"""Connects your Twilio number, and the website's call button, to your hosted server.

Put the server's address in .env as PUBLIC_HOST, then run:  python3 go_live.py
It checks everything first, and changes nothing in Twilio if the server isn't ready.
You can run it again at any time.
"""
import os

import httpx
import jwt
from dotenv import find_dotenv, load_dotenv, set_key
from twilio.base.exceptions import TwilioRestException
from twilio.request_validator import RequestValidator
from twilio.rest import Client

NEEDED = ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_NUMBER", "PUBLIC_HOST"]
FOR_THE_WEBSITE = ["TWILIO_API_KEY", "TWILIO_API_SECRET", "TWILIO_APP_SID"]
NAME = "Fair Call website"  # what the app and the key are called in Twilio


def check_server(host, token, number):
    """What's wrong with the server, or None if it would answer a call right now."""
    try:
        status = httpx.get(f"https://{host}/health", timeout=60).json()
    except (httpx.HTTPError, ValueError):
        return (f"I can't reach Fair Call at https://{host} yet. Is it deployed with the latest code, "
                "and is PUBLIC_HOST right?")
    if status.get("missing"):
        return "The server is up, but it still needs: " + ", ".join(status["missing"])
    # Knock the way Twilio does. It only works if the server has the same token and address as we do.
    url, form = f"https://{host}/voice", {"From": number, "Direction": "outbound-api"}
    signature = RequestValidator(token).compute_signature(url, form)
    answer = httpx.post(url, data=form, headers={"X-Twilio-Signature": signature}, timeout=30)
    if answer.status_code == 403:
        return "The server is up, but its TWILIO_AUTH_TOKEN isn't the same as the one in your .env."
    if f"wss://{host}/live" not in answer.text:
        return "The server is up, but it didn't answer the way it should. Look at its log."


def set_up_website(client, url):
    """An app in Twilio that sends browser calls to our server, and a key to make passes with.

    Returns the settings that weren't in .env yet, after saving them there.
    """
    found = client.applications.list(friendly_name=NAME, limit=1)
    if found:
        app = found[0].update(voice_url=url, voice_method="POST")
    else:
        app = client.applications.create(friendly_name=NAME, voice_url=url, voice_method="POST")
    new = {} if os.getenv("TWILIO_APP_SID") == app.sid else {"TWILIO_APP_SID": app.sid}
    if not os.getenv("TWILIO_API_KEY") or not os.getenv("TWILIO_API_SECRET"):
        key = client.new_keys.create(friendly_name=NAME)
        new |= {"TWILIO_API_KEY": key.sid, "TWILIO_API_SECRET": key.secret}
    for name, value in new.items():
        set_key(find_dotenv(usecwd=True) or ".env", name, value, quote_mode="never")
        os.environ[name] = value
    return new


def check_website(host):
    """What's wrong with calling from the website, or None if it works."""
    answer = httpx.post(f"https://{host}/token", timeout=30)
    if answer.status_code == 429:
        return None  # it's only had enough calls for today
    if answer.status_code != 200:
        return "missing"
    key, secret, app = (os.getenv(name) for name in FOR_THE_WEBSITE)
    try:
        made = jwt.decode(answer.json()["token"], secret, algorithms=["HS256"])
    except jwt.InvalidTokenError:
        return "different"
    same = made["iss"] == key and made["grants"]["voice"]["outgoing"]["application_sid"] == app
    return None if same else "different"


def main():
    load_dotenv()
    settings = {name: os.getenv(name, "").strip() for name in NEEDED}
    empty = [name for name, value in settings.items() if not value]
    if empty:
        raise SystemExit("Fill these in .env first: " + ", ".join(empty))
    sid, token, number, host = settings.values()
    host = host.removeprefix("https://").strip("/")
    if "ngrok" in host:
        raise SystemExit("PUBLIC_HOST in .env is still your laptop's address (ngrok). Put the hosted one there.")

    problem = check_server(host, token, number)
    if problem:
        raise SystemExit(problem)
    print("The server is ready.")

    client, url = Client(sid, token), f"https://{host}/voice"
    try:
        found = client.incoming_phone_numbers.list(phone_number=number, limit=1)
        if not found:
            raise SystemExit("TWILIO_NUMBER in .env isn't a number in this Twilio account.")
        # If the first try fails, Twilio tries once more before giving up on the caller.
        found[0].update(voice_url=url, voice_method="POST", voice_fallback_url=url, voice_fallback_method="POST")
        print(f"{number} now goes to {url}")
        new = set_up_website(client, url)
        account = client.api.accounts(sid).fetch()
        balance = client.api.accounts(sid).balance.fetch()
    except TwilioRestException as error:
        raise SystemExit(f"Twilio said no: {error.msg} (code {error.code})")
    print(f"Twilio balance: {balance.balance} {balance.currency}")
    if account.type == "Trial":
        print("Careful: this is a trial account, so only numbers you've verified can ring it. Upgrade before you share it.")

    if new:
        print("\nI've added this to your .env: " + ", ".join(new))
    problem = check_website(host)
    if problem:
        print(f"\nThe phone number works. The website can't make calls yet: your host's variables are {problem}.\n"
              "Copy these 3 lines from .env to your host, deploy, and run this again:\n  " + "\n  ".join(FOR_THE_WEBSITE))
    else:
        print(f"Done. Anyone can ring Fair Call, or talk to it at https://{host}")


if __name__ == "__main__":
    main()
