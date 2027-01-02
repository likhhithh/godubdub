# DRAFT: a crossword creator that learns

*(Put this in your own words and delete this line.)*

**What it does.** A creator agent turns one day of Indian news into a 9x9, 8-word crossword. Three fans play it. The creator
learns from those plays only, and aims for each fan to solve 5 or 6 words.

**Key choices**
- **AI for language, code for rules.** Claude Sonnet writes, rates and edits clues. Claude Haiku plays. Plain Python builds grids, enforces
  the rules, keeps score and does the learning maths, because these need to be exact and explainable.
- **Two kinds of learning.** Code estimates how often a fan solves a word that was in their full reading, only in a headline, or unread
  (with few or many crossing letters), then picks the grid most likely to put all three on 5 or 6. Claude also rewrites up to six clue-writing lessons.
- **An honest player.** Early on, the model answered from general knowledge even when told not to. So a guess counts only if the fan quotes
  something it read, from an item containing the answer, or if half the letters are filled in. In the 5 rounds this blocked 24 guesses.
- **Real articles.** GNews finds each day's stories; full pages are read only on sites that allow AI tools.

**What I rejected.** Letting the AI place letters (unreliable); choosing 8 words before fitting them (about 0.15% of tries worked, against 18% when
growing the grid word by word); 250-character extracts (fans must read full articles); testing puzzles on the player before the real attempt (that isn't learning from play).

**What the creator learned.** From no opinion (50% for everything), it came to expect about 95% on words a fan read, 96% on
headline words and 3% on unread ones. It settled on 5 headline words plus one article-only word per topic.

**Did it improve?** In the five rounds, 3, 3, 3, 3 and 1 of the 3 fans were on target. That alone proves little: round 1 was good by luck, as the
model later gave such a grid only a 4% chance. The better test is trained against untrained on the same days:

| | Untrained | Trained |
|---|---|---|
| 5 development days: fans on target | 10 of 15 | 14 of 15 |
| 5 development days: words off target | 7 | 1 |
| 2 unseen days (25 December, 1 January): fans on target | 1 of 6 | 6 of 6 |
| 2 unseen days: words off target | 7 | 0 |

I used the development days to find design flaws, so only the unseen days are a clean test, and two days is a small one. Final puzzle 1 (31 December) was one of the development days; the creator never learned from it. This was my fourth full set of rounds. The first used short
extracts. The second showed no real gain (10 of 15 against 8 of 15), which led me to a flaw: the creator ignored overlaps between fans' reading and crossing
letters. The third came before a filter for scandal stories. All are in `runs/`. No run was edited between its rounds.

**Where the player is unlike a real person.** It remembers everything it read and almost never misses a word it has seen, so difficulty depends mostly on
*what* was read, not on how clever the clue is. It barely uses general knowledge, gets one try per word, and never gets bored. Real
people forget, half-remember, and know things from before today. I would test with real players next.
