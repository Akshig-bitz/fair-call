"""Checks that must always pass. Run:  python3 -m pytest -q"""
from fractions import Fraction

import numpy as np
import pytest

from engine import Fact, FairSplit, Question, check_proof, find_proof
from listen import understand, which_item
from simulate import run_family, truly_fair, worth

F = frozenset
ITEMS = ["ring", "piano", "clock"]


def test_combines_answers_into_a_proof():
    facts = [Fact(F({"ring"}), F({"piano"})), Fact(F({"piano"}), F({"clock"}))]
    assert len(find_proof(ITEMS, facts, {"ring"}, {"clock"})) == 2


def test_no_proof_when_answers_do_not_support_it():
    facts = [Fact(F({"ring"}), F({"piano"}))]
    assert find_proof(ITEMS, facts, {"piano"}, {"ring"}) is None
    assert find_proof(ITEMS, facts, {"ring"}, {"piano", "clock"}) is None


def test_checker_rejects_fake_proofs():
    real = Fact(F({"ring"}), F({"piano"}))
    invented = Fact(F({"clock"}), F({"ring"}))
    assert not check_proof(ITEMS, [real], {"clock"}, {"ring"}, [(Fraction(1), invented)])
    assert not check_proof(ITEMS, [real], {"piano"}, {"ring"}, [(Fraction(-1), real)])


@pytest.mark.parametrize("n,m", [(2, 2), (2, 5), (2, 7), (3, 3), (3, 4), (3, 6)])
def test_split_is_fair_by_true_feelings(n, m):
    for seed in range(1000, 1015):
        people = ["Asha", "Riya", "Kabir"][:n]
        items = [f"item{k}" for k in range(m)]
        engine, split, truth, _, _ = run_family(people, items, seed)
        assert split is not None
        assert sorted(i for s in split.values() for i in s) == items
        assert truly_fair(split, truth)
        for p in people:
            engine.reasons(split, p)  # must be explainable


def test_unsure_and_same_answers_never_break_it():
    rng = np.random.default_rng(5)
    finished = 0
    for seed in range(25):
        items = list("abcdef")
        people = ["Asha", "Riya"]
        # whole-number tastes, so exact ties really happen
        truth = {p: dict(zip(items, rng.integers(0, 5, 6).astype(float))) for p in people}
        engine = FairSplit(people, items, seed=seed)
        split = None
        for _ in range(60):
            split, q = engine.step()
            if split or q is None:
                break
            a, b = worth(truth[q.person], q.a), worth(truth[q.person], q.b)
            if rng.random() < 0.2:
                engine.skip(q)
            elif a == b:
                engine.same(q.person, q.a, q.b)
            else:
                engine.prefers(q.person, *((q.a, q.b) if a > b else (q.b, q.a)))
        if split:
            finished += 1
            assert truly_fair(split, truth)
    assert finished >= 20


def test_undo():
    engine = FairSplit(["Asha", "Riya"], ITEMS)
    engine.prefers("Asha", {"ring"}, {"piano"})
    assert engine.undo("Asha") and engine.facts["Asha"] == []
    assert not engine.undo("Asha")


ASK = Question("You", F({"ring"}), F({"piano", "wall clock"}))
OFFER = Question("You", F({"ring"}), F({"piano"}), True)


@pytest.mark.parametrize("text,question,meaning", [
    ("the ring", ASK, "a"), ("Ring please!", ASK, "a"), ("the piano and the clock", ASK, "b"),
    ("the ring over the piano", ASK, "a"), ("ring, not the piano", ASK, "a"),
    ("first one", ASK, "a"), ("the second", ASK, "b"), ("the other one", ASK, "b"),
    ("I'm not sure", ASK, "skip"), ("i don\u2019t know", ASK, "skip"), ("they're the same to me", ASK, "same"),
    ("undo", ASK, "undo"), ("why do you ask?", ASK, "why"), ("can you repeat that", ASK, "repeat"),
    # unclear, so it must ask again and not guess
    ("not the ring", ASK, None), ("anything but the piano", ASK, None),
    ("I love the piano but the ring means more", ASK, None), ("the ring and the piano", ASK, None),
    ("yes", ASK, None), ("hmm", ASK, None), ("", ASK, None), ("I don't want the ring", ASK, None),
    ("yes, happy with that", OFFER, "a"), ("I'd swap", OFFER, "b"), ("I wouldn't swap", OFFER, "a"),
    ("keep mine", OFFER, "a"), ("no swap", OFFER, "a"), ("swap", OFFER, "b"), ("yes", OFFER, None),
    ("no", OFFER, None), ("not happy", OFFER, None),
])
def test_understanding(text, question, meaning):
    assert understand(text, question) == meaning


def test_which_item():
    things = ["ring", "piano", "recipe book"]
    assert which_item("Grandma's recipe book", things) == "recipe book"
    assert which_item("the ring or the piano", things) is None


