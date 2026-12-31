"""Connects a real phone call to the conversation, through Twilio.

  1. Someone rings the number, or calls from the website. Twilio asks /voice what to do.
  2. We tell it to open a live line to /live using Conversation Relay.
  3. Twilio turns speech into text, we reply with text, Twilio speaks it.

For a group (see group.py), group_call.py asks /start, and we ring everyone ourselves.
The website itself is in website.py.

Run:  python3 server.py      (or host it, see README.md)
"""
import asyncio
import os
import re
import secrets
import time
import traceback
from collections import Counter
from datetime import date

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.gzip import GZipMiddleware
from twilio.base.exceptions import TwilioRestException
from twilio.request_validator import RequestValidator
from twilio.rest import Client
from twilio.twiml.voice_response import Connect, VoiceResponse

import website
from ai import from_settings
from conversation import Conversation
from group import Group, GroupCall, read_people
from words import EXPECT

load_dotenv()
# Our address. When we're hosted on Railway, it tells us. On a laptop it's in .env.
HOST = (os.getenv("RAILWAY_PUBLIC_DOMAIN") or os.getenv("PUBLIC_HOST", "")).removeprefix("https://").strip("/")
AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
CALLS_PER_DAY = int(os.getenv("CALLS_PER_DAY", "40"))   # protects your balance
CALLS_EACH = int(os.getenv("CALLS_EACH", "8"))          # from one number in a day, so nobody can use up the line
MOST_SECONDS = int(os.getenv("MOST_SECONDS", "450"))    # longest call: seven and a half minutes
VOICE = os.getenv("VOICE", "UgBBYS2sOqTuMpoF3BR0-v4")    # the "-v4" part is the more natural model
SHOW_WORDS = os.getenv("SHOW_WORDS") == "1"             # print what was heard, for testing only

app = FastAPI()
app.add_middleware(GZipMiddleware)  # a quicker page on slow phones
app.include_router(website.router)
app.mount("/site", website.Files(directory=website.SITE))
ai = from_settings()

# How long a pause must be before we decide the caller has finished, in milliseconds.
# People stop to think while listing things, so we wait longer there. They also start
# while we're still talking, so we ask to hear about that too.
LISTING = {"turnMinSilence": 1800, "speechTimeout": 4000, "reportInputDuringAgentSpeech": "any"}
ANSWERING = {"turnMinSilence": 700, "speechTimeout": 2200, "reportInputDuringAgentSpeech": "dtmf"}

# All in seconds.
QUIET = float(os.getenv("QUIET_SECONDS", "12"))  # silence before we ask if they're still there
SOON = 8        # after a quick question we ask again sooner: short answers sometimes get lost on the line
PAUSING = 15    # extra silence when they've asked us to wait
AFTER_BYE = 2   # how long we stay on the line after the goodbye
TOO_SOON = 1.2  # words this soon after our reply can't be an answer to it: they're finishing their sentence
SLOW = 1.5      # if a reply takes longer than this, say "one second"

# Group calls, also in seconds.
RETRY = float(os.getenv("RETRY_SECONDS", "60"))    # before ringing someone again who didn't answer
LATER = float(os.getenv("LATER_SECONDS", "600"))   # when they asked us to call back later
BREATHER = 4        # between two calls to the same phone
LONGEST_CALL = 600  # after this we stop waiting to hear that a call is over

# The recogniser expects American English unless we tell it where the caller is.
# A phone number shows that, and so does the time zone of a browser.
ACCENTS = {"+91": "en-IN", "+44": "en-GB", "+61": "en-AU", "+64": "en-NZ",
           "Asia/Calcutta": "en-IN", "Asia/Kolkata": "en-IN", "Europe/London": "en-GB", "Australia/": "en-AU",
           "Pacific/Auckland": "en-NZ"}

# Things people say in these calls. The recogniser listens out for them, and for the names of their things.
SAYINGS = ["can't take", "why is it fair"]

