"""Connects a real phone call to the conversation, through Twilio.

  1. Someone rings the number. Twilio asks /voice what to do.
  2. We tell it to open a live line to /live using Conversation Relay.
  3. Twilio turns speech into text, we reply with text, Twilio speaks it.

Run:  python3 server.py
"""
import asyncio
import os
import re
import secrets
import time
import traceback
from datetime import date

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from twilio.request_validator import RequestValidator
from twilio.twiml.voice_response import Connect, VoiceResponse

from ai import from_settings
from conversation import Conversation
from words import EXPECT

load_dotenv()
HOST = os.getenv("PUBLIC_HOST", "").removeprefix("https://").strip("/")
AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
CALLS_PER_DAY = int(os.getenv("CALLS_PER_DAY", "40"))   # protects your balance
MOST_SECONDS = int(os.getenv("MOST_SECONDS", "450"))    # longest call: seven and a half minutes
VOICE = os.getenv("VOICE", "UgBBYS2sOqTuMpoF3BR0-v4")    # the "-v4" part is the more natural model
SHOW_WORDS = os.getenv("SHOW_WORDS") == "1"             # print what was heard, for testing only

app = FastAPI()
ai = from_settings()

# How long a pause must be before we decide the caller has finished, in milliseconds.
# People stop to think while listing things, so we wait longer there.
LISTING = {"turnMinSilence": 1800, "speechTimeout": 4000}
ANSWERING = {"turnMinSilence": 700, "speechTimeout": 2200}

# All in seconds.
QUIET = float(os.getenv("QUIET_SECONDS", "12"))  # silence before we ask if they're still there
PAUSING = 15    # extra silence when they've asked us to wait
AFTER_BYE = 2   # how long we stay on the line after the goodbye
TOO_SOON = 1.2  # words this soon after our reply can't be an answer to it: they're finishing their sentence
SLOW = 1.5      # if a reply takes longer than this, say "one second"

# The recogniser expects American English unless we tell it where the caller is.
ACCENTS = {"+91": "en-IN", "+44": "en-GB", "+61": "en-AU", "+64": "en-NZ"}

passes = {}  # one-time passes, so only calls we answered can open the live line
today = {"date": None, "calls": 0}


def speaking_time(text):
    """Roughly how many seconds the voice needs to say this."""
    return len(text) / 12


def only_noise(words):
    """True for sounds that aren't an answer, like "um" or "hmm"."""
    return not re.sub(r"\b(u+m+|u+h+|h+m+|m+|e+r+|a+h+|o+h+)\b|[^\w]", "", words.lower())


def our_echo(words, text):
    """True if the phone picked up our own voice, like "would you rather have the"."""
    heard, said = (" ".join(re.findall(r"[a-z0-9']+", t.lower())) for t in (words, text))
    return len(heard.split()) >= 5 and "you" in heard.split() and f" {heard} " in f" {said} "


def missed_question(text, spoken):
    """True if the caller spoke over us before hearing most of the question at the end."""
    if spoken is None:
        return False
    start = max(text.rfind(mark, 0, len(text) - 2) for mark in (". ", "? ", "! ")) + 1
    return len(spoken) < start + 0.7 * (len(text) - start)


def belongs(spoken, text):
    """True if these words are from this text, and not from something we said before it."""
    spoken, text = (re.sub(r"\W", "", t.lower()) for t in (spoken, text))
    return spoken[-12:] in text


def left_to_say(text, spoken):
    """What we hadn't said yet when we were cut off, from the start of that sentence."""
    ends = [stop.end() for stop in re.finditer(r"[.?!] ", text) if stop.end() <= len(spoken or "") + 1]
    return text[ends[-1]:] if ends else text


# ---------------------------------------------------------------- answering a call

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
    connect.conversation_relay(
        url=f"wss://{HOST}/live", tts_provider="ElevenLabs", voice=VOICE,
        hints=",".join(EXPECT),           # household words, so "a fan" isn't heard as "a fun"
        turn_detection=True, turn_min_silence=LISTING["turnMinSilence"], speech_timeout=LISTING["speechTimeout"],
        partial_prompts=True,             # tells us they're mid-sentence, so we don't talk over them
        interrupt_sensitivity="low",      # background noise shouldn't cut us off
        ignore_backchannel=True,          # nor should "yeah" or "uh-huh"
        events="speaker-events config-updated").parameter(name="ticket", value=ticket)
    answer.append(connect)
    return Response(str(answer), media_type="application/xml")


