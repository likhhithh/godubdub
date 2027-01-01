"""The creator: turns a day's news into a puzzle by following its current strategy."""
import re
from concurrent.futures import ThreadPoolExecutor

from . import grid, learn, llm
from .config import CREATOR_MODEL, PERSONAS, TOPICS
from .news import full_texts, headlines, tokens

WRITE_SYSTEM = """You write a daily news crossword for Indian readers. From the articles given, propose answers with clues.

ANSWERS
- One word, 3 to 9 letters, A-Z only, spelled exactly as it appears in the article (headline or text).
- Worth finding: people, teams, places, films, companies, or lively nouns at the heart of the story. Not filler such as SAID, NEWS or YEAR, and not obscure passers-by.
- Prefer common letters and a spread of lengths, with plenty of 4 to 6 letter words, so they can cross.

CLUES
- At most 14 words. Tie the clue to today's story so that someone who read it can get exactly one answer.
- Rephrase; never copy the headline. Never use the answer, part of it, or a word with the same root.
- Accurate to the article, with a light touch of wit where it fits. Must match the answer's number and part of speech.
- Skip deaths, crime, disasters and anything unkind.

Reply with JSON only: {"candidates": [{"article": "A3", "answer": "WORD", "clue": "..."}]}"""

JUDGE_SYSTEM = """You are a demanding crossword editor. Rate each entry for how much an Indian news reader would enjoy it, 1 to 5.
5: a lively answer central to the story, and a crisp, accurate clue with one clear answer.
3: acceptable. 2: dull or incidental answer, or a vague clue. 1: wrong, unfair or pointless.
Give 2 or less to answers that are just a passing word in the article, to clues that could fit several answers, and to
clues that talk about "the article" or "the headline". Reply with JSON only: {"ratings": {"ANSWER": 4}}"""

EDIT_SYSTEM = """You are the editor of a news crossword. For each entry you get the answer, a draft clue and the source text.
Keep a clue that is good. Rewrite it if it is wrong, vague, clumsy, fits other words equally well, or gives the answer away.
Clues: at most 14 words, accurate to the source, tied to the story, never containing the answer or a word with the same root.
Never mention the article, report or headline itself. Use a fill-in-the-blank for at most two entries.
Follow the house lessons if any are given. Reply with JSON only: {"clues": {"ANSWER": "final clue"}}"""


# Scandal and family rows: news, but not fun to solve
UNKIND = re.compile(r"\b(estranged|divorc\w*|smear\w*|alleg\w*|affair|incest\w*|misogyn\w*|sexual\w*|nude|obscen\w*|"
                    r"married (his|her) (daughter|son)|dowry|custody|bodysham\w*|slur\w*|leaked)\b", re.I)


def lessons_text(strategy):
    if not strategy["lessons"]:
        return ""
    return "\n\nHOUSE LESSONS (learned from how past puzzles were played):\n" + "\n".join("- " + x for x in strategy["lessons"])


def clue_ok(answer, clue):
    """Reject clues that contain the answer or share its stem."""
    flat = re.sub(r"[^a-z]", "", clue.lower())
    stem = answer.lower()[:max(4, len(answer) - 2)]
    if re.search(r"\b(article|headline|report)('s|’s)?\b", clue, re.I):
        return False
    return 8 <= len(clue) <= 120 and answer.lower() not in flat and not any(
        w.lower().startswith(stem) for w in re.findall(r"[A-Za-z]+", clue))


def candidates_for(day, topic, strategy):
    plan = strategy["plan"]
    want = {v: plan.get(f"{topic}/{v}", 0) for v in ("headline", "body", "any")}
    if want["any"]:
        ask_for = "Propose 16 candidates."
    else:
        n = {v: max(6, 5 * want[v]) for v in ("headline", "body")}
        ask_for = (f"Propose {n['headline']} candidates whose answer appears in one of today's headlines, and {n['body']} whose "
                   "answer appears only in an article's text and in none of today's headlines.")
    articles = full_texts(day, topic)
    prompt = ("ALL OF TODAY'S HEADLINES:\n" + "\n".join("- " + h for h in headlines(day)) + "\n\nARTICLES TO USE:\n"
              + "\n\n".join(f"[{a['id']}] {a['title']}\n{a['text']}" for a in articles)
              + f"\n\n{ask_for} Use as many different articles as you can.")
    reply = llm.ask(CREATOR_MODEL, WRITE_SYSTEM + lessons_text(strategy), prompt)
    by_id, in_headlines, out = {a["id"]: a for a in articles}, tokens(" ".join(headlines(day))), {}
    for x in reply.get("candidates", []):
        answer, clue = str(x.get("answer", "")).upper().strip(), str(x.get("clue", "")).strip()
        art = by_id.get(x.get("article"))
        if not art or not re.fullmatch(r"[A-Z]{3,9}", answer) or not clue_ok(answer, clue):
            continue
        if answer not in tokens(art["title"] + " " + art["text"]):
            continue  # must really come from that day's article
        out.setdefault(answer, {"answer": answer, "clue": clue, "clue_words": tokens(clue), "topic": topic,
                                "article": art["id"], "visibility": "headline" if answer in in_headlines else "body"})
    return list(out.values())


