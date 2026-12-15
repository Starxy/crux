"""Recheck the synthetic readings and the shortest distinguishing experiments, offline."""

from functools import lru_cache
from itertools import combinations, product
import csv
from pathlib import Path


HERE = Path(__file__).resolve().parent
VERSIONS = ("H3", "H4", "H5", "H6")
PAIRS = tuple(combinations(range(len(VERSIONS)), 2))


def rows(name):
    with (HERE / name).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def step(balance, x):
    available = balance + x
    y = min(3, available)
    return y, min(4, available - y)


@lru_cache(maxsize=None)
def last_four(history):
    """Rebuild H5/H6 from the four previous inputs. The current input is fifth."""
    a = b = 0
    for x in history:
        a = step(a, x)[1]
        b = step(b, min(6, x))[1]
    return a, b


def advance(previous, x):
    full, limited, history = previous
    recent, recent_limited = last_four(history)
    a, next_full = step(full, x)
    b, next_limited = step(limited, min(6, x))
    c = step(recent, x)[0]
    d = step(recent_limited, min(6, x))[0]
    return (a, b, c, d), (next_full, next_limited, (*history[-3:], x))


START = (0, 0, ())


def verify_readings():
    observed = rows("observed.csv")
    heldout = rows("heldout.csv")
    predictions = rows("predictions.csv")
    revealed = rows("revealed.csv")
    assert len(observed) == 36 and len(heldout) == len(predictions) == len(revealed) == 27
    histories = {}
    hits = dict.fromkeys(VERSIONS, 0)
    for i, row in enumerate(observed + heldout):
        series = row["series"]
        t, previous = histories.get(series, (0, START))
        assert int(row["t"]) == t
        values, current = advance(previous, int(row["x"]))
        histories[series] = t + 1, current
        if i < len(observed):
            assert values == (int(row["y"]),) * 4
            continue
        position = i - len(observed)
        prediction, truth = predictions[position], revealed[position]
        assert all(row[k] == prediction[k] == truth[k] for k in ("series", "t", "x"))
        actual = int(truth["y"])
        assert values == tuple(int(prediction[h]) for h in VERSIONS)
        for h, y in zip(VERSIONS, values):
            hits[h] += y == actual
        if len(set(values)) > 1:
            print("Divergence", series, t, values, "observed", actual)
    print("Held-out matches", hits)
    assert tuple(hits.values()) == (27, 27, 26, 26)


def shortest_design():
    # Identical states and previously distinguished pairs admit identical continuations.
    # Keep the cheapest input prefix per such key; never prune based on Elo.
    frontier = {(START, 0): (0, ())}
    for length in range(1, 10):
        updated = {}
        for (state, seen), (total, prefix) in frontier.items():
            for x in range(8):
                values, after = advance(state, x)
                mask = seen
                for bit, (i, j) in enumerate(PAIRS):
                    if values[i] != values[j]:
                        mask |= 1 << bit
                key = after, mask
                proposal = total + x, prefix + (x,)
                if key not in updated or proposal < updated[key]:
                    updated[key] = proposal
        frontier = updated
        count, cost, choice = min(
            (-mask.bit_count(), total, prefix)
            for (_, mask), (total, prefix) in frontier.items()
        )
        print(length, "steps, separated pairs", -count, "input sum", cost, choice)
        if -count == len(PAIRS):
            return choice


def two_survivors(inputs):
    state = START
    for x in inputs:
        values, state = advance(state, x)
        if values[0] != values[1]:
            return True
    return False


if __name__ == "__main__":
    verify_readings()
    best = shortest_design()
    assert best == (4, 3, 3, 3, 3, 0, 7, 0, 0)
    for n in range(1, 4):
        valid = [xs for xs in product(range(8), repeat=n) if two_survivors(xs)]
        print(n, "steps, distinct H3/H4 predictions", len(valid))
        if valid:
            break
    assert min(valid, key=sum) == (7, 0, 0)
    # Replay the separate probe after both forecasts. Never add it to the blind score.
    control = START
    traces = []
    for x in (7, 0, 0):
        outputs, control = advance(control, x)
        traces.append(outputs[:2])
    print("Probe H3/H4", *zip(*traces))
    assert traces == [(3, 3), (3, 3), (1, 0)]
