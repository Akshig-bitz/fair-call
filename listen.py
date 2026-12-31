"""Turns what a person said into one clear meaning, using simple rules and no AI.

Most replies on a call are short ("yes", "the sofa", "add a lamp"), and these
rules understand them at once. When they aren't sure they say so. Then the AI
model in ai.py has a go, and if that doesn't work either, the agent asks again.
A wrong guess would be worse than a repeated question, because the result is
built on these answers.
"""
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from words import (HINDI, JOINERS, MISHEARD, MONEY, NUMBERS, ONE_THING, ORDINARY, PADDING, PLACES, SAME_THING, SENTENCE,
                   TALK, THINGS, VAGUE)


@dataclass
class Heard:
    """What the caller meant. `kind` is always one of a few fixed words."""
    kind: str
    things: list = field(default_factory=list)   # what they named
    add: list = field(default_factory=list)      # should go on the list
    remove: list = field(default_factory=list)   # should come off the list
    money: list = field(default_factory=list)    # can't be shared out like an object
    missing: list = field(default_factory=list)  # they named it, but it isn't on the list
    how: str = ""                                # for "change": add, remove or replace
    sure: bool = True                            # False means a guess, so the AI should look first
    by_ai: bool = False
    close: bool = False                          # it only sounded like that, so check it or say it back


# ---------------------------------------------------------------- words

FILLER = {"the", "a", "an", "old", "new", "my", "her", "his", "our", "of", "and", "set", "big", "small", "little"}
TELLS_APART = {"first", "second", "third", "big", "small", "little", "old", "new", "other"}  # "the big chair"
DESCRIBES = TELLS_APART | PLACES  # "the kitchen table"
SEPARATORS = (r",|\b(?:and|then|plus|also|with|or|a|an|the|my|our|your|his|her|their|some|another|this|that|"
              r"these|those|one|1)\b(?!')")


def clean(text):
    text = text.lower().replace("\u2019", "'").strip()
    return re.sub(r"(?<=\d),(?=\d)", "", text)  # 5,000 is one number, not two things


def in_english(text):
    """ "Fridge nahi, cooler" becomes "cooler, not fridge". Only for the Hindi words people mix in."""
    for hindi, english in HINDI:
        text = re.sub(hindi, english, text)
    return re.sub(r"\s+", " ", text).strip(" ,") or text


def singular(word):
    if word in THINGS:
        return word
    for ending, instead in (("ves", "f"), ("ves", "fe"), ("ies", "y"), ("es", ""), ("s", "")):
        if word.endswith(ending) and word[:-len(ending)] + instead in THINGS:
            return word[:-len(ending)] + instead
    return word


def is_thing(word):
    return singular(word) in THINGS


def known(name):
    """True for the name of an everyday thing, like "study table"."""
    return bool(name) and is_thing(name.split()[-1])


SOUNDS = [("ph", "f"), ("dge", "j"), ("tch|ch", "j"), ("ck", "k"), ("sh", "s"), ("th", "t"), ("wh", "w"),
          ("kn", "n"), ("qu", "kw"), ("x", "ks"), ("c(?=[eiy])", "s"), ("[cq]", "k"), ("z", "s"), ("v", "f"),
          ("b", "p"), ("d", "t"), ("g", "k"), ("m", "n"), ("[aeiouyhw]+", "a"), (r"(.)\1+", r"\1")]


def sound(words):
    """Roughly how something sounds, so "fun" and "fan" come out the same."""
    words = re.sub(r"[^a-z]", "", words.lower())
    for letters, same in SOUNDS:
        words = re.sub(letters, same, words)
    return words


def alike(one, two):
    """How alike two words sound, from 0 to 1."""
    return SequenceMatcher(None, sound(one), sound(two)).ratio()


def sounds_like(heard, name):
    """True if `heard` is probably `name`, slightly misheard."""
    one, two = sound(heard), sound(name)
    if len(heard) < 3 or heard in TALK or one[:1] != two[:1]:
        return False
    if min(len(one), len(two)) < 3:
        return one == two  # too short to compare: "two" is not "dog"
    return alike(heard, name) >= (0.95 if is_thing(heard) else 0.8)


def strip(words):
    """Drop the talk around a name: "ok just share the fridge please" is about the fridge."""
    words = list(words)
    while words and words[0] in PADDING:
        words.pop(0)
    while words and words[-1] in PADDING:
        words.pop()
    return words


def tidy(names):
    """Clean, short, different names. Drops anything that can't be a thing, like "something"."""
    out = []
    for name in names:
        words = strip(re.findall(r"[a-z0-9'-]+", clean(name)))
        name = " ".join(words)
        if not all(w in VAGUE or w in TALK for w in words) and len(name) <= 30 and name not in out:
            out.append(name)
    return out


def mentioned(text, items):
    """Which of these items the words refer to.

    A full name always counts. Part of a name counts only if no other item
    shares it, so "the table" is unclear when there are two tables.
    """
    names = {i: [w for w in re.findall(r"[a-z0-9]+", i.lower()) if w not in FILLER] or i.lower().split()
             for i in items}
    spoken = re.findall(r"[a-z0-9]+", text)

    def said(word):
        return any(w in (word, word + "s", word + "es") or singular(w) == singular(word) for w in spoken)

    full = [i for i, words in names.items() if all(said(w) for w in words)]
    if full:  # "the study table" is not also "the table"
        return [i for i in full if not any(set(names[i]) < set(names[j]) for j in full)]
    part = [i for i, words in names.items()
            if any(said(w) and not any(w in other for j, other in names.items() if j != i) for w in words)]
    if part or any(said(w) for words in names.values() for w in words):
        return part

    # Nothing matched exactly. Try another word for the same thing, then a close sound.
    def another_word(word):
        return any(singular(word) in group and any(singular(w) in group for w in spoken) for group in SAME_THING)

    def close_sound(word):
        return any(sounds_like(w, word) for w in spoken)

    for close in (another_word, close_sound):
        found = [i for i, words in names.items() if any(close(w) for w in words)]
        if found:
            return found if len(found) == 1 else []
    return []


def clearly(text, item):
    """True if the main word of this name was really said, like "motor" for "the water motor"."""
    words = item.split()
    main = singular(words[0] if len(words) > 1 and words[-1] in JOINERS else words[-1])
    spoken = {singular(w) for w in re.findall(r"[a-z0-9-]+", text)}
    return main in spoken or any(main in group and group & spoken for group in SAME_THING)


def _bare(text):
    """The words of a short answer, without "it's" or "that's" in front."""
    return re.findall(r"[a-z0-9'-]+", re.sub(r"^\W*(?:(?:i said|it'?s|that'?s|the|an?)\b\W*)+", "", clean(text)))


def garbled(text, items):
    """The one item a very short answer was probably meant to be, when nothing on the list was heard. Otherwise None.

    Phone lines swallow soft sounds, so "fridge" arrives as "bridge", "ridge" or "for each".
    Only for answers to a question about these items, and always said back to the caller.
    """
    spoken = list(dict.fromkeys(_bare(text)))
    words = strip(spoken)
    if any(is_thing(w) for w in spoken):
        return None
    word = words[0] if len(words) == 1 and words[0] not in TALK else ""
    pair = sound("".join(spoken)) if len(spoken) == 2 else ""
    found = []
    for item in items:
        for name in {item, item.split()[-1]}:
            whole = sound(name)
            starts_differently = len(whole) > 3 and re.fullmatch(rf"[^a]{{0,2}}{whole[1:]}", sound(word))
            two_halves = len(whole) > 3 and pair[:1] == whole[:1] and SequenceMatcher(None, pair, whole).ratio() >= 0.85
            if word and (MISHEARD.get(word) == name or starts_differently) or two_halves:
                found.append(item)
                break
    return found[0] if len(found) == 1 else None


