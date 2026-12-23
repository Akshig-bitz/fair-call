"""Try the whole call by typing. Run:  python3 play.py"""
from dotenv import load_dotenv

from ai import from_settings
from conversation import Conversation

if __name__ == "__main__":
    load_dotenv()
    ai = from_settings()
    print("(AI model on)" if ai else "(simple rules only: no GEMINI_API_KEY in .env)")
    call = Conversation(ai)
    print("\nFair Call:", call.greeting)
    while not call.done:
        try:
            said = input("You: ")
        except (EOFError, KeyboardInterrupt):
            break
        print("\nFair Call:", call.reply(said))
