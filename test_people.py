"""How people really talk: Indian English, a bit of Hindi, bad lines, and whoever happens to pick up.

Run:  python3 -m pytest -q
"""
import random

import pytest

from conversation import Conversation
from engine import Question
from group import Group, GroupCall, Person
from listen import hear, names_in

F = frozenset
LIST = ["fridge", "cooler", "sofa", "sewing machine", "cycle", "steel almirah", "mixer", "gas stove"]
PICK = Question("You", F({"fridge"}), F({"cooler"}))
OFFER = Question("You", F({"fridge", "mixer"}), F({"cooler", "sofa", "cycle"}), True)


@pytest.mark.parametrize("said,things", [
    ("so basically there is a fridge, a washing machine and a study table", "fridge, washing machine, study table"),
    ("one buffalo, two goats, a tractor and a pump set", "buffalo, two goats, tractor, pump set"),
    ("my mother's gold bangles, silver anklets, the house and the shop",
     "mother's gold bangles, silver anklets, house, shop"),
    ("ek fridge, ek cooler aur ek almirah", "fridge, cooler, almirah"),
    ("humare paas ek TV hai, ek fridge hai aur ek sofa hai", "tv, fridge, sofa"),
    ("a fridge, no wait not fridge, a freezer, a sofa and a bed", "freezer, sofa, bed"),
    ("number one fridge number two cooler number three sofa", "fridge, cooler, sofa"),
    ("fridge cooler sofa bas", "fridge, cooler, sofa"),
])
def test_lists(said, things):
    assert hear(said, "things").things == things.split(", ")


@pytest.mark.parametrize("stage,said,kind", [
    ("confirm", "haan theek hai", "yes"), ("confirm", "sofa hata do", "edit"), ("confirm", "cooler nahi hai", "edit"),
    ("confirm", "bas itna hi", "yes"), ("confirm", "one minute my mother is calling", "wait"),
    ("favourite", "pata nahi", "unsure"), ("favourite", "my wife wants the fridge", None),
    ("favourite", "I hate the sofa", None), ("favourite", "cycle, no no, fridge", "pick"),
    ("question", "fridge nahi, cooler", "b"), ("question", "pehla wala", "a"), ("question", "the cooler, sorry, the fridge", "a"),
    ("question", "I have my own fridge so cooler", "b"), ("question", "fridge is old", None), ("question", "no cooler", None),
    ("question", "let him take the fridge", None), ("question", "dono", "same"), ("question", "your voice is breaking", "repeat"),
    ("offer", "no need to swap", "a"), ("offer", "soap", "b"), ("offer", "stop", None), ("offer", "I'd be stupid to swap", "a"),
    ("offer", "badal do", "b"), ("offer", "swap means", "repeat"),
    ("who", "haan ji boliye", "yes"), ("who", "is this a scam", "ask_who"), ("who", "I am his mother", "no"),
    ("who", "wait I will give the phone to him", "wait"), ("willing", "I am in the bus", "no"),
    ("willing", "let me call her and check", "no"), ("willing", "Hindi mein bolo", "ask_language"),
    ("agree", "no issues", "yes"), ("agree", "I'll talk to my husband first", "disagree"),
])
def test_what_people_say(stage, said, kind):
    question = {"question": PICK, "offer": OFFER}.get(stage)
    heard = hear(said, "question" if question else stage, LIST, question)
    assert (heard and heard.kind) == kind


def test_a_name_is_not_a_number_or_a_place():
    assert names_in("only three things. Bed, fridge, washing machine.")[0] == ["bed", "fridge", "washing machine"]


# ---------------------------------------------------------------- who picks up, and how the call goes

def second_call():
    group = Group([Person("Sunita"), Person("Ramesh"), Person("Farhan")])
    call = GroupCall(group, "Sunita", seed=1)
    for said in ["yes", "fridge, cooler, sofa, inverter and a water motor", "yes", "no", "the fridge"]:
        call.reply(said)
    while not call.done:
        call.reply("the first one")
    group.finish("Sunita", call)
    return group, GroupCall(group, "Ramesh", seed=1)