def closer(text, question, at_least=0.7, by=0.2):
    """'a' or 'b' if a one-word answer sounds much more like that option: "plum" is the lamp, not the kettle."""
    words = list(set(_bare(text)))
    if len(words) != 1 or words[0] in TALK or is_thing(words[0]):
        return None
    a, b = (max(alike(words[0], name) for item in side for name in (item, item.split()[-1]))
            for side in (question.a, question.b))
    return ("a" if a > b else "b") if max(a, b) >= at_least and abs(a - b) >= by else None


def on_list(words, things):
    """The one listed thing these words mean, even if slightly misheard. Otherwise None."""
    name = " ".join(strip(re.findall(r"[a-z0-9'-]+", clean(words))))
    if name in things:
        return name
    found = mentioned(name, things) if name else []
    return found[0] if len(found) == 1 else None


def same_kind(words, things):
    """The listed things that share a last word with this: both tables, for "the table"."""
    last = singular(words.split()[-1])
    return [t for t in things if singular(t.split()[-1]) == last]


# ---------------------------------------------------------------- names of things

# "We live in a house" and "we share a flat" say where they are. "The house and the car" are things to share.
_HOME = r"(?:same )?(?:house|home|flat|apartment|condo|place|room)"
LIVING_IN = (rf"\b(?:in|of|from|at|into|around|for|to|leaving) (?:a|an|the|my|our|this|that|one) {_HOME}\b|"
             rf"\b(?:share|sharing|rent|renting|live in|lived in) (?:a|an|one) {_HOME}\b")


def _heard_right(word, things):
    """Undo what the phone line does to common things: "fun" is a fan, "ofan" is a fan."""
    if is_thing(word) or word in PADDING or any(word in t.split() for t in things):
        return word
    if word in MISHEARD:
        return MISHEARD[word]
    if len(word) >= 4 and word[0] in "ao" and word not in TALK and is_thing(word[1:]):
        return word[1:]
    return word


def _split_run(words):
    """Split a run with no commas: "fridge sofa study table" is three things. Returns (names, leftover)."""
    names, left, start = [], [], 0
    for i, word in enumerate(words):
        if not is_thing(word):
            continue
        after = words[i + 1] if i + 1 < len(words) else ""
        if f"{singular(word)} {singular(after)}" in ONE_THING or singular(after) in JOINERS:
            continue  # "table lamp", "tv stand": the name isn't finished yet
        first, end = i, i + 1
        while first > start and i - first < 3 and (words[first - 1] not in TALK or words[first - 1] in DESCRIBES):
            first -= 1
        if i + 2 == len(words) and after not in TALK and not is_thing(after):
            end = i + 2  # "guitar amp", "dog leash"
        names.append(" ".join(words[first:end]))
        left += words[start:first]
        start = end
    return names, left + words[start:]


def names_in(text, things=()):
    """(things, money and bills, sure) from speech like "so there's this old fridge, my desk and um a lamp".

    `things` is the list so far: a word that's already on it is never "corrected".
    """
    text = re.sub(r"[.;:!?]+", ",", clean(text))
    text = re.sub(r"\b(a|the|my|our) so far\b", r"\1 sofa", text).replace("chest of drawers", "drawers")
    text = re.sub(r"\b(we|i|they|you|to) rent\b", r"\1", text)  # "we rent a flat" is not a bill
    text = re.sub(r"\bnumber (?:one|two|three|four|five|six|seven|eight|nine|\d)\b", ",", text)
    home = re.search(LIVING_IN, text)
    text = re.sub(LIVING_IN, " ", text)
    found, money, sure = [], [], not (home and is_thing(home[0].split()[-1]))
    for piece in re.split(SEPARATORS, text):
        spoken = re.findall(r"[a-z0-9'-]+", piece)
        words = strip(spoken)
        if not words:
            continue
        if any(w in MONEY for w in words):
            money.append(" ".join(words))
            continue
        if words == ["flat"] or set(words) <= NUMBERS:
            sure = sure and words != ["flat"]  # "only three things", or somewhere they live. A flat to share? Ask the AI
            continue
        if len(words) == 1:
            words = strip([_heard_right(words[0], things)])
        elif any(w in MISHEARD for w in words):
            sure = False  # "a bad chair" may be just that, so let the AI look
        names, left = _split_run(words)
        sure = sure and all(known(n) for n in names)
        rest = [w for w in left if w not in TALK and w not in PLACES and not w.endswith("'s")]
        if rest:
            sure = False
            odd = [w for w in left if w not in TELLS_APART]
            if len(rest) == len(odd) and len(left) <= 3 and not SENTENCE & set(spoken):
                names.append(" ".join(left))  # not a word we know, but it could still be a thing
        found += names
    for wrong in re.findall(r"\bnot (?:the |a |an |my )?([a-z ]+?) ?(?:,|$)", text):
        if found.count(wrong) > 1:  # "a fridge, no wait not fridge, a freezer"
            found = [n for n in found if n != wrong]
    return tidy(found), money, sure


# ---------------------------------------------------------------- changes to the list

TO_THE_LIST = r"\b(?:to|in|on|into|onto|from|off|of) (?:(?:the|my|our|this|that|your) )?(?:shared |whole |full )?list\b"
LEAVE_ALONE = (r"\b(?:don'?t|do not|didn'?t|not|no need to|nothing to|never) (?:(?:want|need|have|going|wish) )?(?:to )?"
               r"(?:add|change|remove|delete|replace|fix|include)\b(?P<rest>.*)")
ADDING = r"add(?:ing|ed)?|include|including|forgot(?: about| to (?:add|say|mention))?|left out"
REMOVING = r"remov(?:e|ing)|delet(?:e|ing)|tak(?:e|ing) (?:out|off|away)|get(?:ting)? rid of"
# Looser wording only counts when we're already talking about the list.
LOOSELY_ADDING = r"also(?: have| got| share)?|plus|we have|we'?ve got|there'?s|there is|put(?: in| down)?|missed|missing"
LOOSELY_REMOVING = (r"drop|scratch|cross(?:ing)? (?:out|off)|leave out|leaving out|not sharing|without|no more|"
                    r"(?:don'?t|doesn'?t|do not) (?:have|need|share|own|want|include|add)")
SWAPPING = [
    r"\b(?:replace|change|swap|switch|rename|correct) (?P<old>.+?) (?:with|to|for|by|into) (?P<new>.+)",
    r"\binstead of (?P<old>[^,]+?),? (?:put |add |have |use |make it |it'?s |it should be )?(?P<new>(?:a|an|the|my) .+)",
    r"(?P<new>.+?) instead of (?P<old>.+)",
    r"\bnot (?P<old>[^,]+?),? (?:but|it'?s|it is|that'?s|i said|i meant|i mean|rather) (?P<new>.+)",
    r"^(?:no,? )?not (?P<old>[^,]+), (?P<new>[^,]+)$",
    r"(?P<new>.+?),? (?:and |but )?not (?P<old>[^,]+),?$",
    r"^(?P<old>[^,]+?) (?:is|was|should be|should have been) (?:actually |really |just )?(?P<new>(?:a|an) .+)",
]
CORRECTING = (r"(?P<no>(?:(?:no|nope|nah|wait|sorry|actually|oh|hey)[, ]+)*)"
              r"(?P<cue>i said|i meant|i mean|it'?s|it is|it was|that'?s|it should be|should be|make it)? ?(?P<rest>.*)$")


CHANGE_IT = (r"\b(?:change|fix|edit|correct|update|modify|redo) (?:\w+ ){0,3}?(?:list|things?|items?|something)\b|"
             r"\blist (?:is|was|has|isn'?t) (?:\w+ )?(?:wrong|a mistake|mistakes|right|correct|incorrect)\b|"
             r"\b(?:wrong|mistake) (?:in|on|with) the list\b")


def _strange(name, text):
    """One odd word on its own is more likely a mishearing than a thing. But "a saxophone" is a thing."""
    counted = rf"\b(a|an|the|my|our|some) {re.escape(name)}|^(two|three|four|five|\d) \w"
    return not known(name) and not re.search(counted, text)


def _vague(words):
    return all(w in VAGUE for w in re.findall(r"[a-z0-9']+", words))