passes = {}  # one-time passes, so only calls we answered can open the live line
today = {"date": None, "calls": 0, "callers": Counter()}
rings = {}   # the group calls that are ringing or talking now
running = {"group": None}  # the group we're ringing now. One at a time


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


def took(heard, choices):
    """Which of the choices their words meant, so the page can mark it. None if it was something else."""
    word = {"a": "one", "b": "two", "why": "why is it fair", "done": "no, that's all"}.get(heard.kind, heard.kind)
    if heard.kind == "pick" and heard.things:
        word = heard.things[0]
    return choices.index(word) if word in choices else None


def left_to_say(text, spoken):
    """What we hadn't said yet when we were cut off, from the start of that sentence."""
    ends = [stop.end() for stop in re.finditer(r"[.?!] ", text) if stop.end() <= len(spoken or "") + 1]
    return text[ends[-1]:] if ends else text


# ---------------------------------------------------------------- answering a call

def missing():
    """The settings we can't work without. Only their names, never what's in them."""
    return ([] if HOST else ["PUBLIC_HOST"]) + [
        name for name in ("TWILIO_AUTH_TOKEN", "TWILIO_ACCOUNT_SID", "TWILIO_NUMBER") if not os.getenv(name, "").strip()]


@app.get("/health")
def health():
    return {"fair_call": "not ready", "missing": missing()} if missing() else {"fair_call": "running"}


async def signed(request):
    """True if this came from someone who knows our Twilio token: Twilio itself, or group_call.py."""
    query = f"?{request.url.query}" if request.url.query else ""
    return bool(AUTH_TOKEN) and RequestValidator(AUTH_TOKEN).validate(
        f"https://{HOST}{request.url.path}{query}", dict(await request.form()),
        request.headers.get("X-Twilio-Signature", ""))


def busy(caller):
    """True if we've had enough calls today, or enough from this caller."""
    if today["date"] != date.today():
        today.update(date=date.today(), calls=0, callers=Counter())
    return today["calls"] >= CALLS_PER_DAY or today["callers"][caller] >= CALLS_EACH


website.router.busy = busy


@app.post("/voice")
async def voice(request: Request):
    if not await signed(request):
        return Response("Not from Twilio", status_code=403)

    answer, form = VoiceResponse(), await request.form()
    caller = None if str(form.get("Direction")).startswith("outbound") else form.get("From")  # None if we rang them
    if busy(caller):
        answer.say("Fair Call has had a busy day. Please try again tomorrow.")
        return Response(str(answer), media_type="application/xml")

    # A call from the website brings the key of its own screen. call_me.py can ask for one too.
    watch = request.query_params.get("watch")
    if watch and watch not in website.screens:
        website.open_screen(watch)
    screen = website.screens.get(watch or form.get("key"))
    if str(caller).startswith("client:"):
        if not screen or screen.used:
            answer.say("Please reload the page, and try again.")
            return Response(str(answer), media_type="application/xml")
        screen.used = True
    today["calls"] += 1
    if caller:
        today["callers"][caller] += 1

    now = time.monotonic()
    for old in [ticket for ticket, visit in passes.items() if now - visit["made"] > 60]:
        del passes[old]
    ticket = secrets.token_urlsafe(24)
    passes[ticket] = {"made": now, "ring": request.query_params.get("ring"), "screen": screen, "zone": form.get("zone")}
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
        visit = passes.pop(ticket, None)
        if setup.get("type") != "setup" or visit is None:
            return await socket.close(1008)
        ring = rings.get(visit["ring"])
        if visit["ring"] and not ring:
            return await socket.close(1008)
        call = ring.pick_up() if ring else Conversation(ai)
        screen = ring.screen if ring else visit["screen"]
        line = Line(socket, setup, call, screen, visit["zone"])
        try:
            await asyncio.wait_for(line.run(), MOST_SECONDS)
        except asyncio.TimeoutError:
            await line.speak("I'm sorry, we've run out of time for this call. Please ring again.")
            await asyncio.sleep(5)
        finally:
            line.close()
        await line.send(type="end")
    except (WebSocketDisconnect, RuntimeError):
        pass  # the caller hung up


