"""Makes Fair Call ring your own phone. Start server.py and ngrok first."""
import os

import httpx
from dotenv import load_dotenv
from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client

NEEDED = ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_NUMBER", "MY_PHONE", "PUBLIC_HOST"]


def main():
    load_dotenv()
    settings = {name: os.getenv(name, "").strip() for name in NEEDED}
    missing = [name for name, value in settings.items() if not value]
    if missing:
        raise SystemExit("Fill these in .env first: " + ", ".join(missing))
    host = settings["PUBLIC_HOST"].removeprefix("https://").strip("/")

    # Check the server can be reached before spending money on a call.
    try:
        ready = httpx.get(f"https://{host}/", timeout=10).json() == {"fair_call": "running"}
    except (httpx.HTTPError, ValueError):
        ready = False
    if not ready:
        raise SystemExit("I can't reach your server. Are server.py and ngrok both running, "
                         "and is PUBLIC_HOST right?")

    client = Client(settings["TWILIO_ACCOUNT_SID"], settings["TWILIO_AUTH_TOKEN"])
    try:
        client.calls.create(to=settings["MY_PHONE"], from_=settings["TWILIO_NUMBER"],
                            url=f"https://{host}/voice", time_limit=480)
    except TwilioRestException as error:
        raise SystemExit(f"Twilio said no: {error.msg} (code {error.code})")
    print("Ringing your phone now. Pick up!")


if __name__ == "__main__":
    main()