"""Whole conversations, typed. Run:  python3 -m pytest -q

The calls marked "real" went wrong on an actual phone. They are replayed here
word for word, so the same problem can never come back.
"""
import random

import pytest

from conversation import FEWEST, FLATMATES, MOST, YOU, Conversation
from engine import Question
from listen import Heard, edits_in, hear, names_in, understand
from simulate import truly_fair, worth
from words import MONEY, TALK, VAGUE

F = frozenset


def talk(call, *lines):
    """Say these one after the other, and return the last reply."""
    for line in lines:
        reply = call.reply(line)
    return reply


def ready(things="fridge, sofa, study table and cycle", *more, seed=0):
    """A call where the list is settled."""
    call = Conversation(seed=seed)
    talk(call, things, "yes", *more)
    return call


def finish(call, taste):
    """Answer as someone with this taste until the call has a result."""
    while call.stage != "wrap" and not call.done:
        if call.stage == "favourite":
            call.reply(f"the {max(call.things, key=taste.get)}")
        else:
            q = call.question
            call.reply("the first one" if worth(taste, q.a) >= worth(taste, q.b) else "the second one")


def finished_call():
    call = ready("example")
    finish(call, dict(zip(call.things, [6, 5, 4, 3, 2, 1])))
    assert call.stage == "wrap"
    return call


# ---------------------------------------------------------------- ordinary calls

@pytest.mark.parametrize("seed", range(12))
def test_own_things_end_in_a_fair_split(seed):
    call = Conversation(seed=seed)
    assert "the bike, the rug, the oven and the fan. Right?" in call.reply("a bike, the rug, an oven and our fan")
    call.reply("yes that's right")
    taste = dict(zip(call.things, [5 + seed, 9, 3 + seed % 4, 7]))
    finish(call, taste)
    assert truly_fair(call.split, {YOU: taste, **{name: call.tastes[name] for name in FLATMATES}})


@pytest.mark.parametrize("seed", range(6))
def test_the_flatmates_have_other_favourites(seed):
    call = ready("fridge, sofa, study table and cycle", seed=seed)
    for favourite in ("fridge", "sofa", "cycle"):  # the caller changes their mind twice
        call.reply(f"the {favourite}")
        for name in FLATMATES:
            taste = call.tastes[name]
            assert max(taste, key=taste.get) != favourite
            assert all(sum(taste[t] for t in f.better) >= sum(taste[t] for t in f.worse) for f in call.engine.facts[name])
        while call.stage != "favourite":
            call.reply("go back")


def test_after_the_result():
    call = finished_call()
    assert "By fair I mean" in call.reply("yes please")
    assert "By fair I mean" in call.reply("why didn't I get the sofa?")
    assert "You get" in call.reply("say it again")
    assert "nothing is final" in call.reply("I don't like it")
    assert "redo that one" in call.reply("change my answer")
    assert "most hate to lose" in finished_call().reply("start over")
    assert "nothing is final" in finished_call().reply("I want the sofa too")
    for bye in ["no, that's all, thanks", "I don't want to change anything", "no thanks"]:
        call = finished_call()
        assert "Goodbye" in call.reply(bye) and call.done


def test_one_more_thing_after_goodbye():
    call = finished_call()
    talk(call, "no thanks")
    assert call.reply("okay bye") == "" and call.done  # just being polite
    assert "added the clock" in call.reply("wait, add a clock") and not call.done


def test_small_talk_never_counts_as_an_answer():
    call = Conversation(seed=0)
    for hello in ["hi", "Hello!", "hey there", "good morning"]:
        assert "Hi there!" in call.reply(hello)
    assert "I can hear you" in call.reply("hello, can you hear me?")
    talk(call, "fridge, sofa, desk and rug", "yes", "the fridge")
    question, things = call.question, list(call.things)
    for said, answer in [("hello?", "still here"), ("I'm still there", "Great"), ("wait", "take your time"),
                         ("are you a real person?", "not a real person"), ("is this recorded?", "keep a recording"),
                         ("who is Riya?", "pretend"), ("what", "rather end up with"), ("why", "who gets what")]:
        assert answer in call.reply(said), said
        assert call.question == question and call.things == things


def test_comparing_sets_is_explained_once():
    call = ready("a fan, a lamp, a sofa, a desk, a study table and a rug", seed=21)  # this one compares three
    taste = dict(zip(call.things, [5, 9, 20, 14, 30, 4]))
    heard, reply = [], call.reply
    call.reply = lambda said: heard.append(reply(said))
    finish(call, taste)
    assert sum("small sets" in h for h in heard) == 1


