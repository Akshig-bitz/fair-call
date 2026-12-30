"""The fairness engine. No AI in this file: it is all maths.

It does three jobs:
  1. pick the next question worth asking,
  2. find a split that is fair whatever the unknown details turn out to be,
  3. prove that, using only the answers each person actually gave.

Nobody is ever asked for a number. Every answer is just
"I'd rather have THIS than THAT".

"Fair" here means EFX: you would not swap your share for anyone else's
once any single thing is taken out of theirs.

Some things can't go to some people: "I can't take the fridge, I'm going by
train." They never get it, and it doesn't count when they look at someone
else's share, because they couldn't use it there either.
"""
from copy import copy, deepcopy
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations, product

import highspy
import numpy as np

MAX_SPLITS = 20_000  # keeps every reply fast enough for a live call


@dataclass(frozen=True)
class Fact:
    """One thing a person told us: `better` is worth at least as much as `worse`."""
    better: frozenset
    worse: frozenset


@dataclass(frozen=True)
class Question:
    """Ask `person`: would you rather have `a` or `b`?

    If `offer` is True, `a` is the share we have in mind for them, so it can be
    asked as "suppose you got a: would you swap it for b?"
    """
    person: str
    a: frozenset
    b: frozenset
    offer: bool = False


# ---------------------------------------------------------------- solver

class _Solver:
    """Finds the smallest cost.x with x >= 0 and low <= rows.x <= high."""

    def __init__(self, rows, low, high):
        rows = np.asarray(rows, float)
        self.n = rows.shape[1]
        self.h = highspy.Highs()
        self.h.setOptionValue("output_flag", False)
        lp = highspy.HighsLp()
        lp.num_col_, lp.num_row_ = self.n, rows.shape[0]
        lp.col_cost_ = np.zeros(self.n)
        lp.col_lower_ = np.zeros(self.n)
        lp.col_upper_ = np.full(self.n, highspy.kHighsInf)
        lp.row_lower_ = np.asarray(low, float)
        lp.row_upper_ = np.asarray(high, float)
        lp.a_matrix_.format_ = highspy.MatrixFormat.kRowwise
        lp.a_matrix_.start_ = np.arange(rows.shape[0] + 1) * self.n
        lp.a_matrix_.index_ = np.tile(np.arange(self.n), rows.shape[0])
        lp.a_matrix_.value_ = rows.ravel()
        self.h.passModel(lp)

    def smallest(self, cost):
        self.h.changeColsCost(self.n, np.arange(self.n, dtype=np.int32), np.asarray(cost, float))
        self.h.run()
        if self.h.getModelStatus() != highspy.HighsModelStatus.kOptimal:
            return None
        return np.array(self.h.getSolution().col_value)


# ---------------------------------------------------------------- proofs

def _row(items, better, worse):
    return [(i in better) - (i in worse) for i in items]


def find_proof(items, facts, mine, theirs):
    """Show that `mine` is worth at least `theirs`, using only `facts`.

    Returns a list of (weight, fact), or None if the facts are not enough.
    The idea: add up some of the answers so that everything left over is
    something the person owns, which can never be worth less than nothing.
    """
    mine, theirs = frozenset(mine), frozenset(theirs)
    if theirs <= mine:
        return []
    if not facts:
        return None
    columns = np.array([_row(items, f.better, f.worse) for f in facts], float).T
    goal = np.array(_row(items, mine, theirs), float)
    weights = _Solver(columns, np.full(len(goal), -highspy.kHighsInf), goal).smallest(
        np.ones(len(facts)))
    if weights is None:
        return None
    proof = [(Fraction(float(w)).limit_denominator(1000), f)
             for w, f in zip(weights, facts) if w > 1e-7]
    return proof if check_proof(items, facts, mine, theirs, proof) else None


def check_proof(items, facts, mine, theirs, proof):
    """Re-check a proof with exact fractions, without trusting the solver."""
    known = set(facts)
    if any(w < 0 or f not in known for w, f in proof):
        return False
    for i in items:
        left = Fraction((i in mine) - (i in theirs))
        left -= sum((w * ((i in f.better) - (i in f.worse)) for w, f in proof), Fraction(0))
        if left < 0:
            return False
    return True


# ---------------------------------------------------------------- engine

