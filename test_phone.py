"""The phone line and the AI model, with a pretend Twilio and a pretend Gemini.

Run:  python3 -m pytest -q
"""
import json
import re
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from twilio.request_validator import RequestValidator

import go_live
import server
from ai import AT, Gemini, check
from conversation import YOU, Conversation
from engine import Question
from words import EXPECT

F = frozenset


# ---------------------------------------------------------------- a pretend Twilio

class Twilio:
    """The other end of the line: it sends what Twilio would, and sorts what we send back."""

    def __init__(self, socket, **setup):
        self.socket, self.settings = socket, []
        self.send("setup", **setup)

    def send(self, kind, **message):
        self.socket.send_json({"type": kind, **message})

    def says(self):
        """The next thing the agent says out loud. Settings that arrive before it are kept in self.settings."""
        while True:
            message = self.socket.receive_json()
            if message["type"] in ("text", "end"):
                return message.get("token", "(hangs up)")
            self.settings.append(message)

    def hears(self, *words):
        """The caller says this, one sentence after the other. Returns the last reply."""
        for said in words:
            self.send("prompt", voicePrompt=said, last=True)
            reply = self.says()
        return reply


@pytest.fixture
def phone(monkeypatch):
    for name, value in {"HOST": "example.test", "AUTH_TOKEN": "secret", "ai": None, "AFTER_BYE": 0.1,
                        "speaking_time": lambda text: 0, "TOO_SOON": -1000}.items():
        monkeypatch.setattr(server, name, value)
    server.today.update(date=None, calls=0)
    return TestClient(server.app)


def ring(phone, number="+100", direction="inbound"):
    form = {"CallSid": "CA1", "From": number, "Direction": direction}
    signature = RequestValidator("secret").compute_signature("https://example.test/voice", form)
    return phone.post("/voice", data=form, headers={"X-Twilio-Signature": signature})


def ticket(answer):
    return {"ticket": answer.text.split('value="')[1].split('"')[0]}


@pytest.fixture
def line(phone):
    with phone.websocket_connect("/live") as socket:
        twilio = Twilio(socket, customParameters=ticket(ring(phone)), direction="outbound-api", to="+910", **{"from": "+1318"})
        assert "Fair Call" in twilio.says()
        yield twilio


def test_whole_phone_call(phone):
    answer = ring(phone)
    assert 'url="wss://example.test/live"' in answer.text and "washing machine" in answer.text
    with phone.websocket_connect("/live") as socket:
        twilio = Twilio(socket, customParameters=ticket(answer), **{"from": "+1555"})
        twilio.says()
        assert not any("transcriptionLanguage" in s.get("session", {}) for s in twilio.settings)  # already American
        assert "the fridge" in twilio.hears("example")
        assert {"type": "config", "session": server.ANSWERING} in twilio.settings  # quicker replies from here
        reply = twilio.hears("the desk")
        while "prove is fair" not in reply:
            reply = twilio.hears("the first one")
        assert "Goodbye" in twilio.hears("no thank you")
        assert twilio.says() == "(hangs up)"


def test_it_listens_for_the_right_words(line):
    accent = next(s for s in line.settings if "language" in s)
    assert accent["language"]["code"] == accent["session"]["transcriptionLanguage"] == "en-IN"
    assert "fan" in accent["language"]["hints"].split(",")
    line.hears("a saxophone, a fridge and a drum")
    hints = next(s for s in line.settings if s["type"] == "hints")["hints"].split(",")
    assert "can't take" in hints
    assert hints[:3] == ["saxophone", "fridge", "drum"] and "fan" in hints and len(hints) <= 50
    line.send("error", description="that setting was refused")  # and the call carries on
    assert "most hate to lose" in line.hears("yes")


def test_strangers_are_kept_out(phone):
    assert phone.post("/voice", data={"From": "+1"}).status_code == 403
    for setup in ({"type": "setup", "customParameters": {"ticket": "made up"}}, {"type": "setup"}, {}):
        with phone.websocket_connect("/live") as socket:
            socket.send_json(setup)
            with pytest.raises(WebSocketDisconnect):
                socket.receive_json()


def test_daily_limit(phone, monkeypatch):
    monkeypatch.setattr(server, "CALLS_PER_DAY", 1)
    ring(phone)
    assert "busy day" in ring(phone).text


