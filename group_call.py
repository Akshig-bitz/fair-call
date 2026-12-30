"""Rings a real group: you first, then the others, then everyone gets the result.

Add these two lines to .env, and ask everyone first if they're happy to be called:

  MY_NAME=Asha
  GROUP=Riya:+919800000000, Kabir:+919900000000

Then run:  python3 group_call.py
Or, to show the calls on your screen as a demo:  python3 group_call.py watch
Then everyone's answers can be seen, so Fair Call says so at the start of every call.

The server at PUBLIC_HOST does the ringing. It only gets these names and numbers for this one group.
"""
import os
import secrets
import sys
import webbrowser

import httpx
from dotenv import load_dotenv
from twilio.request_validator import RequestValidator

NEEDED = ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_NUMBER", "MY_PHONE", "PUBLIC_HOST", "MY_NAME", "GROUP"]


def main():
    load_dotenv()
    settings = {name: os.getenv(name, "").strip() for name in NEEDED}
    missing = [name for name, value in settings.items() if not value]
    if missing:
        raise SystemExit("Fill these in .env first: " + ", ".join(missing))
    host = settings["PUBLIC_HOST"].removeprefix("https://").strip("/")
    url = f"https://{host}/start"
    form = {"name": settings["MY_NAME"], "number": settings["MY_PHONE"], "group": settings["GROUP"]}
    if "watch" in sys.argv[1:]:
        form["watch"] = secrets.token_urlsafe(16)
    signature = RequestValidator(settings["TWILIO_AUTH_TOKEN"]).compute_signature(url, form)
    try:
        answer = httpx.post(url, data=form, headers={"X-Twilio-Signature": signature}, timeout=15).json()
    except (httpx.HTTPError, ValueError):
        raise SystemExit("The server at PUBLIC_HOST didn't accept that. Is it running, and does it have the same "
                         "TWILIO_AUTH_TOKEN as your .env?")
    if "problem" in answer:
        raise SystemExit(answer["problem"])
    print("Calling", ", ".join(answer["calling"]) + ". Your phone rings first. The server's log shows how it goes.")
    if "watch" in form:
        print(f"Watch it here: https://{host}/#watch={form['watch']}")
        webbrowser.open(f"https://{host}/#watch={form['watch']}")


if __name__ == "__main__":
    main()
