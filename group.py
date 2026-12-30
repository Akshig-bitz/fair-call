"""Group mode: a separate phone call with every real person, and one split that's fair to all of them.

  1. Ring the organiser. They say what needs sharing, and answer their questions.
  2. Ring the others. They answer theirs, and never hear what anyone else said.
  3. Ring anyone back if one or two more answers are needed.
  4. Tell the others the result and ask if they're happy. Then tell the organiser.

This file decides who to ring next and what to say. It knows nothing about
phones: server.py makes the real calls, and "python3 play.py group" types them.
"""
import re
import threading
from copy import deepcopy
from dataclasses import dataclass

from conversation import ABOUT, Conversation, listing
from engine import FairSplit
from listen import Heard

FIRST, LAST = 7, 10  # most questions in a call: while others are still to come, and once everyone has answered
TRIES = 3            # how often we ring someone who doesn't answer
EXTRA = 3            # how often we ring one person back with more questions
CANNOT = "Is there anything on the list you can't take, or don't want?"
ALL_IN = "I've spoken to everyone, and"
YES_OR_NO = {"who", "willing", "later", "agree"}  # the stages with a yes or no question


@dataclass
class Person:
    name: str
    number: str = ""
    spoken: bool = False    # they've answered their questions
    heard: dict = None      # the last split we told them
    told: bool = False      # that's still the split
    agreed: bool = None
    wants: tuple = ()       # what they'd like to talk about, if they didn't agree
    money: bool = False     # they'd like to even it out with money
    declined: bool = False  # they don't want to be called again
    wrong: bool = False     # the number belongs to someone else
    later: bool = False     # they asked us to call back later
    tries: int = 0          # calls in a row that got us nowhere
    extra: int = 0          # calls with extra questions

    def wish(self):
        if self.money:
            return f"even out {listing(self.wants)} with some money" if self.wants else "even things out with some money"
        return f"talk about {listing(self.wants) if self.wants else 'it'}"


def read_people(my_name, my_number, others):
    """The group from the settings. `others` looks like "Riya:+9198..., Kabir:+9199..."."""
    people = [Person(my_name.strip(), my_number.replace(" ", ""))]
    for entry in filter(str.strip, others.split(",")):
        name, _, number = entry.partition(":")
        people.append(Person(name.strip(), number.replace(" ", "")))
    if not 2 <= len(people) <= 3:
        raise ValueError("GROUP needs one or two people, like GROUP=Riya:+919800000000, Kabir:+919900000000")
    for person in people:
        if not re.fullmatch(r"[^\W\d_][\w '-]*", person.name):
            raise ValueError("Everyone needs a name. Check MY_NAME and GROUP.")
        if not re.fullmatch(r"\+\d{8,15}", person.number):
            raise ValueError(f"{person.name}'s number should start with + and the country code, like +919800000000.")
    if len({p.name.lower() for p in people}) < len(people):
        raise ValueError("Everyone needs a different name.")
    return people


def names(people):
    people = [p if isinstance(p, str) else p.name for p in people]
    return " and ".join([", ".join(people[:-1]), people[-1]] if len(people) > 1 else people)