def test_one_person_cannot_use_up_the_line(phone, monkeypatch):
    monkeypatch.setattr(server, "CALLS_EACH", 2)
    assert ["busy day" in ring(phone).text for _ in range(3)] == [False, False, True]
    assert "busy day" not in ring(phone, "+200").text
    assert not any("busy day" in ring(phone, "+300", "outbound-api").text for _ in range(5))  # calls we make ourselves


def test_it_says_what_is_missing(phone, monkeypatch):
    for name in ("TWILIO_AUTH_TOKEN", "TWILIO_ACCOUNT_SID", "TWILIO_NUMBER"):
        monkeypatch.setenv(name, "private")
    assert phone.get("/health").json() == {"fair_call": "running"}
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", " ")
    assert phone.get("/health").json() == {"fair_call": "not ready", "missing": ["TWILIO_AUTH_TOKEN"]}
    assert "private" not in phone.get("/health").text


# ---------------------------------------------------------------- going live

@pytest.fixture
def internet(phone, monkeypatch):
    """go_live.py talks to our own server here, instead of the real internet."""
    for name in ("TWILIO_AUTH_TOKEN", "TWILIO_ACCOUNT_SID", "TWILIO_NUMBER"):
        monkeypatch.setenv(name, "private")
    monkeypatch.setattr(go_live.httpx, "get", lambda url, timeout: phone.get(url))
    monkeypatch.setattr(go_live.httpx, "post", lambda url, timeout, **rest: phone.post(url, **rest))
    return monkeypatch


def test_going_live_checks_the_server(internet):
    assert go_live.check_server("example.test", "secret", "+1318") is None
    assert "isn't the same" in go_live.check_server("example.test", "another token", "+1318")
    internet.setenv("TWILIO_NUMBER", "")
    assert "TWILIO_NUMBER" in go_live.check_server("example.test", "secret", "+1318")


def test_going_live_changes_nothing_if_something_is_wrong(internet):
    internet.setattr(go_live, "load_dotenv", lambda: None)
    internet.setattr(go_live, "Client", lambda *_: pytest.fail("it touched the Twilio account"))
    for host, token, problem in [("", "secret", "Fill these in"), ("abc.ngrok-free.dev", "secret", "still your laptop"),
                                 ("example.test", "another token", "isn't the same")]:
        internet.setenv("PUBLIC_HOST", host)
        internet.setenv("TWILIO_AUTH_TOKEN", token)
        with pytest.raises(SystemExit, match=problem):
            go_live.main()


# ---------------------------------------------------------------- timing

def test_a_sentence_in_two_halves(line, monkeypatch):
    question = line.hears("fridge, sofa, lamp and a rug", "yes", "the fridge")
    thing = re.search(r"the (\w+), or", question)[1]
    monkeypatch.setattr(server, "TOO_SOON", 1.2)
    time.sleep(1.3)  # they've had time to hear the question
    line.send("prompt", voicePrompt="the", last=False)
    assert "missed" not in line.hears(f"the {thing}")  # sounds like an answer
    assert f"missed that. The {thing}, or" in line.hears("is broken")  # but it was half a sentence
    time.sleep(1.3)
    line.send("prompt", voicePrompt="the", last=False)
    line.hears(f"the {thing}")
    line.send("prompt", voicePrompt="please", last=True)  # changes nothing, so it doesn't start talking again
    line.send("dtmf", digit="9")
    assert "rather end up with" in line.says()


def test_saying_hi_does_not_lose_the_introduction(line):
    """On a real call, "Hi." cut us off, and the caller never heard who we are, or who Riya and Kabir are."""
    line.send("interrupt", utteranceUntilInterrupt="Hi, this is Fair Call. I'm an", durationUntilInterruptMs=1800)
    assert line.hears("Hi.").startswith("Hi! I'm an automated helper, and I split things")
    line.send("interrupt", utteranceUntilInterrupt="Hi! I'm an automated helper, and I split things so nobody feels "
                                                   "cheated. Let's say", durationUntilInterruptMs=4000)
    assert line.hears("hello?").startswith("Hi! Let's say you're moving out")
    line.send("interrupt", utteranceUntilInterrupt="Hi! Let's say", durationUntilInterruptMs=900)
    assert "Nice to meet you" in line.hears("hello?")  # a third time, so stop starting over
    assert "the sofa, the fridge and the lamp. Right?" in line.hears("a sofa, a fridge and a lamp")


