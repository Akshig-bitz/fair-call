from itertools import product

from fair import is_fair, love, worth

people = list(love)
things = list(love["Asha"])


def all_splits():
    for owners in product(people, repeat=len(things)):
        split = {p: [] for p in people}
        for thing, owner in zip(things, owners):
            split[owner].append(thing)
        yield split


def happiness(split):
    score = 1
    for p in people:
        score = score * worth(p, split[p])
    return score


every = list(all_splits())
fair = [s for s in every if is_fair(s)]
fair.sort(key=happiness, reverse=True)

print("Possible splits:", len(every))
print("Fair splits:", len(fair))
print()
for split in fair:
    print(happiness(split), split)
print()
print("Best:", fair[0])