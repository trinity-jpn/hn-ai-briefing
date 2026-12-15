#!/usr/bin/env python3
"""Curate daily Hacker News AI & Overall briefings and Sunday Weekly Conclusions via Gemini API.

Uses the current `google-genai` SDK and Interactions API (`client.interactions.create`)
with structured JSON output (`response_format`), followed by strict 1:1 canonicalization
against fetched Hacker News raw candidates so URLs, IDs, and stats are never hallucinated.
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


def compact_candidates_for_prompt(
    candidates: list[dict[str, Any]],
    exclude_ids: set[int] | None = None,
) -> list[dict[str, Any]]:
    """Build a compact candidate summary list for the Gemini curation prompt."""
    excluded = exclude_ids or set()
    compact: list[dict[str, Any]] = []
    for c in candidates:
        sid = c.get("id")
        if not isinstance(sid, int) or sid in excluded:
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


def canonicalize_curated_stories(
    raw_stories: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    exclude_ids: set[int] | None = None,
    max_stories: int = 7,
) -> list[dict[str, Any]]:
    """Strictly match curated items 1:1 against raw candidates by ID."""
    by_id: dict[int, dict[str, Any]] = {
        int(c["id"]): c
        for c in candidates
        if isinstance(c, dict) and isinstance(c.get("id"), int)
    }
    excluded = exclude_ids or set()
    seen_in_feed: set[int] = set()
    canonical: list[dict[str, Any]] = []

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
        is_advanced = bool(item.get("is_advanced", False))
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
            takeaways = ["Active Hacker News discussion covering practical trade-offs and community reactions."]

        jargon: list[dict[str, str]] = []
        for jb in item.get("jargon_buster") or []:
            if not isinstance(jb, dict):
                continue
            term = str(jb.get("term") or "").strip()
            meaning = str(jb.get("meaning") or "").strip()
            if term and meaning:
                jargon.append({"term": term, "meaning": meaning})
        if is_advanced and not jargon:
            jargon.append(
                {
                    "term": "Technical Deep Dive",
                    "meaning": "This topic explores underlying engineering, research, or systems internals beyond high-level headlines.",
                }
            )

        canonical.append(
            {
                "id": raw_id,
                "rank": len(canonical) + 1,
                "title": str(source["title"]),
                "url": str(source["url"]),
                "domain": str(source["domain"]),
                "hn_url": str(source["hn_url"]),
                "points": int(source.get("points") or 0),
                "comments_count": int(source.get("comments_count") or 0),
                "is_rising": bool(source.get("is_rising", False)),
                "reading_time_min": reading_min,
                "category": str(item.get("category") or "Tech & Industry").strip() or "Tech & Industry",
                "is_hot": is_hot,
                "is_advanced": is_advanced,
                "labels": labels,
                "tldr": str(item.get("tldr") or "").strip(),
                "why_it_matters": str(item.get("why_it_matters") or "").strip(),
                "hn_takeaways": takeaways,
                "jargon_buster": jargon[:4],
            }
        )
        if len(canonical) >= max_stories:
            break

    # Ensure at least one Hot Topic when stories exist
    if canonical and not any(s["is_hot"] for s in canonical):
        canonical[0]["is_hot"] = True
        canonical[0]["labels"] = ["Hot Topic"] + (["Advanced"] if canonical[0]["is_advanced"] else [])

    return canonical


def build_daily_digest_payload(
    feed: str,
    target_date: dt.date,
    generated_at_iso: str,
    raw_curation: dict[str, Any],
    candidates: list[dict[str, Any]],
    exclude_ids: set[int] | None = None,
) -> dict[str, Any]:
    """Assemble a validated daily curated digest dict matching the archive schema."""
    stories = canonicalize_curated_stories(
        raw_curation.get("stories") or [],
        candidates=candidates,
        exclude_ids=exclude_ids,
        max_stories=7,
    )
    if not stories:
        raise RuntimeError(f"Gemini curation for '{feed}' produced 0 valid canonical stories.")

    subtitle = (
        "Your Hacker News AI briefing \u2014 tailored for newcomers"
        if feed == "ai"
        else "Top stories across every Hacker News topic today"
    )
    hot_theme = str(raw_curation.get("hot_theme_summary") or "").strip()
    if not hot_theme:
        hot_theme = f"Today's top Hacker News {feed.upper()} conversations and emerging releases."

    return {
        "date": target_date.isoformat(),
        "display_date": format_display_date(target_date),
        "generated_at": generated_at_iso,
        "greeting": "Good Morning",
        "subtitle": subtitle,
        "hot_theme_summary": hot_theme,
        "stories": stories,
    }


def load_recent_archive_for_weekly(
    archive_dir: pathlib.Path,
    target_date: dt.date,
    max_days: int = 7,
) -> list[dict[str, Any]]:
    """Load up to `max_days` recent archive days up to `target_date` (oldest first)."""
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
        ai_path = d / "ai.json"
        overall_path = d / "overall.json"
        day_entry: dict[str, Any] = {"date": d.name, "ai": None, "overall": None}
        if ai_path.exists():
            day_entry["ai"] = load_json(ai_path)
        if overall_path.exists():
            day_entry["overall"] = load_json(overall_path)
        if day_entry["ai"] or day_entry["overall"]:
            days.append(day_entry)
    return days[-max_days:]


def canonicalize_weekly_must_reads(
    raw_must_reads: list[dict[str, Any]],
    archive_days: list[dict[str, Any]],
    max_items: int = 4,
) -> list[dict[str, Any]]:
    """Match weekly must_reads 1:1 against archived stories from the week."""
    story_index: dict[int, dict[str, Any]] = {}
    for day in archive_days:
        date_str = day["date"]
        for feed_key in ("ai", "overall"):
            digest = day.get(feed_key)
            if not isinstance(digest, dict):
                continue
            for st in digest.get("stories") or []:
                sid = st.get("id")
                if isinstance(sid, int) and sid not in story_index:
                    story_index[sid] = {
                        "id": sid,
                        "date": date_str,
                        "feed": feed_key,
                        "title": st["title"],
                        "url": st["url"],
                        "hn_url": st["hn_url"],
                        "domain": st["domain"],
                        "is_hot": bool(st.get("is_hot", False)),
                        "is_advanced": bool(st.get("is_advanced", False)),
                    }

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
    overall_stories: list[dict[str, Any]],
    generated_at_iso: str,
    retention_days: int = 30,
) -> dict[str, Any]:
    """Merge new story IDs into history.json with a rolling retention window."""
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
    for st in ai_stories:
        sid = int(st["id"])
        entries_by_key[(sid, date_iso, "ai")] = {"id": sid, "date": date_iso, "feed": "ai"}
    for st in overall_stories:
        sid = int(st["id"])
        entries_by_key[(sid, date_iso, "overall")] = {"id": sid, "date": date_iso, "feed": "overall"}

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


def curate_daily_feeds(
    client: Any,
    model: str,
    target_date: dt.date,
    generated_at_iso: str,
    ai_raw_path: pathlib.Path,
    overall_raw_path: pathlib.Path,
    active_model_ref: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Curate both AI Briefing and Overall feeds from today's raw HN candidates."""
    ai_raw = load_json(ai_raw_path)
    overall_raw = load_json(overall_raw_path)
    ai_candidates = ai_raw.get("candidates") or []
    overall_candidates = overall_raw.get("candidates") or []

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
    selected_ai_ids = {int(s["id"]) for s in ai_digest["stories"]}

    overall_compact = compact_candidates_for_prompt(overall_candidates, exclude_ids=selected_ai_ids)
    overall_system = (
        "You are an expert technology editor curating the daily 'Overall' Hacker News briefing covering EVERY major topic today "
        "(Software/Dev, Systems/Hardware, Security, Science/Health, Business/Economy, Policy, Culture — NOT only AI). "
        "Select 5 to 7 top stories spanning diverse categories from the provided candidates (candidates already exclude today's AI picks). "
        "Rules:\n"
        "- Only return integer `id` values that exist verbatim in the candidate list.\n"
        "- Mark the 1-2 hottest/most buzzworthy stories with `is_hot: true`.\n"
        "- Mark deeply technical/systems/cryptography/security stories with `is_advanced: true` (aim for 2 Advanced stories, 4-5 Beginner-Friendly).\n"
        "- Write plain-English `tldr` (1 crisp sentence), `why_it_matters` (2-3 sentences), 2-3 comment-grounded `hn_takeaways`, and 1-3 clear `jargon_buster` terms (2-3 required on Advanced stories)."
    )
    overall_prompt = (
        f"Date: {format_display_date(target_date)} ({target_date.isoformat()})\n"
        f"Candidates JSON:\n{json.dumps(overall_compact, ensure_ascii=False)}"
    )
    overall_curation = call_gemini_structured(
        client=client,
        model=model,
        system_prompt=overall_system,
        user_prompt=overall_prompt,
        schema=DAILY_CURATION_SCHEMA,
        active_model_ref=active_model_ref,
    )
    overall_digest = build_daily_digest_payload(
        feed="overall",
        target_date=target_date,
        generated_at_iso=generated_at_iso,
        raw_curation=overall_curation,
        candidates=overall_candidates,
        exclude_ids=selected_ai_ids,
    )
    return ai_digest, overall_digest


