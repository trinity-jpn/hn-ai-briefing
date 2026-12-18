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
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

USER_AGENT = "News-RSS-Briefing-Collector/1.0 (+https://example.invalid)"
DEFAULT_TIMEOUT = 15

FEEDS: dict[str, list[tuple[str, str]]] = {
    "world": [
        ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
        ("The Guardian", "https://www.theguardian.com/world/rss"),
    ],
    "japan": [
        ("NHK 社会", "https://www.nhk.or.jp/rss/news/cat1.xml"),
        ("NHK 政治", "https://www.nhk.or.jp/rss/news/cat4.xml"),
        ("NHK 経済", "https://www.nhk.or.jp/rss/news/cat5.xml"),
    ],
}
LANG = {"world": "en", "japan": "ja"}

TRACKING_PARAM = re.compile(r"^(utm_.*|at_.*|ref|fbclid|gclid)$", re.I)
BOILERPLATE = re.compile(r"\s*(?:Continue reading\.{0,3}|Read more\.{0,3}|続きを読む)\s*$", re.I)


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


def fetch_feed(url: str) -> bytes:
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
    })
    with urllib.request.urlopen(req, timeout=DEFAULT_TIMEOUT) as resp:
        status = getattr(resp, "status", 200)
        if status != 200:
            raise RuntimeError(f"HTTP {status}")
        return resp.read()


def parse_feed(data: bytes) -> list[dict[str, Any]]:
    root = ET.fromstring(data)
    items: list[dict[str, Any]] = []
    for el in root.iter():
        if local(el.tag) not in ("item", "entry"):
            continue
        row: dict[str, Any] = {"title": "", "link": "", "date": None, "desc": ""}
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
        if not row["desc"]:
            row["desc"] = content
        items.append(row)
    return items


def collect(mode: str, hours: int, limit: int, history: pathlib.Path | None,
            include_seen: bool) -> dict[str, Any]:
    seen_ids = load_seen_ids(history)
    now = dt.datetime.now(tz=dt.timezone.utc)
    per_feed: list[list[dict[str, Any]]] = []
    used: set[int] = set()
    for source_name, feed_url in FEEDS[mode]:
        try:
            raw_items = parse_feed(fetch_feed(feed_url))
        except (urllib.error.URLError, TimeoutError, OSError, ET.ParseError, RuntimeError) as exc:
            print(f"[warn] Feed {source_name} ({feed_url}) failed: {exc}", file=sys.stderr)
            per_feed.append([])
            continue
        rows: list[dict[str, Any]] = []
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
            rows.append({
                "id": make_id(canon),
                "title": title,
                "url": canon,
                "domain": extract_domain(canon),
                "source_name": source_name,
                "lang": LANG[mode],
                "published_at_iso": published.isoformat(),
                "age_hours": round(max(0.0, age), 2),
                "story_text": clean_html_text(it["desc"], 500),
                "points": 0,
                "comments_count": 0,
                "is_rising": False,
                "hn_url": "",
                "_ts": published.timestamp(),
            })
        rows.sort(key=lambda r: r["_ts"], reverse=True)
        print(f"[info] {source_name}: {len(rows)} items within {hours}h")
        per_feed.append(rows)

    candidates: list[dict[str, Any]] = []
    excluded_seen = 0
    idx = 0
    while len(candidates) < limit and any(idx < len(r) for r in per_feed):
        for rows in per_feed:
            if idx >= len(rows) or len(candidates) >= limit:
                continue
            row = rows[idx]
            if row["id"] in used:
                continue
            if row["id"] in seen_ids and not include_seen:
                excluded_seen += 1
                used.add(row["id"])
                continue
            used.add(row["id"])
            candidates.append(row)
        idx += 1
    for c in candidates:
        c.pop("_ts", None)
        c["already_seen"] = c["id"] in seen_ids
    return {
        "mode": mode,
        "source_type": "rss",
        "lang": LANG[mode],
        "fetched_at": now.isoformat(),
        "window_hours": hours,
        "excluded_seen_count": excluded_seen,
        "candidate_count": len(candidates),
        "candidates": candidates,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Collect recent news candidates from RSS feeds.")
    p.add_argument("--mode", choices=("world", "japan"), required=True)
    p.add_argument("--out", type=pathlib.Path, default=None)
    p.add_argument("--history", type=pathlib.Path, default=pathlib.Path("history.json"))
    p.add_argument("--include-seen", action="store_true")
    p.add_argument("--limit", type=int, default=25)
    p.add_argument("--hours", type=int, default=48)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out = args.out or pathlib.Path(f"data/raw_{args.mode}_candidates.json")
    payload = collect(args.mode, args.hours, args.limit, args.history, args.include_seen)
    if not payload["candidates"]:
        print("[error] No candidates collected", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {payload['candidate_count']} {args.mode} candidates to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
