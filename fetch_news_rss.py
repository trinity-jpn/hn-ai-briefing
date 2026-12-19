#!/usr/bin/env python3
"""Fetch recent world / Japan news candidates from public RSS feeds (stdlib only)."""

from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import hashlib
import html
import json
import pathlib
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
DEFAULT_TIMEOUT = 15
JAPAN_TIER1_MIN_CANDIDATES = 8

FEEDS: dict[str, dict[int, list[tuple[str, str]]]] = {
    "world": {
        1: [
            ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
            ("The Guardian", "https://www.theguardian.com/world/rss"),
        ],
    },
    "japan": {
        1: [
            ("Yahoo!ニュース 国内", "https://news.yahoo.co.jp/rss/categories/domestic.xml"),
            ("Yahoo!ニュース 経済", "https://news.yahoo.co.jp/rss/categories/business.xml"),
            ("livedoor ニュース 国内", "https://news.livedoor.com/topics/rss/dom.xml"),
            ("livedoor ニュース 経済", "https://news.livedoor.com/topics/rss/eco.xml"),
            ("毎日新聞", "https://mainichi.jp/rss/etc/mainichi-flash.rss"),
        ],
        2: [
            ("Google ニュース", "https://news.google.com/rss?hl=ja&gl=JP&ceid=JP:ja"),
        ],
    },
}
LANG = {"world": "en", "japan": "ja"}

TRACKING_PARAM = re.compile(r"^(utm_.*|at_.*|ref|fbclid|gclid)$", re.I)
BOILERPLATE = re.compile(r"\s*(?:Continue reading\.{0,3}|Read more\.{0,3}|続きを読む)\s*$", re.I)
GNEWS_MULTI_LIST = re.compile(r"<(?:ol|ul|li)\b", re.I)
GNEWS_ANCHOR = re.compile(r"<a\b", re.I)


def load_seen_ids(history_path: pathlib.Path | None) -> set[int]:
    """Load previously curated IDs from history.json (same formats as fetch_hn_ai.py)."""
    if not history_path or not history_path.exists():
        return set()
    try:
        data = json.loads(history_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[warn] Could not parse history file {history_path}: {exc}", file=sys.stderr)
        return set()
    seen: set[int] = set()

    def add_id(val: Any) -> None:
        if isinstance(val, int) and not isinstance(val, bool):
            seen.add(val)
        elif isinstance(val, str) and val.isdigit():
            seen.add(int(val))

    def collect(seq: Any) -> None:
        if not isinstance(seq, list):
            return
        for entry in seq:
            if isinstance(entry, (int, str)):
                add_id(entry)
            elif isinstance(entry, dict):
                add_id(entry.get("id"))
                add_id(entry.get("story_id"))
                for k in ("story_ids", "seen_ids", "ids", "stories", "items", "entries"):
                    if k in entry:
                        collect(entry[k])

    if isinstance(data, list):
        collect(data)
    elif isinstance(data, dict):
        for key in ("seen_ids", "ids", "story_ids", "curated_ids", "stories", "items", "entries", "digests"):
            if key in data:
                collect(data[key])
        sbd = data.get("seen_by_date")
        if isinstance(sbd, dict):
            for v in sbd.values():
                if isinstance(v, list):
                    collect(v)
                elif isinstance(v, dict):
                    for nv in v.values():
                        collect(nv)
    return seen


def clean_html_text(raw: str | None, max_chars: int = 500) -> str:
    if not raw:
        return ""
    text = re.sub(r"(?i)<\s*(?:p|br)\s*/?\s*>", " ", raw)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    text = BOILERPLATE.sub("", text).strip()
    if len(text) <= max_chars:
        return text
    cut = text[: max_chars - 3].rsplit(" ", 1)[0].rstrip(" ,;:-")
    if len(cut) < max_chars // 2:
        cut = text[: max_chars - 3].rstrip()
    return cut + "..."


def clean_google_news_desc(raw: str | None, title: str, max_chars: int = 500) -> str:
    """Return empty string for multi-headline Google News HTML lists or title duplicates."""
    if not raw:
        return ""
    if GNEWS_MULTI_LIST.search(raw) or len(GNEWS_ANCHOR.findall(raw)) > 1:
        return ""
    cleaned = clean_html_text(raw, max_chars=max_chars)
    if not cleaned:
        return ""
    norm_title = re.sub(r"\s+", "", title)
    norm_desc = re.sub(r"\s+", "", cleaned)
    if norm_desc == norm_title or norm_desc.startswith(norm_title):
        return ""
    return cleaned


def canonicalize_url(url: str) -> str:
    p = urllib.parse.urlsplit(url.strip())
    query = [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True)
             if not TRACKING_PARAM.match(k)]
    return urllib.parse.urlunsplit(
        (p.scheme.lower(), p.netloc.lower(), p.path, urllib.parse.urlencode(query), "")
    )


def make_id(canonical_url: str) -> int:
    return int(hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()[:12], 16)


