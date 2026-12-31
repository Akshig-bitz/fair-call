"""One phone call, from hello to the result.

Text in, text out. It knows nothing about phones, so the same call can be typed
in a terminal (play.py) or spoken through Twilio (server.py).

This is solo mode: the caller is real, and two pretend flatmates answer for
themselves in the background. group.py builds on it for calls with real people.

Three rules keep a call from going wrong:
  - Nobody gets stuck. After two misses it moves on, or ends kindly.
  - The list changes only when the caller asks, and it says exactly what changed.
  - Changing the list keeps every answer that still makes sense.
"""
import re
from contextlib import nullcontext
from copy import deepcopy

import numpy as np

from engine import FairSplit
from listen import Heard, alike, closer, hear, known, mentioned
from words import MONEY

YOU = "You"
FLATMATES = ["Riya", "Kabir"]
EXAMPLE = ["fridge", "desk", "sofa", "bicycle", "kettle", "lamp"]
FEWEST, MOST = 3, 9
MOST_QUESTIONS = 14

GREETING = ("Hi, this is Fair Call. I'm an automated helper, and I split things so nobody feels cheated. "
            "Let's say you're moving out, and I'll play your two flatmates, Riya and Kabir. "
            "So, tell me what you all need to share, or just say example.")
ANYTHING_ELSE = "Want to hear why it's fair, or change anything?"
NODS = ["Got it.", "Okay.", "Makes sense.", "Alright.", "Good to know."]
OPENERS = ["Would you rather have", "And what about", "How about", "Which would you pick,"]
NO_MONEY = "I can only split objects, not money or bills."
ALOUD = {"tv": "TV", "ac": "AC", "pc": "PC"}

# Asides: we answer them, then go back to whatever we were asking.
ASIDES = {"hello", "hear_me", "still_here", "wait", "fragment", "repeat", "read_list"}
# What people say while we're saying goodbye. Anything else means they're not done yet.
PARTING = {"goodbye", "done", "yes", "no", "hello", "still_here", "hear_me", "repeat", "fragment", "unsure"}

ABOUT = {
    "ask_language": "Sorry, I only speak English for now. Short answers are fine, like yes, no, or just the name of the thing.",
    "ask_who": "I'm Fair Call, an automated helper, not a real person.",
    "ask_flatmates": "Riya and Kabir are pretend. I answer for them, so you can try this on your own.",
    "ask_how": "I ask you a few this-or-that questions, ask the others too, and then suggest a split "
               "I can prove is fair.",
    "ask_long": "It's quick, just a few short questions.",
    "ask_private": "I don't keep a recording, and I won't tell the others what you say. But an AI service helps me "
                   "understand you, so please don't share anything private.",
    "ask_legal": "No, it's only a suggestion, not legal advice.",
    "ask_cost": "I don't charge anything, though your phone company might.",
}


def aloud(thing):
    """How we say it, and how the website shows it: "tv" is "TV"."""
    return " ".join(ALOUD.get(w, w) for w in thing.split())


def listing(things):
    """ "the fan, the lamp and the TV" """
    things = ["the " + aloud(t) for t in things]
    if len(things) < 2:
        return "".join(things) or "nothing"
    return ", ".join(things[:-1]) + " and " + things[-1]


