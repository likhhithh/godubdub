"""One function, ask(), backed by the Anthropic API or the Claude Code CLI. Replies are cached on disk."""
import hashlib
import json
import re
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request

from .config import CACHE, env

SLOTS = threading.Semaphore(6)  # most model calls running at once
FRESH = False  # --fresh: ignore cached replies


def _api(model, system, prompt):
    body = {"model": model, "max_tokens": 16000, "messages": [{"role": "user", "content": prompt}],
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", json.dumps(body).encode(), {
        "x-api-key": env("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return "".join(b.get("text", "") for b in json.load(r)["content"])


def _cli(model, system, prompt):
    # No tools, settings, MCP servers or saved session, and an empty folder:
    # the model sees only the text passed here.
    with tempfile.TemporaryDirectory() as empty:
        r = subprocess.run(
            ["claude", "-p", "--model", model, "--tools", "", "--strict-mcp-config", "--setting-sources", "",
             "--no-session-persistence", "--output-format", "json", "--system-prompt", system],
            input=prompt, capture_output=True, text=True, timeout=300, cwd=empty)
    try:
        d = json.loads(r.stdout)
    except ValueError:
        raise RuntimeError(f"claude CLI failed: {(r.stderr or r.stdout)[:300]}")
    if d.get("is_error"):
        raise RuntimeError(f"claude CLI error: {str(d.get('result'))[:300]}")
    return d["result"]


def parse_json(text):
    """The first complete JSON object in the reply."""
    for m in re.finditer(r"\{", text):
        try:
            return json.JSONDecoder(strict=False).raw_decode(text[m.start():])[0]
        except ValueError:
            continue
    raise ValueError(f"no JSON in reply: {text[:200]!r}")


def ask(model, system, prompt, salt=""):
    """Return the model's reply as a JSON object."""
    key = hashlib.sha256(json.dumps([model, system, prompt, salt]).encode()).hexdigest()[:32]
    path = CACHE / f"{key}.json"
    if path.exists() and not FRESH:
        return json.loads(path.read_text())
    call = _api if env("ANTHROPIC_API_KEY") else _cli
    error = None
    for attempt in range(3):
        try:
            with SLOTS:
                reply = call(model, system, prompt)
            out = parse_json(reply)
            CACHE.mkdir(exist_ok=True)
            path.write_text(json.dumps(out, ensure_ascii=False))
            return out
        except (RuntimeError, ValueError, KeyError, OSError, subprocess.TimeoutExpired) as e:
            error = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"model call failed three times: {error}")