class FairSplit:
    LISTEN = 4  # everyone gets at least this many questions before anything is settled
    TALK = 6    # roughly how many answers per person before it pushes to finish

    def __init__(self, people, items, seed=0):
        self.people, self.items = list(people), list(items)
        if len(set(self.people)) != len(self.people) or len(set(self.items)) != len(self.items):
            raise ValueError("Names and items must all be different.")
        if not 2 <= len(self.people) <= 3:
            raise ValueError("This version handles 2 or 3 people.")
        if len(self.items) < 2 or len(self.people) ** len(self.items) > MAX_SPLITS:
            raise ValueError("Use 2 to 14 items for 2 people, or 2 to 9 items for 3 people.")
        self.facts = {p: [] for p in self.people}
        self.skipped = {p: set() for p in self.people}
        self.history = {p: [] for p in self.people}  # lets a person take back an answer
        self.cannot = {p: set() for p in self.people}  # what each person can't take, or doesn't want
        self.rng = np.random.default_rng(seed)
        self._guesses, self._feels = {}, {}  # worked out once, until that person says more

        m = len(self.items)
        self._bit = {item: 1 << k for k, item in enumerate(self.items)}
        self._has = np.array([[mask >> k & 1 for k in range(m)] for mask in range(1 << m)], bool)
        owners = np.array(list(product(range(len(self.people)), repeat=m)))
        powers = 1 << np.arange(m)
        self._all_splits = self._splits = np.stack([((owners == p) * powers).sum(1)
                                                    for p in range(len(self.people))], 1)
        self._allowed = np.ones(len(owners), bool)  # which of all the splits give nobody something they can't take

    # ---- recording answers

    def _save(self, person):
        self.history[person].append((list(self.facts[person]), set(self.skipped[person])))

    def _add(self, person, pairs):
        self._save(person)
        for better, worse in pairs:
            self.facts[person].append(Fact(frozenset(better), frozenset(worse)))
        self._forget(person)

    def favourite(self, person, item):
        self._add(person, [({item}, {o}) for o in self.items if o != item])

    def prefers(self, person, better, worse):
        self._add(person, [(better, worse)])

    def same(self, person, a, b):
        self._add(person, [(a, b), (b, a)])

    def skip(self, question):
        self._save(question.person)
        self.skipped[question.person].add(frozenset([question.a, question.b]))

    def undo(self, person):
        if not self.history[person]:
            return False
        self.facts[person], self.skipped[person] = self.history[person].pop()
        self._forget(person)
        return True

    # ---- things that can't go to someone

    def refuse(self, person, items):
        """Never give these to this person."""
        self.cannot[person] |= set(items) & set(self.items)
        self._restrict()

    def allow(self, person, items):
        self.cannot[person] -= set(items)
        self._restrict()

    @property
    def leftover(self):
        """Things nobody can take. They stay out of the split."""
        return frozenset.intersection(*(frozenset(self.cannot[p]) for p in self.people))

    def _restrict(self):
        left = self._mask(self.leftover)
        ok = (self._all_splits[:, 0] & left) == left  # park what nobody can take in one place, then drop it
        for k, p in enumerate(self.people):
            ok &= (self._all_splits[:, k] & self._mask(self.cannot[p]) & ~left) == 0
        self._splits, self._allowed = self._all_splits[ok] & ~left, ok
        self._feels.clear()

    def _usable(self, split, person, other):
        """The part of someone else's share that this person could use."""
        return frozenset(split[other]) - self.cannot[person]

    def _forget(self, person):
        self._guesses.pop(person, None)
        self._feels.pop(person, None)

    # ---- changing the list, or stepping back, without losing the answers

    def copy(self):
        """A separate copy of the answers, so a call can return to this moment."""
        twin = copy(self)
        twin.facts = {p: list(f) for p, f in self.facts.items()}
        twin.skipped = {p: set(s) for p, s in self.skipped.items()}
        twin.history = {p: list(h) for p, h in self.history.items()}
        twin.cannot = {p: set(c) for p, c in self.cannot.items()}
        twin._guesses, twin._feels = dict(self._guesses), dict(self._feels)
        twin.rng = deepcopy(self.rng)  # so the same answers lead to the same questions
        return twin

    def with_items(self, items, renamed=None):
        """The same answers, carried over to a changed list of items.

        What we know about the things that stay is still true. "A over B and C"
        means "A over C" once B is gone. But if A itself is gone, that answer
        tells us nothing any more, so it is dropped.
        """
        renamed, keep = renamed or {}, set(items)
        new = FairSplit(self.people, items, seed=int(self.rng.integers(1 << 30)))

        def side(names):
            return frozenset(renamed.get(n, n) for n in names)

        def carry(facts, skipped):
            facts = [Fact(side(f.better), side(f.worse) & keep) for f in facts
                     if side(f.better) <= keep and side(f.worse) & keep]
            pairs = [frozenset(side(s) for s in pair) for pair in skipped]
            return facts, {pair for pair in pairs if all(s <= keep for s in pair)}

        for p in self.people:
            new.facts[p], new.skipped[p] = carry(self.facts[p], self.skipped[p])
            new.history[p] = [carry(*before) for before in self.history[p]]
            new.cannot[p] = set(side(self.cannot[p]) & keep)
        new._restrict()
        return new

    # ---- what each person might feel, given their answers so far

    def _possible_values(self, person, corners=40, count=240):
        """Many different value lists that all agree with this person's answers."""
        if person not in self._guesses:
            m = len(self.items)
            facts = self.facts[person]
            if facts:
                rows = [_row(self.items, f.better, f.worse) for f in facts] + [[1] * m]
                solver = _Solver(rows, [0] * len(facts) + [1],
                                 [highspy.kHighsInf] * len(facts) + [1])
                found = [solver.smallest(self.rng.normal(size=m)) for _ in range(corners)]
                found = [f for f in found if f is not None]
                if not found:
                    raise ValueError(f"{person}'s answers contradict each other.")
                mix = self.rng.dirichlet(np.full(len(found), 0.3), size=count)
                values = mix @ np.array(found)
            else:
                values = self.rng.dirichlet(np.ones(m), size=count)
            values = np.clip(values, 0, None)
            totals = values @ self._has.T
            cheapest = np.where(self._has[None], values[:, None, :], np.inf).min(2)
            cheapest[:, 0] = 0
            self._guesses[person] = (totals, totals - cheapest)
        return self._guesses[person]

    def _feelings(self, i):
        """For every split: is it fair to person number i, how surely, and how much would they like it?"""
        person = self.people[i]
        if person not in self._feels:
            totals, minus_one = self._possible_values(person)
            mine, whole, less = (np.ascontiguousarray(v.T) for v in (totals, totals - 1e-9, minus_one - 1e-9))
            others = [j for j in range(len(self.people)) if j != i]
            usable = ~self._mask(self.cannot[person])
            fair = np.empty((len(self._splits), len(totals)), bool)
            no_envy = np.empty(len(self._splits))
            for k in range(0, len(self._splits), 256):  # small blocks: five times faster than all at once
                block = self._splits[k:k + 256]
                have = mine[block[:, i]]
                fair[k:k + 256] = np.all([have >= less[block[:, j] & usable] for j in others], axis=0)
                no_envy[k:k + 256] = np.all([have >= whole[block[:, j] & usable] for j in others], axis=0).mean(1)
            loved = mine.mean(1)[self._splits[:, i]] ** (1 / len(self.people)) * (0.5 + 0.5 * no_envy)
            self._feels[person] = (fair, fair.mean(1), loved)
        return self._feels[person]

    def _rate_splits(self):
        """For every split: how surely is it fair, and how happy is everyone?"""
        happy, chance, score = [], np.ones(len(self._splits)), np.ones(len(self._splits))
        # Early on, look for a split everyone loves. As the call gets longer,
        # care more and more about simply finishing with a fair one.
        patience = max(0.0, 1 - self.answers_so_far() / (self.TALK * len(self.people)))
        for i in range(len(self.people)):
            fair, surely, loved = self._feelings(i)
            happy.append(fair)
            chance *= surely
            score *= loved ** patience
        return happy, chance, score

    def _names(self, mask):
        return frozenset(i for i in self.items if self._bit[i] & mask)

    def _mask(self, names):
        return sum(self._bit[i] for i in names)

    def _split(self, row):
        return {p: self._names(int(self._splits[row, k])) for k, p in enumerate(self.people)}

    def answers_so_far(self):
        return sum(len(h) for h in self.history.values())

    # ---- the two things the phone agent calls

    def unproven(self, split):
        """Comparisons this split still relies on that nobody has confirmed."""
        gaps = []
        for p in self.people:
            for q in self.people:
                if p == q:
                    continue
                theirs = self._usable(split, p, q)
                for gone in sorted(theirs):
                    rest = theirs - {gone}
                    if find_proof(self.items, self.facts[p], split[p], rest) is None:
                        gaps.append(Question(p, frozenset(split[p]), frozenset(rest)))
        return gaps

    def solve(self):
        """A split proven fair from the answers so far, or None."""
        return self._look()[0]

    def next_question(self, only=None):
        """The most useful question now (or None). `only` limits it to one person."""
        return self._look(only)[1]

    def step(self, only=None):
        """(finished split, None) or (None, next question). `only` limits questions to one person."""
        return self._look(only)

    def best_guess(self):
        """The likeliest fair split when proof isn't possible. Never call it proven."""
        _, chance, score = self._rate_splits()
        return self._split(int(np.argmax(chance * score)))

    def _look(self, only=None):
        happy, chance, score = self._rate_splits()
        order = np.argsort(-chance * score, kind="stable")
        quiet = [p for p in self.people
                 if len(self.history[p]) < self.LISTEN and only in (None, p)]
        if quiet:
            person = min(quiet, key=lambda p: len(self.history[p]))
            question = self._pick(happy, chance, score, order[:60], person)
            if question:
                return None, question
        gaps = []
        tried = 0
        for row in order[:60]:
            if chance[row] < 1 or tried == 6:
                continue
            tried += 1
            split = self._split(row)
            missing = self.unproven(split)
            if not missing:
                return split, None
            gaps = gaps or missing
        # Sure enough about the front-runner? Then stop exploring and offer it.
        # The bar drops as the call goes on, so calls can't drag.
        bar = 0.35 + 0.6 * max(0.0, 1 - self.answers_so_far() / (self.TALK * len(self.people)))
        question = None
        for row in order[:3]:
            if question is None and chance[row] >= bar:
                question = self._offer(self._split(row), only)
        question = question or self._pick(happy, chance, score, order[:60], only)
        if question is None:
            # Simple questions can't help, so ask for the missing piece directly.
            candidates = gaps or [g for row in order[:8] for g in self.unproven(self._split(row))]
            for g in candidates:
                if only in (None, g.person) and not self._pointless(g.person, g.a, g.b):
                    question = g
                    break
        return None, question

    def _offer(self, split, only):
        """The 'would you swap?' question that settles the most about this split."""
        best, best_gain = None, 0
        for gap_person in self.people:
            if only not in (None, gap_person):
                continue
            mine = split[gap_person]
            totals, _ = self._possible_values(gap_person)
            for other in self.people:
                if other == gap_person or not mine:
                    continue
                theirs = self._usable(split, gap_person, other)
                gaps = [g for g in sorted(theirs)
                        if find_proof(self.items, self.facts[gap_person], mine, theirs - {g}) is None]
                for rest, settles in [(theirs, len(gaps))] + [(theirs - {g}, 1) for g in gaps]:
                    if not gaps:
                        continue
                    yes = (totals[:, self._mask(mine)] >= totals[:, self._mask(rest)]).mean()
                    if yes * settles > best_gain and not self._pointless(gap_person, mine, rest):
                        best, best_gain = Question(gap_person, mine, rest, True), yes * settles
        return best

    def _pick(self, happy, chance, score, top, only):
        """Try every short question and keep the one that helps most on average."""
        best, best_gain = None, 1e-3 if only is None else -0.5
        now = (chance[top] * score[top]).max()
        small = [c for size in (1, 2) for c in combinations(self.items, size)]
        pairs = [(a, b) for a, b in combinations(small, 2) if not set(a) & set(b)]
        masks = np.array([[self._mask(a), self._mask(b)] for a, b in pairs])
        effort = np.array([0.004 * (len(a) + len(b) - 2) for a, b in pairs])
        for i, p in enumerate(self.people):
            if only not in (None, p):
                continue
            totals, _ = self._possible_values(p)
            says_a = totals[:, masks[:, 0]] >= totals[:, masks[:, 1]]
            fair = happy[i][top].T.astype(float)
            others = np.prod([happy[j][top].mean(1) for j in range(len(self.people))
                              if j != i], axis=0)
            after = 0
            for answer in (says_a, ~says_a):
                # chance of this answer x how good the best split then looks
                after = after + (answer.T @ fair / len(fair) * others * score[top]).max(1)
            part = says_a.mean(0).clip(1e-9, 1 - 1e-9)
            surprise = -(part * np.log2(part) + (1 - part) * np.log2(1 - part))
            gain = (after - now) / max(now, 1e-9) + 0.03 * surprise - effort
            gain[(part < 0.02) | (part > 0.98)] = -1
            gain[(masks[:, 0] | masks[:, 1]) & self._mask(self.cannot[p]) > 0] = -1  # pointless to ask about these
            for k in np.argsort(-gain)[:40]:
                if gain[k] <= best_gain:
                    break
                a, b = map(frozenset, pairs[k])
                if self._pointless(p, a, b):
                    continue
                best, best_gain = Question(p, a, b), gain[k]
                break
        return best

    def _pointless(self, person, a, b):
        """True if they'd rather not answer this, or their other answers already settle it.

        The guesses alone can't tell: if they all happen to be ties, rounding makes a settled question look open.
        """
        facts = self.facts[person]
        return frozenset([a, b]) in self.skipped[person] or any(
            find_proof(self.items, facts, *pair) is not None for pair in ((a, b), (b, a)))

    # ---- showing it on a screen

    def chances(self):
        """For every way to split the things: how likely is it to be fair to everyone, from the answers so far?

        The order never changes: first everything to the first person, and the last thing moves on fastest.
        0 means it's ruled out. This is a good guess, not a proof. Only step() proves things.
        """
        every = np.zeros(len(self._all_splits))
        every[self._allowed] = self._rate_splits()[1]
        return every

    def place(self, split):
        """Where this split is in that order."""
        owner = {item: k for k, p in enumerate(self.people) for item in split[p]}
        place = 0
        for item in self.items:
            place = place * len(self.people) + owner.get(item, 0)
        return place

    # ---- explaining the result

    def checks(self, split, person):
        """Everything "fair" promises this person: they'd keep their share over anyone else's, minus any one thing.

        Each check is (whose share, the thing taken out, what's left of it, the answers that settle it).
        """
        for other in self.people:
            theirs = self._usable(split, person, other) if other != person else ()
            for gone in sorted(theirs, key=self.items.index):
                proof = find_proof(self.items, self.facts[person], split[person], theirs - {gone})
                if proof is None:
                    raise ValueError("This split has not been proven fair.")
                yield other, gone, theirs - {gone}, [f for _, f in proof]

    def reasons(self, split, person):
        """Why `person` should be content, using only that person's own answers."""
        out = []
        for other in self.people:
            if other == person:
                continue
            theirs = self._usable(split, person, other)
            if not theirs:
                out.append({"other": other, "kind": "nothing to envy", "facts": []})
                continue
            proof = find_proof(self.items, self.facts[person], split[person], theirs)
            if proof is not None:
                out.append({"other": other, "kind": "prefers own", "facts": [f for _, f in proof]})
                continue
            used = []
            for gone in sorted(theirs):
                part = find_proof(self.items, self.facts[person], split[person], theirs - {gone})
                if part is None:
                    raise ValueError("This split has not been proven fair.")
                used += [f for _, f in part if f not in used]
            kind = "single item" if len(theirs) == 1 else "within one item"
            out.append({"other": other, "kind": kind, "facts": used})
        return out

    def uneven(self, split, person):
        """One thing in someone else's share that's probably worth more to this person than all they get, or None.

        With one huge thing, like land, even the fairest split leaves people
        feeling short. EFX allows that, so we say it instead of hiding it.
        """
        if not split[person]:
            return None  # they didn't want anything
        totals, _ = self._possible_values(person)
        mine = totals[:, self._mask(split[person])]
        sure = {i: float((totals[:, self._bit[i]] >= mine).mean())
                for other in self.people if other != person for i in self._usable(split, person, other)}
        most = max(sure, key=sure.get, default=None)
        return most if most and sure[most] >= 0.5 else None
