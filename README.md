# News crossword that learns

One agent turns a day of Indian news into a 9x9, 8-word crossword. Another plays it as three fans.
The creator uses only those plays to improve itself before the next puzzle. The aim is for each fan to solve 5 or 6 of the 8 words.

## Run it

Needs Python 3.9 or later. There is nothing to install.

```bash
cp .env.example .env            # add your GNews key (gnews.io)
python run.py learn             # all 5 rounds, one command, writes the improvement log
python run.py final             # 3 puzzles on unseen days, learning switched off
python run.py compare           # untrained vs trained creator on the same days
python run.py replay            # show saved puzzles and plays; needs no keys
python crossword-assignment/check_puzzle.py runs/final/final-?.json
python -m unittest tests.test_engine
```

Claude is called through `ANTHROPIC_API_KEY` if it is set, and otherwise through a logged-in
[Claude Code](https://claude.com/claude-code) CLI. Dates can be given by hand, e.g. `python run.py final 2026-12-31`.
Saved model replies are reused, so a repeated run is quick; `--fresh` ignores them.

## How it works

| Step | Done by | File |
|---|---|---|
| Fetch, clean and date the news (India time) | Code; Claude Haiku sorts headlines by topic | `crossword/news.py` |
| Propose answers and clues, rate them, then edit the final 8 clues | Claude Sonnet | `crossword/creator.py` |
| Fit 8 connected words into the grid | Randomised search | `crossword/grid.py` |
| Play as three fans | Claude Haiku, with rules enforced in code | `crossword/player.py` |
| Learn from the plays | Statistics in code; Claude Sonnet writes clue lessons | `crossword/learn.py` |

**Learning.** The creator starts with only a spread of topics. After each round it updates its estimate of how often a fan solves
a word that was in their full reading, only in a headline, or in nothing they read. It then picks the word
mix, and the grid, most likely to put all three fans on 5 or 6. Unread words are split by how many letters crossing words reveal. Separately, Claude reads the misses and rewrites up to six
clue-writing lessons. Each version is saved as `runs/learn/strategy-N.json`.

**Keeping the player honest.** Each fan's prompt holds only what that fan may read. The player never receives the answers: a referee
says "right" or "wrong". A guess counts only if the fan quotes a line from a headline or article it read that also contains the answer, or if at least half the
letters are already filled in. Otherwise it is blanked and counts as a miss. Each word gets one attempt. A fingerprint of the player's code, prompt
and model is logged every round to show it never changed.

**Full articles.** GNews finds the stories for each date. Its free plan cuts the text short, so `crossword/fulltext.py` reads the
full page, but only on sites whose robots.txt allows AI tools, never past a paywall, and only if the length matches what GNews
reports. Stories it can't read in full are dropped, as are those about deaths, crime and disasters. Very long pages are trimmed
at 8,000 characters. With a paid GNews key the full text comes from GNews directly.

## What is not in the repo

Keys and full article text. Puzzle files carry only headlines, links and dates, and traces hold the short lines fans quoted.

## Results

| Folder | What it is |
|---|---|
| `runs/learn` | The 5 rounds, with `improvement_log.md` and every strategy version |
| `runs/final` | The final puzzles |
| `runs/compare` | Untrained and trained creators on the same days |
| `runs/compare` | Untrained against trained. `summary.json`: the two unseen days; `summary-development-days.json`: days used while fixing the design |
| `runs/trial-*` | Earlier full runs, kept for the record: short extracts, then before the grid fix, then before the scandal filter |