class Group:
    """What we know so far, shared by all the calls."""

    def __init__(self, people):
        self.people, self.organiser, self.others = people, people[0], people[1:]
        self.things, self.wishes = [], []
        self.engine = self.split = None
        self.problem = ""              # why there's no split, if it can't be done
        self.shown = self.recorded = False  # for a demo: the calls are on a screen, or recorded
        self.lock = threading.RLock()  # two people can be on the phone at once

    @property
    def demo(self):
        """Who else can see or hear these calls. We say so at the start of every one."""
        return " and ".join(["recorded"] * self.recorded + ["shown on a screen"] * self.shown)

    def person(self, name):
        return next(p for p in self.people if p.name == name)

    def next_calls(self):
        """Who to ring now. Empty when there's nothing left to do."""
        with self.lock:
            me = self.organiser
            if me.told or me.declined or me.tries >= TRIES:
                return []
            if not me.spoken:
                return [me]
            if not self.split and not self.problem:
                for p in self.others:
                    if p.declined or p.tries >= TRIES:
                        self.problem = (f"I had the wrong number for {p.name}" if p.wrong else
                                        f"{p.name} would rather not take part" if p.declined else
                                        f"I couldn't get hold of {p.name}")
                        return [me]
                waiting = [p for p in self.others if not p.spoken]
                if waiting:
                    return waiting
                split, question = self.engine.step()
                if split:
                    self.settle(split)
                else:
                    person = question and self.person(question.person)
                    if person and person.extra < EXTRA:
                        return [person]
                    self.problem = "I couldn't find a split I can prove is fair from the answers I have"
            if self.split:
                untold = [p for p in self.others if not p.told and not p.declined and p.tries < TRIES]
                if untold:
                    return untold
            return [me]

    def settle(self, split):
        """This is the split now. Anyone who agreed to a different one has to hear it again."""
        self.split = split
        for p in self.people:
            if p.told and p.heard != split:
                p.told, p.agreed, p.wants, p.money, p.tries = False, None, (), False, 0

    def finish(self, name, call=None):
        """A call is over. `call` is None if they never picked up."""
        with self.lock:
            person, outcome = self.person(name), call.outcome if call else None
            person.later = outcome == "later"
            if call and call.stage == "agree":  # they heard the split, even if the line dropped after that
                person.spoken, person.heard = True, call.split
            if outcome == "spoken":
                person.extra += person.spoken
                person.spoken, person.tries = True, 0
            elif outcome == "told":
                person.tries = 0
                person.told = call.split == self.split  # not if it changed while they were on the phone
                if person.told:
                    person.agreed, person.wants = call.agreed, () if call.agreed else call.wants
                    person.money = call.money and not call.agreed
            elif outcome == "declined":
                person.declined, person.wrong = True, call.wrong
            else:
                person.tries += 1

    def replies(self):
        """How the others feel about the split, in words."""
        happy = [p for p in self.others if p.agreed]
        said = []
        if happy:
            said.append(f"{names(happy)} {'are' if len(happy) > 1 else 'is'} happy with it.")
        for p in self.others:
            if p.agreed is False:
                said.append(f"{p.name} would like to {p.wish()} first.")
            elif p.agreed is None:
                said.append(f"I don't have an answer from {p.name} yet.")
        return " ".join(said)

    def report(self):
        """The end result, for the screen. It never shows what anyone answered."""
        if not self.split:
            return "No split: " + (self.problem or f"{self.organiser.name}'s call wasn't finished") + "."
        def answer(p):
            return {True: "agreed", None: "no answer yet"}.get(
                p.agreed, f"wants to {p.wish()}")
        lines = [f"{p.name} gets {listing(sorted(self.split[p.name]))} ({answer(p)})" for p in self.people]
        if self.engine.leftover:
            lines.append(f"Nobody can take {listing(sorted(self.engine.leftover))}")
        return "\n".join(lines)


