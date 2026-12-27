"""Try the whole call by typing, for free.

  python3 play.py          you, with two pretend flatmates
  python3 play.py group    every call of a real group: you type for each person in turn
"""
import os
import sys

from dotenv import load_dotenv

from ai import from_settings
from conversation import Conversation
from group import Group, GroupCall, Person


def talk(call):
    print("\nFair Call:", call.greeting)
    while not call.done:
        said = input("You: ")
        print("\nFair Call:", call.reply(said))


def play_group(ai):
    names = [os.getenv("MY_NAME") or "Asha", *(p.split(":")[0].strip() for p in os.getenv("GROUP", "").split(",") if p.strip())]
    group = Group([Person(name) for name in (names if 2 <= len(names) <= 3 else [names[0], "Riya", "Kabir"])])
    while calls := group.next_calls():
        person = calls[0]
        print(f"\n======== {person.name}'s phone rings (press Enter to pick up, or type no) ========")
        call = None if input().strip().lower() == "no" else GroupCall(group, person.name, ai)
        if call:
            talk(call)
        group.finish(person.name, call)
    print("\n" + group.report())


if __name__ == "__main__":
    load_dotenv()
    ai = from_settings()
    print("(AI model on)" if ai else "(simple rules only: no GEMINI_API_KEY in .env)")
    try:
        play_group(ai) if "group" in sys.argv[1:] else talk(Conversation(ai))
    except (EOFError, KeyboardInterrupt):
        print()