def best_rated(cands, day):
    """The creator's own quality check. It sees no plays and knows nothing about the player."""
    titles = {a["id"]: a["title"] for a in day["articles"]}
    listing = "\n".join(f"{x['answer']} | {x['clue']} | story: {titles[x['article']]}" for x in cands)
    ratings = llm.ask(CREATOR_MODEL, JUDGE_SYSTEM, listing).get("ratings", {})
    for x in cands:
        x["rating"] = int(ratings.get(x["answer"], 1))
    cands = [x for x in cands if not UNKIND.search(f"{x['answer']} {x['clue']} {titles[x['article']]}")]
    good = [x for x in cands if x["rating"] >= 3]
    return good if len(good) >= 20 else sorted(cands, key=lambda x: -x["rating"])[:20]


def access(day):
    """For each persona and answer: was it in their full reading ("own"), only in a headline ("headline"), or in nothing
    they read? Unread words are split by whether crossing words reveal at least half the letters.

    This uses only the persona table in the brief, not anything about how the player works.
    """
    heads = tokens(" ".join(headlines(day)))
    own = {p: tokens(" ".join(a["title"] + " " + a["text"] for a in full_texts(day, t))) for p, (t, _) in PERSONAS.items()}
    return lambda placed: {p: {w: "own" if w in own[p] else "headline" if w in heads else
                               "unread, crossed" if share >= 0.5 else "unread, open"
                               for w, share in grid.crossed_share(placed).items()} for p in PERSONAS}


def create(day, strategy, puzzle_id):
    with ThreadPoolExecutor(3) as pool:
        cands = [x for part in pool.map(lambda t: candidates_for(day, t, strategy), TOPICS) for x in part]
    cands = best_rated(cands, day)
    plan = {tuple(k.split("/")): n for k, n in strategy["plan"].items() if n}
    find = access(day)
    rate = learn.rates(strategy["evidence"])

    def chance(placed):  # with no evidence yet every grid scores the same, so this does nothing in round 1
        score = 1.0
        for seen in find(placed).values():
            score *= learn.chance_on_target([rate[b] for b in seen.values()])
        return score

    rows, words, off = grid.build(cands, plan, seed=day["date"], chance=chance)
    placed = [(w["answer"], w["row"] - 1, w["col"] - 1, w["direction"]) for w in words]
    seen, ids = find(placed), {w["answer"]: w["id"] for w in words}
    info, arts = {x["answer"]: x for x in cands}, {a["id"]: a for a in day["articles"]}

    entries = "\n\n".join(f"ANSWER: {w['answer']}\nDRAFT: {info[w['answer']]['clue']}\nSOURCE: "
                          f"{arts[info[w['answer']]['article']]['title']}\n{arts[info[w['answer']]['article']]['text'][:2500]}"
                          for w in words)
    edited = llm.ask(CREATOR_MODEL, EDIT_SYSTEM + lessons_text(strategy), entries).get("clues", {})
    answers = {w["answer"] for w in words}
    for w in words:
        x = info[w["answer"]]
        art, new = arts[x["article"]], str(edited.get(w["answer"], "")).strip()
        good = clue_ok(w["answer"], new) and not UNKIND.search(new) and not (tokens(new) & answers)
        w.update(clue=new if good else x["clue"], topic=x["topic"],
                 source={"title": art["title"], "url": art["url"], "published_date": day["date"]})
    puzzle = {"puzzle_id": puzzle_id, "news_date": day["date"], "grid": rows, "words": words, "plays": []}
    notes = {"candidates": len(cands), "off_plan": off, "predicted_chance_all_on_target": round(chance(placed), 2),
             "access": {p: {ids[a]: b for a, b in s.items()} for p, s in seen.items()},
             "visibility": {w["id"]: info[w["answer"]]["visibility"] for w in words}}
    return puzzle, notes
