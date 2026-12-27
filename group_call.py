"""Rings a real group: you first, then the others, then everyone gets the result.

Add these two lines to .env, and ask everyone first if they're happy to be called:

  MY_NAME=Asha
  GROUP=Riya:+919800000000, Kabir:+919900000000

Start server.py and ngrok, then run:  python3 group_call.py
"""
import os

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
    url = f"https://{settings['PUBLIC_HOST'].removeprefix('https://').strip('/')}/start"
    signature = RequestValidator(settings["TWILIO_AUTH_TOKEN"]).compute_signature(url, {})
    try:
        answer = httpx.post(url, headers={"X-Twilio-Signature": signature}, timeout=15).json()
    except (httpx.HTTPError, ValueError):
        raise SystemExit("I can't reach your server. Are server.py and ngrok both running? "
                         "If you changed the token or host in .env, restart server.py.")
    if "problem" in answer:
        raise SystemExit(answer["problem"])
    print("Calling", ", ".join(answer["calling"]) + ". Your phone rings first. The server window shows how it goes.")


if __name__ == "__main__":
    main()