@pytest.mark.parametrize("said,outcome", [
    ("papa is bathing", "later"), ("he is not at home", "later"), ("no", "later"),
    ("The person you are calling is not available. Please leave a message after the tone.", "later"),
    ("stop calling me", "declined"), ("wrong number", "declined"),
])
def test_only_the_right_person_can_say_no(said, outcome):
    group, call = second_call()
    call.reply(said)
    assert call.outcome == outcome and call.done
    group.finish("Ramesh", call)
    assert group.person("Ramesh").declined == (outcome == "declined")


def test_an_unclear_favourite_is_checked():
    _, call = second_call()
    for said in ["yes", "yes", "no"]:
        call.reply(said)
    assert call.reply("in water only") == "Did you say the water motor?"  # it was "inverter only"
    assert "The inverter, okay" in call.reply("no, inverter")
    _, call = second_call()
    for said in ["yes", "yes", "no", "in water only"]:
        call.reply(said)
    assert "The water motor, okay" in call.reply("yes")


def test_someone_who_cannot_decide_still_gets_a_result():
    group, _ = second_call()
    calls, heard = 0, []
    while people := group.next_calls():
        call = GroupCall(group, people[0].name, seed=1)
        while not call.done:
            easy = call.stage in ("who", "willing", "agree")
            heard.append(call.reply("yes" if easy else "I don't know"))
        group.finish(people[0].name, call)
        calls += 1
        assert calls < 9
    assert group.split and any("count the two as equal" in reply for reply in heard)


def test_people_are_told_it_is_not_a_scam():
    _, call = second_call()
    assert "calling for Sunita" in call.greeting
    assert "never ask for money, codes or bank details" in call.reply("how did you get my number")


# ---------------------------------------------------------------- "I can't take that"

def test_cannot_never_means_they_want_it():
    """On a real call, "I can't take the sofa" reached us as "I can't speak to sofa", and we took it for their favourite."""
    question = Question("You", frozenset(["sofa"]), frozenset(["cooler"]))
    for start in ("I can't", "I cannot", "I said I can't", "I won't", "I couldn't", "I'm not able to", "I won't be able to"):
        for verb in ("speak to", "take", "take off", "taste", "think", "bake", "pay", "", "t", "keep", "get", "fit", "be"):
            for end in ("", ". I'm going by the train."):
                said = f"{start} {verb} sofa{end}".replace("  ", " ")
                heard = hear(said, "favourite", LIST)
                assert not heard or heard.kind == "refuse" and heard.things == ["sofa"], said
                heard = hear(said, "question", LIST, question)
                assert not heard or heard.kind == "refuse", said
    for said in ("I can't live without the sofa", "I can't sleep without the sofa", "I won't give up the sofa",
                 "I can't afford to lose the sofa", "I can't wait to get the sofa"):
        assert hear(said, "favourite", LIST).kind == "pick" and hear(said, "question", LIST, question).kind == "a", said
    assert hear("I can take the sofa", "favourite", LIST).how == "maybe"  # it's easy to lose the end of "can't"


def test_a_favourite_they_cannot_take_was_misheard():
    call = Conversation(seed=1)
    for said in ("a sofa, a fridge, a cycle, a kettle, a desk, and a lamp", "yes", "the sofa"):
        call.reply(said)
    assert "most hate to lose?" in call.reply("I said I can't take the sofa. I'm going by the train.")
    assert call.engine.cannot["You"] == {"sofa"} and not call.engine.facts["You"]
    assert "The fridge, okay" in call.reply("the fridge")

