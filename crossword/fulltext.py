"""Read the full article behind a GNews link, only where the site allows AI tools and there is no paywall."""
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from urllib import robotparser

AGENT = "news-crossword/1.0"
# The text goes to an AI model, so a site must allow this script and the named AI tools too.
MUST_ALLOW = ("*", "news-crossword", "Claude-User", "ClaudeBot", "anthropic-ai", "Claude-Web", "Claude-SearchBot")


def _open(url):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read(4_000_000).decode(r.headers.get_content_charset() or "utf-8", errors="replace")


def rules(host):
    """The site's robots.txt, or None if it refuses to show it."""
    parser = robotparser.RobotFileParser()
    try:
        parser.parse(_open(f"https://{host}/robots.txt").splitlines())
    except urllib.error.HTTPError as e:
        if e.code not in (404, 410):
            return None
        parser.parse([])  # no rules published
    except OSError:
        return None
    return parser


class _Paragraphs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.inside, self.skip = [], False, 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "aside", "footer", "nav", "figcaption"):
            self.skip += 1
        elif tag == "p":
            self.inside = True
            self.parts.append("")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "aside", "footer", "nav", "figcaption"):
            self.skip = max(0, self.skip - 1)
        elif tag == "p":
            self.inside = False

    def handle_data(self, data):
        if self.inside and not self.skip:
            self.parts[-1] += data


def _nodes(x):
    if isinstance(x, list):
        for y in x:
            yield from _nodes(y)
    elif isinstance(x, dict):
        yield x
        yield from _nodes(x.get("@graph", []))


def extract(page):
    """(article text, paywalled?) from the page's article data, or its paragraphs if there is none."""
    body, paid = "", False
    for block in re.findall(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", page, re.S | re.I):
        try:
            data = json.loads(block, strict=False)
        except ValueError:
            continue
        for node in _nodes(data):
            paid |= str(node.get("isAccessibleForFree", "true")).lower() == "false"
            text = node.get("articleBody")
            if isinstance(text, str) and len(text) > len(body):
                body = text
    body = re.sub(r"<[^>]+>", " ", html.unescape(html.unescape(body)))
    if len(body) < 500:
        p = _Paragraphs()
        p.feed(page)
        body = "\n".join(t for t in (re.sub(r"\s+", " ", x).strip() for x in p.parts) if len(t) > 60)
    return re.sub(r"[ \t\xa0]+", " ", body).strip(), paid


def add_full_text(items):
    """Return the items whose full article could be read, with "text" replaced. Sites are read politely, one page at a time."""
    by_host = defaultdict(list)
    for x in items:
        by_host[urllib.parse.urlparse(x["url"]).netloc].append(x)

    def site(host):
        allowed, got = rules(host), {}
        for x in by_host[host]:
            if not allowed or not all(allowed.can_fetch(a, x["url"]) for a in MUST_ALLOW):
                continue
            try:
                text, paid = extract(_open(x["url"]))
            except (OSError, ValueError):
                continue
            # GNews says how long the article is, which shows whether we really got all of it
            if not paid and len(text) >= max(400, 0.6 * x["length"]):
                got[x["url"]] = text
            time.sleep(0.5)
        return got

    texts = {}
    with ThreadPoolExecutor(8) as pool:
        for got in pool.map(site, by_host):
            texts.update(got)
    return [{**x, "text": texts[x["url"]], "truncated": False} for x in items if x["url"] in texts]
