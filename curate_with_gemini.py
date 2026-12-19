#!/usr/bin/env python3
"""Curate daily AI (Hacker News), World and Japan (RSS) briefings and Sunday Weekly Conclusions via Gemini API.

Uses the current `google-genai` SDK and Interactions API (`client.interactions.create`)
with structured JSON output (`response_format`), followed by strict 1:1 canonicalization
against fetched raw candidates so URLs, IDs, and stats are never hallucinated.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import sys
import time
from typing import Any


JST = dt.timezone(dt.timedelta(hours=9))
DEFAULT_MODEL = "gemini-3.5-flash-lite"
FALLBACK_MODELS = ("gemini-3.5-flash-lite", "gemini-4-hydrogen", "gemini-3.1-flash-lite")


DAILY_CURATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "hot_theme_summary": {"type": "string"},
        "stories": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "reading_time_min": {"type": "integer"},
                    "category": {"type": "string"},
                    "is_hot": {"type": "boolean"},
                    "is_advanced": {"type": "boolean"},
                    "tldr": {"type": "string"},
                    "why_it_matters": {"type": "string"},
                    "hn_takeaways": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "jargon_buster": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "term": {"type": "string"},
                                "meaning": {"type": "string"},
                            },
                            "required": ["term", "meaning"],
                        },
                    },
                },
                "required": [
                    "id",
                    "reading_time_min",
                    "category",
                    "is_hot",
                    "is_advanced",
                    "tldr",
                    "why_it_matters",
                    "hn_takeaways",
                    "jargon_buster",
                ],
            },
        },
    },
    "required": ["hot_theme_summary", "stories"],
}


WEEKLY_CONCLUSION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "big_picture": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "theme": {"type": "string"},
                    "scope": {"type": "string"},
                    "explanation": {"type": "string"},
                },
                "required": ["theme", "scope", "explanation"],
            },
        },
        "carry_forward": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "point": {"type": "string"},
                    "detail": {"type": "string"},
                },
                "required": ["point", "detail"],
            },
        },
        "must_reads": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "why_read": {"type": "string"},
                },
                "required": ["id", "why_read"],
            },
        },
        "vocabulary_recap": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "term": {"type": "string"},
                    "meaning": {"type": "string"},
                    "seen_in": {"type": "string"},
                },
                "required": ["term", "meaning", "seen_in"],
            },
        },
    },
    "required": [
        "headline",
        "summary",
        "big_picture",
        "carry_forward",
        "must_reads",
        "vocabulary_recap",
    ],
}


DAILY_TRANSLATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "hot_theme_summary": {"type": "string"},
        "stories": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "idx": {"type": "integer"},
                    "title": {"type": "string"},
                    "category": {"type": "string"},
                    "tldr": {"type": "string"},
                    "why_it_matters": {"type": "string"},
                    "hn_takeaways": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "jargon_buster": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "term": {"type": "string"},
                                "meaning": {"type": "string"},
                            },
                            "required": ["term", "meaning"],
                        },
                    },
                },
                "required": [
                    "idx",
                    "title",
                    "category",
                    "tldr",
                    "why_it_matters",
                    "hn_takeaways",
                    "jargon_buster",
                ],
            },
        },
    },
    "required": ["hot_theme_summary", "stories"],
}


WEEKLY_TRANSLATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "big_picture": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "idx": {"type": "integer"},
                    "theme": {"type": "string"},
                    "explanation": {"type": "string"},
                },
                "required": ["idx", "theme", "explanation"],
            },
        },
        "carry_forward": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "idx": {"type": "integer"},
                    "point": {"type": "string"},
                    "detail": {"type": "string"},
                },
                "required": ["idx", "point", "detail"],
            },
        },
        "must_reads": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "idx": {"type": "integer"},
                    "why_read": {"type": "string"},
                },
                "required": ["idx", "why_read"],
            },
        },
        "vocabulary_recap": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "idx": {"type": "integer"},
                    "term": {"type": "string"},
                    "meaning": {"type": "string"},
                    "seen_in": {"type": "string"},
                },
                "required": ["idx", "term", "meaning", "seen_in"],
            },
        },
    },
    "required": [
        "headline",
        "summary",
        "big_picture",
        "carry_forward",
        "must_reads",
        "vocabulary_recap",
    ],
}


def load_json(path: pathlib.Path) -> dict[str, Any]:
    """Read and parse a JSON object from disk."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def write_json(path: pathlib.Path, payload: dict[str, Any]) -> None:
    """Write formatted UTF-8 JSON to disk, creating parent directories."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def format_display_date(date_obj: dt.date) -> str:
    """Format YYYY-MM-DD date as e.g. 'Wednesday, December 16'."""
    return f"{date_obj.strftime('%A')}, {date_obj.strftime('%B')} {date_obj.day}"


def format_date_range(dates: list[str]) -> str:
    """Format a sorted list of ISO dates into e.g. 'Dec 11 – Dec 16, 2026'."""
    parsed = [dt.date.fromisoformat(d) for d in sorted(dates)]
    if not parsed:
        return ""
    first, last = parsed[0], parsed[-1]
    if len(parsed) == 1:
        return f"{first.strftime('%b')} {first.day}, {first.year}"
    if first.year == last.year:
        return f"{first.strftime('%b')} {first.day} \u2013 {last.strftime('%b')} {last.day}, {last.year}"
    return f"{first.strftime('%b')} {first.day}, {first.year} \u2013 {last.strftime('%b')} {last.day}, {last.year}"


RSS_FEEDS = ("world", "japan")
ALL_FEED_KEYS = ("ai", "world", "japan", "overall")

FEED_DEFAULT_CATEGORY = {"ai": "AI News", "world": "World", "japan": "国内"}
RSS_TAKEAWAY_FALLBACK = {
    "en": "Key context summarized from the original report.",
    "ja": "元記事の要約に基づく背景ポイントです。",
}
FEED_META = {
    "ai": {
        "lang": "en",
        "source_type": "hn",
        "greeting": "Good Morning",
        "subtitle": "Your Hacker News AI briefing \u2014 tailored for newcomers",
        "hot_theme": "Today's top Hacker News AI conversations and emerging releases.",
    },
    "overall": {
        "lang": "en",
        "source_type": "hn",
        "greeting": "Good Morning",
        "subtitle": "Top stories across every Hacker News topic today",
        "hot_theme": "Today's top Hacker News OVERALL conversations and emerging releases.",
    },
    "world": {
        "lang": "en",
        "source_type": "rss",
        "greeting": "Good Morning",
        "subtitle": "Top international news today",
        "hot_theme": "Today's top international headlines.",
    },
    "japan": {
        "lang": "ja",
        "source_type": "rss",
        "greeting": "\u304a\u306f\u3088\u3046\u3054\u3056\u3044\u307e\u3059",
        "subtitle": "\u4eca\u65e5\u306e\u65e5\u672c\u306e\u4e3b\u8981\u30cb\u30e5\u30fc\u30b9",
        "hot_theme": "\u4eca\u65e5\u306e\u65e5\u672c\u306e\u4e3b\u8981\u30cb\u30e5\u30fc\u30b9\u3067\u3059\u3002",
    },
}


def compact_candidates_for_prompt(
    candidates: list[dict[str, Any]],
    exclude_ids: set[int] | None = None,
    rss: bool = False,
    id_map: dict[int, int] | None = None,
) -> list[dict[str, Any]]:
    """Build a compact candidate summary list for the Gemini curation prompt.

    With ``rss=True`` candidates get short sequential prompt IDs (1, 2, 3...) so the model
    never has to reproduce a long hash-derived ID; ``id_map`` (if given) is filled with
    prompt_id -> canonical candidate id for mapping Gemini's answer back.
    """
    excluded = exclude_ids or set()
    compact: list[dict[str, Any]] = []
    for c in candidates:
        sid = c.get("id")
        if not isinstance(sid, int) or sid in excluded:
            continue
        if rss:
            prompt_id = len(compact) + 1
            if id_map is not None:
                id_map[prompt_id] = sid
            rss_entry: dict[str, Any] = {
                "id": prompt_id,
                "source_name": c.get("source_name", ""),
                "published_at_iso": c.get("published_at_iso", ""),
                "age_hours": c.get("age_hours", 0),
                "domain": c.get("domain", ""),
                "title": c.get("title", ""),
                "story_text": c.get("story_text", ""),
            }
            compact.append(rss_entry)
            continue
        comments = [
            {"author": cm.get("author", "unknown"), "text": cm.get("text", "")}
            for cm in (c.get("top_comments") or [])[:4]
            if isinstance(cm, dict) and cm.get("text")
        ]
        entry: dict[str, Any] = {
            "id": sid,
            "title": c.get("title", ""),
            "domain": c.get("domain", ""),
            "points": int(c.get("points") or 0),
            "comments_count": int(c.get("comments_count") or 0),
            "age_hours": c.get("age_hours", 0),
            "is_rising": bool(c.get("is_rising", False)),
            "velocity_per_hour": c.get("velocity_per_hour", 0),
            "top_comments": comments,
        }
        if c.get("story_text"):
            entry["story_text"] = c["story_text"]
        if c.get("matched_keywords"):
            entry["matched_keywords"] = c["matched_keywords"]
        compact.append(entry)
    return compact


def remap_prompt_ids(
    raw_stories: list[dict[str, Any]],
    id_map: dict[int, int],
) -> list[dict[str, Any]]:
    """Map Gemini's short sequential prompt IDs back to canonical candidate IDs (drops unknown IDs)."""
    mapped: list[dict[str, Any]] = []
    for item in raw_stories or []:
        if not isinstance(item, dict):
            continue
        pid = item.get("id")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid not in id_map:
            continue
        mapped.append({**item, "id": id_map[pid]})
    return mapped