@pytest.mark.parametrize("stage,said,things,how", [
    ("cannot", "the fridge", ["fridge"], ""), ("cannot", "sofa won't fit in my room", ["sofa"], ""),
    ("cannot", "I can take everything except the fridge", ["fridge"], ""), ("cannot", "I don't want anything", LIST, ""),
    ("cannot", "turn off the cooler", ["cooler"], "maybe"),
    ("question", "I can't carry a fridge in the train", ["fridge"], ""), ("question", "I already have a fridge", ["fridge"], "maybe"),
    ("agree", "I have no place for the sofa", ["sofa"], ""), ("favourite", "sofa nahi chahiye", ["sofa"], "maybe"),
])
def test_refusing_a_thing(stage, said, things, how):
    heard = hear(said, stage, LIST, PICK if stage == "question" else None)
    assert (heard.kind, heard.things, heard.how) == ("refuse", things, how)


@pytest.mark.parametrize("stage,said,kind", [
    ("cannot", "no everything is fine", "no"), ("cannot", "I want the fridge", "no"),
    ("favourite", "I can't live without the fridge", "pick"), ("favourite", "I don't want to lose the fridge", "pick"),
    ("question", "I don't want the fridge, give me the cooler", "b"), ("question", "I can't decide", "unsure"),
])
def test_not_refusing_a_thing(stage, said, kind):
    assert hear(said, stage, LIST, PICK if stage == "question" else None).kind == kind


def finish(group, answers):
    """Ring everyone until it's over. `answers` can override what a person says at a stage. Returns all the replies."""
    heard, calls = [], 0
    while people := group.next_calls():
        name, calls = people[0].name, calls + 1
        call = GroupCall(group, name, seed=1)
        while not call.done:
            said = {"favourite": (call.things or [""])[-1], "question": "the first one", "cannot": "no"}.get(call.stage, "yes")
            special = answers.get((name, call.stage))
            heard.append((name, call.reply(special(call) if special else said)))
        group.finish(name, call)
        assert calls < 15
    return heard


def test_finding_out_at_the_end():
    """ "Wait, I can't take that." The split is fixed on the same call, and everyone hears the new one."""
    group, _ = second_call()

    def complain(call):
        mine = sorted(call.split["Farhan"])
        return "yes" if group.engine.cannot["Farhan"] else f"I can't take the {mine[0]}, I'm leaving tomorrow"
    heard = finish(group, {("Farhan", "agree"): complain})
    refused = group.engine.cannot["Farhan"]
    assert refused and not refused & group.split["Farhan"]
    assert all(person.told and person.agreed for person in group.people)
    last = {name: [reply for who, reply in heard if who == name and "You get" in reply][-1] for name in ("Sunita", "Ramesh")}
    for name, reply in last.items():
        mine = reply.split("You get ")[1].split(".")[0]
        assert all(thing in mine for thing in group.split[name])


@pytest.mark.parametrize("who, heard_the_old_one", [
    ("Farhan", set()), ("Ramesh", {"Farhan"}), ("Sunita", {"Ramesh", "Farhan"})])
def test_a_new_split_is_only_new_to_people_who_heard_the_old_one(who, heard_the_old_one):
    group, _ = second_call()

    def complain(call):
        return "yes" if group.engine.cannot[who] else f"I can't take the {sorted(call.split[who])[0]}"
    heard = finish(group, {(who, "agree"): complain})
    assert group.engine.cannot[who] and all(person.agreed for person in group.people)
    assert {name for name, reply in heard if "there's a new split" in reply} == heard_the_old_one