# ---------------------------------------------------------------- things someone can't take

@pytest.mark.parametrize("seed", range(12))
def test_things_people_cannot_take(seed):
    """Nobody ever gets, or is asked about, a thing they can't take. And the split is still fair."""
    rng = np.random.default_rng(seed)
    people, items = ["Asha", "Riya", "Kabir"], [f"item{k}" for k in range(4 + seed % 4)]
    truth = {p: dict(zip(items, rng.exponential(size=len(items)))) for p in people}
    engine = FairSplit(people, items, seed=seed)
    cannot = {p: {i for i in items if rng.random() < 0.3} for p in people}
    for p in people:
        engine.refuse(p, cannot[p])
        engine.favourite(p, max(items, key=truth[p].get))
    split = None
    for _ in range(60):
        split, q = engine.step()
        if split:
            break
        assert not (q.a | q.b) & cannot[q.person]
        a, b = (sum(truth[q.person][i] for i in side) for side in (q.a, q.b))
        engine.prefers(q.person, *((q.a, q.b) if a >= b else (q.b, q.a)))
    assert split and set().union(*split.values()) == set(items) - set.intersection(*cannot.values())
    for p in people:
        assert not split[p] & cannot[p]
        for other in people:
            usable = split[other] - cannot[p]
            for gone in usable if other != p else ():
                assert sum(truth[p][i] for i in split[p]) >= sum(truth[p][i] for i in usable - {gone}) - 1e-9


def test_changing_your_mind_about_what_you_can_take():
    engine = FairSplit(["Asha", "Riya"], ["fridge", "sofa", "rug"])
    everything = len(engine._splits)
    engine.refuse("Asha", ["fridge"])
    assert len(engine._splits) == everything // 2 and engine.with_items(["fridge", "sofa", "bed"]).cannot["Asha"] == {"fridge"}
    engine.refuse("Riya", ["fridge"])
    assert engine.leftover == {"fridge"}
    engine.allow("Asha", ["fridge"])
    engine.allow("Riya", ["fridge"])
    assert len(engine._splits) == everything


def test_one_huge_thing_is_noticed():
    engine = FairSplit(["Asha", "Riya"], ["land", "sofa", "rug", "lamp"], seed=1)
    engine.favourite("Asha", "land")
    engine.prefers("Asha", {"land"}, {"sofa", "rug"})
    engine.prefers("Asha", {"land"}, {"sofa", "lamp"})
    engine.favourite("Riya", "land")
    split = {"Riya": frozenset({"land"}), "Asha": frozenset({"sofa", "rug", "lamp"})}
    assert engine.uneven(split, "Asha") == "land" and engine.uneven(split, "Riya") is None


def test_never_asks_what_it_already_knows():
    """It once asked "the cycle, or the lamp?" twice in a call. All its guesses were ties, so it looked unanswered."""
    engine = FairSplit(["Asha", "Riya", "Kabir"], ["land", "sofa", "cycle", "lamp", "fridge"], seed=1)
    engine.refuse("Asha", ["fridge"])
    engine.favourite("Asha", "land")
    for better, worse in [({"sofa"}, {"cycle"}), ({"sofa"}, {"lamp"}), ({"sofa"}, {"cycle", "lamp"}),
                          ({"cycle"}, {"lamp"}), ({"land"}, {"sofa", "cycle"})]:
        engine.prefers("Asha", better, worse)
    totals, less = engine._possible_values("Asha")
    ties = totals.copy()
    cycle, lamp = engine._mask({"cycle"}), engine._mask({"lamp"})
    ties[:, cycle] = ties[:, lamp]
    ties[::2, cycle] = np.nextafter(ties[::2, lamp], -1)  # a hair lower
    engine._guesses["Asha"] = (ties, less)
    for _ in range(12):
        split, q = engine.step(only="Asha")
        if split or q is None:
            break
        assert {q.a, q.b} != {F({"cycle"}), F({"lamp"})}
        engine._save("Asha")
        engine.skipped["Asha"].add(frozenset([q.a, q.b]))


@pytest.mark.parametrize("seed", [2, 16, 30, 41])
def test_every_question_is_new(seed):
    rng = np.random.default_rng(seed)
    people, items = ["Asha", "Riya", "Kabir"], [f"item{k}" for k in range(7)]
    truth = {p: dict(zip(items, rng.lognormal(0, 0.8, 7))) for p in people}
    engine = FairSplit(people, items, seed=seed)
    for p in people:
        engine.favourite(p, max(items, key=truth[p].get))
    for p in people:
        for _ in range(8):
            split, q = engine.step(only=p)
            if split or q is None:
                break
            assert not engine._pointless(p, q.a, q.b)
            a, b = (sum(truth[p][i] for i in side) for side in (q.a, q.b))
            engine.prefers(p, *((q.a, q.b) if a >= b else (q.b, q.a)))