def test_a_list_that_starts_while_we_are_talking(line):
    def talking(on):
        line.send("info", name="agentSpeaking", value="on" if on else "off")

    assert line.settings[-1]["session"]["reportInputDuringAgentSpeech"] == "any"
    talking(True)
    for said in ("hello", "yes", "what you all need to share"):  # greetings, and our own voice coming back
        line.send("prompt", voicePrompt=said, last=True)
    line.send("prompt", voicePrompt="a sofa and", last=False)
    assert "So far I have the sofa and the fridge" in line.hears("a sofa and a fridge")
    line.send("prompt", voicePrompt="so far I have the sofa and the fridge", last=True)  # our own voice again
    assert "the sofa, the fridge and the lamp. Right?" in line.hears("and a lamp")
    assert {"type": "config", "session": server.ANSWERING} in line.settings  # from here on, only once we've finished
    talking(False)
    assert "most hate to lose" in line.hears("yes")


def test_answering_before_the_question(line):
    line.hears("example")
    line.send("interrupt", utteranceUntilInterrupt="Okay, let's say it's the", durationUntilInterruptMs=1500)
    assert "ask that properly" in line.hears("the desk please")
    line.send("interrupt", utteranceUntilInterrupt="Something we said long ago", durationUntilInterruptMs=1500)
    assert "The desk, okay" in line.hears("the desk")  # that message came late, so it doesn't count


def test_noise_does_not_end_a_sentence(line, monkeypatch):
    line.hears("fridge, sofa, lamp and a rug", "yes")
    monkeypatch.setitem(server.ANSWERING, "speechTimeout", -900)  # wait 0.1 seconds for words that never come
    line.send("interrupt", utteranceUntilInterrupt="Perfect. I won't tell the others", durationUntilInterruptMs=2000)
    assert line.says().startswith("I won't tell the others")  # carries on from that sentence
    line.send("interrupt", utteranceUntilInterrupt="I won't tell", durationUntilInterruptMs=2000)
    line.says()
    assert {"type": "config", "session": {"interruptible": "dtmf"}} in line.settings  # it's just a noisy room


def test_keypad(line):
    line.hears("fridge, sofa, lamp and a rug", "yes", "the fridge", "purple")
    assert "Say or press one" in line.hears("purple")
    line.send("dtmf", digit="2")
    assert "skip" not in line.says()
    line.send("dtmf", digit="9")
    assert "rather end up with" in line.says()  # any other key repeats the question


def test_silence(line, monkeypatch):
    monkeypatch.setattr(server, "QUIET", 0.05)
    line.send("prompt", voicePrompt="umm", last=True)
    assert [line.says()[:15] for _ in range(4)] == ["Are you still th"[:15]] * 2 + ["I can't hear an", "(hangs up)"]


def test_silence_after_the_result(line, monkeypatch):
    reply = line.hears("example", "the desk")
    while "prove is fair" not in reply:
        reply = line.hears("the first one")
    monkeypatch.setattr(server, "QUIET", 0.05)
    assert "What should I change?" in line.hears("I want to change something")
    assert "may have missed that" in line.says()  # we asked them something, so don't hang up on them
    line.hears("never mind")
    assert "Goodbye" in line.says() and line.says() == "(hangs up)"


def test_a_lost_answer_is_asked_for_again_soon(line, monkeypatch):
    """Twice on a real call, "the lamp" never reached us. Then there was silence for 12 seconds."""
    monkeypatch.setattr(server, "SOON", 0.05)
    question = line.hears("example", "the desk").split(". ")[-1]
    again = line.says()
    assert again.startswith("Sorry, I may have missed that. So, the ")
    assert all(thing in again for thing in re.findall(r"the \w+", question))


def test_never_talks_over_someone_mid_sentence(line, monkeypatch):
    monkeypatch.setattr(server, "QUIET", 0.4)
    for words in ["bed", "bed fan", "bed fan sofa", "bed fan sofa lamp"]:  # a slow list: 1 second
        time.sleep(0.25)
        line.send("prompt", voicePrompt=words, last=False)
    assert "the bed, the fan, the sofa and the lamp" in line.hears("bed, fan, sofa and lamp")


def test_small_judgements():
    text = "Okay, the desk. Would you rather have the lamp, or the sofa?"
    assert server.missed_question(text, "Okay, the desk. Would you")
    assert not server.missed_question(text, "Okay, the desk. Would you rather have the lamp, or the")
    assert not server.missed_question(text, None)
    assert server.left_to_say(text, "Okay, the desk. Would") == "Would you rather have the lamp, or the sofa?"
    assert server.left_to_say(text, "Okay") == server.left_to_say(text, None) == text
    assert server.only_noise("Umm... hmm.") and not server.only_noise("um the sofa")
    assert server.our_echo("Would you rather have the lamp?", text)
    assert not server.our_echo("the lamp or the sofa", text) and not server.our_echo("the desk", text)


