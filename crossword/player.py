"""The player: three personas with fixed prompts, a fixed model and no memory between puzzles.

It never receives the answers. The Referee holds them, says only "right" or "wrong", and
enforces the rules in code: what counts as a miss, when to give up, and that a guess must be
backed by something this persona actually read.
"""
import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import llm
from .config import PERSONAS, PLAYER_MODEL
from .grid import STEP
from .news import full_texts, headlines, tokens

SYSTEM = """You are a {name} doing a small news crossword. This is everything you read in today's news.

HEADLINES YOU SAW:
{headlines}

ARTICLES YOU READ IN FULL:
{articles}

HOW TO PLAY
- Each turn, choose the one unsolved clue you feel surest about and guess it.
- Rely only on the reading above and the letters already in the grid. Do not use anything else you know about the news.
- The guess must fit the length and the known letters.
- In "evidence", copy one short, continuous piece of your reading, containing the answer, that made you think of the answer. Leave it empty if there are none.
- If you have no idea for any remaining clue, choose one and leave "guess" empty.

Reply with JSON only: {{"word": "3A", "guess": "ANSWER", "evidence": "exact words from the reading"}}"""


def squash(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def as_reading(texts):
    return [(squash(t), tokens(t)) for t in texts]


def fingerprint():
    """Changes if the player's code, prompt, model or persona rules change. Logged every round."""
    return hashlib.sha256(Path(__file__).read_bytes() + repr((PLAYER_MODEL, PERSONAS)).encode()).hexdigest()[:12]


class Referee:
    """Knows the answers; the player does not."""

    def __init__(self, puzzle, limit):
        self.words = {w["id"]: w for w in puzzle["words"]}
        self.limit, self.streak = limit, 0
        self.attempts, self.solved, self.letters = [], set(), {}

    def open_words(self):
        done = {a["word"] for a in self.attempts}
        return [w for w in self.words if w not in done]

    def over(self):
        return self.streak >= self.limit or not self.open_words()

    def cells(self, w):
        dr, dc = STEP[w["direction"]]
        return [(w["row"] + dr * i, w["col"] + dc * i) for i in range(len(w["answer"]))]

    def pattern(self, word_id):
        return "".join(self.letters.get(c, "_") for c in self.cells(self.words[word_id]))

    def view(self):
        """All the player sees: clues, lengths and the letters it has earned."""
        lines = [f'{i}: "{self.words[i]["clue"]}" ({len(self.words[i]["answer"])} letters) {self.pattern(i)}'
                 for i in self.open_words()]
        past = [f"{a['word']}: {a['guess'] or '(blank)'} - {'right' if a['word'] in self.solved else 'wrong'}"
                for a in self.attempts]
        return "YOUR TURNS SO FAR:\n" + ("\n".join(past) or "none") + "\n\nUNSOLVED CLUES:\n" + "\n".join(lines)

    def guess(self, word_id, text):
        right = text == self.words[word_id]["answer"]
        self.attempts.append({"word": word_id, "guess": text})
        if right:
            self.solved.add(word_id)
            self.letters.update(zip(self.cells(self.words[word_id]), text))
        self.streak = 0 if right else self.streak + 1


def allowed(guess, evidence, pattern, reading):
    """Why this guess is fair, or None. Stops the model using news it knows but this persona never read."""
    if len(guess) != len(pattern) or any(p not in ("_", g) for p, g in zip(pattern, guess)):
        return None
    # The model sometimes joins two quotes, so each piece is checked on its own.
    for piece in [evidence] + re.split(r"[;|\n]|\.{3}|…", evidence):
        quote = squash(piece)
        for text, words in reading:  # the quote and the answer must come from the same headline or article
            if quote in text and guess in words and (guess.lower() in quote or len(quote) >= 15):
                return "read"
    if sum(p != "_" for p in pattern) * 2 >= len(pattern):
        return "crossing letters"
    return None


def play(puzzle, day, persona, ask=llm.ask):
    topic, limit = PERSONAS[persona]
    heads, articles = headlines(day), full_texts(day, topic)
    system = SYSTEM.format(name=persona.replace("_", " "), headlines="\n".join("- " + h for h in heads),
                           articles="\n\n".join(f"## {a['title']}\n{a['text']}" for a in articles))
    reading = as_reading(heads + [a["title"] + "\n" + a["text"] for a in articles])
    ref, trace = Referee(puzzle, limit), []
    while not ref.over():
        open_words = ref.open_words()
        reply = ask(PLAYER_MODEL, system, ref.view())
        word = str(reply.get("word", "")).strip().upper()
        word = word if word in open_words else open_words[0]
        raw = re.sub(r"[^A-Z]", "", str(reply.get("guess") or "").upper())
        pattern = ref.pattern(word)
        basis = allowed(raw, str(reply.get("evidence") or ""), pattern, reading) if raw else None
        ref.guess(word, raw if basis else "")
        trace.append({"word": word, "letters_seen": pattern, "wanted_to_say": raw,
                      "evidence": str(reply.get("evidence") or "")[:200], "allowed_because": basis,
                      "right": word in ref.solved})
    return {"persona": persona, "attempts": ref.attempts, "gave_up": ref.streak >= limit,
            "words_solved": len(ref.solved)}, trace


def play_all(puzzle, day, ask=llm.ask):
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda p: play(puzzle, day, p, ask), PERSONAS))
    return [r[0] for r in results], {r[0]["persona"]: r[1] for r in results}