def canonicalize_curated_stories(
    raw_stories: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    exclude_ids: set[int] | None = None,
    max_stories: int = 7,
    feed: str = "ai",
) -> list[dict[str, Any]]:
    """Strictly match curated items 1:1 against raw candidates by ID."""
    is_rss = feed in RSS_FEEDS
    lang = FEED_META.get(feed, FEED_META["ai"])["lang"]
    by_id: dict[int, dict[str, Any]] = {
        int(c["id"]): c
        for c in candidates
        if isinstance(c, dict) and isinstance(c.get("id"), int)
    }
    excluded = exclude_ids or set()
    seen_in_feed: set[int] = set()
    canonical: list[dict[str, Any]] = []
    default_category = FEED_DEFAULT_CATEGORY.get(feed, "Tech & Industry")

    for item in raw_stories:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id")
        if not isinstance(raw_id, int):
            continue
        if raw_id in excluded or raw_id in seen_in_feed:
            continue
        source = by_id.get(raw_id)
        if not source:
            continue

        seen_in_feed.add(raw_id)
        is_hot = bool(item.get("is_hot", False))
        is_advanced = False if is_rss else bool(item.get("is_advanced", False))
        labels: list[str] = []
        if is_hot:
            labels.append("Hot Topic")
        if is_advanced:
            labels.append("Advanced")

        try:
            reading_min = max(1, min(15, int(item.get("reading_time_min") or 2)))
        except (TypeError, ValueError):
            reading_min = 2

        takeaways = [
            str(t).strip()
            for t in (item.get("hn_takeaways") or [])
            if isinstance(t, str) and t.strip()
        ][:4]
        if not takeaways:
            if is_rss:
                takeaways = [RSS_TAKEAWAY_FALLBACK[lang]]
            else:
                takeaways = ["Active Hacker News discussion covering practical trade-offs and community reactions."]

        jargon: list[dict[str, str]] = []
        for jb in item.get("jargon_buster") or []:
            if not isinstance(jb, dict):
                continue
            term = str(jb.get("term") or "").strip()
            meaning = str(jb.get("meaning") or "").strip()
            if term and meaning:
                jargon.append({"term": term, "meaning": meaning})
        if is_advanced and not jargon and not is_rss:
            jargon.append(
                {
                    "term": "Technical Deep Dive",
                    "meaning": "This topic explores underlying engineering, research, or systems internals beyond high-level headlines.",
                }
            )

        entry: dict[str, Any] = {
            "id": raw_id,
            "rank": len(canonical) + 1,
            "title": str(source["title"]),
            "url": str(source["url"]),
            "domain": str(source.get("domain") or ""),
            "hn_url": str(source.get("hn_url") or ""),
            "points": 0 if is_rss else int(source.get("points") or 0),
            "comments_count": 0 if is_rss else int(source.get("comments_count") or 0),
            "is_rising": False if is_rss else bool(source.get("is_rising", False)),
            "reading_time_min": reading_min,
            "category": str(item.get("category") or default_category).strip() or default_category,
            "is_hot": is_hot,
            "is_advanced": is_advanced,
            "labels": labels,
            "tldr": str(item.get("tldr") or "").strip(),
            "why_it_matters": str(item.get("why_it_matters") or "").strip(),
            "hn_takeaways": takeaways,
            "jargon_buster": jargon[:4],
            "lang": lang,
            "source_type": "rss" if is_rss else "hn",
        }
        if is_rss:
            entry["source_name"] = str(source.get("source_name") or "")
            entry["published_at_iso"] = str(source.get("published_at_iso") or "")
        canonical.append(entry)
        if len(canonical) >= max_stories:
            break

    # Ensure at least one Hot Topic when stories exist
    if canonical and not any(s["is_hot"] for s in canonical):
        canonical[0]["is_hot"] = True
        canonical[0]["labels"] = ["Hot Topic"] + (["Advanced"] if canonical[0]["is_advanced"] else [])

    return canonical


def build_unavailable_digest_payload(
    feed: str,
    target_date: dt.date,
    generated_at_iso: str,
) -> dict[str, Any]:
    """Assemble an unavailable daily digest payload when upstream candidates are empty."""
    meta = FEED_META.get(feed, FEED_META["ai"])
    return {
        "date": target_date.isoformat(),
        "display_date": format_display_date(target_date),
        "generated_at": generated_at_iso,
        "lang": meta["lang"],
        "source_type": meta["source_type"],
        "status": "unavailable",
        "greeting": meta["greeting"],
        "subtitle": meta["subtitle"],
        "hot_theme_summary": "",
        "stories": [],
    }


def build_daily_digest_payload(
    feed: str,
    target_date: dt.date,
    generated_at_iso: str,
    raw_curation: dict[str, Any],
    candidates: list[dict[str, Any]],
    exclude_ids: set[int] | None = None,
) -> dict[str, Any]:
    """Assemble a validated daily curated digest dict matching the archive schema.

    ``raw_curation['stories']`` must already use canonical candidate IDs.
    """
    meta = FEED_META.get(feed, FEED_META["ai"])
    stories = canonicalize_curated_stories(
        raw_curation.get("stories") or [],
        candidates=candidates,
        exclude_ids=exclude_ids,
        max_stories=7,
        feed=feed,
    )
    if not stories:
        raise RuntimeError(f"Gemini curation for '{feed}' produced 0 valid canonical stories.")

    hot_theme = str(raw_curation.get("hot_theme_summary") or "").strip() or meta["hot_theme"]

    return {
        "date": target_date.isoformat(),
        "display_date": format_display_date(target_date),
        "generated_at": generated_at_iso,
        "lang": meta["lang"],
        "source_type": meta["source_type"],
        "status": "ok",
        "greeting": meta["greeting"],
        "subtitle": meta["subtitle"],
        "hot_theme_summary": hot_theme,
        "stories": stories,
    }


def load_recent_archive_for_weekly(
    archive_dir: pathlib.Path,
    target_date: dt.date,
    max_days: int = 7,
) -> list[dict[str, Any]]:
    """Load up to `max_days` recent archive days up to `target_date` (oldest first).

    Loads ai/world/japan (plus legacy overall.json on older dates), skipping
    unavailable or empty-story feeds so partial outages do not skew Weekly synthesis.
    """
    if not archive_dir.exists():
        return []
    days: list[dict[str, Any]] = []
    for d in sorted(archive_dir.iterdir()):
        if not d.is_dir():
            continue
        try:
            day_date = dt.date.fromisoformat(d.name)
        except ValueError:
            continue
        if day_date > target_date:
            continue
        day_entry: dict[str, Any] = {"date": d.name}
        for feed_key in ALL_FEED_KEYS:
            path = d / f"{feed_key}.json"
            if path.exists():
                loaded = load_json(path)
                if loaded.get("status") == "unavailable" or not (loaded.get("stories") or []):
                    day_entry[feed_key] = None
                else:
                    day_entry[feed_key] = loaded
            else:
                day_entry[feed_key] = None
        if any(day_entry[k] for k in ALL_FEED_KEYS):
            days.append(day_entry)
    return days[-max_days:]


def canonicalize_weekly_must_reads(
    raw_must_reads: list[dict[str, Any]],
    archive_days: list[dict[str, Any]],
    max_items: int = 4,
) -> list[dict[str, Any]]:
    """Match weekly must_reads 1:1 against archived stories from the week (canonical IDs)."""
    story_index: dict[int, dict[str, Any]] = {}
    for day in archive_days:
        date_str = day["date"]
        for feed_key in ALL_FEED_KEYS:
            digest = day.get(feed_key)
            if not isinstance(digest, dict):
                continue
            for st in digest.get("stories") or []:
                sid = st.get("id")
                if isinstance(sid, int) and sid not in story_index:
                    is_rss = st.get("source_type") == "rss" or feed_key in RSS_FEEDS
                    story_lang = "ja" if (feed_key == "japan" or st.get("lang") == "ja") else "en"
                    copied_translations: dict[str, dict[str, str]] = {}
                    src_translations = st.get("translations")
                    if isinstance(src_translations, dict):
                        for tlang in ("en", "ja"):
                            tdata = src_translations.get(tlang)
                            if isinstance(tdata, dict):
                                t_title = str(tdata.get("title") or "").strip()
                                if t_title:
                                    copied_translations[tlang] = {"title": t_title}
                    must_read_entry: dict[str, Any] = {
                        "id": sid,
                        "date": date_str,
                        "feed": feed_key,
                        "lang": story_lang,
                        "source_type": "rss" if is_rss else "hn",
                        "source_name": str(st.get("source_name") or ""),
                        "title": st["title"],
                        "url": st["url"],
                        "hn_url": "" if is_rss else str(st.get("hn_url") or ""),
                        "domain": str(st.get("domain") or ""),
                        "is_hot": bool(st.get("is_hot", False)),
                        "is_advanced": False if is_rss else bool(st.get("is_advanced", False)),
                    }
                    if copied_translations:
                        must_read_entry["translations"] = copied_translations
                    story_index[sid] = must_read_entry

    seen_ids: set[int] = set()
    must_reads: list[dict[str, Any]] = []
    for item in raw_must_reads:
        if not isinstance(item, dict):
            continue
        sid = item.get("id")
        if not isinstance(sid, int) or sid in seen_ids:
            continue
        canonical = story_index.get(sid)
        if not canonical:
            continue
        seen_ids.add(sid)
        must_reads.append(
            {
                **canonical,
                "why_read": str(item.get("why_read") or "").strip(),
            }
        )
        if len(must_reads) >= max_items:
            break
    return must_reads