def test_a_crash_never_means_silence(line, monkeypatch, capsys):
    line.hears("fridge, sofa, lamp and a rug", "yes")
    monkeypatch.setattr(Conversation, "_understand", lambda self, said: 1 / 0)
    assert "lost my train of thought" in line.hears("the fridge")
    monkeypatch.undo()


# ---------------------------------------------------------------- the AI model

def gemini(*answers):
    """A pretend Gemini with one model per answer. An answer is (seconds, reply or error code)."""
    replies = {f"model-{k}": answer for k, answer in enumerate(answers)}

    def handle(request):
        wait, reply = replies[request.url.path.split("/")[-1].split(":")[0]]
        time.sleep(wait)
        if isinstance(reply, int):
            return httpx.Response(reply)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(reply)}]}}]})
    model = Gemini("key", replies)
    model.http = httpx.Client(transport=httpx.MockTransport(handle))
    return model


QUESTION = Question(YOU, F({"desk"}), F({"sofa"}))


def ask(model):
    started = time.monotonic()
    heard = model.hear("I nap a lot", "question", ["desk", "sofa", "fan"], QUESTION, None, "The desk, or the sofa?")
    return heard and heard.kind, time.monotonic() - started


def test_the_first_ai_to_answer_wins():
    kind, seconds = ask(gemini((2, {"kind": "a"}), (0, {"kind": "b"})))
    assert kind == "b" and seconds < 1
    kind, seconds = ask(gemini((0, 500), (0.1, {"kind": "b"})))
    assert kind == "b" and seconds < 1


def test_a_refused_model_is_dropped():
    model = gemini((0, 404), (0.1, {"kind": "b"}))
    assert ask(model)[0] == "b" and model.models == ["model-1"]


def test_a_stuck_ai_does_not_hold_up_the_call(monkeypatch):
    monkeypatch.setattr("ai.GIVE_UP", 0.3)
    kind, seconds = ask(gemini((1, {"kind": "a"}), (1, {"kind": "b"})))
    assert kind is None and seconds < 0.8


def test_ai_answers_are_checked():
    things, kinds = ["study table", "fan"], AT["question"] + ["edit", "pick", "things", "unclear"]

    def checked(**answer):
        return check(answer, kinds, things)
    assert checked(kind="give me everything").kind == checked(nonsense=3).kind == "unclear"
    assert checked(kind="things", add=["something", "", None, 5]).kind == "unclear"
    edit = checked(kind="edit", add=["a kettle", "more things", "5000 rupees"], remove=["the study table", "piano"])
    assert (edit.add, edit.remove, edit.money) == (["kettle"], ["study table"], ["5000 rupees"])
    assert checked(kind="edit").kind == "change"
    assert checked(kind="pick", add=["the fan"]).things == ["fan"] and checked(kind="pick", add=["piano"]).kind == "unclear"


def test_ai_helps_when_the_rules_are_unsure():
    call = Conversation(gemini((0, {"kind": "b"})), seed=0)
    for said in ["fridge, sofa, lamp and a rug", "yes", "the fridge"]:
        call.reply(said)
    q = call.question
    reply = call.reply("my back really hurts these days")
    assert call.previous == q and call.heard.by_ai
    assert reply.startswith(f"So, {call._the(q.b)}.")  # says it back, so they can catch a mistake


def test_call_survives_an_ai_outage():
    call = Conversation(gemini((0, 500)), seed=2)
    for said in ["bike, rug, oven and fan", "yes", "the oven"]:
        call.reply(said)
    while call.stage != "wrap":
        call.reply("whatever you say" if call.asked == 1 else "the first one")
    assert call.split


def test_slow_reply_gets_a_filler(line, monkeypatch):
    monkeypatch.setattr(server, "SLOW", 0.05)
    think = server.Line.think
    monkeypatch.setattr(server.Line, "think", lambda *args: time.sleep(0.2) or think(*args))
    assert line.hears("fridge, sofa and lamp") == "One second."
    assert "Right?" in line.says()


def test_expected_words_are_few_enough():
    assert 20 <= len(EXPECT) == len(set(EXPECT)) <= 50
