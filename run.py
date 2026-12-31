"""python run.py learn | final | compare | replay | fetch DATE...   (see README)"""
import argparse
import importlib.util
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from crossword import creator, learn, llm, news, player
from crossword.config import FINAL_DATES, LEARN_DATES, ROOT, RUNS, TARGET

spec = importlib.util.spec_from_file_location("check_puzzle", ROOT / "crossword-assignment" / "check_puzzle.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def one_puzzle(date, strategy, puzzle_id):
    day = news.load_day(date)
    puzzle, notes = creator.create(day, strategy, puzzle_id)
    puzzle["plays"], trace = player.play_all(puzzle, day)
    errors = checker.check(puzzle)
    if errors:
        raise RuntimeError(f"{puzzle_id} fails check_puzzle.py: {errors}")
    notes["full_text"] = day["full_text"]
    return puzzle, notes, trace


def scores(puzzle):
    return {p["persona"]: p["words_solved"] for p in puzzle["plays"]}


def on_target(s):
    return sum(TARGET[0] <= n <= TARGET[1] for n in s.values())


def miss_distance(s):
    """Words away from the 5-6 band, summed over personas. 0 is perfect."""
    return sum(max(TARGET[0] - n, 0, n - TARGET[1]) for n in s.values())


def show(puzzle, answers=True):
    print(f"\n{puzzle['puzzle_id']}  ({puzzle['news_date']})")
    print("\n".join("  " + " ".join(row.replace("#", ".")) for row in puzzle["grid"]))
    for w in puzzle["words"]:
        print(f"  {w['id']:>3} {w['clue']} ({len(w['answer'])})" + (f"  {w['answer']}" if answers else ""))
    print("  solved: " + ", ".join(f"{k} {v}/8" for k, v in scores(puzzle).items()))


def markdown(entries):
    out = ["# Improvement log", "", "Written by `run.py learn`. Target: each persona solves 5 or 6 of 8.", "",
           "| Round | News date | Sports fan | Entertainment fan | Current affairs fan | On target | Words off target |",
           "|---|---|---|---|---|---|---|"]
    for e in entries:
        s = e["solved"]
        out.append(f"| {e['round']} | {e['news_date']} | {s['sports_fan']} | {s['entertainment_fan']} | "
                   f"{s['current_affairs_fan']} | {on_target(s)}/3 | {miss_distance(s)} |")
    for e in entries:
        c = e["change"]
        fmt = lambda plan: ", ".join(f"{n} {k.replace('/', ' ').replace('_', ' ')}" for k, n in plan.items())
        out += ["", f"## Round {e['round']} ({e['news_date']})", "",
                f"**What happened:** {c['diagnosis']}", "",
                "**Estimated chance of solving a word, before -> after:** " + "; ".join(
                    f"{k} {a} -> {b}" for k, (a, b) in c["solve_rates"].items()), "",
                f"**Word mix:** {fmt(c['plan_before'])} -> {fmt(c['plan_after'])}", ""]
        out += [f"- Lesson added: {x}" for x in c["lessons_added"]] + [f"- Lesson dropped: {x}" for x in c["lessons_dropped"]]
        out += ["", f"Player fingerprint: `{e['player']}`. Articles: {'full text' if e['full_text'] else 'short extracts only'}."]
    return "\n".join(out) + "\n"


def cmd_learn(args):
    folder, strategy, entries = RUNS / args.name, learn.START, []
    save(folder / "strategy-0.json", strategy)
    for n, date in enumerate(args.dates or LEARN_DATES, 1):
        print(f"\n--- round {n}: {date}")
        puzzle, notes, trace = one_puzzle(date, strategy, f"round-{n}")
        strategy, change = learn.update(strategy, puzzle, notes, trace)
        entries.append({"round": n, "news_date": date, "solved": scores(puzzle), "on_target": on_target(scores(puzzle)),
                        "gave_up": {p["persona"]: p["gave_up"] for p in puzzle["plays"]},
                        "player": player.fingerprint(), "full_text": notes["full_text"], "change": change})
        save(folder / f"round-{n}.json", puzzle)
        save(folder / f"round-{n}-trace.json", {"notes": notes, "trace": trace})
        save(folder / f"strategy-{n}.json", strategy)
        save(folder / "improvement_log.json", entries)
        (folder / "improvement_log.md").write_text(markdown(entries))
        show(puzzle)
        print(f"  next mix: {strategy['plan']}")
    save(folder / "strategy-final.json", strategy)


def trained(name):
    path = RUNS / name / "strategy-final.json"
    if not path.exists():
        sys.exit("No trained creator yet: run `python run.py learn` first.")
    return json.loads(path.read_text())


def cmd_final(args):
    strategy = trained(args.name)  # frozen: no learning here
    dates = args.dates or FINAL_DATES
    for date in dates:
        news.load_day(date)  # one at a time, to respect the GNews rate limit
    with ThreadPoolExecutor(3) as pool:  # days don't affect each other
        results = list(pool.map(lambda x: one_puzzle(x[1], strategy, f"final-{x[0]}"), enumerate(dates, 1)))
    for n, (puzzle, notes, trace) in enumerate(results, 1):
        save(RUNS / "final" / f"final-{n}.json", puzzle)
        save(RUNS / "final" / f"final-{n}-trace.json", {"notes": notes, "trace": trace})
        show(puzzle)


def cmd_compare(args):
    """Untrained and trained creators on the same days, with the same player."""
    rows, table = [], {"untrained": learn.START, "trained": trained(args.name)}
    dates = args.dates or FINAL_DATES
    for date in dates:
        news.load_day(date)  # one at a time, to respect the GNews rate limit
    jobs = [(date, label) for date in dates for label in table]
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda j: one_puzzle(j[0], table[j[1]], f"compare-{j[1]}-{j[0]}")[0], jobs))
    for (date, label), puzzle in zip(jobs, results):
        save(RUNS / "compare" / f"{date}-{label}.json", puzzle)
        s = scores(puzzle)
        rows.append({"date": date, "creator": label, "solved": s, "on_target": on_target(s), "off_by": miss_distance(s)})
        print(f"{date} {label:>9}: {list(s.values())}  on target {on_target(s)}/3  words off {miss_distance(s)}")
    for label in table:
        mine = [r for r in rows if r["creator"] == label]
        print(f"{label}: {sum(r['on_target'] for r in mine)}/{3 * len(mine)} on target, "
              f"{sum(r['off_by'] for r in mine)} words off in total")
    save(RUNS / "compare" / "summary.json", rows)