def test_the_question_always_comes_last():
    """People answer as soon as they hear a question, so anything we say after it gets lost, and so does their answer."""
    said = ["yes", "no", "hello", "what", "blah", "a fridge", "a fridge, a sofa and a lamp", "example", "go back", "why",
            "a sofa, a fridge, a cycle, a kettle, a lamp, a desk, a tv, a bed, a fan, a rug and a chair", "add a chair",
            "change the list", "clear the list", "I can't take the fridge", "I can't take anything", "never mind",
            "5000 rupees", "the first one", "the second one", "swap", "bye"]
    for seed in range(100):
        r, call = random.Random(seed), Conversation(seed=seed)
        for reply in [call.greeting] + [call.reply(r.choice(said)) for _ in range(12)]:
            assert "?" not in reply or reply.endswith("?"), reply


# ---------------------------------------------------------------- understanding lists

@pytest.mark.parametrize("said,things", [
    ("a fan a lamp a sofa and a desk", ["fan", "lamp", "sofa", "desk"]),
    ("fridge sofa study table", ["fridge", "sofa", "study table"]),
    ("so there's this old fridge, my desk and um a table lamp", ["old fridge", "desk", "table lamp"]),
    ("ok, just share the fridge", ["fridge"]), ("the ok", []), ("add something to the list", []),
    ("two chairs, a tv stand and a gas stove", ["two chairs", "tv stand", "gas stove"]),
    ("a fun, a lamb and a french", ["fan", "lamp", "fridge"]),  # what the phone line makes of them
    ("Ard Ofan.", ["fan"]),
    # people, places and what happened are not things to share
    ("we live in a house and we need to share a car, a sofa and a dog", ["car", "sofa", "dog"]),
    ("my sister and I bought a fridge, a sofa and a bed last year", ["fridge", "sofa", "bed"]),
    ("the house, the car and the kitchen table", ["house", "car", "kitchen table"]),
    ("mom's ring, a guitar amp and some old records", ["mom's ring", "guitar amp", "old records"]),
    ("everything in the kitchen", []),
])
def test_finding_things(said, things):
    assert names_in(said)[0] == things


def test_money_is_not_a_thing():
    call = Conversation()
    heard = call.reply("my dog, 5,000 rupees and the wifi bill")
    assert "left out the 5000 rupees and the wifi bill" in heard and "not money" in heard and call.things == ["dog"]


LIST = ["fridge", "farm", "study table", "cycle"]
FIXED = ["fridge", "fan", "study table", "cycle"]


@pytest.mark.parametrize("said,add,remove", [
    ("replace the farm with a fan", ["fan"], ["farm"]), ("change farm to fan", ["fan"], ["farm"]),
    ("I said fridge, not french", ["fridge"], []),
    ("I said fan, not farm", ["fan"], ["farm"]), ("no, it's a fan not a farm", ["fan"], ["farm"]),
    ("not a farm, it's a fan", ["fan"], ["farm"]), ("the farm should be a fan", ["fan"], ["farm"]),
    ("remove the farm", [], ["farm"]), ("take the farm off the list", [], ["farm"]),
    ("remove the farm and the cycle", [], ["farm", "cycle"]), ("remove the farm and add a fan", ["fan"], ["farm"]),
    ("add a lamp", ["lamp"], []), ("I forgot the kettle", ["kettle"], []),
    ("can you also add a lamp and a rug to the list", ["lamp", "rug"], []),
])
def test_changing_the_list(said, add, remove):
    heard = edits_in(said, LIST, strong=True)
    assert (heard.kind, heard.add, heard.remove) == ("edit", add, remove)


@pytest.mark.parametrize("said", ["the fridge, not the farm", "I'd rather have the cycle", "not the farm",
                                  "I don't want to change anything", "the farm is a gift from my mum"])
def test_answers_are_not_list_changes(said):
    assert edits_in(said, LIST) is None


def test_naming_a_thing_is_not_always_choosing_it():
    for said in ["my sister would want the sofa", "I'd pass on the sofa", "sofa nahi chahiye", "I hate the sofa",
                 "not the sofa"]:
        call = ready("fridge, sofa, study table and cycle", "the fridge")
        before = len(call.engine.history[YOU])
        call.reply(said)
        assert len(call.engine.history[YOU]) == before and not call.done, said


