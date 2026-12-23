"""One phone call, from hello to the result.

Text in, text out. It knows nothing about phones, so the same call can be typed
in a terminal (play.py) or spoken through Twilio (server.py).

This is solo mode: the caller is real, and two pretend housemates answer for
themselves in the background.
"""
import re

import numpy as np

from engine import FairSplit
from listen import _clean, _command, understand, which_item

YOU = "You"
HOUSEMATES = ["Riya", "Kabir"]
EXAMPLE = ["fridge", "desk", "sofa", "bicycle", "kettle", "lamp"]
FEWEST, MOST = 3, 9
MOST_QUESTIONS = 14


def listing(things):
    things = [f"the {t}" for t in sorted(things)]
    if len(things) < 2:
        return "".join(things) or "nothing"
    return ", ".join(things[:-1]) + " and " + things[-1]


def tidy(names):
    """Clean, short, different names."""
    out = []
    for name in names:
        name = re.sub(r"[^a-z0-9 '-]", "", name.lower()).strip()
        name = re.sub(r"^(and |also |the |an? |my |our |we have |there'?s )+", "", name).strip()
        if name and name not in out and len(name) <= 30:
            out.append(name)
    return out


class Conversation:
    def __init__(self, ai=None, seed=None):
        self.ai = ai
        self.rng = np.random.default_rng(seed)
        self.stage = "things"
        self.done = False
        self.engine = self.split = self.question = None
        self.things, self.tastes = [], {}
        self.asked = self.misses = 0
        self.last = (
            "Hi, this is Fair Call, an automated helper for sharing things out fairly. "
            "Say you're moving out of a flat with two housemates. I'll play them, Riya and Kabir. "
            f"Tell me {FEWEST} to {MOST} things you all need to split, or say example and I'll pick some.")

    @property
    def greeting(self):
        return self.last

    def reply(self, said):
        """What the agent says next."""
        if self.done:
            return ""
        answer = getattr(self, "_" + self.stage)(said)
        if not self.done:
            self.last = answer
        return answer

    def _finish(self, text):
        self.done = True
        return text

    def _goodbye(self):
        return self._finish("No problem. Nothing has been decided. Take care.")

    # ---- what are we sharing?

    def _things(self, said):
        text = _clean(said)
        if re.search(r"\bexamples?\b", text):
            return self._start(EXAMPLE)
        if len(text.split()) <= 4 and _command(text) == "stop":
            return self._goodbye()
        if len(text.split()) <= 5 and _command(text) == "repeat":
            return self.last
        found = self.ai.things(said) if self.ai else None
        if found is None:
            found = re.split(r",|\band\b|\.", text)
        found = tidy(found)
        if not FEWEST <= len(found) <= MOST:
            return (f"I heard {len(found)} thing{'s' * (len(found) != 1)}, and I need {FEWEST} to {MOST}. "
                    "Could you list them all again? Or just say example.")
        self.things = found
        self.stage = "confirm"
        return f"I heard {listing(found)}. Did I get that right?"

    def _confirm(self, said):
        text = _clean(said)
        if re.search(r"\b(no|nope|not|wrong|missed|forgot|isn'?t)\b", text):
            self.stage = "things"
            return "Sorry about that. Please list everything once more."
        if re.search(r"\b(yes|yeah|yep|yup|right|correct|sure|okay|ok|perfect|good)\b", text):
            return self._start(self.things)
        if _command(text) == "stop":
            return self._goodbye()
        return f"Just checking the list: {listing(self.things)}. Is that right, yes or no?"

    def _start(self, things):
        self.things = list(things)
        self.engine = FairSplit([YOU, *HOUSEMATES], self.things, seed=int(self.rng.integers(1 << 30)))
        for name in HOUSEMATES:
            self.tastes[name] = dict(zip(self.things, self.rng.dirichlet(np.ones(len(self.things)))))
            self.engine.favourite(name, max(self.things, key=self.tastes[name].get))
        self.stage = "favourite"
        return (f"Great. We're sharing {listing(self.things)}. I won't tell the others what you say. "
                "If you're not sure about something, just say so. "
                "First, which one thing would you most hate to lose?")

    # ---- questions

    def _favourite(self, said):
        picked = which_item(said, self.things)
        if picked == "stop":
            return self._goodbye()
        if picked == "repeat":
            return self.last
        if picked in self.things:
            self.engine.favourite(YOU, picked)
            return self._next(f"The {picked}, got it.")
        self.misses += 1
        if picked in ("skip", "same") or self.misses >= 2:
            self.misses = 0
            return self._next("That's fine, let's try easier questions.")
        return f"Sorry, just one of these: {listing(self.things)}. Which would you most hate to lose?"

    def _meaning(self, said):
        # Short replies are safe for simple rules. Longer ones need real understanding.
        quick = understand(said, self.question)
        if self.ai and (quick is None or len(said.split()) > 6):
            return self.ai.meaning(said, self.question) or (quick if quick in ("a", "b") else None)
        return quick

    def _question(self, said):
        q, meaning = self.question, self._meaning(said)
        if meaning == "stop":
            return self._goodbye()
        if meaning == "repeat":
            return self._wording()
        if meaning == "why":
            return "Because your answer changes who gets what. " + self._wording()
        if meaning == "undo":
            self.misses = 0
            return self._next("Okay, I've dropped your last answer."
                              if self.engine.undo(YOU) else "There's nothing to undo yet.")
        if meaning is None:
            self.misses += 1
            if self.misses < 3:
                return f"Sorry, I want to get this right. Would you rather have {listing(q.a)}, or {listing(q.b)}?"
            meaning = "skip"
        self.misses = 0
        self.asked += 1
        self._record(q, meaning)
        return self._next({"a": f"Okay, {listing(q.a)}.", "b": f"Okay, {listing(q.b)}.",
                           "same": "Okay, about the same.", "skip": "That's fine, we'll skip it."}[meaning])

    def _record(self, q, meaning):
        if meaning == "a":
            self.engine.prefers(q.person, q.a, q.b)
        elif meaning == "b":
            self.engine.prefers(q.person, q.b, q.a)
        elif meaning == "same":
            self.engine.same(q.person, q.a, q.b)
        else:
            self.engine.skip(q)

    def _next(self, opening):
        """Let the pretend housemates answer, then ask the caller or give the result."""
        self.stage = "question"
        while True:
            split, q = self.engine.step()
            if split:
                self.split = split
                return self._finish(opening + " " + self._result())
            if q is None or self.asked >= MOST_QUESTIONS:
                return self._finish(
                    opening + " I couldn't find a split I can prove is fair from what I've heard, "
                    "so I won't pretend to. This one needs a person to help. Take care.")
            if q.person == YOU:
                self.question = q
                return opening + " " + self._wording()
            taste = self.tastes[q.person]
            a, b = (sum(taste[t] for t in side) for side in (q.a, q.b))
            self._record(q, "a" if a >= b else "b")

    def _wording(self):
        q = self.question
        if q.offer:
            return (f"Suppose you got {listing(q.a)}. Would you be happy with that, "
                    f"or would you rather have {listing(q.b)}?")
        openers = ["Would you rather have", "And between these:", "What about", "Which matters more to you:"]
        return f"{openers[self.asked % len(openers)]} {listing(q.a)}, or {listing(q.b)}?"

    # ---- the result, explained from the caller's own answers

    def _result(self):
        lines = [f"Here's a split I can prove is fair. You get {listing(self.split[YOU])}."]
        for reason in self.engine.reasons(self.split, YOU):
            other, theirs = reason["other"], self.split[reason["other"]]
            line = f"{other} gets {listing(theirs)}."
            told = " and ".join(f"{listing(f.better)} over {listing(f.worse)}" for f in reason["facts"][:2])
            if theirs and reason["kind"] == "prefers own":
                line += " Going by your own answers, yours is at least as good to you."
            elif reason["kind"] == "within one item":
                line += " You might like that a bit more, but take any one thing out and yours is at least as good."
            elif theirs:
                line += " You may have wanted that, but one thing can't be shared."
            if told and theirs:
                line += f" You told me you'd pick {told}."
            lines.append(line)
        lines.append("It's only a suggestion, and it's final only if everyone agrees. Thanks for calling Fair Call!")
        return " ".join(lines)