def _swap(text, things, strong, added):
    """ "Replace the farm with a fan", "I said fan, not farm". """
    for i, pattern in enumerate(SWAPPING):
        match = re.search(pattern, text)
        if not match:
            continue
        old = on_list(match["old"], things)
        if not old and len(added) == 1 and re.fullmatch(r"(it|that|this|the last one)", match["old"].strip()):
            old = added[0]
        new, money, sure = names_in(match["new"], things)
        if i == 0 and old and (new == [old] or (not new and not money and _vague(match["new"]))):
            return Heard("change", how="replace", things=[old])
        if old and new == [old]:
            wanted, wrong = (strip(re.findall(r"[a-z0-9'-]+", match[side])) for side in ("new", "old"))
            if wrong == [old] and wanted and wanted[0] in MISHEARD:  # "a farm, not a fan": they really do mean a farm
                return Heard("edit", add=[" ".join(wanted)], remove=[old], sure=False)
            return Heard("edit", add=new)  # "I said fan, not farm", when we did hear fan
        if money and not new and (old or strong):
            return Heard("edit", money=money)
        if not new or (not old and i > 0):
            continue
        listed = [n for n in new if n in things and n != old]
        if listed and not (strong and old):
            continue  # both are on the list, so this is an answer, not a correction
        if not old and not (known(new[0]) and match[0].startswith(("replace", "swap", "switch"))):
            continue
        if pattern == SWAPPING[-1] and not (strong and known(new[0])):
            continue  # "the lamp is a gift from my mum"
        return Heard("edit", add=[n for n in new if n not in listed], remove=[old] if old else [],
                     missing=[] if old else tidy([match["old"]]), money=money, sure=sure and bool(old))
    return None


def _add_or_remove(text, things, strong, added):
    """ "Remove the fan and add a lamp", "I forgot the kettle", "take that off". """
    adding = ADDING + ("|" + LOOSELY_ADDING if strong else "")
    removing = REMOVING + ("|" + LOOSELY_REMOVING if strong else "")
    verbs = list(re.finditer(rf"\b(?:(?P<remove>{removing})|(?P<add>{adding}))\b", text))
    heard, unclear = Heard("edit"), []
    for verb, following in zip(verbs, [*verbs[1:], None]):
        words = text[verb.end():following.start() if following else None]
        if verb["add"]:
            names, money, sure = names_in(words, things)
            heard.add += names
            heard.money += money
            heard.sure = heard.sure and sure
            # "I forgot something" is about the list. "I forgot" on its own isn't.
            asks = verb["add"].startswith(("add", "includ", "put")) or re.search(r"\b(some|any|thing|item|one)", words)
            if not names and not money and asks and _vague(words):
                unclear.append(Heard("change", how="add"))
            continue
        pieces = [" ".join(strip(p.split())) for p in re.split(SEPARATORS, words)]
        pieces = [p for p in pieces if p and not all(w in TALK for w in p.split())]
        for piece in pieces:
            found, same = on_list(piece, things), same_kind(piece, things)
            if found:
                heard.remove.append(found)
            elif len(same) > 1 and re.search(r"\b(both|all|every)\b", words):
                heard.remove += same
            elif len(same) > 1:
                unclear.append(Heard("change", how="remove", things=same))
            else:
                heard.missing.append(piece)
                heard.sure = False
        if not pieces and added and re.search(r"\b(it|that|them|those|this|last)\b", words):
            heard.remove += list(added)
        elif not pieces and _vague(words):
            unclear.append(Heard("change", how="remove"))
    if heard.add or heard.remove or heard.money or heard.missing:
        return heard
    return unclear[0] if unclear else None


def _correction(text, things, strong, added):
    """ "No, a lamp" straight after we added an alarm, or "it's a fan" when we heard a farm. """
    match = re.match(CORRECTING, text)
    if not (match["no"] or match["cue"]):
        return None
    names, _, sure = names_in(match["rest"], things)
    if len(names) != 1 or names[0] in things or not known(names[0]):
        return None
    wrong = list(added) if len(added) == 1 else [t for t in things if alike(names[0], t) >= 0.8]
    if len(wrong) == 1:
        return Heard("edit", add=names, remove=wrong, sure=sure)
    ordinary = singular(names[0].split()[-1]) in ORDINARY  # "that's the case"
    return Heard("edit", add=names, sure=sure) if strong and not ordinary else None


def _just_names(text, things, waiting):
    """While we're on the list, naming a thing is enough: "a kettle too"."""
    names, money, sure = names_in(text, things)
    how, target = waiting or (None, None)
    refused = re.match(r"(?:no,? )?(?:not|no|minus) (?:the |a |an |my )?([^,]+)$", text)
    if refused and on_list(refused[1], things):
        return Heard("edit", remove=[on_list(refused[1], things)])
    if how == "remove" and names:
        found = [on_list(n, things) for n in names]
        same = same_kind(names[0], things)
        if len(same) > 1 and re.search(r"\b(both|all)\b", text):
            return Heard("edit", remove=same)
        if any(found):
            return Heard("edit", remove=[f for f in found if f])
        return Heard("change", how="remove", things=same) if len(same) > 1 else Heard("edit", missing=names, sure=False)
    if len(names) == 1 and _strange(names[0], text):
        return None
    if how == "replace" and target in things and names:
        return Heard("edit", add=names[:1], remove=[target], sure=sure)
    if how == "change" and len(names) == 1 and on_list(names[0], things):
        return Heard("change", how="replace", things=[on_list(names[0], things)])
    fresh = [n for n in names if n not in things]
    whole = re.search(r"\b(whole|full|list|everything|again|only|just)\b", text)
    if len(names) >= 3 and (whole or sum(t in names for t in things) * 2 >= len(things)):
        return Heard("things", things=names, money=money, sure=sure)  # they've said it all again
    sure = sure and (not fresh or fresh == names)  # old and new things together could mean a swap
    if how in ("add", "change") and (names or money):
        return Heard("edit", add=names, money=money, sure=sure)
    if any(known(n) and singular(n.split()[-1]) not in ORDINARY for n in fresh) or (names and not fresh):
        return Heard("edit", add=names, money=money, sure=sure)
    return None


def edits_in(text, things, strong=False, added=(), waiting=None):
    """What they want changed on the list, or None if they aren't changing it.

    strong:  we're already talking about the list, so looser wording counts
    added:   what we just added, so "no, a lamp" can put it right
    waiting: what we just asked for, like ("add", None) or ("replace", "fan")
    """
    if not things:
        return None
    text = clean(text)
    strong = strong or bool(waiting) or bool(re.search(r"\blist\b", text))
    alone = re.search(LEAVE_ALONE, text)
    if alone and _vague(alone["rest"]):
        return None  # "I don't want to change anything"
    unclear = re.search(CHANGE_IT, text)
    text = re.sub(r"[.;:!?]+", ",", text)
    text = re.sub(r"\b(tak(?:e|ing)|cross) ([^,]{1,40}?) (out|off|away)\b", r"\1 \3 \2", text)
    text = re.sub(r"\bput ([^,]{1,40}?) (in|down)\b", r"put \2 \1", re.sub(TO_THE_LIST, " ", text))
    text = re.sub(r"\s+", " ", text).strip(" ,")
    return (_swap(text, things, strong, added) or _add_or_remove(text, things, strong, added)
            or _correction(text, things, strong, added) or (_just_names(text, things, waiting) if strong else None)
            or (Heard("change") if unclear else None))


# ---------------------------------------------------------------- answers to "this or that?"