class GroupCall(Conversation):
    """One call with one real person."""
    or_example = ""

    def __init__(self, group, name, ai=None, seed=None):
        super().__init__(ai, seed)
        self.group, self.person, self.me = group, group.person(name), name
        self.others = [p.name for p in group.people if p.name != name]
        self.boss = group.organiser.name
        self.leads = self.person is group.organiser
        self.things, self.engine, self.split = list(group.things), group.engine, group.split
        self.stage = "who"  # then willing, the usual stages, and agree
        self.outcome = None  # spoken, told, later or declined
        self.agreed = None
        self.wants = ()  # things they'd have liked instead
        self.reminded = self.wrong = self.money = False
        self.lock = group.lock
        self.about = ABOUT | {
            "ask_who": "I'm Fair Call, an automated helper, not a real person. "
                       + ("You set this call up." if self.leads else
                          f"{self.boss} asked me to call. I never ask for money, codes or bank details."),
            "ask_flatmates": f"{names(self.others)} {'are' if len(self.others) > 1 else 'is'} in this with you. "
                             "Everyone gets their own call.",
        }
        if group.demo:
            self.about["ask_private"] = (f"This is a demo, so our call is {group.demo}, and an AI service helps me "
                                         "understand you. So please don't share anything private.")

    @property
    def greeting(self):
        demo = f" This is a demo, so our call is {self.group.demo}." if self.group.demo else ""
        return f"Hi, this is Fair Call, an automated helper{self._for_whom}.{demo} Is this {self.me}?"

    @property
    def everyone(self):
        return [p.name for p in self.group.people]

    @property
    def choices(self):
        if self.waiting or self.stage not in YES_OR_NO | {"cannot"}:
            return super().choices
        return ["yes", "no"] if self.stage in YES_OR_NO else ["no"] + [f"I can't take {listing([t])}" for t in self.things]

    @property
    def _for_whom(self):
        """People don't trust unknown numbers, so say who asked for this call right away."""
        return "" if self.leads else f" calling for {self.boss}"

    @property
    def can_edit(self):
        """Only the organiser changes the list, and only before the others have answered about it."""
        return self.leads and not self.person.spoken

    # ---- sharing with the other calls

    def reply(self, said, cut_off=False, continued=False):
        if self.done and not continued:
            return ""
        return super().reply(said, cut_off, continued)

    def _understand(self, said):
        # "Kabir wants the sofa" isn't choosing the sofa. This also keeps names away from the AI.
        others = "|".join(re.escape(name) for name in self.others)
        said = re.sub(rf"\b(?:{others})\b", "they", said, flags=re.I)
        return super()._understand(re.sub(rf"\b{re.escape(self.me)}\b", "me", said, flags=re.I))  # "Riya speaking"

    def _respond(self, heard, cut_off):
        about_the_list = heard.kind in ("edit", "change", "clear", "things", "money", "never_mind", "list_ok", "read_list")
        if self.stage in YES_OR_NO - {"agree"} and about_the_list:
            heard = Heard("unclear")
        with self.group.lock:
            text = super()._respond(heard, cut_off)
            self._share_list()
            return text

    def _share_list(self):
        if self.can_edit:
            self.group.things, self.group.engine = self.things, self.engine

    def _moment(self):
        """Only this person's answers. The others may be answering right now."""
        with self.group.lock:
            now = super()._moment() | {"engine": self.engine, "settled": self.group.split, "mine": None}
            if self.engine:
                e = self.engine
                now["mine"] = (list(e.facts[self.me]), set(e.skipped[self.me]), list(e.history[self.me]),
                               set(e.cannot[self.me]), deepcopy(e.rng))
            return now

    def _go_back_to(self, moment):
        with self.group.lock:
            super()._go_back_to(moment)
            if self.engine:
                e, me = self.engine, self.me
                facts, skipped, history, cannot, e.rng = moment["mine"]
                e.facts[me], e.skipped[me], e.history[me] = list(facts), set(skipped), list(history)
                e.cannot[me] = set(cannot)
                e._forget(me)
                e._restrict()
            self.group.split = moment["settled"]
            self._share_list()

    # ---- the yes or no questions around the call

    def current(self):
        if self.stage == "cannot" and not self.waiting:
            return CANNOT
        if self.stage not in YES_OR_NO or self.waiting:
            return super().current()
        return {"who": f"Is this {self.me}?", "willing": "Is now okay?", "later": "Shall I call you back later?",
                "agree": "Are you happy with that split?"}[self.stage]

    def _too_early(self, heard):
        return super()._too_early(heard) or (self.stage == "agree" and heard.kind in ("yes", "no", "disagree"))

    def _ask_properly(self):
        if self.stage == "agree":
            return f"Let me say it all, so it's clear. {self._result()} {self.current()}"
        return self.current() if self.stage in YES_OR_NO | {"cannot"} else super()._ask_properly()

    def _on_hello(self, heard):
        if self.stage != "who":
            return super()._on_hello(heard)
        return f"Hi! This is Fair Call, an automated helper{self._for_whom}. Is this {self.me}?"

    def _on_repeat(self, heard):
        if self.waiting:
            return self.current()
        if self.stage == "cannot":
            return f"We're sharing {listing(self.things)}. {CANNOT}"
        if self.stage == "agree":
            return f"Of course. {self._result()} {self.current()}"
        if self.stage == "who":
            return f"This is Fair Call, an automated helper{self._for_whom}. {self.current()}"
        if self.stage == "willing":
            return self._ask_if_willing()
        return self.current() if self.stage == "later" else super()._on_repeat(heard)

    def _on_goodbye(self, heard):
        if heard.how == "never" and self.stage != "agree":
            return self._leave("declined", "I'm sorry to have bothered you. I won't call again. Goodbye.")
        if self.stage == "later":
            return self._leave("declined", "No problem, I won't call again. Take care.")
        if self.stage != "agree":
            return self._offer_later("No problem.")
        if not self.reminded:
            self.reminded = True
            return "Before you go, are you happy with that split? Just say yes or no."
        return self._leave("told", "No problem. Goodbye!")

    def _leave(self, outcome, text):
        self.outcome = outcome
        return self._finish(text)

    def _bad_line(self):
        return self._finish("I'm having trouble hearing you on this line, so I'll try again later. Take care.")

    def _offer_later(self, opening):
        self._understood()
        self.stage = "later"
        return f"{opening} Shall I call you back later?"

    def _unclear_yes_or_no(self):
        tries = self._miss()
        if tries > 2:
            return self._bad_line()
        hint = " Say yes or no, or press one for yes and two for no." if tries == 2 else ""
        return f"Sorry, I didn't catch that. {self.current()}{hint}"

    def _at_who(self, heard):
        if heard.kind == "yes":
            self._understood()
            return self._begin()
        if heard.kind != "no":
            return self._unclear_yes_or_no()
        self.wrong = heard.how == "wrong number"
        if self.wrong:
            return self._leave("declined", "Oh, I'm sorry, I must have the wrong number. I won't call again. Goodbye.")
        # Someone else picked up. They can't say no for the person we're looking for.
        return self._leave("later", f"No problem, I'll try {self.me} again later. Thank you. Goodbye.")

    def _at_willing(self, heard):
        if heard.kind == "yes":
            return self._start(f"Great. We're sharing {listing(self.things)}.")
        return self._offer_later("No problem.") if heard.kind == "no" else self._unclear_yes_or_no()

    def _at_later(self, heard):
        if heard.kind == "yes":
            return self._leave("later", "Okay, I'll try again in a while. Take care.")
        if heard.kind == "no":
            return self._leave("declined", "No problem, I won't call again. Take care.")
        return self._unclear_yes_or_no()

    # ---- what this call is for

    def _begin(self):
        hi, group = f"Hi {self.me}.", self.group
        if self.leads and group.problem:
            return self._leave("told", f"{hi} I'm sorry, there's no split yet. {group.problem}, so I won't pretend to "
                                       "have an answer. Nothing has been decided. Take care.")
        changed = "Someone couldn't take one of the things, so" if self.person.heard not in (None, group.split) else ""
        if group.split:
            self.split = group.split
            return self._announce(f"{hi} {changed} there's a new split." if changed else hi)
        if self.person.spoken:
            return self._next(f"{hi} {changed or ALL_IN} I just need a little more from you.")
        if self.engine and self.engine.history[self.me]:
            self.asked = len(self.engine.history[self.me]) - 1
            return self._next(f"{hi} We got cut off, so let's carry on.")
        if self.engine and self.engine.cannot[self.me]:
            return self._ask_favourite(f"{hi} We got cut off, so let's carry on.")
        if self.leads:
            self.stage = "things"
            if self.things:
                return self._so_far(f"{hi} We got cut off, so let's carry on.")
            return (f"{hi} I'll talk to you, {names(self.others)} separately, and find a split that's fair to everyone. "
                    "So, what do you all need to share?")
        self.stage = "willing"
        return f"{hi} {self._ask_if_willing()}"

    def _ask_if_willing(self):
        promise = "" if self.group.demo else ", and I won't tell the others what you pick"
        return (f"{self.boss} asked me to help split some shared things fairly. It's a few quick questions{promise}. "
                "Is now okay?")

    # ---- the list belongs to the organiser

    def _pass_on(self, wish=""):
        if self.leads:
            return "The others are answering about this list, so I can't change it now. " + self.current()
        if wish:
            self.group.wishes.append(f"{self.me} asked to {wish}.")
        return f"{self.boss} made the list, so I can't change it myself, but I'll pass that on. " + self.current()

    def _on_edit(self, heard):
        new = [t for t in heard.add if t not in self.things]
        if self.can_edit or not (new or heard.remove):
            return super()._on_edit(heard)
        wishes = [f"add {listing(new)}"] * bool(new) + [f"take off {listing(heard.remove)}"] * bool(heard.remove)
        return self._pass_on(" and ".join(wishes))

    def _on_change(self, heard):
        if self.can_edit:
            return super()._on_change(heard)
        if self.leads:
            return self._pass_on()
        return f"{self.boss} made the list, so I can't change it. But tell me what's wrong and I'll pass it on. {self.current()}"

    def _on_clear(self, heard):
        return super()._on_clear(heard) if self.can_edit else self._pass_on()

    def _on_restart(self, heard):
        """Once there's a split, everyone's answers are fixed: it was proven from them."""
        return getattr(self, "_at_" + self.stage)(heard) if self.stage in YES_OR_NO else super()._on_restart(heard)

    def _set_things(self, things, renamed=None):
        super()._set_things(things, renamed)
        self.asked = min(self.asked, FIRST - 4)  # leave room to ask about what's new

    def _show_example(self, opening):
        if self.misses >= 4:
            return self._bad_line()
        return "This one is for real, so I need your own things, like a fridge, a sofa and a lamp. What do you share?"

    # ---- the questions

    def _start(self, opening="Perfect."):
        self._understood()
        self.question = self.split = self.previous = None
        self.compared_sets, self.asked = False, 0
        cant = set(self.engine.cannot[self.me]) if self.engine else self.cant
        if self.can_edit:
            self.engine = FairSplit([p.name for p in self.group.people], self.things, seed=int(self.rng.integers(1 << 30)))
        while self.engine.undo(self.me):
            pass
        self.engine.refuse(self.me, cant)
        if self.can_edit:
            opening += (" You can change the list any time." if self.group.demo else
                        " I won't tell the others what you pick, and you can change the list any time.")
        if cant:
            return self._ask_favourite(opening)
        self.stage = "cannot"
        return f"{opening} {CANNOT}"

    # ---- things they can't take

    def _at_cannot(self, heard):
        if heard.kind in ("no", "unsure", "same"):
            self._understood()
            return self._ask_favourite("Good.")
        tries = self._miss()
        if heard.kind == "yes" and tries < 3:
            return "Which one can't you take?"
        if tries == 1:
            return f"Sorry, I missed that. {CANNOT}"
        self.misses = 0
        return self._ask_favourite("Okay, let's go on. You can tell me later too.")

    def _on_list_ok(self, heard):
        return self._at_cannot(Heard("no")) if self.stage == "cannot" else super()._on_list_ok(heard)

    def _carry_on(self, opening):
        return f"{opening} {CANNOT}" if self.stage == "cannot" else super()._carry_on(opening)

    def _on_refuse(self, heard):
        if self.stage != "agree":
            return super()._on_refuse(heard)
        mine = [t for t in heard.things if t in self.split[self.me]]
        if not mine:
            self.engine.refuse(self.me, heard.things)
            return f"You don't have {self._the(heard.things)} in this split. {self.current()}"
        if heard.how == "maybe":
            self.waiting = ("refuse", mine)
            return self.current()
        self._understood()
        self.engine.refuse(self.me, mine)
        self._split_again()
        return self._next(f"Thanks for telling me. I'll make sure you don't get {self._the(mine)}.")

    def _on_allow(self, heard):
        if self.stage == "agree":
            self._split_again()
        return super()._on_allow(heard)

    def _split_again(self):
        self.split = self.group.split = None
        self.asked = min(self.asked, LAST - 4)  # we may need an answer or two more

    def _on_money(self, heard):
        """ "Only if he gives me some money for it." A good way to even things out, but theirs to agree on."""
        if self.stage != "agree":
            return super()._on_money(heard)
        big = self.engine.uneven(self.split, self.me)
        self.agreed, self.money, self.wants = False, True, self.wants or ((big,) if big else ())
        about = f"evening out {listing(self.wants) if self.wants else 'the split'} with some money"
        if self.leads:
            return self._leave("told", f"That can work well. Nothing is final, so talk to the others about {about}. "
                                       "Thanks for using Fair Call. Goodbye!")
        return self._leave("told", f"That can work well. I'll tell {self.boss} you'd like to talk about {about}. "
                                   "Nothing is final. Goodbye!")

    def _next(self, opening):
        self.stage = "question"
        everyone = all(self.group.person(name).spoken for name in self.others)
        while True:
            try:
                split, q = self.engine.step(only=self.me)
                break
            except ValueError:  # their answers can't all be true at once, so leave out the latest
                self.engine.undo(self.me)
                if self.previous:
                    self.engine.skip(self.previous)
                self.previous = None
                opening = "Hmm, that doesn't fit with what you said before, so I'll leave it out."
        if split and everyone:
            self.split = split
            self.group.settle(split)
            return self._announce(opening)
        if q is None or self.asked >= (LAST if everyone else FIRST):
            return self._leave("spoken", f"{opening} Thanks, that's all I need for now. I'll talk to the others, "
                                         "then call you back with the result. Bye for now!")
        self.question = q
        return f"{opening} {self._wording()}"

    # ---- the result

    def _announce(self, opening):
        if self.leads and (not self.person.spoken or any(
                not p.told and not p.declined and p.tries < TRIES for p in self.group.others)):
            return self._leave("spoken", f"{opening} That settles it, I have a split I can prove is fair. "
                                         f"I'll check it with {names(self.others)}, then call you back. Bye for now!")
        self._understood()
        self.stage, self.question = "agree", None
        return f"{opening} {self._result()} Are you happy with that? You can also ask me why."

    def _result(self):
        text = super()._result()
        if not self.leads:
            return text
        return " ".join([text.replace(" Nothing's final unless everyone agrees.", ""), self.group.replies()]
                        + self.group.wishes)

    def _about(self, wanted):
        """ "But I want the umbrella." Say who has it, and why, using only what they told us themselves."""
        self._understood()
        said = []
        for name in self.others:
            theirs = [t for t in wanted if t in self.split[name]]
            if theirs:
                said.append(f"{name} has {listing(theirs)} in this split.")
        reasons = [f for reason in self.engine.reasons(self.split, self.me) for f in reason["facts"]]
        over = next((f for f in reasons if f.better <= self.split[self.me] and set(wanted) & f.worse), None)
        if over:
            said.append(f"You get {self._the(over.better)}, and from your answers, you'd pick that over {self._the(over.worse)}.")
        if not said:
            said = [f"You already have {listing(wanted)} in this split."]
        else:
            self.wants = tuple(wanted)
            said.insert(0, "I hear you.")
        return " ".join(said) + " Are you okay with the split as it is? If you'd rather talk it over, just say no."

    def _at_agree(self, heard):
        mine = self.split[self.me]
        wanted = [t for t in heard.things if t not in mine] or heard.things
        if wanted and heard.kind in ("why", "no", "disagree") and not self.wants:
            return self._about(wanted)
        if heard.kind == "why":
            self._understood()
            return f"{self._explain()} Are you happy with that split?"
        if heard.kind in ("undo", "restart"):
            return ("Everyone's answers are in, so I can't change yours now. But if the split doesn't feel right, just say no. "
                    + self.current())
        if heard.kind not in ("yes", "done", "no", "disagree"):
            return self._unclear_yes_or_no()
        self.agreed = heard.kind in ("yes", "done")
        if not self.leads:
            return self._leave("told", f"Lovely. I'll let {self.boss} know. Thanks, {self.me}. Goodbye!" if self.agreed else
                               f"That's completely okay. I'll tell {self.boss} you'd like to talk about "
                               f"{listing(self.wants) if self.wants else 'it'}. "
                               "Nothing is final. Goodbye!")
        if self.agreed and all(p.agreed for p in self.group.others):
            return self._leave("told", "Then it's settled, everyone agrees. Thanks for using Fair Call. Goodbye!")
        first = f"have a chat with the others{f' about {listing(self.wants)}' if self.wants and not self.agreed else ''} first"
        return self._leave("told", f"That's okay. Nothing is final, so {first}. Thanks for using Fair Call. Goodbye!")
