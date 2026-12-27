"""How people really talk: Indian English, a bit of Hindi, bad lines, and whoever happens to pick up.

Run:  python3 -m pytest -q
"""
import pytest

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
    for said in ["yes", "fridge, cooler, sofa, inverter and a water motor", "yes", "the fridge"]:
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
    for said in ["yes", "yes"]:
        call.reply(said)
    assert call.reply("in water only") == "Did you say the water motor?"  # it was "inverter only"
    assert "The inverter, okay" in call.reply("no, inverter")
    _, call = second_call()
    for said in ["yes", "yes", "in water only"]:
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
