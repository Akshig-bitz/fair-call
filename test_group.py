"""Group calls: typed, two at once, and through a pretend Twilio. Run:  python3 -m pytest -q"""
import random
import re
import threading
import time

import pytest
from fastapi.testclient import TestClient
from twilio.request_validator import RequestValidator

import server
from group import TRIES, Group, GroupCall, Person, read_people
from listen import hear
from simulate import truly_fair, worth

LIST = "a fridge, a sofa, a desk, a lamp, a rug and a kettle"
THINGS = ["fridge", "sofa", "desk", "lamp", "rug", "kettle"]


def new_group(*people):
    return Group([Person(name, f"+91980000000{k}") for k, name in enumerate(people or ("Asha", "Riya", "Kabir"))])


def tastes(group, seed):
    rng = random.Random(seed)
    return {p.name: {t: rng.random() for t in THINGS} for p in group.people}


def answer(call, taste, happy="yes"):
    """What an honest person with this taste would say next."""
    if call.stage == "things":
        return LIST
    if call.stage == "favourite":
        return f"the {max(call.things, key=taste.get)}"
    if call.stage == "question":
        q = call.question
        return "the first one" if worth(taste, q.a) >= worth(taste, q.b) else "the second one"
    return happy if call.stage == "agree" else "no" if call.stage == "cannot" else "yes"


def talk(group, name, taste, happy="yes", heard=None):
    """A whole call with one person."""
    call = GroupCall(group, name, seed=1)
    while not call.done:
        reply = call.reply(answer(call, taste, happy))
        if heard is not None:
            heard.append(reply)
    group.finish(name, call)
    return call


def everyone(group, taste, at_once=False, **options):
    """Ring people until nobody is left to ring. Returns how many calls it took."""
    count = 0
    while people := group.next_calls():
        people = people if at_once else people[:1]
        threads = [threading.Thread(target=talk, args=(group, p.name, taste[p.name]), kwargs=options) for p in people]
        [t.start() for t in threads]
        [t.join() for t in threads]
        count += len(people)
        assert count < 25
    return count


def test_the_question_always_comes_last():
    """The same promise as in test_call.py, for everything we say in a group."""
    odd = ["no", "hello", "what", "blah", "why", "I can't take the sofa", "I'm busy", "wrong number", "who is this?",
           "but I want the fridge", "that's not fair", "actually, I can't take the lamp", "never mind", "bye"]
    for seed in range(25):
        r, group = random.Random(seed), new_group()
        taste = tastes(group, seed)
        while people := group.next_calls():
            name = people[0].name
            call = GroupCall(group, name, seed=seed)
            reply = call.greeting
            for _ in range(20):
                assert "?" not in reply or reply.endswith("?"), reply
                if call.done:
                    break
                reply = call.reply(r.choice(odd) if r.random() < 0.15 else answer(call, taste[name]))
            group.finish(name, call)


# ---------------------------------------------------------------- the result

@pytest.mark.parametrize("at_once", [False, True])
@pytest.mark.parametrize("seed", range(8))
def test_everyone_gets_a_fair_split(seed, at_once):
    group = new_group(*(["Asha", "Riya"] if seed % 4 == 0 else []))
    taste = tastes(group, seed)
    everyone(group, taste, at_once)
    assert truly_fair(group.split, taste)
    assert all(p.told and p.agreed for p in group.people)
    assert sorted(sum(map(list, group.split.values()), [])) == sorted(THINGS)


def test_nobody_hears_what_the_others_said():
    group, heard = new_group(), []
    taste = tastes(group, 3)
    everyone(group, taste, heard=heard)
    for name in ("Asha", "Riya", "Kabir"):
        for reply in heard:
            assert not re.search(rf"{name} (said|picked|would|likes|wants|prefers)", reply)
    assert "over" not in group.report()


def test_an_unhappy_person_is_heard():
    group = new_group()
    taste, heard = tastes(group, 5), []
    talk(group, "Asha", taste["Asha"])
    while (person := group.next_calls()[0].name) != "Asha" or not all(p.told for p in group.others):
        talk(group, person, taste[person], happy="no, I'm not happy" if person == "Kabir" else "yes")
    talk(group, "Asha", taste["Asha"], heard=heard)
    assert any("Riya is happy with it. Kabir would like to talk about it first." in reply for reply in heard)
    assert "Nothing is final" in heard[-1] and "Kabir gets" in group.report() and group.next_calls() == []


