"""Points your Twilio number at your hosted server, so anyone can ring Fair Call.

Put the server's address in .env as PUBLIC_HOST, then run:  python3 go_live.py
It checks everything first, and changes nothing if something is wrong.
"""
import os

import httpx
from dotenv import load_dotenv
from twilio.base.exceptions import TwilioRestException
from twilio.request_validator import RequestValidator
from twilio.rest import Client

NEEDED = ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_NUMBER", "PUBLIC_HOST"]


def check_server(host, token, number):
    """What's wrong with the server, or None if it would answer a call right now."""
    try:
        status = httpx.get(f"https://{host}/", timeout=60).json()
    except (httpx.HTTPError, ValueError):
        return f"I can't reach Fair Call at https://{host} yet. Is it deployed, and is PUBLIC_HOST right?"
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
        account = client.api.accounts(sid).fetch()
        balance = client.api.accounts(sid).balance.fetch()
    except TwilioRestException as error:
        raise SystemExit(f"Twilio said no: {error.msg} (code {error.code})")
    print(f"Twilio balance: {balance.balance} {balance.currency}")
    if account.type == "Trial":
        print("Careful: this is a trial account, so only numbers you've verified can ring it. Upgrade before you share it.")
    print("Done. Anyone can ring Fair Call now.")


if __name__ == "__main__":
    main()