@pytest.mark.parametrize("said,meaning", [
    ("no way I'd swap", "a"), ("no thanks", "a"), ("I'm happy with what I have", "a"), ("stick with mine", "a"),
    ("yeah I'd swap", "b"), ("theirs is better", "b"), ("the other one", "b"), ("yes", None), ("no", None),
])
def test_keep_or_swap(said, meaning):
    assert understand(said, Question(YOU, F({"sofa", "dog"}), F({"tv", "bike"}), True)) == meaning


def test_other_words_and_mishearings():
    pair = Question(YOU, F({"sofa"}), F({"dog", "guitar"}))
    assert understand("the pair", pair) == understand("number two", pair) == "b"
    q = Question(YOU, F({"bicycle"}), F({"desk"}))
    for said in ["the cycle", "cycle", "bike", "the bicicle", "one", "the first", "Won."]:
        assert understand(said, q) == "a", said
    for said in ["the table", "two", "2nd.", "to", "the other one"]:
        assert understand(said, q) == "b", said
    for said in ["the kettle", "that one", "the bicycle or the desk"]:
        assert understand(said, q) is None, said
    both = ready("study table, dining table and lamp")
    assert "Which one do you mean" in both.reply("the table")
    assert "The dining table, okay" in both.reply("the dining table")


# ---------------------------------------------------------------- changing the list at any time

def test_list_can_change_at_every_stage():
    call = Conversation(seed=3)
    assert "the fan instead of the clock" in talk(call, "fridge, clock, study table and cycle", "no, it's a fan not a clock")
    assert "most hate to lose" in call.reply("yes")
    assert "added the lamp. So, which one" in call.reply("add a lamp")
    call.reply("the fridge")
    assert "What should I change?" in call.reply("I want to change the list")
    assert "taken off the cycle" in call.reply("remove the cycle")
    assert "What should I add?" in call.reply("add something to the list")
    assert "added the kettle" in call.reply("a kettle")
    finish(call, dict(zip(call.things, [5, 4, 3, 2, 1])))
    assert "the clock instead of the lamp" in call.reply("replace the lamp with a clock")
    finish(call, dict(zip(call.things, [5, 4, 3, 2, 1])))
    assert sorted(sum(map(list, call.split.values()), [])) == ["clock", "fan", "fridge", "kettle", "study table"]


def test_changing_the_list_keeps_earlier_answers():
    call = ready("fridge, sofa, desk, rug and lamp", "the fridge", "the first one")
    kept = call.engine.facts[YOU][-1]
    call.reply("add a kettle")
    assert kept in call.engine.facts[YOU] and "kettle" in call.engine.items
    gone = next(iter(kept.better))
    call.reply(f"remove the {gone}")
    assert all(gone not in fact.better | fact.worse for fact in call.engine.facts[YOU])


@pytest.mark.parametrize("seed", range(6))
def test_still_fair_after_changes(seed):
    call = ready("fridge, sofa, desk, rug and lamp", seed=seed)
    taste = {"fridge": 5 + seed, "sofa": 9, "desk": 4, "rug": 2 + seed, "lamp": 3, "kettle": 6}
    talk(call, "the sofa" if seed < 4 else "the fridge")
    for change in ["add a kettle", "remove the lamp"]:
        q = call.question
        if call.stage == "question":
            call.reply("first" if worth(taste, q.a) >= worth(taste, q.b) else "second")
        call.reply(change)
    finish(call, taste)
    assert set(call.things) == {"fridge", "sofa", "desk", "rug", "kettle"}
    assert truly_fair(call.split, {YOU: taste, **{name: call.tastes[name] for name in FLATMATES}})


def test_unclear_changes_never_touch_the_list():
    for before in ([], ["the fridge"]):
        call = ready("fridge, sofa, study table and cycle", *before)
        things = list(call.things)
        for said in ["change the list", "purple", "blah blah", "no change", "that's the whole list", "remove the piano",
                     "add something", "never mind", "replace the sofa with something", "nothing"]:
            call.reply(said)
            assert call.things == things, said
        assert not call.waiting


def test_clearing_the_list_needs_a_yes():
    for ask in ["clear the list", "remove everything", "start a new list"]:
        for answer in ["no", "purple", "never mind", "the first one", "yes please", "clear the list"]:
            call = ready("fridge, sofa, study table and cycle", "the fridge")
            assert "clear the whole list?" in call.reply(ask)
            call.reply(answer)
            assert len(call.things) == (0 if answer in ("yes please", "clear the list") else 4), answer
        assert "the desk" in call.reply("a desk, a bed and a lamp")