def update_history_file(
    history_path: pathlib.Path,
    target_date: dt.date,
    ai_stories: list[dict[str, Any]],
    world_stories: list[dict[str, Any]],
    japan_stories: list[dict[str, Any]],
    generated_at_iso: str,
    retention_days: int = 30,
) -> dict[str, Any]:
    """Merge new story IDs into history.json with a rolling retention window.

    Legacy ``overall`` entries are kept until they expire via ``retention_days``.
    """
    existing: dict[str, Any] = {}
    if history_path.exists():
        try:
            existing = load_json(history_path)
        except Exception:
            existing = {}

    cutoff_date = target_date - dt.timedelta(days=retention_days)
    entries_by_key: dict[tuple[int, str, str], dict[str, Any]] = {}

    for entry in existing.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        sid = entry.get("id")
        date_str = str(entry.get("date") or "")
        feed_str = str(entry.get("feed") or "ai")
        if not isinstance(sid, int):
            continue
        try:
            entry_dt = dt.date.fromisoformat(date_str)
        except ValueError:
            continue
        if entry_dt >= cutoff_date:
            entries_by_key[(sid, date_str, feed_str)] = {
                "id": sid,
                "date": date_str,
                "feed": feed_str,
            }

    date_iso = target_date.isoformat()
    for feed_name, stories in (("ai", ai_stories), ("world", world_stories), ("japan", japan_stories)):
        for st in stories:
            sid = int(st["id"])
            entries_by_key[(sid, date_iso, feed_name)] = {"id": sid, "date": date_iso, "feed": feed_name}

    entries = sorted(
        entries_by_key.values(),
        key=lambda e: (e["date"], e["feed"], e["id"]),
    )

    seen_set = {e["id"] for e in entries}
    # Also retain any legacy seen_ids that weren't in entries if entries was previously empty
    if not existing.get("entries") and isinstance(existing.get("seen_ids"), list):
        for sid in existing["seen_ids"]:
            if isinstance(sid, int):
                seen_set.add(sid)

    updated_history = {
        "updated_at": generated_at_iso,
        "retention_days": retention_days,
        "seen_ids": sorted(seen_set),
        "entries": entries,
    }
    write_json(history_path, updated_history)
    return updated_history


def is_transient_api_error(exc: Exception) -> bool:
    """Return True for transient capacity/rate-limit/server errors worth retrying or falling back."""
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "503",
            "500",
            "502",
            "504",
            "429",
            "service_unavailable",
            "unavailable",
            "high demand",
            "overloaded",
            "rate limit",
            "resource_exhausted",
            "timeout",
        )
    )


def call_gemini_structured(
    client: Any,
    model: str,
    system_prompt: str,
    user_prompt: str,
    schema: dict[str, Any],
    active_model_ref: list[str] | None = None,
) -> dict[str, Any]:
    """Call Gemini Interactions API with structured JSON output, fast failover, and sticky fallback."""
    preferred = active_model_ref[0] if active_model_ref else model
    candidate_models = list(dict.fromkeys([preferred, model, *FALLBACK_MODELS]))
    last_err: Exception | None = None

    for candidate_model in candidate_models:
        try:
            create_kwargs: dict[str, Any] = {
                "model": candidate_model,
                "system_instruction": system_prompt,
                "input": user_prompt,
                "store": False,
                "response_format": {
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": schema,
                },
            }
            if candidate_model.startswith("gemini-4-"):
                create_kwargs["generation_config"] = {"thinking_level": "medium"}
            interaction = client.interactions.create(**create_kwargs)
            raw_text = interaction.output_text
            if not raw_text:
                raise RuntimeError(
                    f"Gemini interaction ({candidate_model}) returned empty output "
                    f"(status={getattr(interaction, 'status', 'unknown')})."
                )
            parsed = json.loads(raw_text)
            if not isinstance(parsed, dict):
                raise RuntimeError("Gemini structured response did not decode to a JSON object.")
            if active_model_ref is not None:
                active_model_ref[0] = candidate_model
            if candidate_model != preferred:
                print(f"[info] Fallback model '{candidate_model}' succeeded after '{preferred}' was unavailable.")
            return parsed
        except Exception as exc:
            last_err = exc
            if not is_transient_api_error(exc):
                raise
            print(
                f"[warn] Model '{candidate_model}' transient error, trying fallback: {exc}",
                file=sys.stderr,
            )
            time.sleep(1)

    raise RuntimeError(f"All Gemini models failed ({candidate_models}): {last_err}") from last_err



def curate_rss_feed(
    client: Any,
    model: str,
    feed: str,
    target_date: dt.date,
    generated_at_iso: str,
    candidates: list[dict[str, Any]],
    active_model_ref: list[str] | None = None,
) -> dict[str, Any]:
    """Curate one RSS news feed ('world' in English or 'japan' in native Japanese)."""
    id_map: dict[int, int] = {}
    compact = compact_candidates_for_prompt(candidates, rss=True, id_map=id_map)
    common_rules = (
        "- Only return integer `id` values that exist verbatim in the candidate list (short sequential numbers).\n"
        "- Do NOT select multiple stories covering the exact same event from different outlets; "
        "pick the single most informative report.\n"
        "- Mark the 1-2 most major stories with `is_hot: true`.\n"
        "- Always set `is_advanced: false` and `jargon_buster` may be an empty list unless a term truly needs explaining.\n"
        "- Ground every statement strictly in the provided `title` and `story_text`; never invent facts, numbers, or quotes.\n"
        "- `reading_time_min` is 1-3.\n"
    )
    if feed == "world":
        system_prompt = (
            "You are an expert international news editor curating a daily World briefing in plain English. "
            "Select 5 to 7 of the top international stories from the provided RSS candidates.\n"
            "Rules:\n"
            + common_rules
            + "- Write a plain-English `hot_theme_summary` (1-2 sentences), `category` (e.g. Politics, Conflict, Economy, Science, Health), "
            "`tldr` (1 crisp sentence) and `why_it_matters` (2-3 sentences).\n"
            "- Use the `hn_takeaways` field for 2-3 concise Key Context bullets (background facts from the report, not community comments)."
        )
    else:
        system_prompt = (
            "\u3042\u306a\u305f\u306f\u65e5\u672c\u306e\u56fd\u5185\u30cb\u30e5\u30fc\u30b9\u3092\u6bce\u671d\u307e\u3068\u3081\u308b\u7de8\u96c6\u8005\u3067\u3059\u3002"
            "\u63d0\u4f9b\u3055\u308c\u305f\u56fd\u5185\u30cb\u30e5\u30fc\u30b9RSS\u5019\u88dc\u304b\u3089\u3001\u793e\u4f1a\u30fb\u653f\u6cbb\u30fb\u7d4c\u6e08\u306e\u30d0\u30e9\u30f3\u30b9\u3092\u53d6\u308a\u3064\u3064\u3001"
            "`source_name`\uff08\u5a92\u4f53\uff09\u304c\u504f\u3089\u306a\u3044\u3088\u3046\u306b\u4e3b\u8981\u30cb\u30e5\u30fc\u30b95\u301c7\u4ef6\u3092\u9078\u3073\u3001"
            "\u3059\u3079\u3066\u81ea\u7136\u306a\u65e5\u672c\u8a9e\u3067\u66f8\u3044\u3066\u304f\u3060\u3055\u3044\u3002\n"
            "Rules (\u30eb\u30fc\u30eb):\n"
            + common_rules
            + "- \u8907\u6570\u306e\u5a92\u4f53\u304c\u540c\u4e00\u306e\u51fa\u6765\u4e8b\u3092\u5831\u3058\u3066\u3044\u308b\u5834\u5408\u306f\u91cd\u8907\u9078\u5b9a\u305b\u305a\u3001\u6700\u3082\u60c5\u5831\u91cf\u304c\u591a\u304f\u5206\u304b\u308a\u3084\u3059\u30441\u4ef6\u306e\u307f\u3092\u9078\u3076\u3002\n"
            "- `story_text` \u304c\u77ed\u3044\u307e\u305f\u306f\u7a7a\u306e\u5834\u5408\u3082\u3001`title` \u3068 `story_text` \u306b\u660e\u8a18\u3055\u308c\u305f\u4e8b\u5b9f\u306e\u307f\u306b\u57fa\u3065\u304d\u3001\u63a8\u6e2c\u3084\u672a\u78ba\u8a8d\u60c5\u5831\u3092\u88dc\u308f\u306a\u3044\u3002\n"
            "- `hot_theme_summary`\u3001`category`\uff08\u4f8b: \u793e\u4f1a\u30fb\u653f\u6cbb\u30fb\u7d4c\u6e08\uff09\u3001`tldr`\uff081\u6587\uff09\u3001`why_it_matters`\uff082\u301c3\u6587\uff09\u3092\u65e5\u672c\u8a9e\u3067\u66f8\u304f\u3002\n"
            "- `hn_takeaways` \u30d5\u30a3\u30fc\u30eb\u30c9\u306b\u306f\u80cc\u666f\u30dd\u30a4\u30f3\u30c8\uff08Key Context\uff09\u3092\u65e5\u672c\u8a9e\u30672\u301c3\u4ef6\u5165\u308c\u308b\u3002\n"
            "- \u5fc5\u8981\u306a\u5834\u5408\u306e\u307f `jargon_buster` \u306b\u7528\u8a9e\u89e3\u8aac\u3092\u65e5\u672c\u8a9e\u3067\u5165\u308c\u308b\u3002"
        )
    user_prompt = (
        f"Date: {format_display_date(target_date)} ({target_date.isoformat()})\n"
        f"Candidates JSON:\n{json.dumps(compact, ensure_ascii=False)}"
    )
    curation = call_gemini_structured(
        client=client,
        model=model,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        schema=DAILY_CURATION_SCHEMA,
        active_model_ref=active_model_ref,
    )
    curation = {**curation, "stories": remap_prompt_ids(curation.get("stories") or [], id_map)}
    return build_daily_digest_payload(
        feed=feed,
        target_date=target_date,
        generated_at_iso=generated_at_iso,
        raw_curation=curation,
        candidates=candidates,
    )