# ---------------------------------------------------------------- ringing a group

class Ring:
    """One call we make to one person of a group."""

    def __init__(self, group, person, screen=None):
        self.group, self.person, self.screen, self.call = group, person, screen, None
        self.over = asyncio.Event()

    def pick_up(self):
        self.call = GroupCall(self.group, self.person.name, ai)
        self.show("on the phone")
        return self.call

    def show(self, state):
        if self.screen:
            self.screen.person(self.person.name, state)


@app.post("/start")
async def start(request: Request):
    """group_call.py asks us to ring the group in your .env. Nobody without your Twilio token can."""
    if not await signed(request):
        return Response("Not allowed", status_code=403)
    if running["group"] and not running["group"].done():
        return {"problem": "A group is already being called. Wait for it to finish, or restart the server."}
    form = await request.form()
    try:
        people = read_people(form.get("name", ""), form.get("number", ""), form.get("group", ""))
    except ValueError as error:
        return {"problem": str(error)}
    group, watch = Group(people), form.get("watch")
    group.shown, group.recorded = bool(watch), bool(form.get("record"))  # everyone is told
    screen = website.screens[website.open_screen(watch, [p.name for p in people])] if watch else None
    running["group"] = asyncio.create_task(ring_group(group, screen))
    return {"calling": [p.name for p in people], "demo": group.demo}


@app.post("/ended")
async def ended(request: Request):
    """Twilio tells us a call is over, or that nobody picked up."""
    if not await signed(request):
        return Response("Not from Twilio", status_code=403)
    ring = rings.get(request.query_params.get("ring"))
    if ring:
        print(f"{ring.person.name}'s call:", (await request.form()).get("CallStatus"))
        ring.over.set()
    return Response(status_code=204)


async def ring_group(group, screen=None):
    """Keep ringing whoever is next until everyone has heard the result."""
    try:
        while people := group.next_calls():
            # The same phone can't take two calls at once, so ring each number only once at a time.
            by_number = {p.number: p for p in reversed(people)}
            await asyncio.gather(*(ring_one(group, p, screen) for p in by_number.values()))
            await asyncio.sleep(BREATHER)
        print("\nThe group is done.\n" + group.report())
    except TwilioRestException as error:
        print(f"\nTwilio said no: {error.msg} (code {error.code}). I've stopped calling this group.")
    except Exception:
        traceback.print_exc()
        print("\nSomething broke, so I've stopped calling this group.")
    finally:
        if screen:
            screen.over()


async def ring_one(group, person, screen=None):
    if person.tries:
        await asyncio.sleep(LATER if person.later else RETRY)
    ring, key = Ring(group, person, screen), secrets.token_urlsafe(8)
    rings[key] = ring
    try:
        print(f"Ringing {person.name}")
        ring.show("ringing")
        await asyncio.to_thread(dial, person.number, key, group.recorded)
        await asyncio.wait_for(ring.over.wait(), LONGEST_CALL)
    except asyncio.TimeoutError:
        pass
    finally:
        del rings[key]
    group.finish(person.name, ring.call)
    ring.show("happy with it" if person.agreed else "wants to talk about it" if person.told else
              "has answered" if person.spoken else "didn't answer")


def dial(number, key, record):
    client = Client(os.getenv("TWILIO_ACCOUNT_SID"), AUTH_TOKEN)
    client.calls.create(to=number, from_=os.getenv("TWILIO_NUMBER"), url=f"https://{HOST}/voice?ring={key}",
                        status_callback=f"https://{HOST}/ended?ring={key}", timeout=30, time_limit=480, record=record)


# ---------------------------------------------------------------- one live call