@app.websocket("/live")
async def live(socket: WebSocket):
    await socket.accept()
    try:
        setup = await asyncio.wait_for(socket.receive_json(), 10)
    except (asyncio.TimeoutError, ValueError, KeyError, WebSocketDisconnect):
        setup = {}
    ticket = (setup.get("customParameters") or {}).get("ticket")
    try:
        if setup.get("type") != "setup" or passes.pop(ticket, None) is None:
            return await socket.close(1008)
        line = Line(socket, setup)
        try:
            await asyncio.wait_for(line.run(), MOST_SECONDS)
        except asyncio.TimeoutError:
            await line.speak("I'm sorry, we've run out of time for this call. Please ring again.")
            await asyncio.sleep(5)
        await line.send(type="end")
    except (WebSocketDisconnect, RuntimeError):
        pass  # the caller hung up


# ---------------------------------------------------------------- one live call

class Line:
    """Carries words between Twilio and the conversation, and keeps the timing polite."""

    def __init__(self, socket, setup):
        self.socket, self.call = socket, Conversation(ai)
        them = "to" if str(setup.get("direction")).startswith("outbound") else "from"
        number = str(setup.get(them) or "")
        self.accent = next((accent for code, accent in ACCENTS.items() if number.startswith(code)), None)
        self.patience, self.hints = LISTING, EXPECT
        self.text = ""        # what we said last
        self.replied = None   # when we last replied to them. None if we've only greeted or nudged them
        self.cut = None       # Twilio's message, if a sound has just cut us off
        self.cut_off = False  # they answered before hearing our last question
        self.began = None     # when they started the sentence they're in now
        self.latest = 0       # when we last heard a word of it
        self.nudges = self.noises = 0
        self.deadline = 0     # if nothing happens by then, it's our turn to do something

    async def send(self, **message):
        await self.socket.send_json(message)

    async def speak(self, text, **options):
        # preemptible: if they finish their sentence and we need a better reply, it replaces this one
        await self.send(type="text", token=text, last=True, **({"preemptible": True} | options))

    async def say(self, text):
        """Speak, and remember what we said."""
        await self.speak(text)
        self.text = text
        self.wait(speaking_time(text) + self.quiet())
        if SHOW_WORDS:
            print("said:", text)

    def wait(self, seconds):
        self.deadline = time.monotonic() + seconds

    def quiet(self):
        """How long we're happy to hear nothing."""
        if self.call.done:
            return AFTER_BYE
        if self.cut:  # long enough for Twilio to send their words, if there were any
            return self.patience["speechTimeout"] / 1000 + 1
        return QUIET + (PAUSING if self.call.pausing else 0)

    async def run(self):
        # If Twilio doesn't accept one of these, it says so and the call carries on without it.
        if self.accent:
            await self.send(type="config", session={"transcriptionLanguage": self.accent}, language={
                "code": self.accent, "transcriptionProvider": "Deepgram", "speechModel": "nova-3-general",
                "hints": ",".join(EXPECT)})
        # On a bad line they can press 1 or 2 instead of speaking.
        await self.send(type="config", session={"dtmfDetection": True, "reportInputDuringAgentSpeech": "dtmf"})
        await self.say(self.call.greeting)
        while True:
            try:
                message = await asyncio.wait_for(self.socket.receive_json(),
                                                 max(0.05, self.deadline - time.monotonic()))
            except asyncio.TimeoutError:
                if self.call.done:
                    return  # we've said goodbye
                await self.silence()
                continue
            await self.receive(message)

    async def receive(self, message):
        kind, name = message.get("type"), message.get("name")
        if kind == "interrupt":  # a sound cut us off: Twilio has already stopped talking
            if belongs(message.get("utteranceUntilInterrupt") or "", self.text):
                self.cut = self.cut or message
                self.wait(self.quiet())
        elif kind == "dtmf":
            keys = {"1": "one", "2": "two"} if self.call.stage == "question" else {"1": "yes", "2": "no"}
            await self.answer(keys.get(str(message.get("digit")), "repeat"), pressed=True)
        elif kind == "prompt":
            await self.listen(message.get("voicePrompt") or "", message.get("last", True))
        elif kind == "info" and name in ("agentSpeaking", "clientSpeaking"):
            # While either side is talking, never ask "are you still there?"
            talking = str(message.get("value")).lower() in ("on", "true", "start", "started")
            if not (talking and self.call.done):
                self.wait(speaking_time(self.text) + 30 if talking else self.quiet())
        elif kind == "info" and name == "configUpdated":
            language = ((message.get("value") or {}).get("session") or {}).get("transcriptionLanguage")
            if language:
                print("Listening for", language)
        elif kind == "error":
            print("Twilio says:", message.get("description"))

    async def listen(self, words, finished):
        """They're talking, or have just finished."""
        now = time.monotonic()
        noise = only_noise(words) or our_echo(words, self.text)
        if finished and noise:
            self.began = None
            self.wait(self.quiet())
        elif finished:
            await self.answer(words)
        else:
            if not noise:
                if self.began is None or now - self.latest > 2.5:
                    self.began = now
                self.latest, self.nudges = now, 0
            self.wait(AFTER_BYE + 1 if self.call.done else QUIET)

    async def answer(self, words, pressed=False):
        """Work out a reply to what they said, and say it."""
        cut = self.cut or {}
        # We hear about a sentence once it's over, so if we missed the start, work back from its length.
        began = self.began or time.monotonic() - 0.35 * len(words.split()) - self.patience["turnMinSilence"] / 1000
        continued = not pressed and self.replied is not None and (
            began - self.replied < TOO_SOON or cut.get("durationUntilInterruptMs", 9999) < 900)
        if not continued:
            self.cut_off = not pressed and missed_question(self.text, cut.get("utteranceUntilInterrupt"))
        self.cut = self.began = None
        self.nudges = 0

        started = time.monotonic()
        thinking = asyncio.create_task(asyncio.to_thread(self.think, words, self.cut_off, continued))
        if not (await asyncio.wait({thinking}, timeout=SLOW))[0]:
            await self.speak("One second.", preemptible=False)
        text, heard = await thinking, self.call.heard
        if SHOW_WORDS:
            print("\nheard:", words, "(the rest of that sentence)" if continued else "")
            print("took it as:", heard and heard.kind, "(asked the AI)" if heard and heard.by_ai else "")
        print(f"replied in {time.monotonic() - started:.2f}s")
        if not text:
            return self.wait(self.quiet())  # they were only saying goodbye too

        hints = list(dict.fromkeys(self.call.things + EXPECT))[:50]
        if hints != self.hints:  # tell the speech recogniser which words to expect
            self.hints = hints
            await self.send(type="hints", hints=",".join(hints))
        patience = LISTING if self.call.stage == "things" else ANSWERING
        if patience is not self.patience:
            self.patience = patience
            await self.send(type="config", session=patience)
        if continued and not cut and text == self.text:
            return self.wait(speaking_time(text) + self.quiet())  # nothing new, and we're still saying it
        await self.say(text)
        self.replied = time.monotonic()

    def think(self, words, cut_off, continued):
        try:
            return self.call.reply(words, cut_off, continued)
        except Exception:  # whatever breaks, never leave the caller with silence
            traceback.print_exc()
            return self.call.recover()

    async def pick_up(self):
        """A noise cut us off, not the caller. Carry on from that sentence."""
        self.noises += 1
        if self.noises == 2:  # it's a noisy place, so stop letting sounds cut us off
            await self.send(type="config", session={"interruptible": "dtmf"})
        text = left_to_say(self.text, self.cut.get("utteranceUntilInterrupt"))
        self.cut = self.began = self.replied = None
        await self.say(text)

    async def silence(self):
        """Nobody has said anything for a while."""
        if self.cut:
            return await self.pick_up()
        self.nudges += 1
        self.began = self.replied = None
        if self.call.stage == "wrap" and not self.call.waiting:
            self.call.done = True
            return await self.say("Okay. Thanks for calling Fair Call. Goodbye!")
        if self.nudges > 2:
            self.call.done = True
            return await self.say("I can't hear anyone, so I'll hang up now. Ring back any time.")
        await self.say("Are you still there? " + self.call.current())


if __name__ == "__main__":
    if not HOST or not AUTH_TOKEN:
        raise SystemExit("Fill in PUBLIC_HOST and TWILIO_AUTH_TOKEN in your .env file first.")
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