COMMANDS = [
    ("stop", r"(?<!can't )(?<!cannot )(?<!not )\b(stop(?! \w+ing)|quit|exit|hang up|good ?bye|bye)\b"),
    ("undo", r"\b(undo|go back|(made|did) a mistake|by mistake|(last|previous|before) (one|answer|question) (was|is) wrong|"
             r"(previous|last) one i want to change|take (that|it) back|changed? my (mind|answer)|(last|previous) answer|"
             r"not what i (said|meant)|(got|heard) (that|it|me) wrong|didn'?t (say|mean) that|wrong answer)\b"),
    ("repeat", r"\b(repeat|say (that|it) again|pardon|come again|one more time|once more|what was (that|the question)|"
               r"what did you (say|ask)|what do you mean|what are my options|(don'?t|do not|didn'?t) (understand|get (it|that)|"
               r"follow)|(didn'?t|did not|couldn'?t|can'?t) (hear|catch|get (you|it|that))|confus(ed|ing)|missed that|"
               r"(voice|line|sound|network) (is |was )?(not clear|breaking|cutting|low|unclear|bad)|not (clear|audible)|"
               r"louder|speak up|slowly|(lot of|too much|so much) noise|noisy|network (problem|issue)|talking to someone else|(tell|say|ask) (me )?(once |one )?(more|again)|which two|"
               r"what (is|was) (the |your )?(question|swap)|swap means)\b|"
               r"^(sorry|what|huh|excuse me|eh|means?)( what)?\W*$"),
    ("why", r"^(but )?why\b|\bdoes it matter\b|\bwhy (do|are|did|does) (you|this|that|it)\b"),
    ("skip", r"\b(not sure|unsure|(don'?t|do not) know|no idea|dunno|skip|pass(?! on)|neither|none|"
             r"can'?t (decide|choose|say)|hard to say|depends|you (only )?(choose|decide|pick|tell)|nothing( as such)?|"
             r"what do you think|which (one )?is better|whichever|(have|need) to ask|don'?t use (both|either)|"
             r"don'?t (want|need) (both|either|any( of (them|these))?)|(won'?t|don'?t want to) lose anything|next$|"
             r"(something|anything) else|(next|another|different) (question|one))\b"),
    ("same", r"\b(same|50[ /-]?50|fifty fifty|either( one| way| is fine| works)?|equal(ly)?|whatever|(don'?t|do not) mind|no preference|"
             r"(don'?t|do not) care|doesn'?t matter|no difference|both are)\b|"
             r"^any(thing| one| of (them|these))?( is fine| works| will do)?\W*$"),
]

# Naming a thing isn't always choosing it: "I'd pass on the sofa", "my sister wants the sofa".
NOT_A_CHOICE = (r"\b(but|except|unless|although|though|pass on|hate|dislike|sister|brother|mom|mum|dad|mother|father|"
                r"wife|husband|flatmates?|roommates?|friend|riya|kabir|he|she|they|him|her|them|broken|useless|ugly|rubbish|"
                r"^is (the|it|that)|(big|new|old) or (small|old|new)|no (space|room|use)|already (have|got|own)|have my own|price|(not|doesn'?t|don'?t) work(ing)?|"
                r"is (very |too |so |quite )?(big|bulky|large|old|slow|bad|small|heavy|damaged|dirty|spoil(ed|t))|are needed)\b")
# "My wife wants the fridge" doesn't make it their favourite. "My mother gave me the ring" does.
SOMEONE_ELSE = (r"\b(?:wife|husband|mother|father|mom|mum|dad|sister|brother|son|daughter|friend|flatmate|he|she|they)"
                r"(?:'s| \w+)? (?:wants?|needs?|likes?|loves?|should (?:get|have))\b|"
                r"\b(?:hate|dislike|don'?t like) (?:the|my|that|this|our)\b(?! idea| thought)")
# People change their mind in the middle: "the fridge, no no, the cooler". The end is what counts.
SECOND_THOUGHTS = r"\b(?:no,? no|no,? wait|sorry|actually|i mean|so|hmm+)\b|, no,"


# "Would you keep yours, or swap?" These all mean keep.
_SWAP = r"(?:swap|swapping|trade|switch|exchange|interchange)"
NO_SWAP = (rf"\b(?:wouldn'?t|won'?t|don'?t|not|no|never) (?:want to |need to )?(?:{_SWAP}|change)\b|"
           rf"\b(?:no way|never|wouldn'?t|won'?t|don'?t|not)(?: [\w']+){{1,3}} {_SWAP}\b|"
           rf"\b(?:stupid|foolish|crazy|mad|silly) to {_SWAP}\b|^(?:oh |um |uh )?no,? (?:thanks|thank you|deal|way)\W*$")


def _command(text):
    for name, pattern in COMMANDS:
        if re.search(pattern, text):
            return name
    return None


def understand(text, question, things=()):
    """Returns 'a', 'b', 'same', 'skip', 'undo', 'repeat', 'why', 'stop' or None (unclear)."""
    text = clean(text)
    sides = sorted(question.a | question.b)
    if re.fullmatch(r"(i (want|like|love) )?both( of (them|these))?[.!]*", text):
        return "same" if len(question.a) == len(question.b) == 1 else None
    command = _command(text)
    if command:
        return command
    meant = re.search(r"\bi meant? (.+)", text)
    if meant and not mentioned(meant[1], sides):
        return "undo"
    text = re.sub(r"\bwouldn'?t mind\b", "would", text)
    ends = re.split(SECOND_THOUGHTS, text)
    if question.offer and re.search(rf"^\W*(?:i(?:'d| would|'ll| will) )?(?:{_SWAP}|keep)\W*(?:it|mine|them)?\W*$", ends[-1]):
        text = ends[-1]  # "three is more than two, so swap"
    if len(ends) > 1 and len(mentioned(ends[-1], sides)) == 1 and mentioned(" ".join(ends[:-1]), sides):
        text = ends[-1]  # also "I have my own fridge, so the cooler"
    text = re.sub(r"^\W*(?:no,? )?not (?:the |a )?([^,]+), ([^,]+)$", r"\2 not \1", text)
    text = re.sub(CANT_LOSE, "keep", text)
    if re.search(NOT_A_CHOICE, text) or refusal(text, things or sides, UNABLE) or (
            re.fullmatch(r"no (?!no |the )[a-z ]+[.!]?", text) and mentioned(text, sides)):
        return None  # "no cooler" could be "no, the cooler" or "not the cooler", so ask
    # "The dining table" is not an answer to "the lamp, or the desk?", however alike they are.
    if any(t not in sides for t in mentioned(text, things)):
        return None
    # "the ring over the piano", "the ring, not the piano": the choice comes first
    chosen = re.split(r"\b(?:over|rather than|more than|than|instead of|not|don'?t|wouldn'?t|never|leav(?:e|ing))\b", text)[0]
    refused = chosen != text

    named = mentioned(chosen, sides)
    in_a, in_b = any(i in question.a for i in named), any(i in question.b for i in named)
    if in_a != in_b:
        return "a" if in_a else "b"
    if in_a and in_b:
        return None
    if question.offer and re.search(NO_SWAP, text):
        return "a"
    if refused:
        return None
    letter = re.search(r"\boption (a|b)\b", chosen)
    if letter:
        return letter[1]
    # "One" or "two", even when they come out as "won" or "to". But not "that one".
    number = re.fullmatch(r"(?:(?:the|option|number|choice|press|say) )*(?:(one|won|1)|two|too|to|2)\W*", chosen)
    if number:
        return "a" if number[1] else "b"
    if len(question.a) != len(question.b) and re.search(
            r"\b(the|those|other|both the) (two|pair|bundle|set|things)\b|\b(two|three|more) things\b", chosen):
        return "a" if len(question.a) > len(question.b) else "b"  # "the pair", when the other side is one thing
    if re.search(r"\b(first|1st|former)\b", chosen) and not re.search(r"\b(other|second|2nd|last)\b", chosen):
        return "a"
    if re.search(r"\b(second|2nd|latter|last|other)\b", chosen):
        return "b"
    if question.offer:
        if re.search(r"\b(swaps?|swapped|trade|switch|exchange|interchange|change|theirs|more things)\b", chosen):
            return "b"
        if any(len(w) > 3 and sound(w) == "sap" for w in re.findall(r"[a-z]+", chosen)):
            return "b"  # "soap" and "sweep" are what the phone makes of "swap"
        if re.search(r"\b(happy|keep|keeping|mine|stay|stick|fine|okay with|ok with|i'?m good|enough|satisfied|"
                     r"this is better|let it be|leave it)\b", text):
            return "a"
    return None


