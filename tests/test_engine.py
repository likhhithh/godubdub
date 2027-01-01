import json
import unittest

from crossword import creator, fulltext, grid, learn, news, player
from run import checker

SAMPLE = json.load(open("crossword-assignment/sample_puzzle.json"))
LIST = "TRAILER WICKET ALBUM BUDGET MEDAL MERGER ACTOR SINGER CRICKET MINISTER TEST GOAL RUPEE DELHI".split()


def cands():
    t = ("sports", "entertainment", "current_affairs")
    return [{"answer": w, "clue": "x", "clue_words": set(), "topic": t[i % 3], "article": f"A{i}",
             "visibility": ("headline", "body")[i % 2]} for i, w in enumerate(LIST)]


class Grid(unittest.TestCase):
    def test_many_grids_pass_the_official_structure_check(self):
        for seed in range(15):
            rows, words, _ = grid.build(cands(), {("sports", "any"): 3, ("entertainment", "any"): 3, ("current_affairs", "any"): 2}, seed, 300)
            src = {"title": "t", "url": "http://x", "published_date": "2026-12-30"}
            p = {**SAMPLE, "grid": rows, "plays": [], "words": [{**w, "clue": "x", "topic": "sports", "source": src} for w in words]}
            self.assertEqual(checker.check(p), ["need one play per persona"])


    def test_word_cannot_cover_a_shorter_one_inside_it(self):
        cells = {(2 + i, 5): ch for i, ch in enumerate("RENT")}
        self.assertEqual(grid.crossings(cells, "PARENT", 0, 5, "down"), -1)
        self.assertEqual(grid.crossings(cells, "TREND", 2, 4, "across"), 1)


class Choice(unittest.TestCase):
    def test_grid_choice_uses_chance_and_crossings(self):
        placed = [("RENT", 2, 5, "down"), ("TREND", 2, 4, "across")]
        self.assertEqual(grid.crossed_share(placed), {"RENT": 0.25, "TREND": 0.2})
        plan = {("sports", "any"): 3, ("entertainment", "any"): 3, ("current_affairs", "any"): 2}
        _, words, _ = grid.build(cands(), plan, 1, 300, chance=lambda p: float(any(w == "GOAL" for w, *_ in p)))
        self.assertIn("GOAL", [w["answer"] for w in words])


class Player(unittest.TestCase):
    day = {"articles": [{"title": "Last-ball wicket seals win", "text": "A late wicket.", "topic": "sports"},
                        {"title": "New rules", "text": "The budget is out.", "topic": "current_affairs"}]}

    def run_with(self, replies, persona="sports_fan"):
        seen, it = [], iter(replies)
        def ask(model, system, prompt):
            seen.append(system + prompt)
            return next(it)
        return player.play(SAMPLE, self.day, persona, ask), seen

    def test_unread_answer_is_blanked_and_fan_gives_up(self):
        r = [{"word": "2D", "guess": "WICKET", "evidence": "late wicket"},
             {"word": "4D", "guess": "BUDGET", "evidence": "The budget is out"},  # not in a sports fan's reading
             {"word": "1D", "guess": "TRAILER", "evidence": "made up trailer"}, {"word": "3A", "guess": "", "evidence": ""}]
        (play, trace), seen = self.run_with(r)
        self.assertEqual((play["words_solved"], play["gave_up"], len(play["attempts"])), (1, True, 4))
        self.assertEqual(play["attempts"][1]["guess"], "")
        self.assertNotIn("budget is out", seen[0])
        self.assertNotIn("TRAILER", seen[0])

    def test_joined_quotes_count_only_if_a_piece_was_read(self):
        reading = player.as_reading(["When Joe Root morphed. The captain kept quiet."])
        self.assertEqual(player.allowed("ROOT", "When Joe Root morphed; The captain", "____", reading), "read")
        self.assertIsNone(player.allowed("ROOT", "Root is captain; The captain", "____", reading))

    def test_quote_and_answer_must_share_an_article(self):
        reading = player.as_reading(["Kerala star's day out\nUttarakhand were bowled out for just 40", "Qazi loses Bigg Boss final"])
        self.assertEqual(player.allowed("KERALA", "Uttarakhand were bowled out for just 40", "______", reading), "read")
        self.assertIsNone(player.allowed("KERALA", "Qazi loses Bigg Boss final", "______", reading))
        self.assertIsNone(player.allowed("RAPPER", "Qazi loses Bigg Boss final", "______", reading))

    def test_crossing_letters_allow_a_guess(self):
        self.assertEqual(player.allowed("ACTOR", "", "AC_O_", []), "crossing letters")
        self.assertIsNone(player.allowed("ACTOR", "", "A____", []))
        self.assertIsNone(player.allowed("ACTOR", "the actor", "B____", player.as_reading(["The actor"])))


