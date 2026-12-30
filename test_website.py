"""The website: calling from a browser, and watching a call.

Run:  python3 -m pytest -q
"""
import json

import jwt
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from twilio.request_validator import RequestValidator

import go_live
import server
import website
from conversation import EXAMPLE, Conversation
from group import Group, GroupCall, Person
from screen import Screen
from test_phone import Twilio, ticket

SECRET = "s" * 40


@pytest.fixture
def web(monkeypatch):
    """The website, switched on, with a pretend Twilio. One event loop for everything, like the real server."""
    for name, value in {"HOST": "example.test", "AUTH_TOKEN": "secret", "ai": None, "AFTER_BYE": 0.1,
                        "speaking_time": lambda text: 0, "TOO_SOON": -1000}.items():
        monkeypatch.setattr(server, name, value)
    for name, value in {"TWILIO_ACCOUNT_SID": "AC1", "TWILIO_API_KEY": "SK1", "TWILIO_API_SECRET": SECRET,
                        "TWILIO_APP_SID": "AP1", "TWILIO_NUMBER": "+13185550100"}.items():
        monkeypatch.setenv(name, value)
    server.today.update(date=None, calls=0)
    website.screens.clear()
    with TestClient(server.app) as client:
        yield client


def ring(web, **form):
    """Twilio tells us that someone is calling."""
    form = {"CallSid": "CA1", "From": "client:web_1", "Direction": "inbound"} | form
    signature = RequestValidator("secret").compute_signature("https://example.test/voice", form)
    return web.post("/voice", data=form, headers={"X-Twilio-Signature": signature})


def until(watcher, kind):
    while (news := watcher.receive_json())["type"] != kind:
        pass
    return news


# ---------------------------------------------------------------- the page

def test_the_page(web, monkeypatch):
    page = web.get("/").text
    assert "+1 318 555 0100" in page and 'href="tel:+13185550100"' in page and 'data-calls="on"' in page
    assert "{{" not in page
    assert "https://testserver/site/preview.jpg" in page
    for file in ("style.css", "app.js", "quilt.js", "twilio.min.js", "icon.svg", "preview.jpg", "fonts/handjet.woff2"):
        assert web.get("/site/" + file).headers["Cache-Control"] == "no-cache"
    monkeypatch.setenv("TWILIO_API_SECRET", "")
    assert 'data-calls="off"' in web.get("/").text
    assert web.post("/token").status_code == 503


def test_a_pass_for_one_call(web, monkeypatch):
    answer = web.post("/token").json()
    made = jwt.decode(answer["token"], SECRET, algorithms=["HS256"])
    assert made["grants"]["voice"] == {"outgoing": {"application_sid": "AP1"}}  # it can only call us
    assert answer["key"] in website.screens
    name = made["grants"]["identity"]
    again = jwt.decode(web.post("/token").json()["token"], SECRET, algorithms=["HS256"])
    assert again["grants"]["identity"] == name and "testclient" not in name  # the same visitor, but not their address
    server.today["callers"][f"client:{name}"] = server.CALLS_EACH
    assert web.post("/token").status_code == 429


def test_one_pass_is_one_call(web):
    key = web.post("/token").json()["key"]
    assert "<ConversationRelay" in ring(web, key=key).text
    assert "reload the page" in ring(web, key=key).text
    assert "reload the page" in ring(web, key="made up").text
    assert "reload the page" in ring(web).text


# ---------------------------------------------------------------- a whole call from the browser

def test_a_call_from_the_browser(web):
    key = web.post("/token").json()["key"]
    with web.websocket_connect(f"/watch/{key}") as watcher:
        assert until(watcher, "all")["words"] == []
        with web.websocket_connect("/live") as socket:
            twilio = Twilio(socket, customParameters=ticket(ring(web, key=key, zone="Asia/Calcutta")), **{"from": "client:web_1"})
            twilio.says()
            assert any(s.get("session", {}).get("transcriptionLanguage") == "en-IN" for s in twilio.settings)
            now = until(watcher, "said")["now"]
            assert now["choices"] == ["example"] and now["things"] == []

            watcher.send_json({"press": 1})  # they tap "Use an example"
            assert "most hate to lose" in twilio.says()
            now = until(watcher, "said")["now"]
            assert now["things"] == now["choices"] == EXAMPLE and len(now["patches"]) == 3 ** 6
            assert now["took"] == 0 and 0 < now["possible"] < 729

            twilio.send("prompt", voicePrompt="the", last=False)
            assert until(watcher, "hearing")["words"] == "the"
            twilio.hears("the sofa")
            assert until(watcher, "heard")["words"] == "the sofa"
            said = until(watcher, "said")
            assert said["now"]["took"] == EXAMPLE.index("sofa") and said["now"]["ask"] in ("pick", "swap")

            watcher.send_json({"press": 99})  # nonsense only makes us ask again
            assert "which you'd rather" in twilio.says() or "Imagine" in twilio.says()
            while not said["now"]["split"]:
                watcher.send_json({"press": 1})
                twilio.says()
                said = until(watcher, "said")
            now = said["now"]
            assert now["patches"][now["place"]] == "9" and sorted(sum(now["split"].values(), [])) == sorted(EXAMPLE)
            assert {c["other"] for c in now["checks"]} == {name for name in ("Riya", "Kabir") if now["split"][name]}
            assert "Goodbye" in twilio.hears("no thank you")
        until(watcher, "over")
    assert not website.screens[key].words and not website.screens[key].now  # we forget it all
    with web.websocket_connect(f"/watch/{key}") as late:  # their connection dropped at the end
        assert until(late, "over")