class Conversation:
    me, others = YOU, FLATMATES
    about = ABOUT
    or_example = ", or say example and I'll pick some"

    def __init__(self, ai=None, seed=None):
        self.ai = ai
        self.rng = np.random.default_rng(seed)
        self.stage = "things"  # then confirm, favourite, question and wrap
        self.done = False
        self.things, self.tastes = [], {}
        self.engine = self.split = self.question = self.previous = None
        self.asked = 0
        self.misses = 0        # replies in a row we couldn't use
        self.cant = set()      # things they can't take, said before the questions began
        self.refused = ()      # what they've only just refused, so "go back" can undo it
        self.unsure = 0        # questions they couldn't choose an answer to
        self.guess = None      # the favourite we think we heard, until they say it's right
        self.loves = None      # their favourite
        self.lock = nullcontext()  # group calls share an engine, so they take turns
        self.lost = 0          # questions in a row we had to give up on
        self.waiting = None    # what we've asked about the list, like ("add", None)
        self.added = []        # what we just added, so "no, a lamp" can put it right
        self.explained = self.compared_sets = self.reasked = self.pausing = False
        self.heard = None      # what we took their last sentence to mean
        self._before = None    # the moment before their last sentence, and that sentence

    @property
    def greeting(self):
        return GREETING

    @property
    def everyone(self):
        return [self.me, *self.others]

    @property
    def choices(self):
        """Answers they can also give with a key or a tap. The first one is key 1."""
        if self.waiting:
            return ["yes", "no"] if self.waiting[0] in ("clear", "refuse", "nothing") else []
        if self.stage == "question":
            return ["one", "two"]
        if self.stage == "confirm" or self.guess:
            return ["yes", "no"]
        if self.stage == "favourite":
            return [t for t in self.things if t not in self.engine.cannot[self.me]]
        if self.stage == "wrap":
            return ["why is it fair", "no, that's all"]
        return ["example"] if self.or_example and not self.things else []

    def fits(self, said):
        """True if these words clearly answer the question we've just asked, and aren't about an earlier one.

        On the website people can read a question, and answer before we've finished saying it.
        """
        if not self.choices or re.search(r"\b(?:no wait|wait|sorry|i mean|actually|go back)\b", said.lower()):
            return False
        heard = hear(said, self.stage, self.things, self.question, None, self.waiting)
        return bool(heard) and heard.sure and heard.kind in ("a", "b", "same", "pick", "yes", "no", "done", "why", "example")

    def lists(self, said, saying):
        """True if they've started naming things while we're still talking, and it isn't our own voice coming back."""
        heard = hear(said, "things", self.things) if self.stage == "things" else None
        return bool(heard) and heard.kind == "things" and any(t not in saying.lower() for t in heard.things)

    def only_hello(self, said):
        """True if it's only what people say as they pick up, like "hello?" or "yes?", so it isn't an answer yet."""
        heard = hear(said, self.stage, self.things, self.question)
        if heard is None:
            return len(said.split()) <= 3
        return heard.kind in ("hello", "hear_me", "still_here", "yes", "unsure", "fragment")

    # ---- hearing a reply

    def reply(self, said, cut_off=False, continued=False):
        """What the agent says next.

        cut_off:   they spoke over us before hearing our question, so this can't
                   be an answer to it
        continued: they hadn't finished talking, so this belongs to what they
                   said just before. We go back and take both parts together.
        """
        if continued and self._before:
            moment, start = self._before
            self._go_back_to(moment)
            said = f"{start} {said}"
        elif self.done:
            heard = hear(said, self.stage, self.things, self.question, self.previous)
            if heard is None or heard.kind in PARTING:
                return ""
            self.done = False  # "wait, one more thing"
        self._before = (self._moment(), said)
        self.heard = self._understand(said)
        return self._respond(self.heard, cut_off)

    def recover(self):
        """Something broke. Go back to before their last sentence, and ask again."""
        if self._before:
            self._go_back_to(self._before[0])
        self._before = None
        return "Sorry, I lost my train of thought. " + self.current()

    def _moment(self):
        """A copy of everything that can change, so we can come back to this point."""
        now = {k: v for k, v in self.__dict__.items() if k not in ("ai", "_before")}
        return now | {"things": list(self.things), "added": list(self.added), "rng": deepcopy(self.rng),
                      "tastes": {name: dict(taste) for name, taste in self.tastes.items()},
                      "engine": self.engine.copy() if self.engine else None}

    def _go_back_to(self, moment):
        self.__dict__.update(moment)

    def _understand(self, said):
        """Simple rules first, because they're instant. The AI helps when they aren't sure."""
        back = self._taking_back(said)
        if back:
            return Heard("allow", things=back)
        heard = hear(said, self.stage, self.things, self.question, self.previous, self.waiting, self.added)
        if self.ai and (heard is None or not heard.sure):
            heard = self.ai.hear(said, self.stage, self.things, self.question, self.waiting, self.current()) or heard
            if heard and heard.kind in ("a", "b") and closer(said, self.question, 0.5, 0.15) not in (None, heard.kind):
                return Heard("unclear")  # it guessed one option, but the word sounds more like the other
        return heard or Heard("unclear")

    def _respond(self, heard, cut_off):
        self.added, self.pausing = [], False
        guess, self.guess = self.guess, None
        # If we'd asked what to change, that question is over now, unless this was only an aside.
        waiting, self.waiting = self.waiting, None
        if heard.kind in ASIDES or heard.kind in ABOUT:
            self.waiting = waiting
        if cut_off and not waiting and not self.reasked and self._too_early(heard):
            self.reasked = True
            return self._ask_properly()
        self.reasked = False
        if heard.kind in ABOUT:
            return f"{self.about[heard.kind]} {self.current()}"
        refused, self.refused = self.refused, ()
        if heard.kind == "undo" and refused:
            return self._on_allow(Heard("allow", things=list(refused)))
        if heard.kind == "unclear" and waiting:
            return self._unclear_change(waiting)
        # Some replies mean the same thing all through the call. The rest depend on where we are.
        anywhere = getattr(self, "_on_" + heard.kind, None)
        if anywhere:
            return anywhere(heard)
        return self._at_favourite(heard, guess) if self.stage == "favourite" else getattr(self, "_at_" + self.stage)(heard)

    def _miss(self):
        self.misses += 1
        return self.misses

    def _understood(self):
        self.misses = self.lost = 0

    # ---- speaking over us

    def _too_early(self, heard):
        """They spoke before hearing the question, and this sounds like an answer to it."""
        answers = {"favourite": ("pick", "which", "unsure"), "question": ("a", "b", "same", "unsure", "elsewhere")}
        return self.stage != "wrap" and (
            heard.kind == "unclear" or heard.kind in answers.get(self.stage, ()))

    def _ask_properly(self):
        if self.stage == "things" and not self.things:
            return f"Sure. Just tell me {FEWEST} to {MOST} things you need to share{self.or_example}."
        if self.stage in ("things", "confirm"):
            return "Go on. " + self.current()
        if self.stage == "favourite":
            return f"Sorry, let me ask that properly. Which would you most hate to lose: {listing(self.things)}?"
        return "Sorry, let me ask that properly. " + self._wording()

    # ---- things people can say at any point

    def current(self):
        """The question we're waiting on, in as few words as possible."""
        if self.waiting:
            how, target = self.waiting
            if how == "refuse":
                return f"Should I make sure you don't get {self._the(target)}?"
            if how == "nothing":
                return "Just to check, you don't want anything from the list at all?"
            if target:
                return f"What should it be instead of {listing([target])}?"
            return {"add": "What should I add?", "remove": "Which one should I take off?",
                    "clear": "Do you want me to clear the whole list?"}.get(how, "What should I change?")
        if self.stage == "things":
            return "What else do you need to share?" if self.things else "So, what do you all need to share?"
        if self.stage == "confirm":
            return "Is the list right?"
        if self.stage == "favourite":
            return "Which one would you most hate to lose?"
        if self.stage == "wrap":
            return ANYTHING_ELSE
        q = self.question
        if q.offer:
            return f"So, would you keep {self._the(q.a)}, or swap for {self._the(q.b)}?"
        return f"So, {self._the(q.a)}, or {self._the(q.b)}?"

    def _on_hello(self, heard):
        if self.stage == "things" and not self.things:
            return "Hi there! Nice to meet you. Tell me what you all need to share, like a fridge, a sofa and a lamp."
        return "Hi, I'm still here. " + self.current()

    def _on_hear_me(self, heard):
        return "Yes, I'm here, and I can hear you. " + self.current()

    def _on_still_here(self, heard):
        return "Great. " + self.current()

    def _on_wait(self, heard):
        self.pausing = True  # server.py gives them longer before checking on them
        return "Sure, take your time."

    def _on_fragment(self, heard):
        return self.current()

    def _on_money(self, heard):
        return f"{NO_MONEY} You could divide those equally yourselves. {self.current()}"

    def _on_repeat(self, heard):
        if self.waiting:
            return self.current()
        if self.stage == "wrap":
            return f"Of course. {self._result()} Anything else?"
        if self.stage == "question":
            return self._simpler()
        if self.stage == "favourite":
            return f"Out of {listing(self.things)}, which one would you most hate to lose?"
        if self.stage == "confirm":
            return f"I have {listing(self.things)}. Is that right?"
        if self.things:
            return f"So far I have {listing(self.things)}. {self.current()}"
        return f"I help people split shared things fairly. Tell me what you all need to share{self.or_example}."

    def _on_restart(self, heard):
        return self._start("Sure, let's go again.")

    def _on_goodbye(self, heard):
        if self.stage == "wrap":
            return self._thanks()
        return self._finish("No problem. Nothing has been decided. Take care.")

    def _finish(self, text):
        self.done = True
        return text

    # ---- the list

    def _the(self, names):
        """These things, in the order the caller gave them."""
        return listing(sorted(names, key=lambda t: self.things.index(t) if t in self.things else len(self.things)))

    def _on_read_list(self, heard):
        if not self.things:
            return "I don't have anything on the list yet. " + self.current()
        return f"Sure. It's {listing(self.things)}. {self.current()}"

    def _on_clear(self, heard):
        if heard.how != "sure":  # never throw the list away because of one sentence, we may have misheard it
            self.waiting = ("clear", None)
            return self.current()
        self._understood()
        self.things, self.stage = [], "things"
        self.engine = self.split = self.question = self.previous = None
        return "Okay, let's start the list again. What do you all need to share?"

    def _on_change(self, heard):
        """They want to change the list but haven't said how, so ask."""
        if self.stage == "things" and heard.how in ("", "add"):
            return "Sure. What else do you need to share?"
        target = heard.things[0] if heard.how == "replace" and heard.things else None
        self.waiting = (heard.how or "change", target)
        if heard.how == "remove" and len(heard.things) > 1:
            return f"Which one should I take off, {' or '.join(listing([t]) for t in heard.things)}?"
        return "Sure. " + self.current()

    def _on_list_ok(self, heard):
        if self._miss() > 2:  # we keep misunderstanding each other, so move on
            return getattr(self, "_at_" + self.stage)(Heard("unclear"))
        return "Okay, the list stays as it is. " + self.current()

    def _on_never_mind(self, heard):
        self._understood()
        if self.stage == "confirm":
            return self._start("Okay, we'll keep it as it is.")
        return "Okay, we'll keep it as it is. " + self.current()

    def _unclear_change(self, waiting):
        """We asked what to change and couldn't follow the answer. Ask once more, then move on."""
        if self._miss() == 1:
            self.waiting = waiting
            return f"Sorry, I didn't catch that. You can say never mind. {self.current()}"
        self.misses = 0
        if waiting[0] in ("refuse", "nothing"):
            return "Okay, let's go on. " + self.current()
        if self.stage == "confirm":
            return self._start("Let's go with the list we have. You can change it later.")
        return "Let's leave the list for now. " + self.current()

    def _on_edit(self, heard):
        """Change the list, say exactly what changed, and carry on from where we were."""
        self._understood()
        new = [t for t in dict.fromkeys(heard.add) if t not in self.things]
        old = [t for t in self.things if t in heard.remove and t not in heard.add]  # never lose what they asked for
        said, renamed = [], {}
        if len(new) == len(old) == 1:
            things = [new[0] if t == old[0] else t for t in self.things]
            if alike(new[0], old[0]) >= 0.8 or not known(old[0]):
                renamed = {old[0]: new[0]}  # we misheard it, so what they told us about it still counts
            said.append(f"Okay, {listing(new)} instead of {listing(old)}.")
        else:
            room = MOST - len(self.things) + len(old)
            new, extra = new[:room], new[room:]
            spare = len(self.things) + len(new) - FEWEST if self.stage != "things" else len(old)
            old, kept = old[:max(0, spare)], old[max(0, spare):]
            things = [t for t in self.things if t not in old] + new
            done = [f"added {listing(new)}"] * bool(new) + [f"taken off {listing(old)}"] * bool(old)
            if done:
                said.append(f"Okay, I've {' and '.join(done)}.")
            if extra:
                said.append(f"I can only handle {MOST} things, so I've left out {listing(extra)}.")
            if kept:
                said.append(f"I need at least {FEWEST} things, so I've kept {listing(kept)}.")
        if heard.money:
            said.append(NO_MONEY)
        already = [t for t in heard.add if t in self.things and t not in new]
        if already and things == self.things:
            said.append(f"I already have {listing(already)}.")
        if heard.missing:
            said.append(f"I can't find {listing(heard.missing)} on the list.")
        if things == self.things:
            return " ".join(said + [self.current()])
        self._set_things(things, renamed)
        self.added = new
        return self._carry_on(" ".join(said))

    # ---- things they can't take

    def _on_refuse(self, heard):
        """ "I can't take the fridge, I'm going by train." Make sure they never get it."""
        things = [t for t in self.things if t in heard.things]
        self._understood()
        if not self.engine:
            self.cant |= set(things)
            return f"Okay, I'll make sure you don't get {self._the(things)}. {self.current()}"
        everything = set(things) | self.engine.cannot[self.me] >= set(self.things)
        if heard.how != "sure" and (everything or heard.how == "maybe"):
            self.waiting = ("nothing" if everything else "refuse", things)
            return self.current()
        self.engine.refuse(self.me, things)
        self.refused, self.previous = tuple(things), None
        if self.loves in things and not self.asked:  # nobody loves what they can't take, so we'd misheard one of the two
            self.engine.undo(self.me)
            self.stage, self.loves = "favourite", None
        return self._ask_on("Okay, then I'll split it between the others." if everything else
                            f"Okay, I'll make sure you don't get {self._the(things)}.")

    def _taking_back(self, said):
        """ "Actually, I can take the fridge." """
        refused = [t for t in self.things if t in self.engine.cannot[self.me]] if self.engine else []
        can = re.search(r"\bi (?:can|could|will|do|might)(?: \w+)? (?:take|use|carry|manage|want|need)\b", said.lower())
        return mentioned(said.lower(), refused) if refused and can else []

    def _on_allow(self, heard):
        self._understood()
        self.engine.allow(self.me, heard.things)
        self.cant -= set(heard.things)
        return self._ask_on(f"Okay, you could get {self._the(heard.things)} again.")

    def _ask_on(self, opening):
        """Go on with the questions, wherever we were."""
        if self.stage in ("favourite", "cannot"):
            return self._ask_favourite(opening)
        return self._next(opening)

    def _ask_favourite(self, opening):
        if len(set(self.things) - self.engine.cannot[self.me]) < 2:
            return self._next(opening)  # there's nothing to choose between
        self.stage = "favourite"
        return f"{opening} So, which one would you most hate to lose?"

    def _on_things(self, heard):
        """They named several things at once: a first list, or the whole list again."""
        if self.stage == "things":
            return self._take(heard)
        if set(heard.things) == set(self.things):
            same = "That's the same list, and the order doesn't matter."
            return self._start(same) if self.stage == "confirm" else f"{same} {self.current()}"
        if self.stage == "confirm" and len(heard.things) >= FEWEST:
            self.things = []
            return self._take(heard)
        return self._on_edit(Heard("edit", add=heard.things, money=heard.money,
                                   remove=[t for t in self.things if t not in heard.things]))

    def _set_things(self, things, renamed=None):
        """Swap in the new list, keeping the answers that still make sense."""
        renamed = renamed or {}
        self.things, self.split = things, None
        for name, taste in self.tastes.items():
            taste = {renamed.get(t, t): value for t, value in taste.items()}
            self.tastes[name] = {t: taste.get(t, float(self.rng.exponential())) for t in things}
        if self.engine:
            self.engine = self.engine.with_items(things, renamed)
        self.previous = None
        self.asked = min(self.asked, MOST_QUESTIONS - 6)  # leave room to ask about what's new

    def _carry_on(self, opening):
        if self.stage == "things":
            return self._so_far(opening)
        if self.stage == "confirm":
            return f"{opening} Is that everything?"
        if self.stage == "favourite":
            return f"{opening} So, which one would you most hate to lose?"
        return self._next(opening)

    # ---- where we are: collecting the list

    def _at_things(self, heard):
        if heard.kind == "example":
            return self._show_example("Okay,")
        if heard.kind == "no":
            return "Sure, go on. What else is there?"
        tries = self._miss()
        if tries >= 3 and not (heard.kind == "unclear" and self.things):
            return self._show_example("Let me show you with an example instead.")
        if heard.kind == "yes" and self.things:
            return (f"I need at least {FEWEST} things to make it worth splitting, and I have {listing(self.things)}. "
                    "Is there anything else you share, even something small?")
        if heard.kind in ("yes", "unsure"):
            return f"That's okay. Name a few things you share{self.or_example}."
        if tries >= 5:
            return self._bad_line()
        if self.things:
            return f"So far I have {listing(self.things)}. What else is there?"
        if tries == 1:
            return "Sorry, I didn't catch that. Tell me what you share, like a fridge, a sofa and a lamp."
        return "I'm still not getting it, sorry. Let's go one at a time. What's the first thing you share?"

    def _take(self, heard):
        """Add what they named, and read it back once we have enough."""
        self._understood()
        why = "not money or bills" if any(MONEY & set(t.split()) for t in heard.money) else "so tell me if I misheard"
        note = f"I've left out {listing(heard.money)}. I can only split objects, {why}. " if heard.money else ""
        things = list(dict.fromkeys(self.things + heard.things))
        self.things, extra = things[:MOST], things[MOST:]
        if extra:
            self.stage = "confirm"
            return (f"{note}That's {len(things)} things, and I can only handle {MOST}, so I've left out "
                    f"{listing(extra)}. You can swap one for another. Is that okay?")
        return self._so_far(note.strip())

    def _so_far(self, opening=""):
        if len(self.things) >= FEWEST:
            self.stage = "confirm"
            text = f"So that's {listing(self.things)}. Right?"
        elif self.things:
            text = f"So far I have {listing(self.things)}. I need at least {FEWEST}, so what else is there?"
        else:
            text = "Tell me the things you need to share, like a fridge, a sofa and a lamp."
        return f"{opening} {text}".strip()

    def _show_example(self, opening):
        self.things = list(EXAMPLE)
        return self._start(f"{opening} let's say it's {listing(EXAMPLE)}." if opening.endswith(",") else
                           f"{opening} Say you share {listing(EXAMPLE)}.")

    # ---- where we are: checking the list

    def _at_confirm(self, heard):
        if heard.kind == "yes":
            return self._start()
        if heard.kind == "no":
            self.waiting = ("change", None)
            return "Okay, what should I change?"
        if self._miss() == 1:
            return "Sorry, I missed that. Is the list right, or should I change something?"
        return self._start("Let's go with that list for now.")

    def _start(self, opening="Perfect."):
        """Begin the questions."""
        self._understood()
        self.question = self.split = self.previous = None
        self.explained = self.compared_sets = False
        self.asked = 0
        cant = set(self.engine.cannot[self.me]) if self.engine else self.cant
        self.engine = FairSplit([self.me, *self.others], self.things, seed=int(self.rng.integers(1 << 30)))
        self.engine.refuse(self.me, cant)
        for name in self.others:
            before = self.tastes.get(name, {})
            self.tastes[name] = {t: before.get(t, float(self.rng.exponential())) for t in self.things}
        self.stage = "favourite"
        return (f"{opening} I won't tell the others what you pick, and you can change the list any time. "
                "So, which one would you most hate to lose?")

    # ---- where we are: the one thing they'd hate to lose

    def _at_favourite(self, heard, guess=None):
        if guess and heard.kind == "yes":
            heard = Heard("pick", things=[guess])
        elif guess and heard.kind == "no":
            return "Okay, sorry about that. Which one would you most hate to lose?"
        if heard.kind == "pick" and heard.things:
            # This one answer says a lot, so check it if the line made it unclear.
            if (heard.close or heard.by_ai) and heard.things[0] != guess:
                self.guess = heard.things[0]
                asks = "Do you mean" if heard.by_ai else "Did you say"  # they may have described it: "the one that keeps food cold"
                return f"{asks} {listing(heard.things)}?"
            self._understood()
            self.loves = heard.things[0]
            self._differ(self.loves)
            self.engine.favourite(self.me, self.loves)
            return self._next(f"{listing(heard.things).capitalize()}, okay.")
        if heard.kind == "why":
            return "It tells me what matters most to you. " + self.current()
        if heard.kind == "undo":
            return "There's nothing to change yet. " + self.current()
        if heard.kind == "unsure" or self._miss() > 1:
            self.misses = 0
            return self._next("That's fine, let's try easier questions.")
        if heard.kind == "which":
            return f"Which one do you mean, {' or '.join(listing([t]) for t in heard.things)}?"
        if heard.missing:
            return f"I can't find {listing(heard.missing)} on the list. Which of yours would you most hate to lose?"
        return "Sorry, I missed that. Which one thing would you most hate to lose?"

    def _differ(self, favourite):
        """The pretend flatmates never share the caller's favourite. With real people, that's luck."""
        for name, taste in self.tastes.items():
            top, second = sorted(taste, key=taste.get, reverse=True)[:2]
            if top == favourite:
                taste[top], taste[second] = taste[second], taste[top]
                while self.engine.undo(name):
                    pass  # what they said before was with their old taste

    # ---- where we are: "this or that?"

    def _at_question(self, heard):
        q = self.question
        if heard.kind == "why":
            return "Because your answer changes who gets what. " + self._wording()
        if heard.kind == "undo":
            return self._undo(heard.things)
        if heard.kind not in ("a", "b", "same", "unsure"):
            return self._unclear_answer(heard)
        self._understood()
        self.unsure += heard.kind == "unsure"
        if heard.kind == "unsure" and self.unsure > 2:  # with no answers at all, nothing could ever be proven for them
            self._answer("same")
            return self._next("No worries. When you can't choose, I'll count the two as equal for you. "
                              "If that's wrong, say go back." if self.unsure == 3 else "Okay, about equal.")
        self._answer(heard.kind)
        if heard.kind == "same":
            return self._next("Fair enough, about the same.")
        if heard.kind == "unsure":
            return self._next("No worries, let's skip that one.")
        # Only say their choice back when we had to work it out, so they can catch a mistake.
        return self._next(f"So, {self._the(q.a if heard.kind == 'a' else q.b)}." if heard.by_ai or heard.close else
                          NODS[self.asked % len(NODS)])

    def _unclear_answer(self, heard):
        q, tries = self.question, self._miss()
        if tries == 1 and heard.kind == "elsewhere":
            return f"I heard {listing(heard.things)}, but it's just between these two. {self.current()}"
        if tries == 1 and q.offer:
            return f"Sorry, I missed that. You'd have {self._the(q.a)}. Would you keep that, or swap for {self._the(q.b)}?"
        if tries == 1:
            return f"Sorry, I missed that. {self._the(q.a).capitalize()}, or {self._the(q.b)}?"
        if tries == 2:
            return "I'm still not catching it, sorry. " + (
                "Say or press one to keep yours, or two to swap." if q.offer else
                f"Say or press one for {self._the(q.a)}, or two for {self._the(q.b)}.")
        self.misses, self.lost = 0, self.lost + 1
        if self.lost >= 2:
            return self._bad_line()
        self._answer("unsure")
        return self._next("No worries, let's skip that one.")

    def _bad_line(self):
        return self._finish("I'm having trouble hearing you on this line, so let's stop here. Nothing has been decided. "
                            "Please ring back from somewhere quieter. Take care.")

    def _answer(self, kind):
        """Remember the caller's answer to the question we're on."""
        self._record(self.question, kind)
        self.previous = self.question
        self.asked += 1

    def _record(self, q, kind):
        if kind == "a":
            self.engine.prefers(q.person, q.a, q.b)
        elif kind == "b":
            self.engine.prefers(q.person, q.b, q.a)
        elif kind == "same":
            self.engine.same(q.person, q.a, q.b)
        else:
            self.engine.skip(q)

    def _undo(self, instead=()):
        """Take back their last answer. If they told us the right one, use it. Otherwise ask again."""
        q = self.previous
        if not self.engine or not self.engine.undo(self.me):
            return "There's nothing to change yet. " + self.current()
        self._understood()
        self.previous = self.split = None
        self.asked = max(0, self.asked - 1)
        if q is None and not self.engine.history[self.me]:  # it was their favourite
            self.stage = "favourite"
            return "Sure. Which one would you most hate to lose?"
        if q is None:
            return self._next("Sure, I've dropped your last answer.")
        self.question, self.stage = q, "question"
        in_a, in_b = set(instead) & q.a, set(instead) & q.b
        if bool(in_a) != bool(in_b):
            self._answer("a" if in_a else "b")
            return self._next(f"Sorry, {self._the(in_a or in_b)} then.")
        return "Sure, let's redo that one. " + self._wording()

    def _next(self, opening):
        """Let the pretend flatmates answer, then ask the caller or give the result."""
        self.stage = "question"
        for name, taste in self.tastes.items():
            if not self.engine.facts[name]:
                self.engine.favourite(name, max(taste, key=taste.get))
        while True:
            try:
                split, q = self.engine.step()
            except ValueError:  # their answers can't all be true at once, so leave out the latest
                self.engine.undo(self.me)
                if self.previous:
                    self.engine.skip(self.previous)
                self.previous = None
                opening = "Hmm, that doesn't fit with what you said before, so I'll leave it out."
                continue
            if split:
                self.split, self.stage, self.misses, self.explained = split, "wrap", 0, False
                return f"{opening} {self._result()} {ANYTHING_ELSE}"
            if q is None or self.asked >= MOST_QUESTIONS:
                return self._finish(f"{opening} I couldn't find a split I can prove is fair from what I've heard, "
                                    "so I won't pretend to. This one needs a person to help. Take care.")
            if q.person == self.me:
                self.question = q
                return f"{opening} {self._wording()}"
            taste = self.tastes[q.person]
            a, b = (sum(taste[t] for t in side) for side in (q.a, q.b))
            self._record(q, "a" if a >= b else "b")

    def _wording(self):
        q, note = self.question, ""
        if len(q.a) + len(q.b) > 2 and not self.compared_sets:
            self.compared_sets = True  # say this once, so sets don't come out of nowhere
            note = "You'll probably get a few things, so now I'll compare small sets. "
        if q.offer:
            return (f"{note}Say you got {self._the(q.a)}, and someone else got {self._the(q.b)}. "
                    "Would you keep yours, or swap?")
        opener = OPENERS[0] if note else OPENERS[self.asked % len(OPENERS)]
        return f"{note}{opener} {self._the(q.a)}, or {self._the(q.b)}?"

    def _simpler(self):
        q = self.question
        if q.offer:
            return (f"Imagine you end up with {self._the(q.a)}, and someone else gets {self._the(q.b)}. "
                    "If you could trade, would you keep yours, or swap?")
        return f"I'm asking which you'd rather end up with: {self._the(q.a)}, or {self._the(q.b)}?"

    # ---- where we are: they've heard the result

    def _result(self):
        """Short on purpose. The reasons come if they ask why."""
        shares = ", and ".join(f"{name} gets {self._the(self.split[name])}" for name in self.others)
        mine = self._the(self.split[self.me]) if self.split[self.me] else "nothing, as you asked"
        return (f"I've got a split I can prove is fair. You get {mine}. {shares}.{self._notes()} "
                "Nothing's final unless everyone agrees.")

    def _notes(self):
        """What an honest person would add: things nobody can take, and one thing that outweighs the rest."""
        notes, left = "", self.engine.leftover
        if left:
            notes += (f" Nobody can take {self._the(left)}, so I've left {'them' if len(left) > 1 else 'it'} out. "
                      "You could sell or give that away.")
        big = self.engine.uneven(self.split, self.me)
        if big:
            who = next(name for name in self.others if big in self.split[name])
            notes += (f" I should be honest: {listing([big])} seems to matter a lot to you, and {who} gets it. "
                      "So you may feel you got less. You could ask to even that out with some money.")
        return notes

    def _at_wrap(self, heard):
        if heard.kind in ("done", "no"):
            return self._thanks()
        if heard.kind == "why" or (heard.kind == "yes" and not self.explained):
            self._understood()
            self.explained = True
            return f"{self._explain()} Is there anything else you'd like to ask or change?"
        if heard.kind == "yes":
            return "Sure. What would you like to know, or change?"
        if heard.kind == "undo":
            return self._undo(heard.things)
        if heard.kind == "disagree":
            self._understood()
            return ("That's completely okay, nothing is final. I can change your last answer, "
                    "or start the questions over. Which would you like?")
        tries = self._miss()
        if tries == 1:
            return "Sorry, I didn't catch that. You can ask why, change an answer, or say goodbye."
        return "Do you want to hear why it's fair, or are we done?" if tries == 2 else self._thanks()

    def _thanks(self):
        return self._finish("You're welcome. I hope it goes smoothly with the others. "
                            "Thanks for calling Fair Call. Goodbye!")

    def _explain(self):
        """Why this is fair, in the caller's own terms."""
        lines = ["By fair I mean this: if you took any one thing out of someone else's share, "
                 "you wouldn't want to swap with them."]
        for reason in self.engine.reasons(self.split, self.me):
            told = " and ".join(f"{self._the(f.better)} over {self._the(f.worse)}" for f in reason["facts"][:3])
            if reason["kind"] == "nothing to envy":
                lines.append(f"{reason['other']} has nothing you said you could take.")
            elif told:
                lines.append(f"With {reason['other']}, I know that because you'd pick {told}.")
            elif reason["kind"] == "single item":
                you_can = "" if len(self.split[reason["other"]]) == 1 else " you could take"
                lines.append(f"{reason['other']} only has one thing{you_can}, so without it there's nothing to envy.")
        lines.append("The others answered questions too, and it's fair by their answers as well.")
        return " ".join(lines)
