"""Try the engine on many made-up families whose true feelings we know.

The engine never sees the true feelings. It only hears their answers.
At the end we check its split against the truth.

Run:  python simulate.py
"""
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from functools import partial

import numpy as np

from engine import FairSplit


def worth(values, things):
    return sum(values[t] for t in things)


def answer(engine, question, values):
    """Reply to a question the way someone with these true values would."""
    a, b = worth(values, question.a), worth(values, question.b)
    if a >= b:
        engine.prefers(question.person, question.a, question.b)
    else:
        engine.prefers(question.person, question.b, question.a)


def truly_fair(split, truth):
    return all(worth(truth[p], split[p]) >= worth(truth[p], split[q] - {g}) - 1e-9
               for p in split for q in split if p != q for g in split[q])


def truly_no_envy(split, truth):
    return all(worth(truth[p], split[p]) >= worth(truth[p], split[q]) - 1e-9
               for p in split for q in split)


def happiness(split, truth):
    """One number for how well a split suits everyone (1.0 is the best fair split)."""
    return float(np.prod([worth(truth[p], split[p]) for p in split]) ** (1 / len(split)))


def best_happiness(engine, truth):
    splits = (engine._split(row) for row in range(len(engine._splits)))
    return max(happiness(s, truth) for s in splits if truly_fair(s, truth))


def run_family(people, items, seed, limit=80):
    rng = np.random.default_rng(seed)
    truth = {p: dict(zip(items, rng.dirichlet(np.ones(len(items))))) for p in people}
    engine = FairSplit(people, items, seed=seed)
    for p in people:
        engine.favourite(p, max(items, key=truth[p].get))
    asked, waits = {p: 1 for p in people}, []
    for _ in range(limit):
        start = time.perf_counter()
        split, question = engine.step()
        waits.append(time.perf_counter() - start)
        if split or question is None:
            break
        asked[question.person] += 1
        answer(engine, question, truth[question.person])
    return engine, split, truth, asked, waits


def _one(people, items, seed):
    engine, split, truth, asked, waits = run_family(people, items, seed)
    quality = happiness(split, truth) / best_happiness(engine, truth) if split else None
    return split, truth, asked, waits, quality


if __name__ == "__main__":
    families = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    print("people items | solved  truly fair  no envy at all | quality vs best | questions each (avg, worst) | wait (avg, worst)")
    for n, m in [(2, 4), (2, 6), (2, 8), (3, 5), (3, 6), (3, 8)]:
        people, items = ["Asha", "Riya", "Kabir"][:n], [f"item{k}" for k in range(m)]
        solved = fair = free = 0
        counts, waits, good = [], [], []
        with ProcessPoolExecutor() as pool:
            results = list(pool.map(partial(_one, people, items), range(families)))
        for split, truth, asked, w, quality in results:
            counts += asked.values()
            waits += w
            if split:
                solved += 1
                good.append(quality)
                fair += truly_fair(split, truth)
                free += truly_no_envy(split, truth)
        print(f"{n:^6} {m:^5} | {solved:>3}/{families}  {fair:>3}/{solved}      {free:>3}/{solved}         | {np.mean(good):>8.0%}        | "
              f"{np.mean(counts):>8.1f}, {max(counts):<3}             | {np.mean(waits):.2f}s, {max(waits):.2f}s")