def real_group():
    """The first group that was rung on real phones, up to the result."""
    group = new_group("Akshata", "Riya", "Kabir")
    lines = {
        "Akshata": ["Yes.", "a jeans, a box, an umbrella, a balm, a charger, a bag and a t shirt", "Yes.", "No.", "The bag."],
        "Riya": ["Yes.", "Yes.", "No.", "The umbrella."], "Kabir": ["Yes.", "Yes.", "No.", "The jeans."]}
    answers = {
        "Akshata": [("jeans", "umbrella"), ("jeans", "balm"), ("t shirt", "umbrella"), ("jeans box", "bag"),
                    ("jeans charger", "bag"), ("jeans", "box"), ("t shirt", "box")],
        "Riya": [("charger", "box"), ("balm", "box"), ("charger", "balm"), ("umbrella balm", "charger t shirt")],
        "Kabir": [("charger", "balm"), ("umbrella", "balm"), ("charger", "box"), ("jeans t shirt", "box balm bag")]}

    def things(text):
        return frozenset(t for t in group.things if t in text)
    for name, said in lines.items():
        call = GroupCall(group, name, seed=1)
        for line in said:
            call.reply(line)
        assert len(group.things) == 7
        for better, worse in answers[name]:
            group.engine.prefers(name, things(better), things(worse))
        call.outcome = "spoken"
        group.finish(name, call)
    group.split = {name: things(text) for name, text in
                   {"Akshata": "box balm bag", "Riya": "umbrella charger", "Kabir": "jeans t shirt"}.items()}
    return group


def test_real_group_call():
    """ "But I want the umbrella." It used to say goodbye. Now it explains first."""
    group = real_group()
    call = GroupCall(group, "Riya", seed=1)
    call.reply("Yes.")
    reply = call.reply("I want the jeans")
    assert "Kabir has the jeans" in reply and "You get the umbrella" in reply and not call.done
    assert "talk about the jeans" in call.reply("no")
    group.finish("Riya", call)
    call = GroupCall(group, "Kabir", seed=1)
    call.reply("Yes.")
    assert "By fair I mean" in call.reply("Why is this said?")
    call.reply("I'm happy.")
    group.finish("Kabir", call)
    call = GroupCall(group, "Akshata", seed=1)
    assert "Kabir is happy with it. Riya would like to talk about the jeans first." in call.reply("Yes.")
    assert ("Riya has the umbrella in this split. You get the bag, and from your answers, you'd pick that over the umbrella."
            in call.reply("But I want the umbrella."))
    assert "about the umbrella first" in call.reply("I still want the umbrella") and call.done and call.agreed is False
    group.finish("Akshata", call)
    assert "(wants to talk about the umbrella)" in group.report() and group.next_calls() == []


def test_wanting_something_else_can_still_end_in_yes():
    def last_call():
        group = real_group()
        for person in group.others:
            person.told = person.agreed = True
        call = GroupCall(group, "Akshata", seed=1)
        call.reply("yes")
        return call
    for said in ["But I want the umbrella.", "can I have the umbrella", "why didn't I get the umbrella", "the umbrella"]:
        call = last_call()
        assert "Riya has the umbrella" in call.reply(said), said
        assert "Then it's settled" in call.reply("okay fine") and call.agreed
    call = last_call()
    assert "already have the bag" in call.reply("I want the bag") and not call.wants
    call = last_call()
    assert "Then it's settled" in call.reply("I'm happy with the bag") and call.agreed


# ---------------------------------------------------------------- who gets rung

def test_order_of_calls():
    group = new_group()
    taste = tastes(group, 1)
    assert [p.name for p in group.next_calls()] == ["Asha"]
    talk(group, "Asha", taste["Asha"])
    assert [p.name for p in group.next_calls()] == ["Riya", "Kabir"]


def test_no_answer_is_tried_again_and_then_explained():
    group, heard = new_group(), []
    taste = tastes(group, 1)
    talk(group, "Asha", taste["Asha"])
    for _ in range(TRIES):
        assert "Riya" in [p.name for p in group.next_calls()]
        group.finish("Riya")
    assert [p.name for p in group.next_calls()] == ["Asha"]
    talk(group, "Asha", taste["Asha"], heard=heard)
    assert "I couldn't get hold of Riya" in heard[-1] and group.next_calls() == []


def test_the_split_stays_proven_after_the_result():
    group = new_group()
    taste = tastes(group, 1)
    while not group.split:
        talk(group, group.next_calls()[0].name, taste[group.next_calls()[0].name])
    call = GroupCall(group, "Riya", seed=1)
    call.reply("yes")
    for said in ["start over", "change my last answer", "go back", "add a mirror", "clear the list"]:
        assert "happy with" in call.reply(said) or "just say no" in call.reply(said)
    group.engine.reasons(group.split, "Riya")


