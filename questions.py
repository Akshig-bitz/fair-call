import random
from itertools import combinations, product

from fair import love

people = ["You", "Riya"]
things = ["ring", "piano", "clock", "camera"]
riya_secret = love["Riya"]  # only used to answer for Riya


def worth(values, pile):
    return sum(values[t] for t in pile)


def random_person():
    return {t: random.random() for t in things}


def happy(values, mine, theirs):
    for removed in theirs:
        rest = [t for t in theirs if t != removed]
        if worth(values, mine) < worth(values, rest):
            return False
    return True


def all_splits():
    for owners in product(people, repeat=len(things)):
        yield {p: [t for t, o in zip(things, owners) if o == p] for p in people}


def all_questions():
    piles = [[t] for t in things] + [list(c) for c in combinations(things, 2)]
    return [(a, b) for a, b in combinations(piles, 2) if not set(a) & set(b)]


def best_question(person):
    def unevenness(question):
        a, b = question
        says_a = sum(worth(g, a) > worth(g, b) for g in guesses[person])
        return abs(says_a / len(guesses[person]) - 0.5)
    return min(all_questions(), key=unevenness)


def chance_fair(split):
    chance = 1
    for me, other in [("You", "Riya"), ("Riya", "You")]:
        good = sum(happy(g, split[me], split[other]) for g in guesses[me])
        chance = chance * good / len(guesses[me])
    return chance


def liked(split):
    score = 1
    for p in people:
        score = score * sum(worth(g, split[p]) for g in guesses[p])
    return score


def ask(person, a, b):
    if person == "Riya":
        return worth(riya_secret, a) > worth(riya_secret, b)
    while True:
        reply = input(f"Would you rather have (1) {' + '.join(a)}  or  (2) {' + '.join(b)}? ")
        if reply.strip() in ["1", "2"]:
            return reply.strip() == "1"
        print("Please type 1 or 2.")


guesses = {p: [random_person() for _ in range(3000)] for p in people}

for turn in range(1, 5):
    for person in people:
        a, b = best_question(person)
        prefers_a = ask(person, a, b)
        guesses[person] = [g for g in guesses[person]
                           if (worth(g, a) > worth(g, b)) == prefers_a]
    print(f"   (guesses still possible for you: {len(guesses['You'])})")

splits = list(all_splits())
top = max(chance_fair(s) for s in splits)
good = [s for s in splits if chance_fair(s) >= top - 0.02]
best = max(good, key=liked)

print()
print("You get:", best["You"])
print("Riya gets:", best["Riya"])
print(f"Chance this is fair to both: {chance_fair(best):.0%}")