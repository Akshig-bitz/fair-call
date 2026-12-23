"""Connects a real phone call to the conversation, through Twilio.

  1. Someone rings the number. Twilio asks /voice what to do.
  2. We tell it to open a live line to /live using Conversation Relay.
  3. Twilio turns speech into text, we reply with text, Twilio speaks it.

Run:  python3 server.py
"""
import asyncio
import json
import os
import secrets
import time
from datetime import date

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from twilio.request_validator import RequestValidator
from twilio.twiml.voice_response import Connect, VoiceResponse

from ai import from_settings
from conversation import Conversation

load_dotenv()
HOST = os.getenv("PUBLIC_HOST", "").removeprefix("https://").strip("/")
AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
CALLS_PER_DAY = int(os.getenv("CALLS_PER_DAY", "40"))   # protects your balance
MOST_SECONDS = int(os.getenv("MOST_SECONDS", "480"))    # longest call: 8 minutes
QUIET_SECONDS = float(os.getenv("QUIET_SECONDS", "10"))  # silence before a nudge

app = FastAPI()
ai = from_settings()
passes = {}  # one-time passes, so only calls we answered can open the live line
today = {"date": None, "calls": 0}


def speaking_time(text):
    """Roughly how many seconds the voice needs to say this."""
    return len(text) / 14


@app.get("/")
def health():
    return {"fair_call": "running"}


@app.post("/voice")
async def voice(request: Request):
    form = dict(await request.form())
    signature = request.headers.get("X-Twilio-Signature", "")
    if not AUTH_TOKEN or not RequestValidator(AUTH_TOKEN).validate(f"https://{HOST}/voice", form, signature):
        return Response("Not from Twilio", status_code=403)

    answer = VoiceResponse()
    if today["date"] != date.today():
        today.update(date=date.today(), calls=0)
    if today["calls"] >= CALLS_PER_DAY:
        answer.say("Fair Call has had a busy day. Please try again tomorrow.")
        return Response(str(answer), media_type="application/xml")
    today["calls"] += 1

    now = time.monotonic()
    for old in [p for p, made in passes.items() if now - made > 60]:
        del passes[old]
    ticket = secrets.token_urlsafe(24)
    passes[ticket] = now
    connect = Connect()
    connect.conversation_relay(url=f"wss://{HOST}/live").parameter(name="ticket", value=ticket)
    answer.append(connect)
    return Response(str(answer), media_type="application/xml")


@app.websocket("/live")
async def live(socket: WebSocket):
    await socket.accept()
    try:
        await asyncio.wait_for(_call(socket), MOST_SECONDS)
    except asyncio.TimeoutError:
        try:
            await _say(socket, "I'm sorry, we've run out of time for this call. Please ring again.")
            await asyncio.sleep(5)
            await socket.send_json({"type": "end"})
        except (WebSocketDisconnect, RuntimeError):
            pass
    except (WebSocketDisconnect, RuntimeError):
        pass  # the caller hung up


async def _say(socket, text):
    await socket.send_json({"type": "text", "token": text, "last": True})


async def _call(socket):
    try:
        setup = await asyncio.wait_for(socket.receive_json(), 10)
    except (asyncio.TimeoutError, json.JSONDecodeError):
        return await socket.close(1008)
    ticket = (setup.get("customParameters") or {}).get("ticket")
    if setup.get("type") != "setup" or passes.pop(ticket, None) is None:
        return await socket.close(1008)

    call, nudges = Conversation(ai), 0
    await _say(socket, call.greeting)
    deadline = time.monotonic() + speaking_time(call.greeting) + QUIET_SECONDS
    while not call.done:
        try:
            message = await asyncio.wait_for(socket.receive_json(), max(0.1, deadline - time.monotonic()))
        except asyncio.TimeoutError:
            nudges += 1
            if nudges > 2:
                text = "I can't hear anyone, so I'll hang up now. Ring back any time."
                await _say(socket, text)
                await asyncio.sleep(speaking_time(text) + 1)
                return await socket.send_json({"type": "end"})
            text = "Are you still there? " + call.last
            await _say(socket, text)
            deadline = time.monotonic() + speaking_time(text) + QUIET_SECONDS
            continue

        kind = message.get("type")
        if kind == "interrupt":  # they spoke over us: Twilio has already stopped talking
            deadline = time.monotonic() + QUIET_SECONDS
        elif kind == "error":
            print("Twilio says:", message.get("description"))
        elif kind == "prompt" and message.get("last", True) and message.get("voicePrompt", "").strip():
            nudges, started = 0, time.monotonic()
            text = await asyncio.to_thread(call.reply, message["voicePrompt"])
            print(f"replied in {time.monotonic() - started:.2f}s")
            await _say(socket, text)
            deadline = time.monotonic() + speaking_time(text) + QUIET_SECONDS

    await asyncio.sleep(speaking_time(text) + 2)  # let the result finish before hanging up
    await socket.send_json({"type": "end"})


if __name__ == "__main__":
    if not HOST or not AUTH_TOKEN:
        raise SystemExit("Fill in PUBLIC_HOST and TWILIO_AUTH_TOKEN in your .env file first.")
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