def curate_daily_feeds(
    client: Any,
    model: str,
    target_date: dt.date,
    generated_at_iso: str,
    ai_raw_path: pathlib.Path,
    world_raw_path: pathlib.Path,
    japan_raw_path: pathlib.Path,
    active_model_ref: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Curate the AI (HN), World (RSS, English) and Japan (RSS, Japanese) feeds."""
    ai_raw = load_json(ai_raw_path) if ai_raw_path.exists() else {}
    world_raw = load_json(world_raw_path) if world_raw_path.exists() else {}
    japan_raw = load_json(japan_raw_path) if japan_raw_path.exists() else {}
    ai_candidates = ai_raw.get("candidates") or []
    world_candidates = world_raw.get("candidates") or []
    japan_candidates = japan_raw.get("candidates") or []

    if not ai_candidates:
        print("[warn] No candidates for 'ai'; skipping Gemini curation.", file=sys.stderr)
        ai_digest = build_unavailable_digest_payload("ai", target_date, generated_at_iso)
    else:
        ai_compact = compact_candidates_for_prompt(ai_candidates)
        ai_system = (
            "You are an expert AI news editor curating a daily Hacker News AI Briefing for a reader who is NEW to AI. "
            "Select 5 to 7 of the most important, high-signal AI stories from the provided candidates. "
            "Rules:\n"
            "- Only return integer `id` values that exist verbatim in the candidate list.\n"
            "- Mark the 1-2 hottest/most impactful stories with `is_hot: true`.\n"
            "- Mark deeply technical/research/systems/math stories with `is_advanced: true` (aim for 2 Advanced stories if candidates support it, and keep 4-5 stories `is_advanced: false` beginner-friendly).\n"
            "- Write plain-English `tldr` (1 crisp sentence) and `why_it_matters` (2-3 sentences explaining real-world impact simply).\n"
            "- Write 2-3 `hn_takeaways` grounded directly in the provided `top_comments`.\n"
            "- Include 2-3 simple `jargon_buster` terms on every `is_advanced: true` story (and 1-2 helpful terms on others)."
        )
        ai_prompt = (
            f"Date: {format_display_date(target_date)} ({target_date.isoformat()})\n"
            f"Candidates JSON:\n{json.dumps(ai_compact, ensure_ascii=False)}"
        )
        ai_curation = call_gemini_structured(
            client=client,
            model=model,
            system_prompt=ai_system,
            user_prompt=ai_prompt,
            schema=DAILY_CURATION_SCHEMA,
            active_model_ref=active_model_ref,
        )
        ai_digest = build_daily_digest_payload(
            feed="ai",
            target_date=target_date,
            generated_at_iso=generated_at_iso,
            raw_curation=ai_curation,
            candidates=ai_candidates,
        )

    if not world_candidates:
        print("[warn] No candidates for 'world'; skipping Gemini curation.", file=sys.stderr)
        world_digest = build_unavailable_digest_payload("world", target_date, generated_at_iso)
    else:
        world_digest = curate_rss_feed(
            client, model, "world", target_date, generated_at_iso,
            world_candidates, active_model_ref,
        )

    if not japan_candidates:
        print("[warn] No candidates for 'japan'; skipping Gemini curation.", file=sys.stderr)
        japan_digest = build_unavailable_digest_payload("japan", target_date, generated_at_iso)
    else:
        japan_digest = curate_rss_feed(
            client, model, "japan", target_date, generated_at_iso,
            japan_candidates, active_model_ref,
        )
    return ai_digest, world_digest, japan_digest


def build_weekly_prompt_days(
    archive_days: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[int, int]]:
    """Compact archive days for the Weekly prompt using short sequential IDs (1, 2, 3...).

    Returns (compact_days, id_map) where id_map maps prompt_id -> canonical story id.
    """
    id_map: dict[int, int] = {}
    canon_to_prompt: dict[int, int] = {}
    compact_days: list[dict[str, Any]] = []
    for day in archive_days:
        compact_day: dict[str, Any] = {"date": day["date"]}
        for feed_key in ALL_FEED_KEYS:
            digest = day.get(feed_key)
            if not isinstance(digest, dict):
                continue
            items: list[dict[str, Any]] = []
            for st in digest.get("stories") or []:
                sid = st.get("id")
                if not isinstance(sid, int):
                    continue
                if sid not in canon_to_prompt:
                    pid = len(id_map) + 1
                    id_map[pid] = sid
                    canon_to_prompt[sid] = pid
                en_trans = (
                    (st.get("translations") or {}).get("en")
                    if (feed_key == "japan" or st.get("lang") == "ja")
                    and isinstance(st.get("translations"), dict)
                    else None
                )
                if not isinstance(en_trans, dict):
                    en_trans = {}
                items.append(
                    {
                        "id": canon_to_prompt[sid],
                        "title": en_trans.get("title") or st.get("title"),
                        "source_name": st.get("source_name") or st.get("domain"),
                        "category": en_trans.get("category") or st.get("category"),
                        "is_hot": st.get("is_hot"),
                        "is_advanced": st.get("is_advanced"),
                        "tldr": en_trans.get("tldr") or st.get("tldr"),
                        "why_it_matters": en_trans.get("why_it_matters") or st.get("why_it_matters"),
                        "jargon_buster": en_trans.get("jargon_buster") or st.get("jargon_buster", []),
                    }
                )
            if items:
                compact_day[feed_key] = items
        compact_days.append(compact_day)
    return compact_days, id_map


def synthesize_weekly_conclusion(
    client: Any,
    model: str,
    target_date: dt.date,
    archive_dir: pathlib.Path,
    active_model_ref: list[str] | None = None,
) -> dict[str, Any]:
    """Generate the Weekly Conclusion JSON (English) from up to the last 7 archived days."""
    archive_days = load_recent_archive_for_weekly(archive_dir, target_date=target_date, max_days=7)
    if not archive_days:
        raise RuntimeError(f"No archived days found in {archive_dir} to synthesize weekly conclusion.")

    iso_year, iso_week, _ = target_date.isocalendar()
    week_id = f"{iso_year}-W{iso_week:02d}"
    days_covered = [d["date"] for d in archive_days]

    compact_days, id_map = build_weekly_prompt_days(archive_days)

    weekly_system = (
        "You are synthesizing a 'Weekly Conclusion' from the past week's AI Briefing (Hacker News), World and Japan news archives "
        "for a reader who is NEW to AI. Focus on what the reader should carry forward into next week.\n"
        "Write EVERYTHING in English (headline, summary, big_picture, carry_forward, why_read, vocabulary_recap), "
        "even when a `japan` story has a Japanese title.\n"
        "Requirements:\n"
        "- `headline`: punchy 8-14 word summary of the week.\n"
        "- `summary`: 2 clear sentences capturing the week across AI, world and Japan news.\n"
        "- `big_picture`: 3 themes (`scope` must be one of 'AI', 'World', 'Japan', or 'AI & Tech').\n"
        "- `carry_forward`: 4-5 actionable, lasting takeaways.\n"
        "- `must_reads`: 3-4 standout story `id`s verbatim (short integers) from the archived days, with an English `why_read`.\n"
        "- `vocabulary_recap`: 5 essential beginner-friendly AI terms seen this week (with `seen_in` like 'Dec 15 \u00b7 ...')."
    )
    weekly_prompt = (
        f"Week ID: {week_id} ({format_date_range(days_covered)})\n"
        f"Archived Days JSON:\n{json.dumps(compact_days, ensure_ascii=False)}"
    )
    raw_weekly = call_gemini_structured(
        client=client,
        model=model,
        system_prompt=weekly_system,
        user_prompt=weekly_prompt,
        schema=WEEKLY_CONCLUSION_SCHEMA,
        active_model_ref=active_model_ref,
    )
    must_reads = canonicalize_weekly_must_reads(
        remap_prompt_ids(raw_weekly.get("must_reads") or [], id_map),
        archive_days=archive_days,
        max_items=4,
    )
    if not must_reads:
        raise RuntimeError("Weekly synthesis produced 0 valid must_reads matching archive story IDs.")

    return {
        "week_id": week_id,
        "title": "Weekly Conclusion",
        "lang": "en",
        "date_range": format_date_range(days_covered),
        "generated_date": target_date.isoformat(),
        "display_date": format_display_date(target_date),
        "days_covered": days_covered,
        "headline": str(raw_weekly.get("headline") or "").strip(),
        "summary": str(raw_weekly.get("summary") or "").strip(),
        "big_picture": raw_weekly.get("big_picture") or [],
        "carry_forward": raw_weekly.get("carry_forward") or [],
        "must_reads": must_reads,
        "vocabulary_recap": raw_weekly.get("vocabulary_recap") or [],
    }


def _iter_matched_idx_items(
    raw_items: Any,
    target_list: list[dict[str, Any]],
):
    """Yield (target_item, raw_item) pairs matched by 1-based integer `idx`, rejecting bools/dupes."""
    if not isinstance(raw_items, list):
        return
    seen_indices: set[int] = set()
    limit = len(target_list)
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        idx = item.get("idx")
        if isinstance(idx, bool) or not isinstance(idx, int):
            continue
        if idx < 1 or idx > limit or idx in seen_indices:
            continue
        seen_indices.add(idx)
        yield target_list[idx - 1], item


def merge_daily_translation(
    digest: dict[str, Any],
    raw_translation: dict[str, Any],
    target_lang: str,
) -> dict[str, Any]:
    """Attach translated text fields onto a daily digest and its stories without mutating IDs/URLs/flags."""
    if not isinstance(raw_translation, dict):
        return digest

    hot_theme = str(raw_translation.get("hot_theme_summary") or "").strip()
    if hot_theme:
        digest.setdefault("translations", {})[target_lang] = {"hot_theme_summary": hot_theme}

    stories = digest.get("stories") or []
    for story, tr_item in _iter_matched_idx_items(raw_translation.get("stories"), stories):
        takeaways = [
            str(t).strip()
            for t in (tr_item.get("hn_takeaways") or [])
            if isinstance(t, str) and t.strip()
        ][:4]
        src_jargon = story.get("jargon_buster") or []
        if not src_jargon:
            jargon: list[dict[str, str]] = []
        else:
            jargon = []
            for jb in tr_item.get("jargon_buster") or []:
                if not isinstance(jb, dict):
                    continue
                term = str(jb.get("term") or "").strip()
                meaning = str(jb.get("meaning") or "").strip()
                if term and meaning:
                    jargon.append({"term": term, "meaning": meaning})
            jargon = jargon[:4]

        story.setdefault("translations", {})[target_lang] = {
            "title": str(tr_item.get("title") or "").strip(),
            "category": str(tr_item.get("category") or "").strip(),
            "tldr": str(tr_item.get("tldr") or "").strip(),
            "why_it_matters": str(tr_item.get("why_it_matters") or "").strip(),
            "hn_takeaways": takeaways,
            "jargon_buster": jargon,
        }

    return digest


def translate_daily_digest(
    client: Any,
    model: str,
    digest: dict[str, Any],
    target_lang: str,
    active_model_ref: list[str] | None = None,
) -> dict[str, Any]:
    """Translate a curated daily digest one-way (`en -> ja` or `ja -> en`) with graceful fallback."""
    stories = digest.get("stories") or []
    if not stories:
        return digest

    compact_stories = [
        {
            "idx": idx,
            "title": st.get("title", ""),
            "category": st.get("category", ""),
            "tldr": st.get("tldr", ""),
            "why_it_matters": st.get("why_it_matters", ""),
            "hn_takeaways": st.get("hn_takeaways", []),
            "jargon_buster": st.get("jargon_buster", []),
        }
        for idx, st in enumerate(stories, start=1)
    ]
    payload = {
        "hot_theme_summary": digest.get("hot_theme_summary", ""),
        "stories": compact_stories,
    }
    if target_lang == "ja":
        system_prompt = (
            "You are a bilingual news editor translating a curated daily briefing from English into crisp, natural editorial Japanese.\n"
            "Rules:\n"
            "- Return `idx` verbatim (1..N) for every story.\n"
            "- Keep well-known AI/tech acronyms and product names recognizable (e.g., LLM, RAG, Claude, LoRA, or `KVキャッシュ (KV Cache)` in `jargon_buster`).\n"
            "- Preserve structure strictly: if a story's `jargon_buster` is `[]`, return `[]`.\n"
            "- Never invent facts, numbers, or quotes."
        )
    else:
        system_prompt = (
            "You are a bilingual news editor translating a curated daily Japan briefing from Japanese into clear, natural news English.\n"
            "Rules:\n"
            "- Return `idx` verbatim (1..N) for every story.\n"
            "- Render domestic Japanese institutions/concepts clearly (e.g., Bank of Japan (BOJ), Diet, Ministry of Finance).\n"
            "- Preserve structure strictly: if a story's `jargon_buster` is `[]`, return `[]`.\n"
            "- Never invent facts, numbers, or quotes."
        )

    try:
        raw_translation = call_gemini_structured(
            client=client,
            model=model,
            system_prompt=system_prompt,
            user_prompt=f"Translate to '{target_lang}':\n{json.dumps(payload, ensure_ascii=False)}",
            schema=DAILY_TRANSLATION_SCHEMA,
            active_model_ref=active_model_ref,
        )
        return merge_daily_translation(digest, raw_translation, target_lang)
    except Exception as exc:
        print(
            f"[warn] Daily translation to '{target_lang}' failed; keeping native digest unmodified: {exc}",
            file=sys.stderr,
        )
        return digest


def merge_weekly_translation(
    weekly_payload: dict[str, Any],
    raw_translation: dict[str, Any],
) -> dict[str, Any]:
    """Attach Japanese (`ja`) translations directly onto weekly_payload and each matched item by `idx`."""
    if not isinstance(raw_translation, dict):
        return weekly_payload

    headline = str(raw_translation.get("headline") or "").strip()
    summary = str(raw_translation.get("summary") or "").strip()
    if headline or summary:
        weekly_payload.setdefault("translations", {})["ja"] = {
            "headline": headline,
            "summary": summary,
        }

    for bp_item, tr_item in _iter_matched_idx_items(
        raw_translation.get("big_picture"), weekly_payload.get("big_picture") or []
    ):
        bp_item.setdefault("translations", {})["ja"] = {
            "theme": str(tr_item.get("theme") or "").strip(),
            "explanation": str(tr_item.get("explanation") or "").strip(),
        }

    for cf_item, tr_item in _iter_matched_idx_items(
        raw_translation.get("carry_forward"), weekly_payload.get("carry_forward") or []
    ):
        cf_item.setdefault("translations", {})["ja"] = {
            "point": str(tr_item.get("point") or "").strip(),
            "detail": str(tr_item.get("detail") or "").strip(),
        }

    for vr_item, tr_item in _iter_matched_idx_items(
        raw_translation.get("vocabulary_recap"), weekly_payload.get("vocabulary_recap") or []
    ):
        vr_item.setdefault("translations", {})["ja"] = {
            "term": str(tr_item.get("term") or "").strip(),
            "meaning": str(tr_item.get("meaning") or "").strip(),
            "seen_in": str(tr_item.get("seen_in") or "").strip(),
        }

    for mr_item, tr_item in _iter_matched_idx_items(
        raw_translation.get("must_reads"), weekly_payload.get("must_reads") or []
    ):
        why_read = str(tr_item.get("why_read") or "").strip()
        if why_read:
            mr_item.setdefault("translations", {}).setdefault("ja", {})["why_read"] = why_read

    return weekly_payload


def translate_weekly_conclusion(
    client: Any,
    model: str,
    weekly_payload: dict[str, Any],
    active_model_ref: list[str] | None = None,
) -> dict[str, Any]:
    """Translate Weekly Conclusion text (`en -> ja`) via WEEKLY_TRANSLATION_SCHEMA with graceful fallback."""
    compact_payload = {
        "headline": weekly_payload.get("headline", ""),
        "summary": weekly_payload.get("summary", ""),
        "big_picture": [
            {"idx": idx, "theme": item.get("theme", ""), "explanation": item.get("explanation", "")}
            for idx, item in enumerate(weekly_payload.get("big_picture") or [], start=1)
        ],
        "carry_forward": [
            {"idx": idx, "point": item.get("point", ""), "detail": item.get("detail", "")}
            for idx, item in enumerate(weekly_payload.get("carry_forward") or [], start=1)
        ],
        "must_reads": [
            {"idx": idx, "why_read": item.get("why_read", "")}
            for idx, item in enumerate(weekly_payload.get("must_reads") or [], start=1)
        ],
        "vocabulary_recap": [
            {
                "idx": idx,
                "term": item.get("term", ""),
                "meaning": item.get("meaning", ""),
                "seen_in": item.get("seen_in", ""),
            }
            for idx, item in enumerate(weekly_payload.get("vocabulary_recap") or [], start=1)
        ],
    }
    system_prompt = (
        "You are a bilingual editor translating a Weekly Conclusion from English into crisp, natural editorial Japanese.\n"
        "Rules:\n"
        "- Return `idx` verbatim (1..N) for every list item.\n"
        "- Keep well-known AI/tech acronyms and product names recognizable (e.g., LLM, RAG, Claude, LoRA).\n"
        "- Never invent facts or alter the meaning of `why_read`."
    )
    try:
        raw_translation = call_gemini_structured(
            client=client,
            model=model,
            system_prompt=system_prompt,
            user_prompt=f"Translate Weekly Conclusion to 'ja':\n{json.dumps(compact_payload, ensure_ascii=False)}",
            schema=WEEKLY_TRANSLATION_SCHEMA,
            active_model_ref=active_model_ref,
        )
        return merge_weekly_translation(weekly_payload, raw_translation)
    except Exception as exc:
        print(
            f"[warn] Weekly translation to 'ja' failed; keeping English weekly payload unmodified: {exc}",
            file=sys.stderr,
        )
        return weekly_payload


def run_validation_only(
    archive_dir: pathlib.Path,
    weekly_dir: pathlib.Path,
    history_path: pathlib.Path,
) -> int:
    """Validate existing archives, weekly schema, and canonicalization logic without API calls."""
    sample_candidates = [
        {
            "id": 999001,
            "title": "Valid Test Story",
            "url": "https://example.com/valid",
            "domain": "example.com",
            "hn_url": "https://news.ycombinator.com/item?id=999001",
            "points": 120,
            "comments_count": 45,
            "is_rising": True,
        }
    ]
    mock_gemini = [
        {
            "id": 999001,
            "title": "TAMPERED",
            "url": "https://evil.example/",
            "reading_time_min": 3,
            "category": "AI Research",
            "is_hot": True,
            "is_advanced": True,
            "tldr": "Test summary.",
            "why_it_matters": "Test impact.",
            "hn_takeaways": ["Takeaway 1"],
            "jargon_buster": [{"term": "Term", "meaning": "Meaning"}],
        },
        {
            "id": 888888,
            "reading_time_min": 2,
            "category": "Fake",
            "is_hot": False,
            "is_advanced": False,
            "tldr": "Hallucinated ID should be dropped.",
            "why_it_matters": "Dropped.",
            "hn_takeaways": ["Dropped"],
            "jargon_buster": [],
        },
    ]
    canon = canonicalize_curated_stories(mock_gemini, sample_candidates)
    assert len(canon) == 1, f"Expected 1 canonical story, got {len(canon)}"
    assert canon[0]["title"] == "Valid Test Story", "Canonical title overwrite failed"
    assert canon[0]["url"] == "https://example.com/valid", "Canonical URL overwrite failed"
    assert canon[0]["labels"] == ["Hot Topic", "Advanced"], f"Unexpected labels: {canon[0]['labels']}"
    assert canon[0]["is_rising"] is True
    assert canon[0]["source_type"] == "hn" and canon[0]["lang"] == "en"

    # --- RSS: sequential prompt IDs, source_name forwarding, empty hn_url, fallbacks ---
    rss_candidates = [
        {
            "id": 123456789012345,
            "title": "Outlet A story",
            "url": "https://news.example/a",
            "domain": "news.example",
            "source_name": "BBC World",
            "published_at_iso": "2026-12-18T01:00:00Z",
            "age_hours": 2.0,
            "story_text": "Body A.",
            "points": 0,
            "comments_count": 0,
            "top_comments": [],
        },
        {
            "id": 223456789012345,
            "title": "NHK \u653f\u6cbb\u306e\u8a18\u4e8b",
            "url": "https://www3.nhk.or.jp/news/b.html",
            "domain": "www3.nhk.or.jp",
            "source_name": "NHK \u653f\u6cbb",
            "published_at_iso": "2026-12-18T02:00:00Z",
            "age_hours": 1.0,
            "story_text": "\u672c\u6587B\u3002",
        },
    ]
    rss_map: dict[int, int] = {}
    rss_prompt = compact_candidates_for_prompt(rss_candidates, rss=True, id_map=rss_map)
    assert [e["id"] for e in rss_prompt] == [1, 2], "RSS prompt IDs must be sequential 1..N"
    assert rss_map == {1: 123456789012345, 2: 223456789012345}, f"Bad RSS id map: {rss_map}"
    for banned in ("points", "comments_count", "velocity_per_hour", "top_comments", "is_rising"):
        assert banned not in rss_prompt[0], f"RSS prompt must omit {banned}"
    for needed in ("source_name", "published_at_iso", "age_hours", "domain", "title", "story_text"):
        assert needed in rss_prompt[0], f"RSS prompt missing {needed}"

    raw_rss = {
        "hot_theme_summary": "",
        "stories": [
            {"id": 2, "reading_time_min": 2, "category": "", "is_hot": False, "is_advanced": True,
             "tldr": "\u8981\u7d04", "why_it_matters": "\u7406\u7531", "hn_takeaways": [], "jargon_buster": []},
            {"id": 99, "tldr": "hallucinated", "hn_takeaways": [], "jargon_buster": []},
            {"id": 1, "reading_time_min": 2, "category": "Politics", "is_hot": True, "is_advanced": True,
             "tldr": "Summary", "why_it_matters": "Impact", "hn_takeaways": [], "jargon_buster": []},
        ],
    }
    mapped = remap_prompt_ids(raw_rss["stories"], rss_map)
    assert [m["id"] for m in mapped] == [223456789012345, 123456789012345], "RSS id remap failed"
    target = dt.date(2026, 12, 18)
    japan_digest = build_daily_digest_payload(
        "japan", target, "2026-12-18T00:00:00Z", {**raw_rss, "stories": mapped}, rss_candidates
    )
    jstories = japan_digest["stories"]
    assert japan_digest["lang"] == "ja" and japan_digest["source_type"] == "rss"
    assert japan_digest["greeting"] == "\u304a\u306f\u3088\u3046\u3054\u3056\u3044\u307e\u3059"
    assert "Hacker News" not in japan_digest["hot_theme_summary"], "Japan hot_theme fallback leaked HN text"
    assert jstories[0]["category"] == "\u56fd\u5185", f"Bad Japan default category: {jstories[0]['category']}"
    assert jstories[0]["hn_takeaways"] == ["\u5143\u8a18\u4e8b\u306e\u8981\u7d04\u306b\u57fa\u3065\u304f\u80cc\u666f\u30dd\u30a4\u30f3\u30c8\u3067\u3059\u3002"]
    assert jstories[0]["source_name"] == "NHK \u653f\u6cbb" and jstories[0]["hn_url"] == ""
    assert jstories[0]["published_at_iso"] == "2026-12-18T02:00:00Z"
    for s in jstories:
        assert s["is_advanced"] is False and s["is_rising"] is False, "RSS must force is_advanced/is_rising False"
        assert not any(j["term"] == "Technical Deep Dive" for j in s["jargon_buster"]), "RSS got Technical Deep Dive"
        assert s["source_type"] == "rss" and s["lang"] == "ja"
        assert s["labels"] == (["Hot Topic"] if s["is_hot"] else []), f"Bad RSS labels: {s['labels']}"
        assert s["points"] == 0 and s["comments_count"] == 0
    world_digest = build_daily_digest_payload(
        "world", target, "2026-12-18T00:00:00Z", {"stories": [mapped[1]]}, rss_candidates
    )
    wstory = world_digest["stories"][0]
    assert world_digest["lang"] == "en" and world_digest["subtitle"] == "Top international news today"
    assert wstory["category"] == "Politics" and wstory["source_name"] == "BBC World"
    assert wstory["hn_takeaways"] == ["Key context summarized from the original report."]
    assert "Hacker News" not in world_digest["hot_theme_summary"]
    no_cat = canonicalize_curated_stories([{**mapped[1], "category": ""}], rss_candidates, feed="world")
    assert no_cat[0]["category"] == "World"

    # --- Weekly: sequential IDs + RSS must-read canonicalization ---
    ai_digest_mock = {"stories": [{**canon[0], "id": 999001}]}
    week_days = [{"date": "2026-12-18", "ai": ai_digest_mock, "world": world_digest, "japan": japan_digest, "overall": None}]
    prompt_days, weekly_map = build_weekly_prompt_days(week_days)
    assert sorted(weekly_map) == list(range(1, len(weekly_map) + 1)), "Weekly prompt IDs must be sequential"
    assert set(weekly_map.values()) == {999001, 123456789012345, 223456789012345}
    rss_pid = next(p for p, c in weekly_map.items() if c == 223456789012345)
    weekly_must = canonicalize_weekly_must_reads(
        remap_prompt_ids([{"id": rss_pid, "why_read": "Because."}, {"id": 77, "why_read": "x"}], weekly_map),
        week_days,
    )
    assert len(weekly_must) == 1 and weekly_must[0]["id"] == 223456789012345
    assert weekly_must[0]["hn_url"] == "" and weekly_must[0]["source_type"] == "rss"
    assert weekly_must[0]["source_name"] == "NHK \u653f\u6cbb" and weekly_must[0]["feed"] == "japan"
    assert weekly_must[0]["is_advanced"] is False
    assert weekly_must[0]["lang"] == "ja"

    # --- Phase 2: merge_daily_translation, merge_weekly_translation, zero double-translation ---
    tr_digest = {
        "hot_theme_summary": "English theme",
        "stories": [
            {
                "id": 101,
                "url": "https://example.com/101",
                "title": "First Title",
                "is_hot": True,
                "jargon_buster": [],
            },
            {
                "id": 102,
                "url": "https://example.com/102",
                "title": "Second Title",
                "is_hot": False,
                "jargon_buster": [{"term": "RAG", "meaning": "Retrieval-Augmented Generation"}],
            },
        ],
    }
    merge_daily_translation(
        tr_digest,
        {
            "hot_theme_summary": "\u65e5\u672c\u8a9e\u30c6\u30fc\u30de",
            "stories": [
                {
                    "idx": 1,
                    "title": "\u7b2c1\u306e\u8a18\u4e8b",
                    "category": "AI",
                    "tldr": "\u8981\u7d041",
                    "why_it_matters": "\u7406\u75311",
                    "hn_takeaways": ["\u89b3\u70b91"],
                    "jargon_buster": [{"term": "Hallucinated", "meaning": "Should be stripped"}],
                },
                # idx 2 intentionally omitted; invalid/bool/out-of-range/duplicate indices must be ignored
                {"idx": True, "title": "Bool"},
                {"idx": 99, "title": "OOB"},
                {"idx": 1, "title": "Duplicate"},
            ],
        },
        "ja",
    )
    assert tr_digest["translations"]["ja"]["hot_theme_summary"] == "\u65e5\u672c\u8a9e\u30c6\u30fc\u30de"
    s1_tr = tr_digest["stories"][0]["translations"]["ja"]
    assert s1_tr["title"] == "\u7b2c1\u306e\u8a18\u4e8b"
    assert s1_tr["jargon_buster"] == [], "Empty source jargon_buster must force empty translated jargon_buster"
    assert tr_digest["stories"][0]["id"] == 101 and tr_digest["stories"][0]["url"] == "https://example.com/101"
    assert "translations" not in tr_digest["stories"][1], "Omitted idx 2 should be safely skipped"

    # Zero double-translation in build_weekly_prompt_days & canonicalize_weekly_must_reads
    ja_story = {
        "id": 223456789012345,
        "title": "\u65e5\u672c\u8a9e\u30bf\u30a4\u30c8\u30eb",
        "url": "https://www3.nhk.or.jp/news/b.html",
        "domain": "www3.nhk.or.jp",
        "source_name": "NHK \u653f\u6cbb",
        "lang": "ja",
        "source_type": "rss",
        "category": "\u653f\u6cbb",
        "tldr": "\u65e5\u672c\u8a9eTLDR",
        "why_it_matters": "\u65e5\u672c\u8a9e\u7406\u7531",
        "jargon_buster": [],
        "translations": {
            "en": {
                "title": "English Title",
                "category": "Politics",
                "tldr": "English TLDR",
                "why_it_matters": "English Why",
                "jargon_buster": [],
            }
        },
    }
    en_story = {
        "id": 333001,
        "title": "AI Release",
        "url": "https://example.com/ai",
        "domain": "example.com",
        "lang": "en",
        "source_type": "hn",
        "hn_url": "https://news.ycombinator.com/item?id=333001",
        "category": "AI",
        "tldr": "AI TLDR",
        "why_it_matters": "AI Why",
        "jargon_buster": [],
        "translations": {"ja": {"title": "AI\u30ea\u30ea\u30fc\u30b9"}},
    }
    p2_days = [{"date": "2026-12-18", "ai": {"stories": [en_story]}, "world": None, "japan": {"stories": [ja_story]}, "overall": None}]
    p2_prompt_days, p2_map = build_weekly_prompt_days(p2_days)
    assert p2_prompt_days[0]["japan"][0]["title"] == "English Title", "Weekly prompt should prefer translations.en for japan stories"
    assert p2_prompt_days[0]["japan"][0]["tldr"] == "English TLDR"
    p2_must = canonicalize_weekly_must_reads(
        [{"id": 223456789012345, "why_read": "Key policy shift."}, {"id": 333001, "why_read": "Major AI milestone."}],
        p2_days,
    )
    assert p2_must[0]["lang"] == "ja" and p2_must[0]["translations"] == {"en": {"title": "English Title"}}
    assert p2_must[1]["lang"] == "en" and p2_must[1]["translations"] == {"ja": {"title": "AI\u30ea\u30ea\u30fc\u30b9"}}

    weekly_sample = {
        "headline": "Big Week",
        "summary": "Summary.",
        "big_picture": [{"theme": "T1", "scope": "Japan", "explanation": "E1"}],
        "carry_forward": [{"point": "P1", "detail": "D1"}],
        "must_reads": p2_must,
        "vocabulary_recap": [{"term": "LLM", "meaning": "Large Language Model", "seen_in": "Dec 18"}],
    }
    merge_weekly_translation(
        weekly_sample,
        {
            "headline": "\u91cd\u8981\u306a1\u9031\u9593",
            "summary": "\u8981\u7d04\u3002",
            "big_picture": [{"idx": 1, "theme": "\u30c6\u30fc\u30de1", "explanation": "\u8aac\u660e1"}],
            "carry_forward": [{"idx": 1, "point": "\u30dd\u30a4\u30f3\u30c81", "detail": "\u8a73\u7d301"}],
            "must_reads": [
                {"idx": 1, "why_read": "\u653f\u7b56\u8ee2\u63db\u3060\u304b\u3089\u3002"},
                {"idx": 2, "why_read": "\u4e3b\u8981\u306aAI\u30ea\u30ea\u30fc\u30b9\u3002"},
            ],
            "vocabulary_recap": [{"idx": 1, "term": "LLM", "meaning": "\u5927\u898f\u6a21\u8a00\u8a9e\u30e2\u30c7\u30eb", "seen_in": "12\u670818\u65e5"}],
        },
    )
    assert weekly_sample["translations"]["ja"]["headline"] == "\u91cd\u8981\u306a1\u9031\u9593"
    assert weekly_sample["big_picture"][0]["scope"] == "Japan"
    assert weekly_sample["big_picture"][0]["translations"]["ja"]["theme"] == "\u30c6\u30fc\u30de1"
    assert weekly_sample["must_reads"][0]["translations"]["en"]["title"] == "English Title"
    assert weekly_sample["must_reads"][0]["translations"]["ja"]["why_read"] == "\u653f\u7b56\u8ee2\u63db\u3060\u304b\u3089\u3002"
    assert weekly_sample["must_reads"][1]["translations"]["ja"]["title"] == "AI\u30ea\u30ea\u30fc\u30b9"
    assert weekly_sample["must_reads"][1]["translations"]["ja"]["why_read"] == "\u4e3b\u8981\u306aAI\u30ea\u30ea\u30fc\u30b9\u3002"

    # --- Fault isolation: empty candidates -> unavailable digest, Weekly skips unavailable ---
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = pathlib.Path(tmp)
        ai_p = tmp_path / "ai.json"
        world_p = tmp_path / "world.json"
        japan_p = tmp_path / "japan.json"
        write_json(ai_p, {"candidates": sample_candidates})
        write_json(world_p, {"candidates": [rss_candidates[0]]})
        write_json(japan_p, {"candidates": []})

        calls: list[str] = []

        class _FakeInteractions:
            def create(self, **kwargs):
                sys_inst = kwargs.get("system_instruction", "")
                if "\u56fd\u5185\u30cb\u30e5\u30fc\u30b9" in sys_inst:
                    raise AssertionError("Gemini must NOT be called when japan candidates are empty")
                calls.append("world" if "international news" in sys_inst else "ai")
                sid = 1 if "international news" in sys_inst else 999001
                payload = {
                    "hot_theme_summary": "Theme",
                    "stories": [
                        {
                            "id": sid,
                            "reading_time_min": 2,
                            "category": "News",
                            "is_hot": True,
                            "is_advanced": False,
                            "tldr": "T",
                            "why_it_matters": "W",
                            "hn_takeaways": ["K"],
                            "jargon_buster": [],
                        }
                    ],
                }
                return type("Resp", (), {"output_text": json.dumps(payload), "status": "completed"})()

        fake_client = type("FakeClient", (), {"interactions": _FakeInteractions()})()
        out_ai, out_world, out_japan = curate_daily_feeds(
            fake_client, DEFAULT_MODEL, target, "2026-12-18T00:00:00Z", ai_p, world_p, japan_p
        )
        assert sorted(calls) == ["ai", "world"], f"Expected only ai & world calls, got {calls}"
        assert out_ai["status"] == "ok" and len(out_ai["stories"]) == 1
        assert out_world["status"] == "ok" and len(out_world["stories"]) == 1
        assert out_japan["status"] == "unavailable"
        assert out_japan["stories"] == []
        assert out_japan["hot_theme_summary"] == ""

        arch = tmp_path / "archive"
        write_json(arch / "2026-12-18" / "ai.json", out_ai)
        write_json(arch / "2026-12-18" / "world.json", out_world)
        write_json(arch / "2026-12-18" / "japan.json", out_japan)
        loaded_days = load_recent_archive_for_weekly(arch, target_date=target, max_days=7)
        assert len(loaded_days) == 1
        assert loaded_days[0]["ai"] is not None and loaded_days[0]["world"] is not None
        assert loaded_days[0]["japan"] is None, "Unavailable feed must be skipped by load_recent_archive_for_weekly"

    # --- History records all three feeds ---
    with tempfile.TemporaryDirectory() as tmp:
        hp = pathlib.Path(tmp) / "history.json"
        write_json(hp, {"entries": [{"id": 5, "date": "2026-12-17", "feed": "overall"}], "seen_ids": [5]})
        hist = update_history_file(hp, target, [{"id": 999001}], world_digest["stories"], jstories, "2026-12-18T00:00:00Z")
        feeds = {e["feed"] for e in hist["entries"]}
        assert feeds == {"ai", "world", "japan", "overall"}, f"Unexpected history feeds: {feeds}"

    if archive_dir.exists():
        days = load_recent_archive_for_weekly(archive_dir, target_date=dt.date(2099, 12, 31), max_days=7)
        assert days, f"No valid archive days in {archive_dir}"
        for d in days:
            for feed_key in ALL_FEED_KEYS:
                if d.get(feed_key):
                    assert isinstance(d[feed_key].get("stories"), list), f"Missing stories in {d['date']}/{feed_key}"
                    if feed_key in RSS_FEEDS:
                        for st in d[feed_key]["stories"]:
                            assert st.get("source_type") == "rss", f"{d['date']}/{feed_key} story missing source_type=rss"
                            assert st.get("is_advanced") is False and "hn_url" in st
    if weekly_dir.exists():
        weekly_files = sorted(weekly_dir.glob("*.json"))
        for wf in weekly_files:
            wdata = load_json(wf)
            for req_key in ("week_id", "big_picture", "carry_forward", "must_reads", "vocabulary_recap"):
                assert req_key in wdata, f"Missing {req_key} in {wf}"
    if history_path.exists():
        hdata = load_json(history_path)
        assert isinstance(hdata.get("seen_ids"), list), "history.json missing seen_ids list"

    print("Validation passed: canonicalization (HN + RSS), ID mapping, archive schemas, weekly schemas, and history.json are valid.")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Curate daily AI (Hacker News), World and Japan (RSS) briefings using the Gemini API."
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("GEMINI_MODEL", DEFAULT_MODEL),
        help=f"Gemini model ID (default: {DEFAULT_MODEL} or GEMINI_MODEL env var)",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="Override target date in YYYY-MM-DD (defaults to current Asia/Tokyo date)",
    )
    parser.add_argument(
        "--ai-raw",
        type=pathlib.Path,
        default=pathlib.Path("data/raw_candidates.json"),
        help="Path to raw AI candidates JSON (default: data/raw_candidates.json)",
    )
    parser.add_argument(
        "--world-raw",
        type=pathlib.Path,
        default=pathlib.Path("data/raw_world_candidates.json"),
        help="Path to raw World RSS candidates JSON (default: data/raw_world_candidates.json)",
    )
    parser.add_argument(
        "--japan-raw",
        type=pathlib.Path,
        default=pathlib.Path("data/raw_japan_candidates.json"),
        help="Path to raw Japan RSS candidates JSON (default: data/raw_japan_candidates.json)",
    )
    parser.add_argument(
        "--archive-dir",
        type=pathlib.Path,
        default=pathlib.Path("data/archive"),
        help="Archive base directory (default: data/archive)",
    )
    parser.add_argument(
        "--weekly-dir",
        type=pathlib.Path,
        default=pathlib.Path("data/weekly"),
        help="Weekly conclusion output directory (default: data/weekly)",
    )
    parser.add_argument(
        "--history",
        type=pathlib.Path,
        default=pathlib.Path("history.json"),
        help="History file path (default: history.json)",
    )
    parser.add_argument(
        "--force-weekly",
        action="store_true",
        help="Generate Weekly Conclusion even if target date is not Sunday",
    )
    parser.add_argument(
        "--skip-translation",
        action="store_true",
        help="Skip one-way EN<->JA translations (for fast local debugging)",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate schemas and canonicalization logic locally without calling the Gemini API",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.validate_only:
        return run_validation_only(args.archive_dir, args.weekly_dir, args.history)

    if not os.environ.get("GEMINI_API_KEY"):
        print(
            "Error: GEMINI_API_KEY environment variable is not set. "
            "Set it in GitHub Actions Secrets or your shell before running curation.",
            file=sys.stderr,
        )
        return 1

    from google import genai  # Lazy import so --help and --validate-only work without SDK installed

    now_jst = dt.datetime.now(tz=JST)
    target_date = dt.date.fromisoformat(args.date) if args.date else now_jst.date()
    generated_at_iso = dt.datetime.now(tz=dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    client = genai.Client(
        http_options={
            "timeout": 45_000,
            "retry_options": {"attempts": 2},
        }
    )
    active_model_ref = [args.model]
    ai_digest, world_digest, japan_digest = curate_daily_feeds(
        client=client,
        model=args.model,
        target_date=target_date,
        generated_at_iso=generated_at_iso,
        ai_raw_path=args.ai_raw,
        world_raw_path=args.world_raw,
        japan_raw_path=args.japan_raw,
        active_model_ref=active_model_ref,
    )

    if not args.skip_translation:
        if ai_digest.get("status") != "unavailable" and ai_digest.get("stories"):
            ai_digest = translate_daily_digest(client, args.model, ai_digest, "ja", active_model_ref)
        if world_digest.get("status") != "unavailable" and world_digest.get("stories"):
            world_digest = translate_daily_digest(client, args.model, world_digest, "ja", active_model_ref)
        if japan_digest.get("status") != "unavailable" and japan_digest.get("stories"):
            japan_digest = translate_daily_digest(client, args.model, japan_digest, "en", active_model_ref)

    date_slug = target_date.isoformat()
    outputs = (
        ("ai", ai_digest, "data/curated_digest.json"),
        ("world", world_digest, "data/curated_world_digest.json"),
        ("japan", japan_digest, "data/curated_japan_digest.json"),
    )
    for feed_name, digest, curated_path in outputs:
        write_json(args.archive_dir / date_slug / f"{feed_name}.json", digest)
        write_json(pathlib.Path(curated_path), digest)

    update_history_file(
        history_path=args.history,
        target_date=target_date,
        ai_stories=ai_digest["stories"],
        world_stories=world_digest["stories"],
        japan_stories=japan_digest["stories"],
        generated_at_iso=generated_at_iso,
    )

    print(
        f"Curated {date_slug}: {len(ai_digest['stories'])} AI, "
        f"{len(world_digest['stories'])} World, {len(japan_digest['stories'])} Japan stories "
        f"-> {args.archive_dir / date_slug}"
    )

    # Sunday (weekday == 6) or --force-weekly triggers Weekly Conclusion
    if target_date.weekday() == 6 or args.force_weekly:
        weekly_payload = synthesize_weekly_conclusion(
            client=client,
            model=args.model,
            target_date=target_date,
            archive_dir=args.archive_dir,
            active_model_ref=active_model_ref,
        )
        if not args.skip_translation:
            weekly_payload = translate_weekly_conclusion(
                client=client,
                model=args.model,
                weekly_payload=weekly_payload,
                active_model_ref=active_model_ref,
            )
        weekly_path = args.weekly_dir / f"{weekly_payload['week_id']}.json"
        write_json(weekly_path, weekly_payload)
        print(f"Synthesized Weekly Conclusion ({weekly_payload['week_id']}) -> {weekly_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