class Line:
    """Carries words between Twilio and the conversation, and keeps the timing polite."""

    def __init__(self, socket, setup, call, screen=None, zone=None):
        self.socket, self.call, self.screen = socket, call, screen
        self.reads = bool(screen) and not screen.people  # they can see our questions, not only hear them
        self.inbox = asyncio.Queue()  # what Twilio tells us, and taps on the page
        self.picture = None           # what to draw on the screen
        them = "to" if str(setup.get("direction")).startswith("outbound") else "from"
        where = zone or str(setup.get(them) or "")
        self.accent = next((accent for place, accent in ACCENTS.items() if where.startswith(place)), None)
        self.patience, self.hints = LISTING, EXPECT
        self.text = ""        # what we said last
        self.replied = None   # when we last replied to them. None if we've only greeted or nudged them
        self.cut = None       # Twilio's message, if a sound has just cut us off
        self.cut_off = False  # they answered before hearing our last question
        self.began = None     # when they started the sentence they're in now
        self.latest = 0       # when we last heard a word of it
        self.talking = 0      # we're talking until about then
        self.nudges = self.noises = self.hellos = 0
        self.deadline = 0     # if nothing happens by then, it's our turn to do something
        self.reader = None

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
        if self.screen:
            self.screen.said(self.call.me, text, self.picture)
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
        if self.call.pausing:
            return QUIET + PAUSING
        return QUIET if self.nudges or self.call.stage in ("things", "wrap") else min(QUIET, SOON)

    async def run(self):
        # If Twilio doesn't accept one of these, it says so and the call carries on without it.
        if self.accent:
            await self.send(type="config", session={"transcriptionLanguage": self.accent}, language={
                "code": self.accent, "transcriptionProvider": "Deepgram", "speechModel": "nova-3-general",
                "hints": ",".join(EXPECT)})
        # On a bad line they can press 1 or 2 instead of speaking.
        early = (LISTING if self.call.stage == "things" else ANSWERING)["reportInputDuringAgentSpeech"]
        await self.send(type="config", session={"dtmfDetection": True, "reportInputDuringAgentSpeech": early})
        if self.screen:
            self.picture = self.draw()
            self.screen.press = lambda number: self.inbox.put_nowait({"type": "dtmf", "digit": number})
        self.reader = asyncio.create_task(self.read())
        await self.say(self.call.greeting)
        while True:
            try:
                message = await asyncio.wait_for(self.inbox.get(), max(0.05, self.deadline - time.monotonic()))
            except asyncio.TimeoutError:
                if self.call.done:
                    return  # we've said goodbye
                await self.silence()
                continue
            if message is None:
                raise WebSocketDisconnect
            await self.receive(message)

    async def read(self):
        """Everything Twilio sends, in order. None once the line is closed."""
        try:
            while True:
                self.inbox.put_nowait(await self.socket.receive_json())
        except (WebSocketDisconnect, RuntimeError, ValueError, KeyError):
            self.inbox.put_nowait(None)

    def close(self):
        if self.reader:
            self.reader.cancel()
        if self.screen:
            self.screen.press = None
            if not self.screen.people:  # for a group there are more calls to come
                self.screen.over()

    def draw(self):
        try:
            return self.screen.picture(self.call)
        except Exception:  # a drawing problem must never spoil the call
            traceback.print_exc()
            return None

    async def receive(self, message):
        kind, name = message.get("type"), message.get("name")
        if kind == "interrupt":  # a sound cut us off: Twilio has already stopped talking
            self.talking = 0
            if belongs(message.get("utteranceUntilInterrupt") or "", self.text):
                self.cut = self.cut or message
                self.wait(self.quiet())
        elif kind == "dtmf":
            key, choices = str(message.get("digit")), self.call.choices
            await self.answer(choices[int(key) - 1] if key.isdigit() and 0 < int(key) <= len(choices) else "repeat",
                              pressed=True)
        elif kind == "prompt":
            await self.listen(message.get("voicePrompt") or "", message.get("last", True))
        elif kind == "info" and name in ("agentSpeaking", "clientSpeaking"):
            # While either side is talking, never ask "are you still there?"
            talking = str(message.get("value")).lower() in ("on", "true", "start", "started")
            if name == "agentSpeaking":
                self.talking = time.monotonic() + speaking_time(self.text) + 3 if talking else 0
            if self.screen:
                self.screen.show("talking", who="us" if name == "agentSpeaking" else self.call.me, on=talking)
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
        if self.call.stage == "things" and now < self.talking and not self.call.lists(words, self.text):
            noise = True  # a "hello" or our own voice, not a list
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
                if self.screen:
                    self.screen.hearing(self.call.me, words)
            self.wait(AFTER_BYE + 1 if self.call.done else QUIET)

    async def answer(self, words, pressed=False):
        """Work out a reply to what they said, and say it."""
        cut = self.cut or {}
        if cut and self.replied is None and self.hellos < 2 and not pressed and self.call.only_hello(words) and (
                missed_question(self.text, cut.get("utteranceUntilInterrupt"))):
            if self.screen:
                self.screen.heard(self.call.me, words)
            return await self.pick_up(hello=True)
        # We hear about a sentence once it's over, so if we missed the start, work back from its length.
        began = self.began or time.monotonic() - 0.35 * len(words.split()) - self.patience["turnMinSilence"] / 1000
        clear = pressed or self.reads and self.call.fits(words)
        continued = not clear and self.replied is not None and (
            began - self.replied < TOO_SOON or cut.get("durationUntilInterruptMs", 9999) < 900)
        if not continued:
            self.cut_off = not clear and missed_question(self.text, cut.get("utteranceUntilInterrupt"))
        self.cut = self.began = None
        self.nudges = 0

        started = time.monotonic()
        if self.screen:
            self.screen.heard(self.call.me, words)
        thinking = asyncio.create_task(asyncio.to_thread(self.think, words, self.cut_off, continued))
        if not (await asyncio.wait({thinking}, timeout=SLOW))[0]:
            await self.speak("One second.", preemptible=False)
        text, heard = await thinking, self.call.heard
        if SHOW_WORDS:
            print("\nheard:", words, "(the rest of that sentence)" if continued else "")
            print("took it as:", heard and heard.kind if text else "just saying goodbye",
                  "(asked the AI)" if text and heard and heard.by_ai else "")
        print(f"replied in {time.monotonic() - started:.2f}s")
        if not text:
            return self.wait(self.quiet())  # they were only saying goodbye too

        hints = list(dict.fromkeys(self.call.things + SAYINGS + EXPECT))[:50]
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
        choices = self.call.choices
        try:
            text = self.call.reply(words, cut_off, continued)
        except Exception:  # whatever breaks, never leave the caller with silence
            traceback.print_exc()
            text = self.call.recover()
        if self.screen:
            self.picture = self.draw()
            if self.picture and self.call.heard:
                self.picture["took"] = took(self.call.heard, choices)
        return text

    async def pick_up(self, hello=False):
        """A noise or a "hello?" cut us off, not an answer. Carry on from that sentence."""
        text = left_to_say(self.text, self.cut.get("utteranceUntilInterrupt"))
        if hello:
            self.hellos += 1
            text = text if text == self.text else f"Hi! {text}"
        else:
            self.noises += 1
            if self.noises == 2:  # it's a noisy place, so stop letting sounds cut us off
                await self.send(type="config", session={"interruptible": "dtmf"})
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
            return await self.say("I can't hear anyone, so I'll hang up now. Take care.")
        lost = self.nudges == 1 and self.call.stage != "things"
        await self.say(("Sorry, I may have missed that. " if lost else "Are you still there? ") + self.call.current())


if __name__ == "__main__":
    if missing():
        print("Still to fill in, in .env or on your host:", ", ".join(missing()))
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