def extract_domain(url: str) -> str:
    host = urllib.parse.urlsplit(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def local(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def parse_date(text: str | None) -> dt.datetime | None:
    if not text:
        return None
    text = text.strip()
    d: dt.datetime | None = None
    try:
        d = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        d = None
    if d is None:
        try:
            d = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(dt.timezone.utc)


def fetch_feed(url: str) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
    })
    with urllib.request.urlopen(req, timeout=DEFAULT_TIMEOUT) as resp:
        status = int(getattr(resp, "status", 200) or 200)
        if status != 200:
            raise RuntimeError(f"HTTP {status}")
        return status, resp.read()


def parse_feed(data: bytes) -> list[dict[str, Any]]:
    root = ET.fromstring(data)
    items: list[dict[str, Any]] = []
    for el in root.iter():
        if local(el.tag) not in ("item", "entry"):
            continue
        row: dict[str, Any] = {
            "title": "",
            "link": "",
            "date": None,
            "desc": "",
            "source": "",
            "guid": "",
        }
        content = ""
        for ch in el:
            name = local(ch.tag)
            txt = ch.text or ""
            if name == "title":
                row["title"] = txt
            elif name == "link":
                href = ch.get("href")
                if href:
                    if not row["link"] or ch.get("rel") in (None, "alternate"):
                        row["link"] = href
                elif txt.strip():
                    row["link"] = txt
            elif name in ("pubDate", "published", "updated", "date"):
                d = parse_date(txt)
                if d and (row["date"] is None or name in ("pubDate", "published")):
                    row["date"] = d
            elif name in ("description", "summary"):
                row["desc"] = txt
            elif name in ("encoded", "content"):
                content = txt
            elif name == "source":
                row["source"] = txt.strip()
            elif name == "guid":
                row["guid"] = txt.strip()
        if not row["desc"]:
            row["desc"] = content
        items.append(row)
    return items


def _fetch_and_parse_tier(
    feeds: list[tuple[str, str]],
    tier: int,
    mode: str,
    hours: int,
    now: dt.datetime,
) -> tuple[list[list[dict[str, Any]]], list[dict[str, Any]], list[str]]:
    per_feed: list[list[dict[str, Any]]] = []
    stats: list[dict[str, Any]] = []
    errors: list[str] = []

    for default_source, feed_url in feeds:
        http_status: int | str = "error"
        err_msg = ""
        rows: list[dict[str, Any]] = []
        is_google_news = "news.google.com" in feed_url

        try:
            http_status, raw_bytes = fetch_feed(feed_url)
            raw_items = parse_feed(raw_bytes)
        except urllib.error.HTTPError as exc:
            http_status = int(exc.code)
            err_msg = f"HTTP {exc.code}: {exc.reason}"
        except (TimeoutError, socket.timeout) as exc:
            http_status = "timeout"
            err_msg = f"timeout: {exc}"
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                http_status = "timeout"
            else:
                http_status = "network_error"
            err_msg = str(exc.reason or exc)
        except ET.ParseError as exc:
            http_status = "parse_error"
            err_msg = f"XML parse error: {exc}"
        except (OSError, RuntimeError) as exc:
            http_status = "error"
            err_msg = str(exc)
        else:
            for it in raw_items:
                link = (it["link"] or "").strip()
                if urllib.parse.urlsplit(link).scheme not in ("http", "https"):
                    continue
                title = clean_html_text(it["title"], 300)
                published = it["date"]
                if not title or published is None:
                    continue
                age = (now - published).total_seconds() / 3600.0
                if age > hours:
                    continue
                canon = canonicalize_url(link)
                source_name = default_source
                if is_google_news:
                    source_name = (it.get("source") or "").strip() or default_source
                    story_text = clean_google_news_desc(it["desc"], title, 500)
                else:
                    story_text = clean_html_text(it["desc"], 500)
                rows.append({
                    "id": make_id(canon),
                    "title": title,
                    "url": canon,
                    "domain": extract_domain(canon),
                    "source_name": source_name,
                    "lang": LANG[mode],
                    "published_at_iso": published.isoformat(),
                    "age_hours": round(max(0.0, age), 2),
                    "story_text": story_text,
                    "points": 0,
                    "comments_count": 0,
                    "is_rising": False,
                    "hn_url": "",
                    "_ts": published.timestamp(),
                })
            rows.sort(key=lambda r: r["_ts"], reverse=True)
            print(f"[info] {default_source} (tier {tier}, HTTP {http_status}): {len(rows)} items within {hours}h")

        if err_msg:
            msg = f"Feed {default_source} ({feed_url}) failed [{http_status}]: {err_msg}"
            print(f"[warn] {msg}", file=sys.stderr)
            errors.append(msg)

        fresh_count = len(rows)
        if fresh_count:
            nonempty = sum(1 for r in rows if r["story_text"])
            desc_nonempty_pct = round(100.0 * nonempty / fresh_count, 1)
            avg_desc_chars = round(sum(len(r["story_text"]) for r in rows) / fresh_count, 1)
        else:
            desc_nonempty_pct = 0.0
            avg_desc_chars = 0.0

        stats.append({
            "tier": tier,
            "source_name": default_source,
            "url": feed_url,
            "http_status": http_status,
            "error": err_msg,
            "fresh_count": fresh_count,
            "desc_nonempty_pct": desc_nonempty_pct,
            "avg_desc_chars": avg_desc_chars,
        })
        per_feed.append(rows)

    return per_feed, stats, errors


