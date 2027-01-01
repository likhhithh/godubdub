"""How the creator improves itself, using only the plays.

Two parts:
1. Numbers (code). From every attempt so far it estimates how often a persona solves a word whose
   answer was in its full reading ("own"), only in a headline ("headline"), or in nothing it read,
   split by whether crossing words reveal at least half the letters. It picks the word mix most likely
   to put all three personas on 5 or 6, and the creator scores every possible grid with the same rates.
2. Words (Claude). It reads the clues and guesses and rewrites a short list of clue-writing lessons.
"""
import json
from itertools import product

from . import llm
from .config import CREATOR_MODEL, PERSONAS, TARGET, TOPICS, WORDS

BUCKETS = ("own", "headline", "unread, open", "unread, crossed")

START = {
    "version": 0,
    # No view yet on what makes a word easy: just a spread of topics.
    "plan": {"sports/any": 3, "entertainment/any": 3, "current_affairs/any": 2},
    # solved / tried counts, starting from one imaginary solve and one imaginary miss each
    "evidence": {k: {"solved": 0, "tried": 0} for k in BUCKETS},
    "lessons": [],
}

REFLECT_SYSTEM = """You improve a news crossword creator. Three fixed fans played its latest puzzle. Each should solve 5 or 6 of 8.
Fans read full articles on their own topic and only headlines on the rest. The word mix is tuned separately; you own the CLUES.
Look at what each fan guessed and why they missed. Then rewrite the list of clue-writing lessons for the next puzzle, which uses different news.
- At most 6 lessons, each one sentence of at most 25 words.
- Each lesson must be something a writer can do while writing a single clue. Nothing about counting solves per fan, the word mix, or reporting to anyone.
- Keep old ones that still hold, fix or drop ones the evidence contradicts.
- General rules only: no names or answers from this puzzle. Do not invent causes the plays do not show.
Reply with JSON only: {"diagnosis": "two sentences on what happened and why", "lessons": ["..."]}"""


def rates(evidence):
    return {k: (v["solved"] + 1) / (v["tried"] + 2) for k, v in evidence.items()}


def chance_on_target(probabilities):
    dist = [1.0]
    for p in probabilities:
        dist = [(dist[i] * (1 - p) if i < len(dist) else 0) + (dist[i - 1] * p if i else 0) for i in range(len(dist) + 1)]
    return sum(dist[TARGET[0]:TARGET[1] + 1])


def best_plan(evidence):
    """Score every mix of topic x (in a headline / only in the text) and return the best."""
    rate, best = rates(evidence), None
    unread = [evidence[k] for k in BUCKETS if k.startswith("unread")]  # crossings are not known until there is a grid
    missing = (sum(v["solved"] for v in unread) + 1) / (sum(v["tried"] for v in unread) + 2)
    for counts in product(range(5), repeat=6):
        if sum(counts) != WORDS:
            continue
        head, body = dict(zip(TOPICS, counts[:3])), dict(zip(TOPICS, counts[3:]))
        total = [head[t] + body[t] for t in TOPICS]
        if min(total) < 1 or max(total) > 4:
            continue
        score = 1.0
        for topic, _ in PERSONAS.values():
            own = head[topic] + body[topic]
            other_heads = sum(head.values()) - head[topic]
            score *= chance_on_target([rate["own"]] * own + [rate["headline"]] * other_heads
                                      + [missing] * (WORDS - own - other_heads))
        key = (round(score, 6), min(total) - max(total))  # ties go to the more even spread of topics
        if best is None or key > best[0]:
            best = (key, head, body)
    (score, _), head, body = best
    plan = {f"{t}/{v}": n for v, part in (("headline", head), ("body", body)) for t, n in part.items() if n}
    return plan, score


def update(strategy, puzzle, notes, trace):
    """Read the plays, return (new strategy, what changed)."""
    new = json.loads(json.dumps(strategy))
    for play in puzzle["plays"]:
        answers = {w["id"]: w["answer"] for w in puzzle["words"]}
        for a in play["attempts"]:  # words never reached say nothing about difficulty
            bucket = new["evidence"][notes["access"][play["persona"]][a["word"]]]
            bucket["tried"] += 1
            bucket["solved"] += a["guess"] == answers[a["word"]]
    new["plan"], expected = best_plan(new["evidence"])

    lines = [f"{w['id']} {w['answer']} ({w['topic']}, answer in {notes['visibility'][w['id']]}): {w['clue']}" for w in puzzle["words"]]
    for play in puzzle["plays"]:
        lines.append(f"\n{play['persona']}: solved {play['words_solved']}/8, gave up: {play['gave_up']}")
        lines += [f"  {t['word']}: said {t['wanted_to_say'] or 'nothing'} -> "
                  + ("right" if t["right"] else "not backed by their reading, so blank" if t["wanted_to_say"] and not t["allowed_because"] else "wrong")
                  + f" [answer was in: {notes['access'][play['persona']][t['word']]}]" for t in trace[play["persona"]]]
    reply = llm.ask(CREATOR_MODEL, REFLECT_SYSTEM, "CURRENT LESSONS:\n" + ("\n".join("- " + x for x in strategy["lessons"]) or "none")
                    + "\n\nPUZZLE AND PLAYS:\n" + "\n".join(lines))
    answers = {w["answer"] for w in puzzle["words"]}
    from .news import tokens
    new["lessons"] = [str(x) for x in reply.get("lessons", []) if len(str(x)) <= 240 and not tokens(str(x)) & answers][:6]
    new["version"] += 1
    change = {
        "diagnosis": reply.get("diagnosis", ""),
        "solve_rates": {k: [round(rates(strategy["evidence"])[k], 2), round(v, 2)] for k, v in rates(new["evidence"]).items()},
        "plan_before": strategy["plan"], "plan_after": new["plan"], "expected_chance_all_on_target": round(expected, 2),
        "lessons_added": [x for x in new["lessons"] if x not in strategy["lessons"]],
        "lessons_dropped": [x for x in strategy["lessons"] if x not in new["lessons"]],
    }
    return new, change
