"""Turns what a person typed (later: said) into one clear meaning.

These are simple rules, with no AI. When it isn't sure it says so,
and the agent asks again. A wrong guess would be worse than a repeat question,
because the final result is built on these answers.

Longer or unclear replies go to the AI model in ai.py, which returns the same words.
"""
import re

FILLER = {"the", "a", "an", "old", "my", "her", "his", "our", "of", "and", "set", "big", "small"}

COMMANDS = [
    ("stop", r"\b(stop|quit|exit|hang up|goodbye|bye)\b"),
    ("undo", r"\b(undo|go back|take (that|it) back|changed? my (mind|answer)|i meant)\b"),
    ("repeat", r"\b(repeat|say (that|it) again|pardon|come again|what was (that|the question))\b"),
    ("why", r"^(but )?why\b|\bwhy (do|are|did) you\b"),
    ("skip", r"\b(not sure|unsure|(don'?t|do not) know|no idea|dunno|skip|pass|can'?t (decide|choose|say))\b"),
    ("same", r"\b(same|either( one| way| is fine)?|equal(ly)?|(don'?t|do not) mind|no preference|don'?t care)\b"),
]


def _mentions(text, item):
    words = [w for w in re.findall(r"[a-z0-9]+", item.lower()) if w not in FILLER]
    return any(re.search(rf"\b{re.escape(w)}s?\b", text) for w in words)


def _command(text):
    for name, pattern in COMMANDS:
        if re.search(pattern, text):
            return name
    return None


def _clean(text):
    return text.lower().replace("\u2019", "'").strip()


def understand(text, question):
    """Returns 'a', 'b', 'same', 'skip', 'undo', 'repeat', 'why', 'stop' or None (unclear)."""
    text = _clean(text)
    command = _command(text)
    if command:
        return command
    if re.search(r"\b(but|except|unless|although|though)\b", text):
        return None  # "I love the piano but..." could mean either thing
    # "the ring over the piano", "the ring, not the piano": the choice comes first
    chosen = re.split(r"\b(?:over|rather than|more than|than|instead of|not|don'?t|wouldn'?t|never)\b", text)[0]
    refused = chosen != text

    in_a = any(_mentions(chosen, i) for i in question.a)
    in_b = any(_mentions(chosen, i) for i in question.b)
    if in_a != in_b:
        return "a" if in_a else "b"
    if in_a and in_b:
        return None
    if re.search(r"\b(wouldn'?t|don'?t|not) (want to )?(swap|trade|switch)\b", text) and question.offer:
        return "a"
    if refused:
        return None
    if re.search(r"\b(first|former|1|one)\b", chosen) and not re.search(r"\b(other|second|2)\b", chosen):
        return "a"
    if re.search(r"\b(second|latter|2|two|other)\b", chosen):
        return "b"
    if question.offer:
        if re.search(r"\b(swap|trade|switch)\b", chosen):
            return "b"
        if re.search(r"\b(yes|yeah|yep|happy|keep|fine|good|okay|ok|sure)\b", chosen):
            return "a"
    return None


def which_item(text, items):
    """For 'which one would you hate to lose?'. Returns an item, a command, or None."""
    text = _clean(text)
    command = _command(text)
    if command:
        return command
    if re.search(r"\b(not|don'?t|except|but)\b", text):
        return None
    found = [i for i in items if _mentions(text, i)]
    return found[0] if len(found) == 1 else None