def cmd_replay(args):
    files = [Path(f) for f in args.dates] or sorted(RUNS.glob(f"{args.name}/round-?.json")) + sorted(RUNS.glob("final/final-?.json"))
    for f in files:
        puzzle = json.loads(f.read_text())
        show(puzzle)
        answer = {w["id"]: w["answer"] for w in puzzle["words"]}
        for p in puzzle["plays"]:
            print(f"  {p['persona']}: " + " ".join(
                a["word"] + ("+" if a["guess"] == answer[a["word"]] else f"-({a['guess'] or 'blank'})") for a in p["attempts"])
                + ("  gave up" if p["gave_up"] else ""))


def cmd_fetch(args):
    for date in args.dates or LEARN_DATES:
        day = news.load_day(date, refetch=args.refetch)
        print(date, len(day["articles"]), "articles,", "full text" if day["full_text"] else "short extracts only")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["learn", "final", "compare", "replay", "fetch"])
    ap.add_argument("dates", nargs="*", help="dates as YYYY-MM-DD (or puzzle files, for replay)")
    ap.add_argument("--name", default="learn", help="folder under runs/ for the learning run")
    ap.add_argument("--fresh", action="store_true", help="ignore saved model replies")
    ap.add_argument("--refetch", action="store_true", help="fetch: download again even if saved")
    a = ap.parse_args()
    llm.FRESH = a.fresh
    try:
        globals()["cmd_" + a.command](a)
    except (news.NewsError, RuntimeError) as e:
        sys.exit(f"Stopped: {e}")