def synthesize_weekly_conclusion(
    client: Any,
    model: str,
    target_date: dt.date,
    archive_dir: pathlib.Path,
    active_model_ref: list[str] | None = None,
) -> dict[str, Any]:
    """Generate the Weekly Conclusion JSON from up to the last 7 archived days."""
    archive_days = load_recent_archive_for_weekly(archive_dir, target_date=target_date, max_days=7)
    if not archive_days:
        raise RuntimeError(f"No archived days found in {archive_dir} to synthesize weekly conclusion.")

    iso_year, iso_week, _ = target_date.isocalendar()
    week_id = f"{iso_year}-W{iso_week:02d}"
    days_covered = [d["date"] for d in archive_days]

    compact_days: list[dict[str, Any]] = []
    for day in archive_days:
        compact_day: dict[str, Any] = {"date": day["date"], "ai": [], "overall": []}
        for feed_key in ("ai", "overall"):
            digest = day.get(feed_key)
            if not isinstance(digest, dict):
                continue
            for st in digest.get("stories") or []:
                compact_day[feed_key].append(
                    {
                        "id": st.get("id"),
                        "title": st.get("title"),
                        "category": st.get("category"),
                        "is_hot": st.get("is_hot"),
                        "is_advanced": st.get("is_advanced"),
                        "tldr": st.get("tldr"),
                        "why_it_matters": st.get("why_it_matters"),
                        "jargon_buster": st.get("jargon_buster", []),
                    }
                )
        compact_days.append(compact_day)

    weekly_system = (
        "You are synthesizing a 'Weekly Conclusion' from the past week's AI Briefing and Overall Hacker News archives "
        "for a reader who is NEW to AI. Focus on what the reader should carry forward into next week.\n"
        "Requirements:\n"
        "- `headline`: punchy 8-14 word summary of the week.\n"
        "- `summary`: 2 clear sentences capturing the week across AI and broader tech.\n"
        "- `big_picture`: 3 themes (`scope` should be 'AI', 'AI & Tech', or 'Overall').\n"
        "- `carry_forward`: 4-5 actionable, lasting takeaways.\n"
        "- `must_reads`: 3-4 standout story `id`s verbatim from the archived days, with `why_read`.\n"
        "- `vocabulary_recap`: 5 essential beginner-friendly AI terms seen this week (with `seen_in` like 'Dec 15 · ...')."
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
        raw_weekly.get("must_reads") or [],
        archive_days=archive_days,
        max_items=4,
    )
    if not must_reads:
        raise RuntimeError("Weekly synthesis produced 0 valid must_reads matching archive story IDs.")

    return {
        "week_id": week_id,
        "title": "Weekly Conclusion",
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

    if archive_dir.exists():
        days = load_recent_archive_for_weekly(archive_dir, target_date=dt.date(2099, 12, 31), max_days=7)
        assert days, f"No valid archive days in {archive_dir}"
        for d in days:
            for feed_key in ("ai", "overall"):
                if d.get(feed_key):
                    assert isinstance(d[feed_key].get("stories"), list), f"Missing stories in {d['date']}/{feed_key}"
    if weekly_dir.exists():
        weekly_files = sorted(weekly_dir.glob("*.json"))
        for wf in weekly_files:
            wdata = load_json(wf)
            for req_key in ("week_id", "big_picture", "carry_forward", "must_reads", "vocabulary_recap"):
                assert req_key in wdata, f"Missing {req_key} in {wf}"
    if history_path.exists():
        hdata = load_json(history_path)
        assert isinstance(hdata.get("seen_ids"), list), "history.json missing seen_ids list"

    print("Validation passed: canonicalization, archive schemas, weekly schemas, and history.json are valid.")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Curate daily Hacker News AI & Overall briefings using the Gemini API."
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
        "--overall-raw",
        type=pathlib.Path,
        default=pathlib.Path("data/raw_overall_candidates.json"),
        help="Path to raw Overall candidates JSON (default: data/raw_overall_candidates.json)",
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
    ai_digest, overall_digest = curate_daily_feeds(
        client=client,
        model=args.model,
        target_date=target_date,
        generated_at_iso=generated_at_iso,
        ai_raw_path=args.ai_raw,
        overall_raw_path=args.overall_raw,
        active_model_ref=active_model_ref,
    )

    date_slug = target_date.isoformat()
    ai_archive_path = args.archive_dir / date_slug / "ai.json"
    overall_archive_path = args.archive_dir / date_slug / "overall.json"
    write_json(ai_archive_path, ai_digest)
    write_json(overall_archive_path, overall_digest)
    write_json(pathlib.Path("data/curated_digest.json"), ai_digest)
    write_json(pathlib.Path("data/curated_overall_digest.json"), overall_digest)

    update_history_file(
        history_path=args.history,
        target_date=target_date,
        ai_stories=ai_digest["stories"],
        overall_stories=overall_digest["stories"],
        generated_at_iso=generated_at_iso,
    )

    print(
        f"Curated {date_slug}: {len(ai_digest['stories'])} AI stories -> {ai_archive_path}, "
        f"{len(overall_digest['stories'])} Overall stories -> {overall_archive_path}"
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
        weekly_path = args.weekly_dir / f"{weekly_payload['week_id']}.json"
        write_json(weekly_path, weekly_payload)
        print(f"Synthesized Weekly Conclusion ({weekly_payload['week_id']}) -> {weekly_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