def which_item(text, items):
    """For 'which one would you hate to lose?'. Returns an item, a command, or None."""
    text = re.sub(CANT_LOSE, "keep", clean(text))
    command = _command(text)
    if command:
        return command
    ends = re.split(SECOND_THOUGHTS, text)
    if len(ends) > 1 and len(mentioned(ends[-1], items)) == 1:
        text = ends[-1]
    if re.search(r"\b(not|don'?t|except|but)\b|" + UNABLE, text) or re.search(SOMEONE_ELSE, text):
        return None
    found = mentioned(text, items)
    return found[0] if len(found) == 1 else None


# ---------------------------------------------------------------- "I can't take that"

UNABLE = (r"\b(?:can'?t|cannot|can not|couldn'?t|could not|(?:won'?t|will not)(?: be able to)?|unable to|not able to|"
          r"not going to)\b")
# "I can't live without the fridge" names the fridge because they want it, whatever the "can't" says.
CANT_LOSE = (r"\b(?:can'?t|cannot|can not|couldn'?t|could not|won'?t|will not|wouldn'?t|would not|don'?t|do not|never|not|unable to)"
             r"(?: (?:really|even|ever|be able to|want to|wanna|bear to|stand to|afford to|like to))* (?:(?:\w+ ){1,3}without|lose|losing|"
             r"give (?:up|away)|giving (?:up|away)|let go(?: of)?|part with|leave|spare|miss|resist|say no to|wait (?:to|for))\b")
CANT_TAKE = (r"\b(?:can'?t|cannot|can not|couldn'?t|could not|won'?t be able to|will not be able to|unable to|not able to) "
             r"(?:really |even )?(?:take|carry|use|fit|move|"
             r"bring|transport|shift|manage|store|accommodate|ride|drive|operate)\b(?! without)|\b(?:won'?t|will not|doesn'?t|does not) fit\b|"
             r"\bno (?:space|room|place|use) (?:for|of)\b|\bof no use\b|\bnever use\b|\bdon'?t (?:know how to )?(?:use|ride|drive)\b")
# These could be something else, so we check first.
# "I can't the sofa", or "I can't speak to sofa": the line lost a word, or garbled it.
LOST_VERB = UNABLE + (r"(?! (?:(?:decide|choose|select|hear|say|tell|remember|understand|believe|compare|explain|help|stop|wait|"
                      r"be)\b|pick (?:between|one|any)\b|think (?:of|about)\b))")
CAN_TAKE = (r"\bi can (?:really |even )?(?:take|carry|bring|fit|move|transport|shift)\b"
            r"(?! (?:only|just|any|every|all|both|whatever))(?!.*\bonly\b)")  # the end of "can't" is easy to lose
MAY_NOT_WANT = (LOST_VERB + "|"
                r"\b(?:don'?t|do not) (?:want|need)(?! to\b)|\balready (?:have|got|own)\b|\bhave my own\b|\bnot for me\b|\buseless\b|"
                r"\bwhat will i do with\b|\btoo (?:big|heavy|bulky|old)\b|\b(?:don'?t|do not) give (?:me|it to me)\b")
WHERE_IT_ENDS = r"\b(?:but|so|because|since|then|only|just|i'?d|i want|i would|i'?ll|i will|give me)\b|[.;!?]"


def refusal(text, things, cue):
    """The things they say they can't take, like "the fridge" in "I can't carry the fridge, I'm going by train"."""
    match = re.search(cue, text)
    if not match or re.match(r" ?any(?:thing|one)? (?:else|more|other)\b", text[match.end():]):
        return []

    def named(part):
        return [t for t in mentioned(part, things) if clearly(part, t)]
    if re.match(r" ?any(?:thing| of (?:it|them|these|this))?\b(?! else)", text[match.end():]) or re.match(
            r" ?(?:these|all of (?:it|them|these|this))\b", text[match.end():]):
        return list(things)
    return (named(re.split(WHERE_IT_ENDS, text[match.end():])[0])
            or named(re.split(r"[.;!?]|\bbut\b", text[:match.start()])[-1]))


# ---------------------------------------------------------------- everything else people say

# They must never be rung again after this.
NEVER_AGAIN = (r"\b(?:stop|quit) (?:calling|ringing|disturbing|bothering)\b|\b(?:don'?t|do not|never) (?:ever )?(?:call|ring|disturb|"
               r"contact)(?: (?:me|us|here|this number|again|back|any ?more))*\W*$|\b(?:remove|delete) my number\b|\bleave me alone\b")
GOODBYE = (r"\b(good ?bye|bye|hang up|(?:end|cut|disconnect|drop|finish) (?:the |this )?(?:call|phone)|"
           r"leave me alone|i(?:'m| am) getting late)\b|\b(?:(?:have|got|need) to|gotta) (?:go|leave|run)(?: now)?\W*$|\bnot interested\W*$")
STOP = (r"(?:(?:please|ok(?:ay)?|just|can you|no)[, ]+)*(?:stop|quit|exit|end)"
        r"(?:[, ]+(?:it|this|that|now|please|talking|the call))*")
ONE_MOMENT = (r"(?:(?:ok|okay|yeah|yes|um|uh|just|sorry|hey|oh|no)[, ]+)*"
              r"(?:wait|hold on|hang on|(?:just )?(?:a|one) (?:second|sec|minute|min|moment)|"
              r"give me (?:a|one) (?:second|sec|minute|min|moment)|let me (?:think|see|check)(?: about (?:it|that))?)"
              r"(?:[, ]+(?:wait|please|(?:a|one) (?:second|sec|minute|min|moment)|let me (?:think|see|check)))*")
# "One minute, somebody is at the door"
ONE_MOMENT_WHILE = (r"^(?:(?:ok|okay|yeah|yes|um|uh|sorry|wait|hello)[, ]+)*(?:(?:one|a|1) (?:minute|second|sec|min|moment)|hold)\b|"
                    r"\b(?:give|giving|pass|passing|hand|handing) (?:(?:him|her|it|you) )?(?:the )?(?:phone|to (?:him|her))\b|"
                    r"^wait\b.*\b(?:phone|door|calling|coming|someone|somebody|give (?:it|the phone))\b|\bhold (?:on|the line)\W*$|"
                    r"\blet me (?:think|ask)\b|\bcall(?:ing)? (?:him|her)\b.*\bwait\b")
STILL_HERE = r"(?:(?:yes|yeah|yep|hello|hi)[, ]+)?(?:i'?m|i am)(?: still)? (?:here|there|listening)"
CANCEL = (r"(?:(?:no|oh|ok|okay|actually|sorry|just)[, ]+)*(?:cancel|never ?mind|forget|leave|skip|nothing|drop)"
          r"(?: (?:it|that|about it|about that))?")
HEAR_ME = r"\b(can you hear me|are you (?:still )?(?:there|here|listening)|any(?:one|body) there|you there)\b"
HELLO = r"(?:(?:hi+|hello+|hey+|namaste|yo|there|good|morning|afternoon|evening|fair|call|again|nice to meet you)[, ]*)+"
SAYS_HELLO = r"\b(hi+|hello+|hey+|namaste|morning|afternoon|evening)\b"