def _round_robin_select(
    per_feed: list[list[dict[str, Any]]],
    limit: int,
    used: set[int],
    seen_ids: set[int],
    include_seen: bool,
) -> tuple[list[dict[str, Any]], int]:
    selected: list[dict[str, Any]] = []
    excluded_seen = 0
    idx = 0
    while len(selected) < limit and any(idx < len(r) for r in per_feed):
        for rows in per_feed:
            if idx >= len(rows) or len(selected) >= limit:
                continue
            row = rows[idx]
            if row["id"] in used:
                continue
            if row["id"] in seen_ids and not include_seen:
                excluded_seen += 1
                used.add(row["id"])
                continue
            used.add(row["id"])
            selected.append(row)
        idx += 1
    return selected, excluded_seen


def collect(
    mode: str,
    hours: int,
    limit: int,
    history: pathlib.Path | None,
    include_seen: bool,
) -> dict[str, Any]:
    seen_ids = load_seen_ids(history)
    now = dt.datetime.now(tz=dt.timezone.utc)
    mode_tiers = FEEDS[mode]
    used: set[int] = set()

    per_feed_t1, feed_stats, errors = _fetch_and_parse_tier(
        mode_tiers[1], tier=1, mode=mode, hours=hours, now=now
    )
    candidates, excluded_seen = _round_robin_select(
        per_feed_t1, limit=limit, used=used, seen_ids=seen_ids, include_seen=include_seen
    )

    if mode == "japan" and 2 in mode_tiers and len(candidates) < JAPAN_TIER1_MIN_CANDIDATES:
        print(
            f"[info] Japan Tier 1 yielded {len(candidates)} (< {JAPAN_TIER1_MIN_CANDIDATES}); "
            "fetching Tier 2 fallback...",
            file=sys.stderr,
        )
        per_feed_t2, t2_stats, t2_errors = _fetch_and_parse_tier(
            mode_tiers[2], tier=2, mode=mode, hours=hours, now=now
        )
        feed_stats.extend(t2_stats)
        errors.extend(t2_errors)
        remaining = max(0, limit - len(candidates))
        t2_selected, t2_excluded = _round_robin_select(
            per_feed_t2, limit=remaining, used=used, seen_ids=seen_ids, include_seen=include_seen
        )
        candidates.extend(t2_selected)
        excluded_seen += t2_excluded

    for c in candidates:
        c.pop("_ts", None)
        c["already_seen"] = c["id"] in seen_ids

    return {
        "mode": mode,
        "source_type": "rss",
        "lang": LANG[mode],
        "status": "ok" if candidates else "empty",
        "errors": errors,
        "feed_stats": feed_stats,
        "fetched_at": now.isoformat(),
        "window_hours": hours,
        "excluded_seen_count": excluded_seen,
        "candidate_count": len(candidates),
        "candidates": candidates,
    }


def append_summary(summary_file: str, mode: str, payload: dict[str, Any]) -> None:
    target = summary_file.strip()
    if not target:
        return
    path = pathlib.Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"### RSS Fetch: `{mode}` ({payload['status']}, {payload['candidate_count']} candidates)\n",
        "| Feed | Tier | HTTP | Fresh Items | % Non-Empty Desc | Avg Desc Chars |\n",
        "| --- | ---: | ---: | ---: | ---: | ---: |\n",
    ]
    for st in payload.get("feed_stats", []):
        lines.append(
            f"| {st['source_name']} | {st['tier']} | {st['http_status']} | "
            f"{st['fresh_count']} | {st['desc_nonempty_pct']}% | {st['avg_desc_chars']} |\n"
        )
    lines.append("\n")
    with path.open("a", encoding="utf-8") as fh:
        fh.writelines(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Collect recent news candidates from RSS feeds.")
    p.add_argument("--mode", choices=("world", "japan"), required=True)
    p.add_argument("--out", type=pathlib.Path, default=None)
    p.add_argument("--history", type=pathlib.Path, default=pathlib.Path("history.json"))
    p.add_argument("--include-seen", action="store_true")
    p.add_argument("--limit", type=int, default=25)
    p.add_argument("--hours", type=int, default=48)
    p.add_argument("--allow-empty", action="store_true")
    p.add_argument("--summary-file", type=str, default="")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out = args.out or pathlib.Path(f"data/raw_{args.mode}_candidates.json")
    payload = collect(args.mode, args.hours, args.limit, args.history, args.include_seen)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    append_summary(args.summary_file, args.mode, payload)
    if not payload["candidates"]:
        if args.allow_empty:
            print(f"[warn] No {args.mode} candidates collected; wrote empty payload to {out}", file=sys.stderr)
            return 0
        print("[error] No candidates collected", file=sys.stderr)
        return 1
    print(f"Saved {payload['candidate_count']} {args.mode} candidates to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