def test_list_stays_between_three_and_nine():
    call = ready("fridge, sofa and lamp")
    assert "I need at least 3" in call.reply("remove the lamp") and len(call.things) == FEWEST
    assert "I can only handle 9" in call.reply("add a rug, a bed, a desk, a fan, a tv, a kettle, a clock and a mirror")
    assert len(call.things) == MOST


def test_reading_the_list_back():
    call = Conversation(seed=0)
    assert "What else" in talk(call, "a fridge and a sofa", "ok")
    assert "It's the fridge and the sofa" in call.reply("can you repeat the list")
    talk(call, "a lamp", "yes", "the fridge")
    for ask in ["repeat the list", "what's on the list?", "read me the list", "what are the things again"]:
        heard = call.reply(ask)
        assert "the fridge, the sofa and the lamp" in heard and heard.endswith(call.current())


# ---------------------------------------------------------------- when it's hard to hear

def test_never_stuck():
    call = ready("fridge, sofa, study table and cycle", "the fridge")
    first = call.question
    assert "missed that" in call.reply("purple")
    assert "Say or press one" in call.reply("purple")
    assert "skip that one" in call.reply("purple") and call.question != first
    for _ in range(10):
        call.reply("purple")
    assert call.done  # it ends kindly, and doesn't go round in circles


def test_answering_too_early():
    call = Conversation(seed=1)
    assert "Just tell me 3 to 9 things" in call.reply("purple", cut_off=True)
    assert "Hi there!" in call.reply("hello", cut_off=True)
    call.reply("example")
    before = len(call.engine.history[YOU])
    assert "ask that properly" in call.reply("the desk", cut_off=True)
    assert len(call.engine.history[YOU]) == before  # nothing was recorded
    assert "The desk, okay" in call.reply("the desk", cut_off=True)  # but it only asks again once
    assert "Nothing has been decided" in call.reply("goodbye", cut_off=True)


def test_a_sentence_in_two_halves():
    call = ready("fridge, sofa, study table and cycle", "the fridge")
    question = call.question
    call.reply("Add a")
    assert "added the kettle" in call.reply("kettle to the list.", continued=True)
    call = ready("fridge, sofa, study table and cycle", "the fridge")
    first = call.reply("the first one")
    assert call.reply("I think", continued=True) == first  # the same answer, and only counted once
    assert call.previous == question and call.asked == 1
    call = finished_call()
    assert "Goodbye" in call.reply("No.")
    assert "What should I change?" in call.reply("I want to change the list", continued=True) and not call.done


def test_carries_on_after_a_crash():
    call = ready("fridge, sofa, study table and cycle", "the fridge")
    question, things = call.question, list(call.things)
    call.reply("add a kettle")
    assert "lost my train of thought" in call.recover()
    assert call.question == question and call.things == things


def test_answers_that_contradict_each_other():
    call = ready("fridge, sofa, study table and cycle", "the fridge")
    call.engine.prefers(YOU, F({"sofa"}), F({"cycle"}))
    call.engine.prefers(YOU, F({"cycle"}), F({"study table", "sofa"}))
    call.previous = call.question
    call.question = Question(YOU, F({"study table"}), F({"sofa", "cycle"}))
    call.engine.prefers(YOU, F({"study table"}), F({"sofa"}))
    call.reply("the first one")
    assert not call.done and call.question  # it asks something else


# ---------------------------------------------------------------- real calls that went wrong

def test_real_call_wireless():
    """It misheard "a fan" as "a fun", then got stuck fixing the list, then threw the list away."""
    call = Conversation(seed=0)
    call.reply("I want to share a fun a lamp. A sofa, a desk, a study table, a dining table, and a rug.")
    things = ["fan", "lamp", "sofa", "desk", "study table", "dining table", "rug"]
    assert call.things == things
    for said in ["Remove the sum.", "Ard Ofan.", "Add a fan and a lamp. To the list.", "Yes.", "The study table.",
                 "Want to add something to the list.", "No. Remove the something.", "Add a 5000 rupees", "to the list.",
                 "Replace no. Just add a 5,000 rupees to the list.", "This is the wireless.", "This is it.", "No change."]:
        call.reply(said)
        assert call.things == things and not call.done, said
    assert call.stage == "question"


