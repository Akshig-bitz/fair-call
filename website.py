"""The website: talk to Fair Call from a browser, and watch it work out a fair split.

  /            the page (its files are in site/)
  /token       a pass for one browser call, through Twilio's Voice SDK
  /watch/KEY   what's happening in that call right now. Only someone with the key can see it
  /example     a short call with answers written in advance, for people who only want to look
"""
import asyncio
import hashlib
import os
import secrets
import time
from functools import lru_cache
from html import escape
from pathlib import Path

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from twilio.jwt.access_token import AccessToken
from twilio.jwt.access_token.grants import VoiceGrant

from conversation import Conversation
from screen import Screen

SITE = Path(__file__).parent / "site"
KEEP = 30 * 60    # seconds we remember a screen
AT_ONCE = 200     # screens we keep at most, so nobody can fill up the memory

router = APIRouter()
screens = {}      # key -> Screen


def settings():
    """What browser calls need, on top of the phone settings. go_live.py makes these."""
    return [os.getenv(name, "").strip() for name in
            ("TWILIO_ACCOUNT_SID", "TWILIO_API_KEY", "TWILIO_API_SECRET", "TWILIO_APP_SID")]


def open_screen(key=None, people=()):
    now = time.monotonic()
    for old in [k for k, s in screens.items() if now - s.made > KEEP and not s.watchers]:
        del screens[old]
    if len(screens) >= AT_ONCE:
        del screens[min(screens, key=lambda k: screens[k].made)]
    key = key or secrets.token_urlsafe(16)
    screens[key] = Screen(people)
    return key


def caller_name(request):
    """The same visitor gets the same name all day, so the daily limit works. It isn't their address."""
    address = request.headers.get("x-real-ip") or (request.client.host if request.client else "")
    return "web_" + hashlib.sha256(f"{address} {os.getenv('TWILIO_AUTH_TOKEN')}".encode()).hexdigest()[:16]


# ---------------------------------------------------------------- the page

class Files(StaticFiles):
    """What's in site/. Browsers ask for a newer version each time, so nobody sees an old page."""

    def file_response(self, *args, **more):
        answer = super().file_response(*args, **more)
        answer.headers["Cache-Control"] = "no-cache"
        return answer


@router.get("/", response_class=HTMLResponse)
def page(request: Request):
    number, text = os.getenv("TWILIO_NUMBER", "").strip(), (SITE / "index.html").read_text()
    spaced = f"+1 {number[2:5]} {number[5:8]} {number[8:]}" if number.startswith("+1") and len(number) == 12 else number
    for name, value in {"number": number, "spaced number": spaced, "address": request.headers.get("host", ""),
                        "browser calls": "on" if all(settings()) else "off"}.items():
        text = text.replace("{{" + name + "}}", escape(value))
    return HTMLResponse(text, headers={"Cache-Control": "no-cache"})


@router.post("/token")
def token(request: Request):
    account, api_key, secret, app = settings()
    if not all((account, api_key, secret, app)):
        return JSONResponse({"problem": "Calls from the browser are switched off right now."}, status_code=503)
    name = caller_name(request)
    if router.busy(f"client:{name}"):
        return JSONResponse({"problem": "Fair Call has had a busy day. Please try again tomorrow."}, status_code=429)
    pass_ = AccessToken(account, api_key, secret, identity=name, ttl=900)
    pass_.add_grant(VoiceGrant(outgoing_application_sid=app, incoming_allow=False))
    return {"token": pass_.to_jwt(), "key": open_screen()}


# ---------------------------------------------------------------- watching a call

@router.websocket("/watch/{key}")
async def watch(socket: WebSocket, key: str):
    await socket.accept()
    screen = screens.get(key)
    if not screen:
        return await socket.close(4404)
    inbox = screen.join()

    async def show():
        try:
            while True:
                await socket.send_json(await inbox.get())
        except (WebSocketDisconnect, RuntimeError):
            pass  # they closed the page

    showing = asyncio.create_task(show())
    try:
        while True:  # taps on an answer
            news = await socket.receive_json()
            number = news.get("press") if isinstance(news, dict) else None
            if screen.press and isinstance(number, int):
                screen.press(number)
    except (WebSocketDisconnect, RuntimeError, ValueError, KeyError):
        pass  # they closed the page, or sent nonsense
    finally:
        screen.leave(inbox)
        showing.cancel()


# ---------------------------------------------------------------- the example on the front page

LIKES = {"fridge": 9, "desk": 5, "sofa": 6, "bicycle": 8, "kettle": 2, "lamp": 3}


@router.get("/example")
@lru_cache
def example():
    """The real program, with a caller whose answers follow from LIKES."""
    call, screen, steps = Conversation(None, seed=11), Screen(), []

    def answer():
        if call.stage != "question":
            return {"things": "Example.", "favourite": "The bicycle.", "wrap": "Why is it fair?"}[call.stage]
        q = call.question
        a, b = (sum(LIKES[t] for t in side) for side in (q.a, q.b))
        if q.offer:
            return "Keep mine." if a >= b else "Swap."
        return call._the(q.a if a >= b else q.b).capitalize() + "."

    while not steps or steps[-1]["now"]["stage"] != "wrap":
        words = answer()
        reply = call.reply(words)
        steps.append({"heard": words, "said": reply, "now": screen.picture(call)})
    return {"steps": steps}