class Learn(unittest.TestCase):
    def test_plan_follows_evidence(self):
        ev = {"own": {"solved": 38, "tried": 40}, "headline": {"solved": 38, "tried": 40}, "unread, open": {"solved": 0, "tried": 30}, "unread, crossed": {"solved": 3, "tried": 10}}
        plan, score = learn.best_plan(ev)
        self.assertEqual(sum(plan.values()), 8)
        self.assertGreater(score, 0.5)
        easy = learn.best_plan({k: {"solved": 40, "tried": 40} for k in ev})[1]
        self.assertLess(easy, 0.1)  # if everything is always solved, no mix can hit 5-6

    def test_chance(self):
        self.assertAlmostEqual(learn.chance_on_target([1] * 5 + [0] * 3), 1)
        self.assertAlmostEqual(learn.chance_on_target([0.5] * 8), (56 + 28) / 256)


class News(unittest.TestCase):
    def test_clean(self):
        def a(title, url="https://www.thehindu.com/x", at="2026-12-29T10:00:00Z"):
            return {"title": title, "url": url, "publishedAt": at, "source": {"name": "s"}, "category": "sports",
                    "description": "d", "content": "body... [900 chars]"}
        got = news.clean([a("India win the final Test match"), a("India win final Test match today"),
                          a("Other day story here", at="2026-12-29T19:00:00Z"), a("Foreign story piece", "https://example.org/x"),
                          a("Blocked publisher piece", "https://indianexpress.com/x"), a("Three killed on road")], "2026-12-29")
        self.assertEqual([x["title"] for x in got], ["India win the final Test match"])
        self.assertEqual((got[0]["text"], got[0]["truncated"]), ("d\nbody", True))

    def test_full_text_extraction(self):
        story = "A long sentence about the match that says what happened. " * 12
        page = '<script type="application/ld+json">' + json.dumps({"@graph": [{"articleBody": story}]}) + "</script>"
        self.assertEqual(fulltext.extract(page), (story.strip(), False))
        self.assertEqual(fulltext.extract(f"<nav><p>{'menu ' * 20}</p></nav><p>{story}</p>"), (story.strip(), False))
        paid = '<script type="application/ld+json">{"isAccessibleForFree": "False"}</script>'
        self.assertTrue(fulltext.extract(paid)[1])

    def test_scandal_is_filtered(self):
        self.assertTrue(creator.UNKIND.search("Cricketer whose estranged wife wants to contest"))
        self.assertFalse(creator.UNKIND.search("Foreign affairs minister visiting Kochi"))

    def test_clue_check(self):
        self.assertFalse(creator.clue_ok("SINGER", "A singer adds dates"))
        self.assertFalse(creator.clue_ok("ELECTION", "Voters electing a new house"))
        self.assertFalse(creator.clue_ok("DUO", "Article's tag for the Kiwis"))
        self.assertTrue(creator.clue_ok("BUDGET", "Annual spending plan for schools"))


if __name__ == "__main__":
    unittest.main()
