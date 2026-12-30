"""What people can watch while Fair Call is on the phone.

A Screen follows one call, or all the calls to one group. The website draws it:
the words, the question, and a quilt where every patch is one way to split the
things. Patches lose their colour as the answers rule them out.

It lives in memory only, and it's gone soon after the call.
"""
import asyncio
import time

import numpy as np

from conversation import aloud


class Screen:
    def __init__(self, people=()):
        self.made = time.monotonic()
        self.used = False         # one browser call per screen
        self.ended = False
        self.words = []           # who said what, so far
        self.now = {}             # what to draw at this moment
        self.people = {name: "" for name in people}  # for a group: what's happening with each person
        self.watchers = set()
        self.press = None         # set by the live line, so a tap on the page counts as an answer
        self._before = None

    # ---- people watching

    def join(self):
        """A new watcher first gets everything that has happened so far."""
        inbox = asyncio.Queue()
        inbox.put_nowait({"type": "all", "words": self.words, "now": self.now, "people": self.people})
        if self.ended:  # their connection dropped, and they missed the end
            inbox.put_nowait({"type": "over"})
        self.watchers.add(inbox)
        return inbox

    def leave(self, inbox):
        self.watchers.discard(inbox)

    def show(self, kind, **what):
        for inbox in self.watchers:
            inbox.put_nowait({"type": kind, **what})

    # ---- what happens in a call

    def hearing(self, who, words):
        """They're still talking. These are the words so far."""
        self.show("hearing", who=who, words=words)

    def heard(self, who, words):
        self.words.append({"who": who, "words": words})
        self.show("heard", who=who, words=words)

    def said(self, who, words, picture):
        """We said this to them. `picture` is how things look now."""
        self.words.append({"to": who, "words": words})
        self.now = picture or self.now
        self.show("said", to=who, words=words, now=self.now)

    def person(self, name, state):
        self.people[name] = state
        self.show("person", name=name, state=state)

    def over(self):
        """The end. The page keeps what it has, but we forget everything."""
        self.press, self.ended = None, True
        self.show("over")
        self.words, self.now, self._before = [], {}, None

    # ---- drawing

    def picture(self, call):
        """Everything the page needs to draw this moment of the call."""
        with call.lock:
            return self._picture(call)

    def _picture(self, call):
        def names(things):
            return [aloud(t) for t in call.things if t in things]

        q = call.question if call.stage == "question" and not call.waiting else None
        picture = {
            "people": call.everyone, "me": call.me, "things": names(call.things), "stage": call.stage,
            "ask": "" if not q else "swap" if q.offer else "pick",
            "a": names(q.a) if q else [], "b": names(q.b) if q else [],
            "choices": [aloud(c) for c in call.choices],
            "patches": "", "possible": 0, "place": None, "split": None, "checks": [],
        }
        engine = call.engine
        if not engine or engine.items != call.things:
            return picture
        sure = engine.chances()
        possible = self._still_possible(engine, sure > 0)
        patches = np.where(possible, np.ceil(sure * 9).clip(1, 9), 0)
        if call.split:
            place = engine.place(call.split)
            patches[place] = 9
            picture |= {
                "place": place, "split": {name: names(call.split[name]) for name in call.everyone},
                "checks": [{"other": other, "gone": aloud(gone), "left": names(left),
                            "told": [[names(f.better), names(f.worse)] for f in facts]}
                           for other, gone, left, facts in engine.checks(call.split, call.me)]}
        return picture | {"patches": "".join(map(str, patches.astype(int))), "possible": int((patches > 0).sum())}

    def _still_possible(self, engine, possible):
        """The chances are estimates, so they wobble. Once a split is ruled out it stays out,
        unless the list changed or an answer was taken back."""
        same = (tuple(engine.items), {p: set(c) for p, c in engine.cannot.items()})
        facts = {p: set(f) for p, f in engine.facts.items()}
        if self._before:
            was_same, was_facts, was_possible = self._before
            if was_same == same and all(was_facts[p] <= facts[p] for p in facts):
                possible = possible & was_possible
        self._before = (same, facts, possible)
        return possible