def test_real_call_rupees():
    """It ignored the money without a word, and a greeting became an answer."""
    call = Conversation(seed=0)
    call.reply("Hello?")
    call.reply("I would like to share a fridge, a sofa, a bed. A study table, a dining table, and a lamp.")
    assert "The dining table, okay" in talk(call, "Yes.", "Hi.", "I would most hate to lose would be my dining table.")
    things, question = list(call.things), call.question
    assert len(things) == 6
    for said in ["Add a 5000 rupees in the list.", "The 5,000 rupees.", "Wait. But can you actually split the 5,000 rupees?"]:
        assert "not money" in call.reply(said)
    assert "Great." in call.reply("I'm still there.")
    assert call.things == things and call.question == question
    call.reply("2nd.")
    assert call.previous == question


def test_real_call_alarm():
    """It joined two things into one, and turned a lamp into an alarm."""
    call = Conversation(seed=0)
    talk(call, "I want to share a fan a lamp, a sofa, a desk, a study table, a dining table, and a rug.", "Yeah.", "The rug.")
    assert "taken off the fan and the lamp" in call.reply("Can you remove a fan, a lamp from the list?")
    assert "added the fan" in call.reply("Add a fan to the list.")
    assert "added the alarm" in call.reply("And so add alarm to the list.")
    assert "What should it be instead of the alarm?" in call.reply("Replace alarm with alarm.")
    assert "the lamp instead of the alarm" in call.reply("Replace alarm with a lamp.")
    assert "between these two" in talk(call, "The study table.") or call.previous
    assert sorted(call.things) == ["desk", "dining table", "fan", "lamp", "rug", "sofa", "study table"]


def test_real_call_farm():
    """It heard "farm", there was no way to fix it, and a new order counted as a new list."""
    call = Conversation(seed=0)
    call.reply("a fridge, a study table, a cycle and a farm")
    assert call.things == ["fridge", "study table", "cycle", "fan"]
    assert "already have the fan" in talk(call, "yes", "I said fan, not farm")
    talk(call, "the fridge", "change the list")
    assert "same list" in call.reply("cycle, fridge, fan, study table")
    assert call.question and not call.waiting


def test_real_call_repeat():
    """It put "the ok" on the list, and didn't know a cycle is a bicycle."""
    call = Conversation(seed=0)
    talk(call, "ok, just share the fridge", "the ok")
    assert call.things == ["fridge"]
    assert "It's the fridge." in call.reply("can you repeat the list")
    assert "The bicycle, okay" in talk(call, "a bicycle and a desk", "yes", "the cycle")


def test_real_call_study_table():
    """ "I want the study table for myself" took the study table off the list."""
    things = "lamp, fan, sofa, desk, study table, dining table and rug"
    for want in ["I want the study table.", "I want the study table for myself.", "I'd like the study table"]:
        for before in ([], ["the desk"]):
            for ask in ["change the list", "change the study table"]:
                call = ready(things, *before)
                talk(call, ask, want)
                assert len(call.things) == 7 and not call.waiting, (want, ask)
        call = Conversation(seed=0)
        assert "already have the study table" in talk(call, things, "no", want) and len(call.things) == 7
        call = finished_call()
        assert "nothing is final" in talk(call, "change something", want.replace("study table", "desk"))
    offer = Question(YOU, F({"fan", "sofa"}), F({"lamp", "study table"}), True)
    listed = ["fan", "sofa", "lamp", "study table", "chair"]
    assert hear("I want the study table.", "question", listed, offer, None, ("change", None)).kind == "b"
    assert hear("I would add the swaps.", "question", listed, offer).kind == "b"
    assert hear("I would keep mind.", "question", listed, offer).kind == "a"
    swap = hear("I would swap the chair with the bottle.", "question", listed, offer)
    assert (swap.kind, swap.add, swap.remove) == ("edit", ["bottle"], ["chair"])
    assert hear("I want a kettle", "question", listed, offer, None, ("add", None)).add == ["kettle"]


# ---------------------------------------------------------------- hundreds of messy callers

SAID = """hi|um|purple|uh huh|yes|no|the fan|the first one|2nd|keep|swap|both|not sure|why|what?|repeat the list|
add something to the list|add a kettle|to the list.|remove the fan|remove that|replace the lamp with a clock|
I said fan, not farm|no, a lamp|Add a 5000 rupees|This is it.|No change.|that's the whole list|change the list|nothing|
never mind|go back|no I said the sofa|start over|clear the list|fridge, sofa, desk and a bed|a sofa|two chairs|the table|
study table and dining table|example|the french|a saxophone|who are you|are you still there|wait|that's not fair|thanks|
remove the lamp and the sofa|remove everything|the desk and the rug|1st option.|
bed, fan, sofa, lamp, desk, chair, fridge, oven, kettle, rug, mirror and clock""".replace("\n", "").split("|")