def test_nobody_is_left_agreeing_to_an_old_split():
    """Whatever people change at the end, everyone last heard the split that counts."""
    changed = 0
    for seed in range(40):
        rng, (group, _) = random.Random(seed), second_call()
        heard, before = {}, None
        for _ in range(25):
            people = group.next_calls()
            if not people:
                break
            call = GroupCall(group, people[0].name, seed=seed)
            while not call.done and rng.random() > 0.02:  # sometimes the line drops
                said = {"favourite": call.things[-1], "question": "the first one", "cannot": "no"}.get(call.stage, "yes")
                if call.stage == "agree" and not call.waiting and rng.random() < 0.4:
                    refused = sorted(call.engine.cannot[call.me])
                    said = (f"actually I can take the {refused[0]}" if refused and rng.random() < 0.5 else
                            f"I can't take the {rng.choice(sorted(call.split[call.me]) or ['sofa'])}")
                call.reply(said)
                if call.split:
                    heard[call.me] = call.split
            group.finish(call.me, call)
            changed += bool(before and group.split and group.split != before)
            before = group.split or before
        for person in group.people:
            assert not person.told or not group.split or heard[person.name] == group.split
            assert not group.split or not group.engine.cannot[person.name] & group.split[person.name]
    assert changed > 20


def test_what_nobody_can_take_is_left_out():
    group, _ = second_call()
    group.engine.refuse("Sunita", ["sofa"])
    heard = finish(group, {(name, "cannot"): lambda call: "the sofa" for name in ("Ramesh", "Farhan")})
    assert "Nobody can take the sofa, so I've left it out" in heard[-2][1] or any("Nobody can take the sofa" in r for _, r in heard)
    assert "sofa" not in set().union(*group.split.values()) and "Nobody can take the sofa" in group.report()


def test_someone_who_wants_nothing():
    group, call = second_call()
    for said in ["yes", "yes"]:
        call.reply(said)
    assert "don't want anything from the list at all?" in call.reply("I don't want anything")
    call.reply("yes")
    group.finish("Ramesh", call)
    heard = finish(group, {})
    assert not group.split["Ramesh"] and any("You get nothing, as you asked" in reply for _, reply in heard)


def test_a_lost_word_is_not_a_yes():
    """ "Haan, I can't the washing machine" once settled a split with that washing machine in it."""
    things = ["washing machine", "iron", "fridge"]
    ask = Question("You", F({"fridge"}), F({"iron"}))
    for stage in ("cannot", "favourite", "question", "agree", "wrap"):
        for said in ("haan I can't the fridge", "yes but I cannot the fridge", "I can't the fridge"):
            heard = hear(said, stage, things, ask if stage == "question" else None)
            assert (heard.kind, heard.things) == ("refuse", ["fridge"])
            assert heard.how == ("" if stage == "cannot" else "maybe")  # so it checks first
    assert hear("I can't lose the fridge", "favourite", things).kind == "pick"
    assert hear("yes I can't wait", "agree", things).kind == "yes"


def test_changing_your_mind():
    _, call = second_call()
    for said in ["yes", "yes", "the sofa"]:
        reply = call.reply(said)
    assert "make sure you don't get the sofa" in reply and call.engine.cannot["Ramesh"] == {"sofa"}
    call.reply("go back")
    assert not call.engine.cannot["Ramesh"]
    call.reply("I can't take the cooler")
    call.reply("actually I can take the cooler")
    assert not call.engine.cannot["Ramesh"]


def test_evening_out_one_huge_thing_with_money():
    group = Group([Person("Sunita"), Person("Ramesh"), Person("Farhan")])
    worth = {"land": 20, "sofa": 3, "cycle": 2, "radio": 1.5, "fridge": 2.5}

    def pick(call):
        q = call.question
        return "the first one" if sum(map(worth.get, q.a)) >= sum(map(worth.get, q.b)) else "the second one"
    answers = {(p.name, "question"): pick for p in group.people} | {(p.name, "favourite"): lambda call: "the land" for p in group.people}
    answers["Sunita", "things"] = lambda call: ", ".join(worth)
    for name in ("Ramesh", "Farhan"):
        answers[name, "agree"] = lambda call: "yes" if "land" in call.split[call.me] else "only if I get some money for it"
    heard = finish(group, answers)
    assert any("the land seems to matter a lot to you" in reply for _, reply in heard)
    assert any("evening out the land with some money" in reply for _, reply in heard)
    assert "wants to even out the land with some money" in group.report()
    assert Person("Asha", money=True).wish() == "even things out with some money"