def test_strangers_cannot_watch(web):
    with web.websocket_connect("/watch/guess") as watcher:
        with pytest.raises(WebSocketDisconnect):
            watcher.receive_json()


def test_a_drawing_problem_never_spoils_the_call(web, monkeypatch):
    monkeypatch.setattr(Screen, "picture", lambda *_: 1 / 0)
    key = web.post("/token").json()["key"]
    with web.websocket_connect("/live") as socket:
        twilio = Twilio(socket, customParameters=ticket(ring(web, key=key)))
        assert "Fair Call" in twilio.says()
        assert "most hate to lose" in twilio.hears("example")


def test_people_can_answer_before_we_finish_asking(web, monkeypatch):
    """On the website they read the question, so a quick answer isn't the end of their last sentence."""
    monkeypatch.setattr(server, "TOO_SOON", 1000)
    key = web.post("/token").json()["key"]
    with web.websocket_connect("/live") as socket:
        twilio = Twilio(socket, customParameters=ticket(ring(web, key=key)))
        twilio.says()
        assert "Right?" in twilio.hears("a fridge, a sofa and a lamp")
        assert "most hate to lose" in twilio.hears("yes")
        assert "The sofa, okay" in twilio.hears("the sofa")


# ---------------------------------------------------------------- the picture

def test_ruled_out_patches_stay_out():
    call, screen = Conversation(seed=5), Screen()
    call.reply("example")
    before = screen.picture(call)
    call.reply("the lamp")
    while call.stage == "question":
        after = screen.picture(call)
        json.dumps(after)
        assert all(b != "0" or a == "0" for a, b in zip(after["patches"], before["patches"]))
        assert after["possible"] == sum(p != "0" for p in after["patches"])
        before = after
        call.reply("the first one")
    assert screen.picture(call)["possible"] <= before["possible"] + 1
    call.reply("go back")  # taking an answer back can only open things up again
    assert screen.picture(call)["possible"] >= 1


def test_the_quilt_leaves_out_what_someone_cannot_take():
    call, screen = Conversation(seed=5), Screen()
    call.reply("example")
    call.reply("I can't take the fridge")
    patches = screen.picture(call)["patches"]
    assert set(patches[:3 ** 5]) == {"0"}  # the first third gives You the fridge


def test_the_example():
    steps = website.example()["steps"]
    assert steps[-1]["now"]["split"] and len(steps) >= 5
    assert [s["now"]["possible"] for s in steps] == sorted((s["now"]["possible"] for s in steps), reverse=True)
    json.dumps(steps)


# ---------------------------------------------------------------- a group on a screen

def test_everyone_is_told_when_a_call_is_on_a_screen():
    group = Group([Person("Asha"), Person("Riya")])
    group.things = ["fridge", "sofa", "lamp"]
    assert "screen" not in GroupCall(group, "Riya").greeting
    assert "won't tell the others" in GroupCall(group, "Riya").reply("yes")
    group.shown = True
    call = GroupCall(group, "Riya")
    assert "shown on a screen" in call.greeting
    assert "won't tell the others" not in call.reply("yes")
    assert "shown on a screen" in call.reply("is this private?")
    group.recorded = True  # only when we ask for it, to make a video
    call = GroupCall(group, "Riya")
    assert "our call is recorded and shown on a screen. Is this Riya?" in call.greeting
    assert "keep a recording" not in call.reply("are you recording this?")


# ---------------------------------------------------------------- going live

class Account:
    """A pretend Twilio account with apps and keys."""

    def __init__(self):
        self.apps, self.keys = [], 0
        self.applications = self.new_keys = self

    def list(self, friendly_name, limit):
        return self.apps

    def create(self, friendly_name, voice_url=None, voice_method=None):
        if voice_url:
            self.apps.append(self)
            self.sid, self.voice_url = "AP1", voice_url
            return self
        self.keys += 1
        return type("Key", (), {"sid": "SK1", "secret": SECRET})

    def update(self, voice_url, voice_method):
        self.voice_url = voice_url
        return self


def test_setting_up_browser_calls(web, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("MY_NAME=Asha\nTWILIO_APP_SID=\n")
    monkeypatch.setattr(go_live.httpx, "post", lambda url, timeout: web.post(url.removeprefix("https://example.test")))
    for name in go_live.FOR_THE_WEBSITE:
        monkeypatch.setenv(name, "")
    account = Account()
    assert go_live.check_website("example.test") == "missing"
    assert set(go_live.set_up_website(account, "https://example.test/voice")) == set(go_live.FOR_THE_WEBSITE)
    assert (tmp_path / ".env").read_text().splitlines() == [
        "MY_NAME=Asha", "TWILIO_APP_SID=AP1", "TWILIO_API_KEY=SK1", f"TWILIO_API_SECRET={SECRET}"]
    assert go_live.check_website("example.test") is None
    assert go_live.set_up_website(account, "https://new.test/voice") == {} and account.keys == 1
    assert account.voice_url == "https://new.test/voice"
    monkeypatch.setattr(website, "settings", lambda: ["AC1", "SK1", "another secret" * 4, "AP1"])
    assert go_live.check_website("example.test") == "different"