@pytest.mark.parametrize("seed", range(40))
def test_messy_callers(seed):
    rng, call = random.Random(seed), Conversation(seed=seed)
    for _ in range(40):
        reply = call.reply(rng.choice(SAID), cut_off=rng.random() < 0.15, continued=rng.random() < 0.1)
        assert reply and len(call.things) <= MOST and len(set(call.things)) == len(call.things)
        for thing in call.things:
            words = set(thing.split())
            assert not words & MONEY and not words <= VAGUE | TALK, thing
        if call.done:
            break
        if call.stage != "things":
            assert len(call.things) >= FEWEST
        if call.stage == "question":
            assert call.question.a | call.question.b <= set(call.things)
        if call.stage == "wrap":
            assert sorted(sum(map(list, call.split.values()), [])) == sorted(call.things)
            call.engine.reasons(call.split, YOU)  # raises an error if it isn't proven


def test_rules_say_when_they_are_not_sure():
    assert hear("purple monkey", "question", LIST, Question(YOU, F({"fridge"}), F({"cycle"}))) is None
    assert not hear("a bad chair and a lamp", "things").sure


GARBLED = ["fridge", "sofa", "cycle", "lamp", "desk", "mixer"]


@pytest.mark.parametrize("said, meant", [
    ("bridge", "fridge"), ("the bridge.", "fridge"), ("ridge", "fridge"), ("breach", "fridge"), ("for each", "fridge"),
    ("so far", "sofa"), ("That's so far.", "sofa"), ("camp", "lamp"), ("stamp", "lamp"), ("mask", "desk"), ("fixer", "mixer"), ("psycho", "cycle")])
def test_short_answers_the_phone_line_spoiled(said, meant):
    """A real caller had to say "fridge" again and again."""
    other = next(t for t in GARBLED if t != meant)
    first, second = (hear(said, "question", GARBLED, Question(YOU, F({one}), F({two})))
                     for one, two in ((meant, other), (other, meant)))
    assert (first.kind, second.kind) == ("a", "b") and first.close  # so it's said back to them
    pick = hear(said, "favourite", GARBLED)
    assert pick.things == [meant] and pick.close


@pytest.mark.parametrize("said, meant, other", [
    ("Plum.", "lamp", "kettle"), ("lap", "lamp", "sofa"), ("suffer", "sofa", "lamp"), ("cutlet", "kettle", "sofa"),
    ("stable", "table", "fan"), ("color", "cooler", "bed"), ("gutter", "guitar", "lamp"), ("bread", "bed", "sofa")])
def test_the_option_that_sounds_closer(said, meant, other):
    things = [meant, other, "bookshelf"]
    first, second = (hear(said, "question", things, Question(YOU, F({one}), F({two})))
                     for one, two in ((meant, other), (other, meant)))
    assert (first.kind, second.kind) == ("a", "b") and first.close


def test_the_ai_cannot_overrule_the_sound():
    class Guesser:
        def hear(self, *_):
            return Heard("b", by_ai=True)
    call = Conversation(Guesser())
    call.stage, call.things = "question", ["lamp", "kettle", "sofa"]
    call.question = Question(YOU, F({"lamp"}), F({"kettle"}))
    assert call._understand("blank").kind == "unclear"           # sounds more like the lamp, so ask again
    assert call._understand("the thing for tea").kind == "b"     # a description is what the AI is for


def test_a_favourite_they_describe():
    class Guesser:
        def hear(self, *_):
            return Heard("pick", things=["fridge"], by_ai=True)
    call = Conversation(Guesser(), seed=1)
    for said in ["a fridge, a sofa and a lamp", "yes"]:
        call.reply(said)
    assert call.reply("The 1 that keeps food cold.") == "Do you mean the fridge?"
    assert call.reply("yes").startswith("The fridge, okay.")


@pytest.mark.parametrize("said", ["theek", "not sure", "one sec", "which", "hmm", "no idea", "the other", "come again",
                                  "a watch", "good question", "my mom", "say again", "too hard", "the bridge is far from here"])
def test_other_short_replies_are_not_an_item(said):
    for item in GARBLED[1:]:
        heard = hear(said, "question", GARBLED, Question(YOU, F({"fridge"}), F({item})))
        assert not (heard and heard.close)
    heard = hear(said, "favourite", GARBLED)
    assert not (heard and heard.things)
