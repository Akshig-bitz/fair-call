"""Whole calls, typed and through a pretend Twilio. Run:  python3 -m pytest -q"""
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from twilio.request_validator import RequestValidator

import server
from ai import Gemini
from conversation import HOUSEMATES, YOU, Conversation
from engine import Question
from simulate import truly_fair, worth


def finish(call, taste):
    """Answer as someone with this taste until the call ends."""
    said = f"the {max(call.things, key=taste.get)}"
    while not call.done:
        call.reply(said)
        q = call.question
        if q and not call.done:
            side = q.a if worth(taste, q.a) >= worth(taste, q.b) else q.b
            said = " and ".join(side)


@pytest.mark.parametrize("seed", range(12))
def test_own_things_end_in_a_fair_split(seed):
    call = Conversation(seed=seed)
    assert "the bike, the fan, the oven and the rug" in call.reply("a bike, the rug, an oven and our fan")
    call.reply("yes that's right")
    taste = dict(zip(call.things, [5 + seed, 9, 3 + seed % 4, 7]))
    finish(call, taste)
    assert truly_fair(call.split, {YOU: taste, **{h: call.tastes[h] for h in HOUSEMATES}})


def test_awkward_callers():
    call = Conversation(seed=1)
    assert "I need 3 to 9" in call.reply("umm hello")
    call.reply("cup, plate and pan")
    assert "once more" in call.reply("no that's wrong")
    call.reply("example")
    call.reply("the desk")
    for _ in range(60):
        call.reply("purple")  # never makes sense, but must still end politely
    assert call.done
    call = Conversation()
    assert "Nothing has been decided" in call.reply("goodbye")


def fake_gemini(handler):
    model = Gemini("key", "test")
    model.http = httpx.Client(transport=httpx.MockTransport(handler))
    return model


def says(value):
    return lambda request: httpx.Response(200, json={
        "candidates": [{"content": {"parts": [{"text": json.dumps(value)}]}}]})


def test_ai_answers_are_checked():
    q = Question(YOU, frozenset({"desk"}), frozenset({"sofa"}))
    assert fake_gemini(says({"meaning": "b"})).meaning("I nap a lot", q) == "b"
    assert fake_gemini(says({"meaning": "give me all"})).meaning("x", q) is None
    assert fake_gemini(says(["odd"])).meaning("x", q) is None
    assert fake_gemini(lambda r: httpx.Response(500)).meaning("x", q) is None
    assert fake_gemini(says({"things": ["fan", 3]})).things("x") == ["fan"]


def test_call_survives_ai_outage():
    call = Conversation(fake_gemini(lambda r: httpx.Response(500)), seed=2)
    call.reply("bike, rug, oven and fan")
    call.reply("yes")
    finish(call, dict(zip(call.things, [4, 3, 2, 1])))
    assert call.split


@pytest.fixture
def phone(monkeypatch):
    monkeypatch.setattr(server, "HOST", "example.test")
    monkeypatch.setattr(server, "AUTH_TOKEN", "secret")
    monkeypatch.setattr(server, "ai", None)
    monkeypatch.setattr(server, "speaking_time", lambda text: 0)
    server.today.update(date=None, calls=0)
    return TestClient(server.app)


def ring(phone):
    form = {"CallSid": "CA1", "From": "+100"}
    signature = RequestValidator("secret").compute_signature("https://example.test/voice", form)
    return phone.post("/voice", data=form, headers={"X-Twilio-Signature": signature})


def ticket(answer):
    return answer.text.split('value="')[1].split('"')[0]


def test_whole_phone_call(phone):
    answer = ring(phone)
    assert answer.status_code == 200 and 'url="wss://example.test/live"' in answer.text
    with phone.websocket_connect("/live") as line:
        line.send_json({"type": "setup", "customParameters": {"ticket": ticket(answer)}})
        assert "Fair Call" in line.receive_json()["token"]
        line.send_json({"type": "prompt", "voicePrompt": "example", "last": True})
        line.receive_json()
        line.send_json({"type": "interrupt", "utteranceUntilInterrupt": "First"})
        said = "the desk"
        while True:
            line.send_json({"type": "prompt", "voicePrompt": said, "last": True})
            heard = line.receive_json()["token"]
            if "prove is fair" in heard:
                break
            said = "the first one"
        assert line.receive_json() == {"type": "end"}


def test_strangers_are_kept_out(phone):
    assert phone.post("/voice", data={"From": "+1"}).status_code == 403
    with phone.websocket_connect("/live") as line:
        line.send_json({"type": "setup", "customParameters": {"ticket": "made up"}})
        with pytest.raises(WebSocketDisconnect):
            line.receive_json()


def test_daily_limit(phone, monkeypatch):
    monkeypatch.setattr(server, "CALLS_PER_DAY", 1)
    ring(phone)
    assert "busy day" in ring(phone).text


def test_silence_hangs_up(phone, monkeypatch):
    monkeypatch.setattr(server, "QUIET_SECONDS", 0.05)
    with phone.websocket_connect("/live") as line:
        line.send_json({"type": "setup", "customParameters": {"ticket": ticket(ring(phone))}})
        heard = [line.receive_json() for _ in range(5)]
    assert "still there" in heard[1]["token"] and heard[-1] == {"type": "end"}
