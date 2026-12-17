"""Collect vacancies, keep the relevant ones, send the new ones to Telegram.

First run (empty state): everything posted in the last `max_age_days`, sent as grouped digests.
Later runs: only vacancies not sent before, one message each.

Usage:
    python -m vacancy_bot.main            # normal run
    python -m vacancy_bot.main --dry-run  # print what would be sent, send nothing, save nothing
"""
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import sources

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "data" / "seen.json"


# ----------------------------------------------------------------------------- filters
def compile_all(patterns):
    return [re.compile(p, re.I) for p in patterns]


def title_ok(title, inc, exc):
    return any(p.search(title) for p in inc) and not any(p.search(title) for p in exc)


def remote_ok(location, allow, block, allow_unstated=False):
    """Remote boards: keep only roles open worldwide, to EMEA, or to Georgia (the country)."""
    loc = location.strip()
    if not loc or loc.lower() in ("remote", "fully remote", "100% remote"):
        return allow_unstated  # region not stated
    if any(p.search(loc) for p in block) and not re.search(r"worldwide|anywhere|global|emea|europe", loc, re.I):
        return False
    return any(p.search(loc) for p in allow)


def onsite(j, short_pats, desc_pats):
    """True when a posting on a remote board is really office-based or hybrid, or needs relocation."""
    head = j["title"] + " | " + j["location"]
    if any(p.search(head) for p in short_pats):
        return True
    desc = j.get("desc") or ""
    return bool(desc) and any(p.search(desc) for p in desc_pats)


