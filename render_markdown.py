#!/usr/bin/env python3
"""Render curated Hacker News digest JSON into clean Markdown digests.

By default, reads ``data/curated_digest.json`` and writes both
``digests/<YYYY-MM-DD>.md`` and ``latest.md`` using UTF-8 encoding.
Pass ``--world`` / ``--japan`` to render the RSS World and Japan briefings into
``digests/<YYYY-MM-DD>-world.md`` / ``latest-world.md`` and
``digests/<YYYY-MM-DD>-japan.md`` / ``latest-japan.md``.
Pass ``--weekly`` to render the Weekly Conclusion JSON from ``data/weekly/``
into ``digests/weekly-<week_id>.md`` and ``latest-weekly.md``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _escape_md_inline(text: str) -> str:
    """Normalize whitespace in single-line Markdown fields."""
    return " ".join(str(text).split())


def _escape_md_link_text(text: str) -> str:
    """Escape square brackets inside Markdown link labels."""
    return _escape_md_inline(text).replace("[", r"\[").replace("]", r"\]")


def _is_rss(obj: dict[str, Any], default: bool = False) -> bool:
    st = obj.get("source_type")
    return st == "rss" if st else default


def _format_badges(story: dict[str, Any], rss: bool = False) -> str:
    badges: list[str] = []
    if story.get("is_hot"):
        badges.append("**🔥 Hot Topic**")
    if not rss:
        if story.get("is_rising"):
            badges.append("**⚡ Rising**")
        if story.get("is_advanced"):
            badges.append("**🎓 Advanced**")
        else:
            badges.append("**✨ Beginner-Friendly**")

    category = _escape_md_inline(story.get("category", ""))
    if category:
        badges.append(f"*{category}*")
    return " · ".join(badges)


def render_markdown(
    digest: dict[str, Any],
    *,
    feed_title: str = "AI Briefing",
    jargon_heading: str = "New to AI? Jargon Buster",
    footer_topic: str = "Hacker News AI discussions",
) -> str:
    """Convert a curated digest dictionary into a Markdown document."""
    date_str = str(digest.get("date", "")).strip() or "unknown-date"
    display_date = _escape_md_inline(digest.get("display_date") or date_str)
    greeting = _escape_md_inline(digest.get("greeting") or "Good Morning")
    resolved_title = _escape_md_inline(feed_title or "AI Briefing")
    subtitle = _escape_md_inline(
        digest.get("subtitle")
        or "Your Hacker News AI briefing — tailored for newcomers"
    )
    hot_theme = _escape_md_inline(digest.get("hot_theme_summary") or "")
    generated_at = _escape_md_inline(digest.get("generated_at") or "")

    stories: list[dict[str, Any]] = sorted(
        digest.get("stories") or [],
        key=lambda s: int(s.get("rank", 999)),
    )

    total_stories = len(stories)
    total_minutes = sum(int(s.get("reading_time_min", 2) or 2) for s in stories)
    hot_count = sum(1 for s in stories if s.get("is_hot"))
    advanced_count = sum(1 for s in stories if s.get("is_advanced"))
    beginner_count = total_stories - advanced_count
    digest_rss = _is_rss(digest) or (
        bool(stories) and all(_is_rss(s) for s in stories)
    )
    if digest_rss:
        stats_line = (
            f"**Date:** `{date_str}` · "
            f"**{total_stories} stories** · "
            f"~{total_minutes} min read · "
            f"🔥 {hot_count} Hot"
        )
    else:
        stats_line = (
            f"**Date:** `{date_str}` · "
            f"**{total_stories} stories** · "
            f"~{total_minutes} min read · "
            f"🔥 {hot_count} Hot · "
            f"✨ {beginner_count} Beginner-Friendly · "
            f"🎓 {advanced_count} Advanced"
        )

    lines: list[str] = [
        f"# {greeting} — {resolved_title} ({display_date})",
        "",
        f"*{subtitle}*",
        "",
        stats_line,
        "",
    ]

    if digest.get("status") == "unavailable" or not stories:
        notice = (
            "> *本日のニュースは配信元から取得できませんでした。*"
            if digest.get("lang") == "ja"
            else "> *Today's briefing for this feed could not be fetched from upstream sources.*"
        )
        lines.extend([notice, "", "---", ""])
        resolved_footer_topic = _escape_md_inline(
            footer_topic or "Hacker News discussions"
        )
        footer = f"*Curated from {resolved_footer_topic} for {date_str}."
        if generated_at:
            footer += f" Generated at `{generated_at}`."
        footer += "*"
        lines.extend([footer, ""])
        return "\n".join(lines)

    if hot_theme:
        lines.extend(
            [
                "## Today's Pulse",
                "",
                f"> {hot_theme}",
                "",
            ]
        )

    lines.extend(["## At a Glance", ""])
    for idx, story in enumerate(stories, start=1):
        rank = story.get("rank", idx)
        title = _escape_md_inline(story.get("title", "Untitled"))
        points = story.get("points", 0)
        comments = story.get("comments_count", 0)
        hn_url = str(story.get("hn_url") or "").strip()
        url = str(story.get("url") or hn_url).strip()

        story_rss = _is_rss(story, digest_rss)
        tag_parts: list[str] = []
        if story.get("is_hot"):
            tag_parts.append("`Hot Topic`")
        if not story_rss:
            if story.get("is_rising"):
                tag_parts.append("`Rising`")
            if story.get("is_advanced"):
                tag_parts.append("`Advanced`")
            else:
                tag_parts.append("`Beginner-Friendly`")
        tags = " ".join(tag_parts)
        tags_prefix = f"{tags} " if tags else ""

        title_md = f"[{_escape_md_link_text(title)}]({url})" if url else title
        if story_rss:
            src = _escape_md_inline(story.get("source_name") or story.get("domain") or "")
            suffix = f" — {src}" if src else ""
            lines.append(f"{rank}. {tags_prefix}**{title_md}**{suffix}")
        else:
            lines.append(
                f"{rank}. {tags_prefix}**{title_md}** — ▲ {points} pts · 💬 {comments} comments"
            )

    lines.extend(["", "---", ""])

    for idx, story in enumerate(stories, start=1):
        rank = story.get("rank", idx)
        title = _escape_md_inline(story.get("title", "Untitled"))
        hn_url = str(story.get("hn_url") or "").strip()
        url = str(story.get("url") or hn_url).strip()
        domain = _escape_md_inline(story.get("domain") or "news.ycombinator.com")
        points = story.get("points", 0)
        comments = story.get("comments_count", 0)
        reading_min = story.get("reading_time_min", 2)
        tldr = _escape_md_inline(story.get("tldr") or "")
        why = _escape_md_inline(story.get("why_it_matters") or "")
        takeaways = story.get("hn_takeaways") or []
        jargon = story.get("jargon_buster") or []

        lines.append(f"## {rank}. {title}")
        lines.append("")
        story_rss = _is_rss(story, digest_rss)
        badges_md = _format_badges(story, rss=story_rss)
        if badges_md:
            lines.append(badges_md)
            lines.append("")

        if story_rss:
            src_name = _escape_md_inline(story.get("source_name") or story.get("domain") or "")
            published = _escape_md_inline(story.get("published_at_iso") or "")
            src_md = f"[{src_name}]({url})" if (url and src_name) else src_name
            parts = [f"Source: {src_md}"] if src_md else []
            if published:
                parts.append(f"🕒 {published}")
            parts.append(f"⏱️ {reading_min} min read")
            lines.append(" · ".join(parts))
        else:
            source_md = f"[{domain}]({url})" if url else domain
            hn_md = f"[{comments} comments]({hn_url})" if hn_url else f"{comments} comments"
            lines.append(
                f"Source: {source_md} · ▲ {points} points · 💬 {hn_md} · ⏱️ {reading_min} min read"
            )
        lines.append("")

        if tldr:
            lines.append(f"> **TL;DR:** {tldr}")
            lines.append("")

        if why:
            lines.append("**Why it matters**")
            lines.append("")
            lines.append(why)
            lines.append("")

        if takeaways:
            lines.append("**Key Context**" if story_rss else "**What Hacker News is saying**")
            lines.append("")
            for item in takeaways:
                cleaned = _escape_md_inline(item)
                if cleaned:
                    lines.append(f"- {cleaned}")
            lines.append("")

        if jargon:
            resolved_jargon_heading = (
                "Key Terms"
                if story_rss
                else _escape_md_inline(jargon_heading or "Jargon Buster")
            )
            lines.append(f"**{resolved_jargon_heading}**")
            lines.append("")
            for entry in jargon:
                term = _escape_md_inline(entry.get("term", ""))
                meaning = _escape_md_inline(entry.get("meaning", ""))
                if term and meaning:
                    lines.append(f"- **{term}:** {meaning}")
            lines.append("")

        action_links: list[str] = []
        if url:
            action_links.append(f"[Read Original Article ↗]({url})")
        if hn_url and not story_rss:
            if hn_url != url:
                action_links.append(f"[Hacker News Discussion]({hn_url})")
            else:
                action_links.append(f"[View on Hacker News]({hn_url})")
        if action_links:
            lines.append(" | ".join(action_links))
            lines.append("")

        if idx < total_stories:
            lines.extend(["---", ""])

    lines.extend(["---", ""])
    resolved_footer_topic = _escape_md_inline(
        footer_topic or "Hacker News discussions"
    )
    footer = f"*Curated from {resolved_footer_topic} for {date_str}."
    if generated_at:
        footer += f" Generated at `{generated_at}`."
    footer += "*"
    lines.append(footer)
    lines.append("")

    return "\n".join(lines)


def render_weekly_markdown(weekly: dict[str, Any]) -> str:
    """Convert a Weekly Conclusion JSON dictionary into a Markdown document."""
    week_id = _escape_md_inline(weekly.get("week_id") or "unknown-week")
    title = _escape_md_inline(weekly.get("title") or "Weekly Conclusion")
    date_range = _escape_md_inline(weekly.get("date_range") or week_id)
    generated_date = _escape_md_inline(weekly.get("generated_date") or "")
    display_date = _escape_md_inline(weekly.get("display_date") or generated_date)
    days_covered = [str(d).strip() for d in (weekly.get("days_covered") or []) if str(d).strip()]
    headline = _escape_md_inline(weekly.get("headline") or "")
    summary = _escape_md_inline(weekly.get("summary") or "")
    big_picture = weekly.get("big_picture") or []
    carry_forward = weekly.get("carry_forward") or []
    must_reads = weekly.get("must_reads") or []
    vocabulary_recap = weekly.get("vocabulary_recap") or []

    lines: list[str] = [
        f"# {title} — {date_range}",
        "",
    ]

    meta_parts = [f"**Week:** `{week_id}`"]
    if display_date and generated_date:
        meta_parts.append(f"**Published:** {display_date} (`{generated_date}`)")
    elif generated_date:
        meta_parts.append(f"**Published:** `{generated_date}`")
    if days_covered:
        meta_parts.append(f"**Days Covered:** {', '.join(f'`{d}`' for d in days_covered)}")
    lines.append(" · ".join(meta_parts))
    lines.append("")

    if headline:
        lines.extend([f"## {headline}", ""])
    if summary:
        lines.extend([f"> {summary}", ""])

    if big_picture:
        lines.extend(["## The Week's Big Picture", ""])
        for idx, item in enumerate(big_picture, start=1):
            theme = _escape_md_inline(item.get("theme", ""))
            scope = _escape_md_inline(item.get("scope", ""))
            explanation = _escape_md_inline(item.get("explanation", ""))
            if not theme:
                continue
            scope_md = f" (`{scope}`)" if scope else ""
            lines.append(f"### {idx}. {theme}{scope_md}")
            lines.append("")
            if explanation:
                lines.append(explanation)
                lines.append("")

    if carry_forward:
        lines.extend(["## What to Carry Forward", ""])
        for idx, item in enumerate(carry_forward, start=1):
            point = _escape_md_inline(item.get("point", ""))
            detail = _escape_md_inline(item.get("detail", ""))
            if point and detail:
                lines.append(f"{idx}. **{point}** — {detail}")
            elif point:
                lines.append(f"{idx}. **{point}**")
        lines.append("")

    if must_reads:
        lines.extend(["## Top Must-Reads of the Week", ""])
        for idx, story in enumerate(must_reads, start=1):
            stitle = _escape_md_inline(story.get("title", "Untitled"))
            sdate = _escape_md_inline(story.get("date", ""))
            feed = _escape_md_inline(story.get("feed", ""))
            feed_label = {
                "ai": "AI Briefing",
                "world": "World",
                "japan": "Japan",
                "overall": "Overall",
            }.get(feed.lower(), feed)
            story_rss = _is_rss(story, feed.lower() in ("world", "japan"))
            url = str(story.get("url") or "").strip()
            hn_url = str(story.get("hn_url") or "").strip()
            domain = _escape_md_inline(
                (story.get("source_name") or story.get("domain") or "") if story_rss
                else (story.get("domain") or "")
            )
            why_read = _escape_md_inline(story.get("why_read") or "")

            tag_parts: list[str] = []
            if sdate:
                tag_parts.append(f"`{sdate}`")
            if feed_label:
                tag_parts.append(f"`{feed_label}`")
            if story.get("is_hot"):
                tag_parts.append("`Hot Topic`")
            if not story_rss:
                if story.get("is_advanced"):
                    tag_parts.append("`Advanced`")
                else:
                    tag_parts.append("`Beginner-Friendly`")

            title_md = f"[{_escape_md_link_text(stitle)}]({url})" if url else stitle
            lines.append(f"### {idx}. {title_md}")
            lines.append("")
            if tag_parts:
                lines.append(" ".join(tag_parts))
                lines.append("")
            if why_read:
                lines.append(why_read)
                lines.append("")

            links: list[str] = []
            if url:
                label = f"Read Article ({domain}) ↗" if domain else "Read Article ↗"
                links.append(f"[{label}]({url})")
            if hn_url and not story_rss:
                links.append(f"[Hacker News Discussion]({hn_url})")
            if links:
                lines.append(" | ".join(links))
                lines.append("")

    if vocabulary_recap:
        lines.extend(["## Weekly AI Vocabulary Recap", ""])
        for entry in vocabulary_recap:
            term = _escape_md_inline(entry.get("term", ""))
            meaning = _escape_md_inline(entry.get("meaning", ""))
            seen_in = _escape_md_inline(entry.get("seen_in", ""))
            if term and meaning:
                suffix = f" *(Seen in: {seen_in})*" if seen_in else ""
                lines.append(f"- **{term}:** {meaning}{suffix}")
        lines.append("")

    lines.extend(["---", ""])
    footer = f"*Weekly Conclusion synthesized for `{week_id}` ({date_range})."
    if generated_date:
        footer += f" Generated on `{generated_date}`."
    footer += "*"
    lines.append(footer)
    lines.append("")

    return "\n".join(lines)


def _resolve_latest_weekly_file(weekly_dir: Path) -> Path | None:
    if not weekly_dir.exists() or not weekly_dir.is_dir():
        return None
    candidates = sorted(weekly_dir.glob("*.json"))
    return candidates[-1] if candidates else None


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Render curated Hacker News digest JSON to Markdown files."
    )
    parser.add_argument(
        "--world",
        action="store_true",
        help=(
            "Use World briefing defaults: data/curated_world_digest.json, "
            "digests/<date>-world.md, latest-world.md."
        ),
    )
    parser.add_argument(
        "--japan",
        action="store_true",
        help=(
            "Use Japan briefing defaults: data/curated_japan_digest.json, "
            "digests/<date>-japan.md, latest-japan.md."
        ),
    )
    parser.add_argument(
        "--weekly",
        action="store_true",
        help=(
            "Render a Weekly Conclusion JSON from data/weekly/<week_id>.json "
            "into digests/weekly-<week_id>.md and latest-weekly.md."
        ),
    )
    parser.add_argument(
        "--weekly-dir",
        type=Path,
        default=Path("data/weekly"),
        help="Directory to locate the latest weekly JSON when --weekly is used without --input (default: data/weekly)",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Path to curated digest JSON (default: data/curated_digest.json, data/curated_world_digest.json with --world, data/curated_japan_digest.json with --japan, or latest file in data/weekly with --weekly)",
    )
    parser.add_argument(
        "--digests-dir",
        type=Path,
        default=Path("digests"),
        help="Directory for dated digest Markdown files (default: digests)",
    )
    parser.add_argument(
        "--latest",
        type=Path,
        default=None,
        help="Path to latest Markdown digest (default: latest.md, latest-world.md / latest-japan.md with --world / --japan, or latest-weekly.md with --weekly)",
    )
    parser.add_argument(
        "--suffix",
        type=str,
        default=None,
        help="Optional filename suffix for dated Markdown archive (e.g. '-world')",
    )
    parser.add_argument(
        "--feed-title",
        type=str,
        default=None,
        help="Heading title for the digest (default: 'AI Briefing', or 'World'/'Japan Briefing' with --world/--japan)",
    )
    parser.add_argument(
        "--jargon-heading",
        type=str,
        default=None,
        help="Heading label for the Jargon Buster section",
    )
    parser.add_argument(
        "--footer-topic",
        type=str,
        default=None,
        help="Topic phrase used in the Markdown footer",
    )
    args = parser.parse_args(argv)

    if args.weekly:
        if args.latest is None:
            args.latest = Path("latest-weekly.md")
    elif args.world or args.japan:
        name = "world" if args.world else "japan"
        if args.input is None:
            args.input = Path(f"data/curated_{name}_digest.json")
        if args.latest is None:
            args.latest = Path(f"latest-{name}.md")
        if args.suffix is None:
            args.suffix = f"-{name}"
        if args.feed_title is None:
            args.feed_title = "World Briefing" if args.world else "Japan Briefing"
        if args.jargon_heading is None:
            args.jargon_heading = "Key Terms"
        if args.footer_topic is None:
            args.footer_topic = "international news RSS feeds" if args.world else "Japanese news RSS feeds"
    else:
        if args.input is None:
            args.input = Path("data/curated_digest.json")
        if args.latest is None:
            args.latest = Path("latest.md")
        if args.suffix is None:
            args.suffix = ""
        if args.feed_title is None:
            args.feed_title = "AI Briefing"
        if args.jargon_heading is None:
            args.jargon_heading = "New to AI? Jargon Buster"
        if args.footer_topic is None:
            args.footer_topic = "Hacker News AI discussions"

    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.weekly:
        weekly_input = args.input or _resolve_latest_weekly_file(args.weekly_dir)
        if weekly_input is None or not weekly_input.exists():
            print(
                f"Error: weekly JSON file not found (searched {args.input or args.weekly_dir})",
                file=sys.stderr,
            )
            return 1

        with weekly_input.open("r", encoding="utf-8") as fh:
            weekly = json.load(fh)

        week_id = str(weekly.get("week_id", "")).strip() or weekly_input.stem
        markdown_text = render_weekly_markdown(weekly)

        args.digests_dir.mkdir(parents=True, exist_ok=True)
        dated_path = args.digests_dir / f"weekly-{week_id}.md"
        dated_path.write_text(markdown_text, encoding="utf-8")

        args.latest.parent.mkdir(parents=True, exist_ok=True)
        args.latest.write_text(markdown_text, encoding="utf-8")

        print(f"Wrote {dated_path} and {args.latest} (weekly {week_id}).")
        return 0

    if not args.input.exists():
        print(f"Error: input file not found: {args.input}", file=sys.stderr)
        return 1

    with args.input.open("r", encoding="utf-8") as fh:
        digest = json.load(fh)

    date_str = str(digest.get("date", "")).strip()
    if not date_str:
        print("Error: curated digest JSON is missing a non-empty 'date' field.", file=sys.stderr)
        return 1

    markdown_text = render_markdown(
        digest,
        feed_title=args.feed_title,
        jargon_heading=args.jargon_heading,
        footer_topic=args.footer_topic,
    )

    args.digests_dir.mkdir(parents=True, exist_ok=True)
    dated_path = args.digests_dir / f"{date_str}{args.suffix}.md"
    dated_path.write_text(markdown_text, encoding="utf-8")

    args.latest.parent.mkdir(parents=True, exist_ok=True)
    args.latest.write_text(markdown_text, encoding="utf-8")

    print(f"Wrote {dated_path} and {args.latest} ({len(digest.get('stories', []))} stories).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