# Questions about the call itself. conversation.py has the answers.
ASKS = [
    ("ask_flatmates", r"\bwho(?:'s| is| are) (?:riya|kabir|they|these people|the others|my flatmates)\b"),
    ("ask_language", r"\b(?:in|speak|know|talk) (?:hindi|marathi|tamil|telugu|bengali|kannada|gujarati|punjabi|malayalam)\b|"
                     r"\bhindi (?:me|mein)\b|\b(?:don'?t|do not|no) (?:know|speak|understand) english\b"),
    ("ask_who", r"\b(?:scam|spam|fraud|loan call|sales call|which company|who gave you|how did you get (?:my|this|our)|what do you want|why (?:are you calling|did you call)|where are you calling|"
                r"who(?: is|'s) (?:speaking|calling)|are you selling|bank call|customer care|are you from|being screened|(?:say|state) your name|reason for (?:your |the )?call(?:ing)?|which me)\b|^who\W*$|"
                r"\b(?:who are you|who is this|who'?s this|(?:are you|is this|you'?re) (?:a |an |just a )?"
                r"(?:real|human|person|robot|bot|ai|machine|computer|recording)|am i (?:talking|speaking) (?:to|with))\b"),
    ("ask_how", r"\bhow (?:does|do|will|is) (?:this|it|that|you|fair call) (?:work|do|going to work)\b|"
                r"\bwhat (?:is|does|do|can) (?:this|fair call|you)(?: do| about| for| regarding)?\??$|\b(?:regarding|about) what\b"),
    ("ask_long", r"\bhow (?:long|much longer|much time|many (?:more )?questions|many more)\b|\bare we (?:done|nearly|almost)\b|"
                 r"\b(?:too|very|so) (?:long|many questions)\b"),
    ("ask_private", r"\b(?:being recorded|record(?:ing|ed) (?:this|me|the call)|is (?:this|it) (?:private|recorded|safe|"
                    r"confidential)|privacy|who (?:can|will) (?:hear|see|know)|my data)\b"),
    ("ask_legal", r"\b(?:legal|legally|binding|lawyer|court|official|a contract)\b"),
    ("ask_cost", r"\b(?:how much (?:does|is|will) (?:this|it) (?:cost|going)|is (?:this|it) free|does (?:this|it) cost|is it free|"
                 r"(?:will|do) (?:you|i|we)(?: have to)? (?:charge|pay|get charged))\b"),
]

WANTS = r"\b(?:i|we)(?:'d| would| really| just)* (?:want|like|love|need|prefer|rather have|keep) (?!to\b)"

READ_LIST = (r"\b(repeat|read|say|tell me|what'?s|what is|what are|what was|which|remind|go over|hear)\b.*"
             r"\b(list|items|things|options|stuff)\b|\bwhat (do|did|have) (you|we|i) (have|say|got|said)\b|"
             r"\bread (it|them|that|everything)( back| out| again)?\b")
CLEAR = (r"\b(?:clear|reset|restart|wipe|scrap) (?:the |my |this |our )?(?:whole |entire )?list\b|"
         r"\b(?:remove|delete|clear) (?:everything|all(?: of (?:it|them))?)\b|\bstart (?:a |the )?(?:new |fresh )?list\b|"
         r"\bstart (?:over|again|fresh|from scratch)\b|\b(?:new|different) list\b")
EXAMPLE = (r"\b(?:examples?|sample|demo)\b|\b(?:you|just) (?:pick|choose|decide)\b|\bpick (?:some|for me|something)\b|"
           r"\bsurprise me\b")

NOT_DONE = (r"\b(?:not (?:done|finished|yet|all|it|everything|right|correct|good|okay|ok|fine|quite|complete|really)|"
            r"isn'?t (?:right|correct|it|all|complete|everything|good|okay)|wrong|incorrect|mistake|incomplete|"
            r"there'?s more|(?:one|some|a few) more|more (?:things|items|stuff))\b")
_FINE = r"(?:it|all|everything|right|correct|fine|good|great|perfect|okay|ok|enough|done|cool|alright)"
_LIST = r"(?:the |my |our )?(?:(?:whole|full|complete|entire|final|correct|right) )?(?:list|lot|thing|wireless)"
ALL_GOOD = (
    rf"\b(?:nothing|no (?:more|other|changes?)|never ?mind|(?:that|this|it)(?:'?s| is| was|'?ll be) (?:all )?(?:{_FINE}|{_LIST})|"
    rf"that (?:would|should) be (?:all|it|everything)|{_LIST} (?:is|looks|sounds|seems) (?:all )?{_FINE}|"
    r"(?:whole|full|complete|entire) list|i (?:think|guess|suppose|believe) so|that'?ll do|(?:that |it )?works(?: for me)?|"
    r"(?:leave|keep) (?:it|the list|that|them|everything)|forget (?:it|that|about it)|(?:carry|go|move) (?:on|ahead|forward)|"
    r"continue|proceed|keep going|let'?s (?:go|start|begin|do it|move)|next|"
    r"(?:looks?|sounds?|all|seems?) (?:good|great|right|fine|set|perfect|correct|done|okay|ok)|"
    r"(?:i'?m|we'?re|i am|we are) (?:done|good|fine|finished|happy)|done|finished|everything|enough)\b")
_START = r"^(?:(?:um+|uh+|oh|well|so|hmm+|ah|and|then|but)[, ]+)*"
_ANY_LEAVE_ALONE = LEAVE_ALONE.replace("(?P<rest>.*)", "")
# Said later on, when we've already moved past the list.
LIST_IS_FINE = (_ANY_LEAVE_ALONE + r"|\bno (?:more )?changes?\b|\bnothing (?:else )?to (?:add|change)\b|"
                r"\b(?:that|this|it)(?:'?s| is| was) (?:it|all|everything|"
                r"the (?:(?:whole|full|entire|complete|final|right|correct) )?(?:list|lot|wireless))\b|"
                r"\b(?:whole|full|entire|complete) list\b|\b(?:keep|leave) the list\b|"
                rf"\blist (?:is|looks|sounds) (?:all )?{_FINE}\b")
YES = (_START + r"(?:yes|yeah|yep|yup|ya|yah|haan?|sure|right|correct|ok|okay|okey|exactly|absolutely|definitely|"
       r"certainly|of course|fine|perfect|good|great|cool|awesome|alright|all right|true|mm? ?hm+|uh ?huh|please do)\b")
NO = _START + r"(?:no|nope|nah|nahi|not)\b"

AFTER_RESULT = [
    ("done", _ANY_LEAVE_ALONE + r"|\bno changes?\b"),
    ("restart", r"\b(?:start (?:over|again|from scratch|fresh)|from the (?:start|beginning)|restart|do (?:it|this) again)\b"),
    ("undo", r"\b(?:change|last (?:one|answer)|undo|go back|different answer|i meant)\b"),
    ("why", r"\b(?:why|how|who decided|explain|what does|what do you mean|don'?t (?:understand|get it)|confus\w*|prove|proof|reason)\b"),
    ("repeat", r"\b(?:repeat|again|pardon|what did (?:i|they|you)|who (?:gets|got)|what do i get|one more time)\b|^(?:sorry|what|huh)\??$"),
    ("disagree", r"\b(?:unfair|not fair|isn'?t fair|don'?t (?:like|agree|want)|disagree|not happy|i want|lying|"
                 r"cheat(?:ing|ed)?|wrong|bad|terrible|rubbish)\b"),
    ("done", r"\b(?:no|nope|nah|nothing|thanks?|thank you|all good|that'?s (?:it|all|fine|great|perfect|good|okay)|"
             r"i'?m (?:good|fine|done|happy)|stop|okay|ok|great|perfect|fine|cool|awesome|nice|amazing|love it|"
             r"sounds (?:good|fair|right|great)|works for me|agree)\b"),
]


def _content(text):
    """They're happy, or have nothing to add or change."""
    return bool(re.search(ALL_GOOD, text) or re.search(_ANY_LEAVE_ALONE, text))


