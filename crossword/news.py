"""Fetch one day's Indian news from GNews, clean it, sort it by topic and save it locally."""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from . import fulltext, llm
from .config import DATA, PLAYER_MODEL, TOPICS, env

IST = timezone(timedelta(hours=5, minutes=30))
# category -> how many parts to split the day into, so the news is not just its last few hours
CATEGORIES = {"sports": 4, "entertainment": 4, "nation": 2, "business": 2, "technology": 2}
PER_TOPIC = {"sports": 16, "entertainment": 16, "current_affairs": 20, "other": 8}
MAX_CHARS = 8000  # trims a few very long tables and live blogs

INDIAN = re.compile(r"(\.in$|thehindu|ndtv|indiatoday|indiatimes|hindustantimes|livemint|moneycontrol|cricbuzz|"
                    r"rediff|deccanherald|deccanchronicle|news18|firstpost|bollywoodhungama|pinkvilla|koimoi|sacnilk|"
                    r"telegraphindia|tribuneindia|newindianexpress|business-standard|businesstoday|thequint|scroll|"
                    r"theprint|wionews|zeenews|dnaindia|outlookindia|filmfare|sportstar|espncricinfo|mykhel|crictracker|"
                    r"dtnext|barandbench|livelaw|thenewsminute|republicworld|abplive|india|mid-day|freepressjournal|"
                    r"cnbctv18|inc42|yourstory|gadgets360|digit|thehansindia|telanganatoday|onmanorama|mathrubhumi)")
# This publisher's robots.txt turns away AI tools, so its group's stories are not used.
EXCLUDED = re.compile(r"(^|\.)(indianexpress|financialexpress)\.com$")
GRIM = re.compile(r"\b(kill\w*|dead|death\w*|dies|died|murder\w*|rape\w*|pocso|suicide\w*|assault\w*|molest\w*|abuse\w*|"
                  r"tragedy|crash\w*|avalanche\w*|terror\w*|blast\w*|bod(y|ies) found|mourn\w*|funeral|stabb\w*|"
                  r"shot|lynch\w*|harass\w*|hanged|hung|arrest\w*|deepfake\w*|accident\w*|jail\w*|injur\w* in|victim\w*|passes away|demise|stampede)\b", re.I)
SORT_SYSTEM = ("You sort Indian news headlines by topic. sports: any sport. entertainment: films, TV, music, celebrities. "
               "current_affairs: politics, government, courts, business, economy, technology. other: anything else "
               "(weather, health tips, lifestyle, horoscopes, crime). Reply with JSON only: "
               '{"topics": {"0": "sports", "1": "other"}} with every number given.')


class NewsError(RuntimeError):
    pass


def _get(category, start, end, size):
    key = env("GNEWS_API_KEY")
    if not key:
        raise NewsError("GNEWS_API_KEY is missing: copy .env.example to .env and add it")
    stamp = lambda t: t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    q = urllib.parse.urlencode({"category": category, "country": "in", "lang": "en", "max": size,
                                "from": stamp(start), "to": stamp(end), "apikey": key})
    for attempt in range(3):
        try:
            with urllib.request.urlopen("https://gnews.io/api/v4/top-headlines?" + q, timeout=30) as r:
                return json.load(r).get("articles", [])
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 2:
                raise NewsError(f"GNews {e.code}: {e.read().decode(errors='replace')[:200].replace(key, '***')}") from None
        except OSError as e:
            if attempt == 2:
                raise NewsError(f"GNews unreachable: {type(e).__name__}") from None
        time.sleep(2 * (attempt + 1))


def _words(title):
    return {w for w in re.findall(r"[a-z0-9]+", title.lower()) if len(w) > 3}


def _same_story(a, b):
    a, b = _words(a), _words(b)
    return bool(a and b) and len(a & b) / min(len(a), len(b)) >= 0.7


def clean(raw, day):
    """Drop other dates, excluded and foreign sites, grim stories and repeats."""
    kept = []
    for x in raw:
        host = urllib.parse.urlparse(x["url"]).hostname or ""
        when = datetime.fromisoformat(x["publishedAt"].replace("Z", "+00:00")).astimezone(IST)
        title = re.sub(r"\s+", " ", x["title"]).strip()
        body = re.sub(r"\s*\.{3}\s*\[\d+ chars\]\s*$", "", x.get("content") or "")
        if when.date().isoformat() != day or EXCLUDED.search(host) or not INDIAN.search(host):
            continue
        if re.search(r"horoscope|gold rate|match prediction", title, re.I) or GRIM.search(title + " " + (x.get("description") or "")):
            continue
        if any(_same_story(title, k["title"]) for k in kept):
            continue
        kept.append({"title": title, "url": x["url"], "source": x["source"]["name"], "category": x["category"],
                     "published": when.isoformat(),
                     "text": ((x.get("description") or "").strip() + "\n" + body.strip())[:MAX_CHARS],
                     "length": len(body) + int((re.search(r"\[(\d+) chars\]\s*$", x.get("content") or "") or [0, 0])[1]),
                     "truncated": bool(re.search(r"\[\d+ chars\]\s*$", x.get("content") or ""))})
    return kept


def load_day(day, log=print, refetch=False):
    """The day's articles, from disk if saved (raw replies are kept in data/, which git ignores)."""
    path = DATA / f"{day}.json"
    if path.exists() and not refetch:
        return json.loads(path.read_text())
    start = datetime.fromisoformat(day).replace(tzinfo=IST)
    if datetime.now(IST) < start + timedelta(days=1):
        raise NewsError(f"{day} is not over yet in India; run this after midnight IST")
    raw, size = [], 25
    for category, parts in CATEGORIES.items():
        for part in range(parts):
            a = start + timedelta(hours=24 // parts * part)
            got = _get(category, a, a + timedelta(hours=24 // parts, seconds=-1), size)
            raw += [{**x, "category": category} for x in got]
            time.sleep(1.1)
    items = clean(raw, day)
    if any(x["truncated"] for x in items):  # free GNews plan: read the pages themselves where allowed
        items = fulltext.add_full_text(items)
        for x in items:
            x["text"] = x["text"][:MAX_CHARS]
    listing = "\n".join(f"{i}. [{x['category']}] {x['title']}" for i, x in enumerate(items))
    topics = llm.ask(PLAYER_MODEL, SORT_SYSTEM, listing)["topics"]
    pool, count = [], dict.fromkeys(PER_TOPIC, 0)
    for i, x in enumerate(items):
        topic = topics.get(str(i), "other")
        topic = topic if topic in PER_TOPIC else "other"
        if count[topic] < PER_TOPIC[topic]:
            count[topic] += 1
            pool.append({"id": f"A{len(pool) + 1}", "topic": topic, **x})
    if min(count[t] for t in TOPICS) < 4:
        raise NewsError(f"too little news for {day}: {count}")
    truncated = sum(x["truncated"] for x in pool) > len(pool) / 2
    out = {"date": day, "full_text": not truncated, "articles": pool}
    DATA.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    log(f"  {day}: {len(raw)} fetched, {len(pool)} kept {count}, " + ("SHORT EXTRACTS ONLY" if truncated else "full text"))
    return out


def tokens(text):
    return set(re.findall(r"[A-Z]+", re.sub(r"['’]S\b", "", text.upper())))


def headlines(day):
    return [x["title"] for x in day["articles"]]


def full_texts(day, topic):
    return [x for x in day["articles"] if x["topic"] == topic]
