"""Fit 8 connected words into a 9x9 grid: randomised placement with many restarts. No AI."""
import random

from .config import SIZE, WORDS

STEP = {"across": (0, 1), "down": (1, 0)}


def crossings(cells, word, r, c, d):
    """How many existing letters the word would cross there, or -1 if it can't go there."""
    dr, dc = STEP[d]
    n = len(word)
    if r < 0 or c < 0 or r + dr * (n - 1) >= SIZE or c + dc * (n - 1) >= SIZE:
        return -1
    if (r - dr, c - dc) in cells or (r + dr * n, c + dc * n) in cells:
        return -1
    hits = 0
    for i, letter in enumerate(word):
        y, x = r + dr * i, c + dc * i
        old = cells.get((y, x))
        if old is not None:
            if old != letter or (i + 1 < n and (y + dr, x + dc) in cells):
                return -1  # two filled cells in a row means lying on top of another word
            hits += 1
        elif (y + dc, x + dr) in cells or (y - dc, x - dr) in cells:
            return -1  # a new letter may not touch a neighbour: that would spell a stray word
    return -1 if hits == n else hits


def clash(x, y):
    """Two entries that can't share a puzzle: same story, same answer, or one clue gives the other away."""
    return (x["article"] == y["article"] or x["answer"] == y["answer"]
            or x["answer"] in y["clue_words"] or y["answer"] in x["clue_words"])


def grow(candidates, plan, rng, strict):
    """Grow one grid word by word, taking only words that fit both the space and the plan.

    With strict=False a word outside the plan may be used when nothing in the plan fits.
    Returns (placements, words outside the plan), or None at a dead end.
    """
    left, cells, placed, chosen, off = dict(plan), {}, [], [], 0

    def slot(x):
        return next((k for k in ((x["topic"], x["visibility"]), (x["topic"], "any")) if left.get(k)), None)

    def put(x, r, c, d):
        nonlocal off
        for i, letter in enumerate(x["answer"]):
            cells[r + STEP[d][0] * i, c + STEP[d][1] * i] = letter
        placed.append((x["answer"], r, c, d))
        chosen.append(x)
        if slot(x):
            left[slot(x)] -= 1
        else:
            off += 1

    pool = candidates[:]
    rng.shuffle(pool)
    first = next((x for x in pool if slot(x)), pool[0])
    d, n = rng.choice(("across", "down")), len(first["answer"])
    along, side = rng.randint(0, SIZE - n), rng.randint(0, SIZE - 1)
    put(first, *((side, along) if d == "across" else (along, side)), d)

    while len(placed) < WORDS:
        options = []
        for in_plan in (True,) if strict else (True, False):
            for x in pool:
                if bool(slot(x)) != in_plan or any(clash(x, y) for y in chosen):
                    continue
                word, spots = x["answer"], []
                for (y, z), letter in cells.items():
                    for i, ch in enumerate(word):
                        if ch == letter:
                            for d, (dr, dc) in STEP.items():
                                n = crossings(cells, word, y - dr * i, z - dc * i, d)
                                if n > 0:
                                    spots.append((n + rng.random(), y - dr * i, z - dc * i, d))
                if spots:
                    options.append((max(spots), x))
                    if len(options) == 5:  # compare a few words, not all, to stay quick and varied
                        break
            if options:
                break
        if not options:
            return None
        (_, r, c, d), x = max(options, key=lambda o: o[0])
        put(x, r, c, d)
    return placed, off


def finish(placed):
    """Rows of the grid plus each word's standard number and 1-based position."""
    cells = {}
    for word, r, c, d in placed:
        for i, letter in enumerate(word):
            cells[r + STEP[d][0] * i, c + STEP[d][1] * i] = letter
    rows = ["".join(cells.get((r, c), "#") for c in range(SIZE)) for r in range(SIZE)]
    number = {s: i + 1 for i, s in enumerate(sorted({(r, c) for _, r, c, _ in placed}))}
    words = [{"id": f"{number[r, c]}{d[0].upper()}", "direction": d, "row": r + 1, "col": c + 1, "answer": w}
             for w, r, c, d in placed]
    words.sort(key=lambda w: (int(w["id"][:-1]), w["id"][-1]))
    return rows, words


def crossed_share(placed):
    """answer -> the share of its letters that belong to another word too."""
    used = {}
    for w, r, c, d in placed:
        for i in range(len(w)):
            cell = (r + STEP[d][0] * i, c + STEP[d][1] * i)
            used[cell] = used.get(cell, 0) + 1
    return {w: sum(used[r + STEP[d][0] * i, c + STEP[d][1] * i] > 1 for i in range(len(w))) / len(w) for w, r, c, d in placed}


def build(candidates, plan, seed, tries=1500, chance=lambda placed: 0):
    """The best of many random grids: highest chance of landing every fan on target (in steps of 0.05),
    then closest to the plan, then best-rated words and most crossings.

    plan maps (topic, visibility) -> count; visibility may be "any".
    Returns (grid rows, words, how many words are outside the plan).
    """
    rng, rating = random.Random(seed), {x["answer"]: x.get("rating", 0) for x in candidates}
    for strict in (True, False):
        best, best_score = None, None
        for _ in range(tries):
            grown = grow(candidates, plan, rng, strict)
            if not grown:
                continue
            placed, off = grown
            letters = sum(len(w) for w, *_ in placed)
            filled = len({(r + STEP[d][0] * i, c + STEP[d][1] * i) for w, r, c, d in placed for i in range(len(w))})
            quality = sum(rating.get(w, 0) for w, *_ in placed)
            score = (round(chance(placed) * 20), -off, quality + letters - filled, letters)
            if best_score is None or score > best_score:
                best, best_score = placed, score
        if best:
            return (*finish(best), -best_score[1])
    raise RuntimeError("no grid found for these candidates")