def hear(said, stage, things=(), question=None, previous=None, waiting=None, added=()):
    """What the caller meant, or None if these rules can't tell.

    stage: where we are in the call: things, confirm, favourite, question or wrap.
    """
    text, things = in_english(clean(said)), list(things)
    plain = re.sub(r"[.!?]+", "", text).strip()
    editing = stage in ("things", "confirm")

    # Things that can come up at any moment.
    if question and question.offer and plain == "stop":
        return None  # on the phone, "swap" can sound like "stop", so ask again before hanging up
    if re.search(NEVER_AGAIN, text):
        return Heard("goodbye", how="never")
    if re.search(GOODBYE, text) or re.fullmatch(STOP, plain):
        return Heard("goodbye")
    if re.fullmatch(ONE_MOMENT, plain):
        return Heard("wait")
    if re.search(ONE_MOMENT_WHILE, text) and not mentioned(text, things) and not (editing and names_in(text)[0]):
        return Heard("wait")
    if re.fullmatch(STILL_HERE, plain):
        return Heard("still_here")
    if re.search(HEAR_ME, text):
        return Heard("hear_me")
    if re.fullmatch(HELLO, plain) and re.search(SAYS_HELLO, plain) and not (stage == "later" and "evening" in plain):
        return Heard("hello")
    if waiting and waiting[0] == "clear" and (re.search(YES, text) or re.search(CLEAR, text)):
        return Heard("clear", how="sure")
    if things and re.search(CLEAR, text) and (editing or "list" in text or "everything" in text):
        return Heard("clear")

    if waiting and re.fullmatch(CANCEL, plain):
        return Heard("never_mind")
    if re.fullmatch(r"(?:please |and |also )*", re.sub(TO_THE_LIST, "", plain)) and plain:
        return Heard("fragment")  # just "to the list": the end of something they already said

    if waiting and waiting[0] in ("refuse", "nothing"):  # "Should I make sure you don't get the fridge?"
        named = mentioned(text, things)
        if not named and re.search(YES, text) or re.search(CANT_TAKE, text):
            return Heard("refuse", things=waiting[1], how="sure")
        if not named and re.search(NO, text):
            return Heard("never_mind")
        waiting = None
    if stage in ("cannot", "favourite", "question", "wrap", "agree") and not waiting:
        kept = re.sub(CANT_LOSE, "keep", text)
        refused = refusal(kept, things, CANT_TAKE) or (refusal(kept, things, MAY_NOT_WANT) if stage == "cannot" else [])
        maybe = refused or (refusal(kept, things, MAY_NOT_WANT) if stage != "question" else []) or (
            refusal(kept, things, CAN_TAKE) if stage in ("cannot", "favourite") else [])
        if maybe:
            return Heard("refuse", things=maybe, how="" if refused else "maybe")

    # "I want the study table" is about who gets it, even if we've just asked what to change on the list.
    wanted = mentioned(text, things) if waiting and re.search(WANTS, text) and "list" not in text else []
    if wanted and not any(n not in things and known(n) and not on_list(n, things) for n in names_in(text, things)[0]):
        if editing:
            return Heard("edit", add=wanted)
        waiting = None
        meant = _BY_STAGE[stage](text, things, question, previous)
        return meant or Heard("disagree" if stage == "wrap" else "elsewhere", things=wanted)
    # "I would add the swaps" is still an answer to "would you keep yours, or swap?"
    if question and question.offer and stage == "question" and not waiting and re.search(r"\b(swaps?|swapped|keep)\b", text):
        if not re.search(r"\b(list|something|anything|things?|items?|one)\b", text) and not names_in(text, things)[0]:
            meant = understand(text, question, things)
            if meant in ("a", "b"):
                return Heard(meant)

    edit = edits_in(text, things, editing, added, waiting)
    if edit and stage == "question" and refusal(re.sub(CANT_LOSE, "keep", text), things, LOST_VERB):
        edit = None  # "I can't take off the sofa" is about taking it, not about the list
    if things and re.search(READ_LIST, text) and not (edit and (edit.remove or edit.add)):
        return Heard("read_list")
    if edit and stage == "things" and edit.kind == "edit" and not edit.remove and not edit.missing:
        return Heard("things", things=edit.add, money=edit.money, sure=edit.sure)
    if edit:
        return edit
    for kind, pattern in ASKS:
        if re.search(pattern, text) and not (stage == "wrap" and kind in ("ask_how", "ask_long")):
            return Heard(kind)
    if stage == "agree" and re.search(r"\bno money\b|\b(?:don'?t|not) (?:want|need|about) (?:any |the )?money\b", text):
        return Heard("yes" if re.search(r"\b(?:yes|okay|ok|fine|happy)\b", text) else "unclear")
    if stage == "agree" and re.search(r"\b(?:pay|pays|paid|compensat\w+|make up for)\b", text):
        return Heard("money")
    if stage not in ("things", "who", "willing", "later") and any(w in MONEY for w in re.findall(r"[a-z]+", text)):
        return Heard("money")
    if waiting:
        if _content(text) or re.search(NO, text):
            return Heard("never_mind")
        return Heard("repeat") if _command(text) == "repeat" else None
    return _BY_STAGE[stage](text, things, question, previous)


def _listing(text, things, question, previous):
    """We asked what they need to share."""
    names, money, sure = names_in(text, things)
    if len(names) == 1 and _strange(names[0], text):
        names = []
    if names or money:
        return Heard("things", things=names, money=money, sure=sure)
    if re.search(EXAMPLE, text):
        return Heard("example")
    command = _command(text)
    if command in ("repeat", "why"):
        return Heard("repeat")
    if command in ("skip", "same") and "nothing" not in text:
        return Heard("unsure")
    if things and re.search(NOT_DONE, text):
        return Heard("no")
    if _content(text) or re.search(NO, text):
        return Heard("yes")  # nothing more to add
    return None


def _confirming(text, things, question, previous):
    """We read the list back and asked if it's right."""
    if re.search(r"\bno,? (?:that'?s|it'?s|yeah|yes)[a-z ,]* (?:right|correct|fine|good)\b", text):
        return Heard("yes")
    if re.search(NOT_DONE, text):
        return Heard("no")
    if _command(text) == "repeat":
        return Heard("repeat")
    if _content(text) or re.search(YES, text):
        return Heard("yes")
    return Heard("no") if re.search(NO, text) else None


def _choosing(text, things, question, previous):
    """We asked which one thing they'd most hate to lose."""
    picked = which_item(text, things)
    if picked in things:
        return Heard("pick", things=[picked], close=not clearly(text, picked))
    if picked in ("skip", "same") or re.search(r"\b(all|every(thing)?)\b", text):
        return Heard("unsure")
    if picked in ("repeat", "why", "undo"):
        return Heard(picked)
    words = set(re.findall(r"[a-z]+", text))
    close = [t for t in things if words & set(t.split())]
    if len(close) > 1 and not mentioned(text, things):
        return Heard("which", things=close)  # "the table", when there are two tables
    names, _, _ = names_in(text, things)
    absent = [n for n in names if known(n) and n not in things]
    if len(absent) == 1 == len(names):
        return Heard("pick", missing=absent, sure=False)
    if re.search(LIST_IS_FINE, text):
        return Heard("list_ok")
    both = mentioned(text, things)
    if both:  # "the fridge and the cooler"
        two = len(both) == 2 and not re.search(r"\b(not|don'?t|except|but)\b", text) and not re.search(SOMEONE_ELSE, text)
        return Heard("which", things=both) if two else None
    if re.search(YES, text) or re.search(NO, text):
        return Heard("yes" if re.search(YES, text) else "no")
    item = None if re.search(UNABLE, text) else garbled(text, things)
    return Heard("pick", things=[item], close=True) if item else None