# Cyrillic, Greek, Armenian, Hebrew, Arabic, Devanagari, Thai, CJK, Hangul: a posting written in these
# scripts is in a language other than English or Georgian.
_OTHER_SCRIPT = re.compile("[\u0370-\u03ff\u0400-\u052f\u0530-\u058f\u0590-\u06ff\u0900-\u097f\u0e00-\u0e7f"
                           "\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def language_ok(j, langs):
    """Drop postings written in, or requiring, a language other than English or Georgian."""
    title = j["title"]
    if _OTHER_SCRIPT.search(title):
        return False
    if not langs:
        return True
    names = "(?:%s)" % "|".join(re.escape(x) for x in langs)
    if re.search(r"(?<![\w])%s" % names, title, re.I):  # "German-speaking Data Analyst", "Data Analyst (Turkish)"
        return False
    desc = j.get("desc") or ""
    if desc:
        need = (r"(?:fluen\w+|native|proficien\w+|speak\w*|command of|knowledge of)\s+(?:in\s+|of\s+)?(?:\w+\s+(?:and|&|or)\s+)?%s\b"
                r"|\b%s[- ](?:speaking|speaker|language|fluency|skills|proficiency)"
                r"|\b%s\s+(?:is\s+)?(?:required|mandatory|essential|a must)") % (names, names, names)
        if re.search(need, desc, re.I):
            return False
    return True


_GENERIC = {"კომპანია", "ჯგუფი", "ჰოლდინგი", "სადაზღვევო", "ბანკი", "საქართველო", "group", "holding",
            "company", "bank", "georgia", "limited", "gmbh"}


def norm_keys(j):
    """Keys that are equal when the same vacancy is posted on two sites.

    Sites spell employers differently ("Unison" vs "Insurance Company Unison"), so a vacancy gets
    one key per meaningful word of the employer name; sharing any key counts as a duplicate.
    """
    title = re.sub(r"[^\w]+", " ", j["title"].split(" / ")[0].lower()).strip()
    words = [w for w in re.sub(r"[^\w]+", " ", j["company"].lower()).split() if len(w) >= 4 and w not in _GENERIC]
    return [title + "|" + w for w in words] or [title + "|" + j["company"].lower().strip()]


# ----------------------------------------------------------------------------- telegram
def tg_send(text):
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    chat = os.environ["TELEGRAM_CHAT_ID"].strip()
    data = urllib.parse.urlencode({
        "chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true",
    }).encode()
    for attempt in range(4):
        try:
            with urllib.request.urlopen("https://api.telegram.org/bot%s/sendMessage" % token, data, timeout=30) as r:
                json.load(r)
            time.sleep(1.1)  # stay under Telegram's per-chat rate limit
            return
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            if e.code == 429:
                wait = json.loads(body).get("parameters", {}).get("retry_after", 5)
                time.sleep(wait + 1)
                continue
            raise RuntimeError("Telegram refused the message (%s): %s" % (e.code, body[:200]))
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            if attempt == 3:
                raise RuntimeError("Could not reach Telegram after 4 tries") from None
            time.sleep(5 * (attempt + 1))  # dropped connection: wait and try again
    raise RuntimeError("Telegram kept rate-limiting; gave up")


def esc(s):
    return html.escape(s or "", quote=False)


def fmt_single(j):
    lines = ["🆕 <b>%s</b>" % esc(j["title"])]
    if j["company"]:
        lines.append("🏢 " + esc(j["company"]))
    lines.append("📍 " + esc(j["location"] or "Remote"))
    meta = []
    if j["posted"]:
        meta.append("posted " + j["posted"].strftime("%d %b"))
    if j["deadline"]:
        meta.append("deadline " + j["deadline"])
    if meta:
        lines.append("🗓 " + esc(", ".join(meta)))
    lines.append('🔗 <a href="%s">%s</a>' % (html.escape(j["url"]), esc(j["source"])))
    return "\n".join(lines)


def fmt_digest_line(j):
    bits = [b for b in (j["company"], j["location"], j["posted"].strftime("%d %b") if j["posted"] else "") if b]
    return '• <a href="%s">%s</a>\n  %s' % (html.escape(j["url"]), esc(j["title"]), esc(" · ".join(bits)))


# ----------------------------------------------------------------------------- run
def collect(cfg, today):
    inc, exc = compile_all(cfg["title_include"]), compile_all(cfg["title_exclude"])
    allow = compile_all(r"\b(?:%s)\b" % p for p in cfg["remote_allow"])  # whole words only
    block = compile_all(cfg["remote_block"])
    onsite_short = compile_all(cfg.get("onsite_block", []))
    onsite_desc = compile_all(cfg.get("onsite_block_description", []))
    cutoff = today - timedelta(days=cfg["max_age_days"])
    kept, errors, counts = [], [], {}
    for name, fn in sources.ALL.items():
        if not cfg["sources"].get(name, True):
            continue
        try:
            jobs = fn(cfg, today)
        except Exception as e:  # one broken site must not stop the others
            errors.append("%s: %s" % (name, str(e)[:150]))
            continue
        n = 0
        for j in jobs:
            if not j["url"] or not title_ok(j.get("match_text") or j["title"], inc, exc):
                continue
            if j["scope"] == "remote" and not remote_ok(j["location"], allow, block,
                                                          cfg.get("remote_allow_unstated", False)):
                continue
            if j["scope"] == "remote" and onsite(j, onsite_short, onsite_desc):
                continue
            if not language_ok(j, cfg.get("languages_blocked", [])):
                continue
            if name == "Company career pages" and not j["location"].strip():
                continue
            if j["posted"] and j["posted"] < cutoff:
                continue
            kept.append(j)
            n += 1
        counts[name] = (len(jobs), n)
    return kept, errors, counts


def main():
    dry = "--dry-run" in sys.argv
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    today = datetime.now(timezone.utc).date()
    state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}
    seen, seen_keys = state.get("seen", {}), state.get("keys", {})
    first_run = not state.get("backfill_done")

    kept, errors, counts = collect(cfg, today)

    fresh, batch_keys = [], set()
    for j in sorted(kept, key=lambda x: x["posted"] or date.min, reverse=True):
        uid, keys = j["source"] + ":" + j["id"], norm_keys(j)
        if uid in seen or any(k in seen_keys or k in batch_keys for k in keys):
            continue
        batch_keys.update(keys)
        fresh.append(j)

    for name, (total, matched) in counts.items():
        print("%-18s fetched %4d, matched %3d" % (name, total, matched))
    for e in errors:
        print("ERROR", e)
    print("new to send: %d (first run: %s)" % (len(fresh), first_run))

    if dry:
        for j in fresh:
            print(" -", j["source"], "|", j["posted"], "|", j["title"], "|", j["company"], "|", j["location"])
        return

    def mark(j):
        seen[j["source"] + ":" + j["id"]] = today.isoformat()
        for k in norm_keys(j):
            seen_keys[k] = today.isoformat()

    def save(fails):
        # forget entries older than 120 days so the file stays small
        limit = (today - timedelta(days=120)).isoformat()
        out = {
            "backfill_done": True,
            "last_run": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "fails": fails,
            "seen": {k: v for k, v in seen.items() if v >= limit},
            "keys": {k: v for k, v in seen_keys.items() if v >= limit},
        }
        STATE_FILE.parent.mkdir(exist_ok=True)
        STATE_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")

    try:
        if first_run:
            tg_send("📋 <b>Vacancies from the last %d days</b>: %d found. New ones will arrive one by one from now on."
                    % (cfg["max_age_days"], len(fresh)))
            by_source = {}
            for j in fresh:
                by_source.setdefault(j["source"], []).append(j)
            size = cfg["backfill_batch_size"]
            for src, jobs in by_source.items():
                for i in range(0, len(jobs), size):
                    chunk = jobs[i:i + size]
                    head = "<b>%s</b> (%d–%d of %d)\n\n" % (esc(src), i + 1, i + len(chunk), len(jobs))
                    tg_send(head + "\n\n".join(fmt_digest_line(j) for j in chunk))
                    for j in chunk:
                        mark(j)
        else:
            for j in fresh:
                tg_send(fmt_single(j))
                mark(j)
    except BaseException:
        save(state.get("fails", {}))  # keep what was already sent, so it is not sent twice
        raise

    # tell the owner when a site has been failing for 3 runs in a row (a layout change, usually)
    fails = state.get("fails", {})
    failing_now = {e.split(":")[0] for e in errors}
    for name in list(fails):
        if name not in failing_now:
            del fails[name]
    for name in failing_now:
        fails[name] = fails.get(name, 0) + 1
        if fails[name] == 3:
            tg_send("⚠️ <b>%s</b> could not be read 3 runs in a row. The site may have changed." % esc(name))

    save(fails)


if __name__ == "__main__":
    main()