def test_people_can_say_no_or_later():
    group = new_group()
    talk(group, "Asha", tastes(group, 1)["Asha"])
    call = GroupCall(group, "Riya", seed=1)
    assert "Asha asked me" in call.reply("speaking")
    assert "call you back later?" in call.reply("I'm driving right now")
    assert "try again in a while" in call.reply("yeah call me later") and call.outcome == "later"
    group.finish("Riya", call)
    assert group.person("Riya").later and "Riya" in [p.name for p in group.next_calls()]
    call = GroupCall(group, "Riya", seed=1)
    for said in ["yes", "not interested", "no, don't call me again"]:
        last = call.reply(said)
    assert "won't call again" in last
    group.finish("Riya", call)
    assert [p.name for p in group.next_calls()] == ["Asha"] and "rather not" in group.problem


def test_cut_off_calls_carry_on():
    group = new_group()
    call = GroupCall(group, "Asha", seed=1)
    for said in ["yes", LIST, "yes", "no", "the sofa", "the first one"]:
        call.reply(said)
    group.finish("Asha", call)  # the line drops here
    call = GroupCall(group, "Asha", seed=1)
    assert "got cut off" in call.reply("yes") and call.stage == "question"
    assert len(group.engine.history["Asha"]) == 2


# ---------------------------------------------------------------- what people say

@pytest.mark.parametrize("stage,said,kind", [
    ("who", "yes", "yes"), ("who", "speaking", "yes"), ("who", "yeah this is Riya", "yes"), ("who", "hello?", "hello"),
    ("who", "who is this?", "ask_who"), ("who", "no, wrong number", "no"), ("who", "she's not here", "no"),
    ("who", "hold on", "wait"), ("who", "one", "yes"), ("willing", "sure", "yes"), ("willing", "okay go ahead", "yes"),
    ("willing", "I'm busy", "no"), ("willing", "not now", "no"), ("willing", "no problem", "yes"),
    ("willing", "can you call me back later", "no"), ("later", "yes", "yes"), ("later", "tomorrow", "yes"),
    ("later", "no don't call me", "goodbye"), ("who", "stop calling me", "goodbye"), ("agree", "yes", "yes"), ("agree", "sounds good", "yes"),
    ("agree", "no", "disagree"), ("agree", "no that's fine", "yes"), ("agree", "I'm not happy", "disagree"),
    ("agree", "why", "why"), ("agree", "I wanted the sofa", "disagree"), ("agree", "say that again", "repeat"),
    ("agree", "purple", None),
])
def test_yes_or_no(stage, said, kind):
    heard = hear(said, stage, THINGS)
    got = heard and {"no": "disagree"}.get(heard.kind, heard.kind) if stage == "agree" else heard and heard.kind
    assert got == kind


def at_question(name="Riya"):
    group = new_group()
    talk(group, "Asha", tastes(group, 1)["Asha"])
    call = GroupCall(group, name, seed=1)
    for said in ["yes", "sure", "no", "the sofa"]:
        call.reply(said)
    return group, call


def test_only_the_organiser_changes_the_list():
    group, call = at_question()
    question = call.question
    assert "I'll pass that on" in call.reply("add a mirror")
    assert "I'll pass that on" in call.reply("clear the list")
    assert call.things == group.things == THINGS and call.question == question
    assert group.wishes == ["Riya asked to add the mirror."]


def test_what_someone_else_wants_is_not_an_answer():
    group, call = at_question()
    before = list(group.engine.history["Riya"])
    call.reply("Kabir wants the " + min(call.question.a))
    assert group.engine.history["Riya"] == before


def test_agreeing_before_hearing_it_all_does_not_count():
    group = new_group()
    taste = tastes(group, 1)
    for name in ("Asha", "Riya", "Kabir"):
        if name in [p.name for p in group.next_calls()]:
            call = GroupCall(group, name, seed=1)
            while not call.done and call.stage != "agree":
                call.reply(answer(call, taste[name]))
            if call.stage != "agree":
                group.finish(name, call)
    if call.stage == "agree":
        assert "Let me say it all" in call.reply("yes", cut_off=True) and call.agreed is None
        assert "Goodbye" in call.reply("yes") and call.agreed


def test_half_a_sentence_never_undoes_someone_else():
    group, riya = at_question("Riya")
    kabir = GroupCall(group, "Kabir", seed=2)
    kabir.reply("yes"), kabir.reply("sure"), kabir.reply("no")
    riya.reply("the first one")
    kabir.reply("the desk")  # Kabir answers while Riya is still finishing her sentence
    before = list(group.engine.facts["Kabir"])
    riya.reply("I think", continued=True)
    assert group.engine.facts["Kabir"] == before and riya.engine is kabir.engine is group.engine