def _answering(text, things, question, previous):
    """We asked a "this or that?" question."""
    if re.search(AFTER_RESULT[1][1], text):
        return Heard("restart")
    if "list" in text.split() and re.search(LIST_IS_FINE, text):
        return Heard("list_ok")
    meant = understand(text, question, things)
    corrects = re.match(r"(?:(?:no|wait|sorry|actually|oh)[, ]+)+(?:i (?:said|meant?) )?(.+)|i (?:said|meant?) (.+)", text)
    if previous and corrects and not mentioned(text, question.a | question.b):
        earlier = mentioned(corrects[1] or corrects[2], sorted(previous.a | previous.b))
        if earlier:
            return Heard("undo", things=earlier)  # "no, I said the lamp", about the question before
    unwanted = refusal(re.sub(CANT_LOSE, "keep", text), things, MAY_NOT_WANT) if meant is None else []
    if unwanted:  # "I don't want the fridge, give me the cooler" is an answer. "I don't want the fridge" may be more
        others = [t for t in mentioned(text, question.a | question.b) if t not in unwanted]
        for side, against in ((question.a, question.b), (question.b, question.a)):
            if others and set(others) <= side and set(unwanted) <= against:
                return Heard("a" if side is question.a else "b")
        return Heard("refuse", things=unwanted, how="maybe")
    elsewhere = mentioned(text, things)
    if meant is None and elsewhere and not set(elsewhere) & (question.a | question.b):
        return Heard("elsewhere", things=elsewhere)
    kind = {"skip": "unsure", "stop": "goodbye"}.get(meant, meant)
    if kind:
        named = mentioned(text, question.a | question.b) if kind in ("a", "b") else []
        return Heard(kind, sure=len(text.split()) <= 6 or kind not in ("a", "b"),
                     close=bool(named) and not any(clearly(text, t) for t in named))
    if re.search(LIST_IS_FINE, text):
        return Heard("list_ok")
    if re.search(UNABLE, text):
        return None  # "I can't..." is never a choice, however close the rest sounds
    item = garbled(text, things or sorted(question.a | question.b))
    side = ("a" if item in question.a else "b") if item in question.a | question.b else closer(text, question)
    return Heard(side, close=True) if side else None


def _wrapping(text, things, question, previous):
    """They've heard the result, and we asked if they want to know why or change anything."""
    for kind, pattern in AFTER_RESULT:
        if re.search(pattern, text):
            return Heard(kind, sure=len(text.split()) <= 6)
    return Heard("yes") if re.search(YES, text) else None


WRONG_NUMBER = r"\bwrong (?:number|person)\b|\b(?:no one|nobody|there is no|no such)\b.*\b(?:me|here|name|person)\b"
NOT_NOW = (r"\b(?:busy|driving|(?:not|isn'?t) (?:now|a good time|here|home|available|in)|in a meeting|at work|can'?t talk|"
           r"(?:call|ring|try) (?:me |back )?(?:back|later|again|tomorrow|tonight|in the)|another time|some other time|"
           r"wrong (?:number|person)|(?:this|it) is(?: not|n'?t)|this is (?:his|her|their|they)|"
           r"(?:i am|i'm|he is|she is|he's|she's|me is) (?:his|her|my|in|on|at|out|not|sleeping|away|eating|outside|travelling|"
           r"cooking|working|taking|busy|going)|(?:not available|leave a message|after the tone|the beep|there is no|don'?t trust)|"
           r"let me (?:call|ask|check|talk)|call (?:me )?(?:on|by)|(?:he|she|me) (?:has )?(?:gone|went)|eating|no time|call (?:after|me (?:after|in|at)|in|at)|"
           r"(?:mother|father|mummy|papa|wife|husband|brother|sister|son|daughter|they)(?: here| speaking)?$|"
           r"(?:mummy|papa|mother|father|sir|madam|didi|bhaiya) is)\b")
PRESSED = {"one": "yes", "1": "yes", "two": "no", "2": "no"}
ITS_ME = r"\b(?:speaking|this is|it'?s me|that'?s me|i am|myself|^me|me (?:here|speaking|only)|yes|tell|start|quick(?:ly)?|fast|told (?:me|us)|minutes? only)\b"


def _yes_or_no(text, things, question, previous):
    """Is this Riya? Is now okay? Shall I call back later?"""
    if text.strip(" .!") in PRESSED:
        return Heard(PRESSED[text.strip(" .!")])
    if question != "later" and re.search(WRONG_NUMBER, text):
        return Heard("no", how="wrong number")
    if question == "later" and re.search(r"\bleave it\b", text):
        return Heard("no")
    if re.search(r"\b(?:later|call back|tomorrow|tonight|dinner|lunch|(?:sun|mon|tues|wednes|thurs|fri|satur)day)\b", text) and question == "later":
        return Heard("no" if re.search(r"\b(?:don'?t|do not|never|no need)\b", text) else "yes")
    if re.search(r"\b(?:no (?:problem|worries|issues?)|not a problem)\b", text):
        return Heard("yes")
    if question == "later" and re.search(r"\b(?:evening|morning|afternoon|hour|minutes|o'?clock|after|at \d+)\b", text):
        return Heard("yes")
    if re.search(NOT_NOW, text) or re.search(NO, text) or re.search(r"\b(?:don'?t|do not|never)\b", text):
        return Heard("no")
    if re.search(YES, text) or re.search(ITS_ME, text) or re.search(r"\b(?:go ahead|now is|it'?s (?:fine|okay|ok|good))\b", text):
        return Heard("yes")
    return Heard("repeat") if _command(text) == "repeat" else None


def _agreeing(text, things, question, previous):
    """They've heard the split, and we asked if they're happy with it."""
    if text.strip(" .!") in PRESSED:
        return Heard(PRESSED[text.strip(" .!")])
    if re.search(r"\bnot bad\b", text) and not mentioned(text, things):
        return Heard("yes")
    if re.match(r"(?:no|nah|nope),? (?:(?:that|it)(?:'s| is)|i'?m|i am|all) (?:all )?(?:fine|good|okay|ok|great|happy)\b", text):
        return Heard("yes")
    about = mentioned(text, things)  # "but I want the umbrella"
    for kind, pattern in AFTER_RESULT:
        if kind in ("restart", "undo", "why", "repeat", "disagree") and re.search(pattern, text):
            return Heard(kind, things=about, sure=bool(about) or len(text.split()) <= 6)
    if re.search(r"\b(?:no (?:problem|worries|complaints?|objections?|issues?)|not (?:a problem|bad)|nothing to say|"
                 r"i accept|done|i (?:guess|think|suppose) so|at least|"
                 r"as you (?:wish|like|say)|whatever|i(?:'ll| will) adjust|it'?s (?:okay|ok|fine))\b", text):
        return Heard("yes")
    if re.search(r"\bbut (?:who|how|what|when|where)\b", text) and not about:
        return None
    if re.search(NO, text) or re.search(r"\b(?:not|don'?t|rather|but|wanted|expected|half|less|think (?:and|about)|(?:are|is) old|"
                                        r"(?:he|she|they) got more|(?:ask|talk|discuss|speak)(?:ing)? (?:to|with|at))\b", text):
        return Heard("disagree", things=about, sure=bool(about) or len(text.split()) <= 6)
    if re.search(YES, text) or re.search(r"\b(?:happy|i agree|agreed|works|thanks?|thank you|sounds|nice|love|superb|excellent)\b", text):
        return Heard("yes")
    return Heard("disagree", things=about) if about else None


def _refusing(text, things, question, previous):
    """We asked if there's anything they can't take, or don't want."""
    text = re.sub(CANT_LOSE, "keep", text)
    named = mentioned(text, things)
    fine = re.search(r"\b(?:can|will) (?:take|use|carry|manage)\b|\b(?:want|like|love|need|keep|okay|ok|fine|good|no problem)\b", text)
    if named and (not fine or re.search(r"\b(?:except|apart from|other than|besides|not)\b", text)):
        about = {w for t in named for w in t.split()} | {"except", "apart", "besides"}
        extra = [w for w in re.findall(r"[a-z']+", text) if singular(w) not in about and w not in about | TALK]
        clear = all(clearly(text, t) for t in named) and not extra  # "turn off the TV" isn't for us, so check
        return Heard("refuse", things=named, how="" if clear else "maybe")
    command = _command(text)
    if command == "repeat":
        return Heard("repeat")
    if command or fine or _content(text) or re.search(NO, text) or re.search(r"\b(?:nothing|none|everything|all|any)\b", text):
        return Heard("no")
    return Heard("yes") if re.search(YES, text) else None


_BY_STAGE = {"cannot": _refusing, "who": _yes_or_no, "willing": _yes_or_no, "agree": _agreeing,
             "later": lambda text, things, question, previous: _yes_or_no(text, things, "later", previous),
             "things": _listing, "confirm": _confirming, "favourite": _choosing,
             "question": _answering, "wrap": _wrapping}
