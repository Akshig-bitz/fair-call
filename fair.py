# How much each person secretly loves each thing (made-up numbers)
love = {
    "Asha": {"ring": 50, "piano": 20, "clock": 20, "camera": 10},
    "Riya": {"ring": 40, "piano": 35, "clock": 5, "camera": 20},
}


def worth(person, things):
    return sum(love[person][t] for t in things)


def is_fair(split):
    for me in split:
        for other in split:
            if me == other:
                continue
            for removed in split[other]:
                rest = [t for t in split[other] if t != removed]
                if worth(me, split[me]) < worth(me, rest):
                    return False
    return True


if __name__ == "__main__":
    split = {"Asha": ["ring", "clock"], "Riya": ["piano", "camera"]}
    print(split)
    print("  Fair?", is_fair(split))