@pytest.mark.parametrize("seed", range(25))
def test_messy_groups(seed):
    """Whatever people say, the calls end, and nobody is rung for ever."""
    rng, group = random.Random(seed), new_group()
    taste = tastes(group, seed)
    noise = ["purple", "hello?", "no", "wait", "add a mirror", "remove the sofa", "why", "bye", "start over", "go back",
             "what", "change the list", "who are you", "I'm busy", "both", "not sure", "example", "clear the list", "5000 rupees"]
    calls = 0
    while people := group.next_calls():
        person = rng.choice(people)
        call = GroupCall(group, person.name, seed=seed) if rng.random() < 0.85 else None
        for _ in range(60 if call else 0):
            if call.done or rng.random() < 0.01:
                break
            said = rng.choice(noise) if rng.random() < 0.3 else answer(call, {t: 0.5 for t in call.things} | taste[person.name])
            assert call.reply(said, cut_off=rng.random() < 0.1, continued=rng.random() < 0.05), said
        group.finish(person.name, call)
        calls += 1
        assert calls < 60
    if group.split:
        for p in group.people:
            group.engine.reasons(group.split, p.name)  # raises an error if it isn't proven
    assert group.report()


def test_settings():
    people = read_people("Asha", "+91 98000 00000", "Riya:+919800000001, Kabir: +91 98000 00002")
    assert [p.number for p in people] == ["+919800000000", "+919800000001", "+919800000002"]
    for others in ["", "Riya:98000", "Riya", "Asha:+919800000001", "A:+919800000001,B:+919800000001,C:+919800000001"]:
        with pytest.raises(ValueError):
            read_people("Asha", "+919800000000", others)


# ---------------------------------------------------------------- ringing for real

def post(phone, path, **form):
    signature = RequestValidator("secret").compute_signature("https://example.test" + path, form)
    return phone.post(path, data=form, headers={"X-Twilio-Signature": signature})


@pytest.mark.parametrize("numbers", ["one phone", "three phones"])
def test_a_whole_group_by_phone(monkeypatch, capsys, numbers):
    dialled = []
    for name, value in {"HOST": "example.test", "AUTH_TOKEN": "secret", "ai": None, "AFTER_BYE": 0.02, "BREATHER": 0.01,
                        "RETRY": 0.01, "speaking_time": lambda text: 0, "TOO_SOON": -1000,
                        "dial": lambda number, key, record: dialled.append((number, key))}.items():
        monkeypatch.setattr(server, name, value)
    last = "012" if numbers == "three phones" else "000"
    people = {"name": "Asha", "number": "+91980000000" + last[0],
              "group": f"Riya:+91980000000{last[1]}, Kabir:+91980000000{last[2]}"}
    server.today.update(date=None, calls=0)
    server.running["group"] = None
    with TestClient(server.app) as phone:
        assert phone.post("/start", data=people).status_code == 403
        assert "GROUP" in post(phone, "/start", **people | {"group": ""}).json()["problem"]
        assert post(phone, "/start", **people).json() == {"calling": ["Asha", "Riya", "Kabir"], "demo": ""}
        assert "already" in post(phone, "/start", **people).json()["problem"]
        done, missed = 0, False
        while not server.running["group"].done():
            if len(dialled) == done:
                time.sleep(0.01)
                continue
            number, key = dialled[done]
            done += 1
            assert done < 20
            if done == 2 and not missed:  # the second call isn't picked up
                missed = True
                post(phone, f"/ended?ring={key}", CallStatus="no-answer")
                continue
            xml = post(phone, f"/voice?ring={key}", To=number).text
            with phone.websocket_connect("/live") as line:
                line.send_json({"type": "setup", "direction": "outbound-api", "to": number,
                                "customParameters": {"ticket": xml.split('value="')[1].split('"')[0]}})
                call = server.rings[key]
                while True:
                    message = line.receive_json()
                    if message["type"] == "end":
                        break
                    if message["type"] == "text" and not call.call.done:
                        said = answer(call.call, {t: k + len(call.person.name) % 3 * (k % 2) for k, t in enumerate(THINGS)})
                        line.send_json({"type": "prompt", "voicePrompt": said, "last": True})
            post(phone, f"/ended?ring={key}", CallStatus="completed")
    printed = capsys.readouterr().out
    assert "The group is done." in printed and printed.count("(agreed)") == 3 and "no-answer" in printed
