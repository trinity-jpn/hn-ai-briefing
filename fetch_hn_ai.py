#!/usr/bin/env python3
"""Fetch live Hacker News stories from the past 24-48 hours (AI or overall).

Uses only the Python 3.12 standard library and official free Hacker News APIs:
- HN Firebase API (topstories, beststories, item details & top-level comments)
- Algolia HN Search API (recent high-scoring stories & targeted AI search)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import html
import json
import math
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

FIREBASE_BASE = "https://hacker-news.firebaseio.com/v0"
ALGOLIA_SEARCH_URL = "https://hn.algolia.com/api/v1/search"
ALGOLIA_SEARCH_BY_DATE_URL = "https://hn.algolia.com/api/v1/search_by_date"
HN_ITEM_WEB_URL = "https://news.ycombinator.com/item?id={item_id}"

USER_AGENT = "HN-AI-Briefing-Collector/1.0 (+https://news.ycombinator.com)"
DEFAULT_TIMEOUT = 15

# Pure AI / ML / robotics lab and platform domains
AI_DOMAINS = {
    "openai.com",
    "anthropic.com",
    "deepmind.google",
    "huggingface.co",
    "mistral.ai",
    "deepseek.com",
    "x.ai",
    "cohere.com",
    "perplexity.ai",
    "cursor.com",
    "ollama.com",
    "together.ai",
    "groq.com",
    "cerebras.ai",
    "allenai.org",
    "eleuther.ai",
    "stability.ai",
    "midjourney.com",
    "runwayml.com",
    "elevenlabs.io",
    "waymo.com",
    "figure.ai",
    "bostondynamics.com",
    "lmsys.org",
    "lmarena.ai",
    "scale.com",
    "tenstorrent.com",
    "thinkingmachines.ai",
    "windsurf.com",
    "cognition.ai",
    "langchain.com",
    "vllm.ai",
    "pytorch.org",
}

# Case-sensitive patterns for short acronyms & product names that would collide
# with ordinary words if matched case-insensitively.
CASE_SENSITIVE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("AI", re.compile(r"\b(?:AI|AIs|AI's|GenAI|OpenAI|xAI)\b")),
    ("ML", re.compile(r"\b(?:ML|AutoML|TinyML|MLOps|CoreML|MLX)\b")),
    ("LLM", re.compile(r"\b(?:LLMs?|VLMs?|SLMs?|MLLMs?)\b")),
    ("AGI", re.compile(r"\b(?:AGI|ASI)\b")),
    ("RL/Alignment", re.compile(r"\b(?:RLHF|RLAIF|RLVR|GRPO|DPO|PPO)\b")),
    ("LoRA/Quant", re.compile(r"\b(?:LoRA|QLoRA|GGUF|AWQ|GPTQ|FP8|FP4|INT4|MXFP4)\b")),
    ("RAG/MCP", re.compile(r"\b(?:RAG|MCP|A2A)\b")),
    ("MoE", re.compile(r"\bMoE\b")),
    ("AI-Hardware", re.compile(r"\b(?:GPUs?|TPUs?|NPUs?|CUDA|ROCm|TensorRT|Triton)\b")),
    ("GPT", re.compile(r"\b(?:ChatGPT|GPT-?\d[\w.-]*|GPTs?)\b")),
    ("OpenAI-o", re.compile(r"\b(?:o1|o3|o4)(?:-mini|-pro|-preview)?\b")),
    ("Models", re.compile(r"\b(?:Claude|Sonnet|Opus|Haiku|Gemini|Gemma|Llama(?:\s?\d)?|Mistral|Mixtral|Codestral|Devstral|Qwen\d*(?:\.\d+)?|DeepSeek|Grok(?:-?\d)?|Phi-?\d|Command\s?R|Nemotron|Olmo|OLMo|Kimi|MiniMax|GLM-?\d|Seedance|Veo\s?\d?|Sora)\b")),
    ("AI-Audio/Vision", re.compile(r"\b(?:OCR|ASR|TTS|STT|NLP)\b")),
    ("ONNX/vLLM", re.compile(r"\b(?:ONNX|vLLM|SGLang|TensorFlow|PyTorch|JAX|Diffusers|ComfyUI|LiteLLM)\b")),
]

# Case-insensitive patterns for unambiguous AI / ML / robotics / AI-policy phrases.
CASE_INSENSITIVE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("artificial-intelligence", re.compile(r"\bartificial intelligence\b", re.I)),
    ("machine-learning", re.compile(r"\bmachine learning\b", re.I)),
    ("deep-learning", re.compile(r"\bdeep learning\b", re.I)),
    ("neural-network", re.compile(r"\bneural (?:network|networks|net|nets|engine|rendering)\b", re.I)),
    ("language-model", re.compile(r"\b(?:large |small |vision |foundation |frontier |reasoning |world |diffusion |multimodal |open[- ]?weights? )?(?:language )?models?\b(?<!3d model)(?<!car model)", re.I)),
    ("ai-compound", re.compile(r"\bai[-/](?:powered|native|first|driven|based|generated|assisted|agent|agents|model|models|coding|safety|alignment|policy|regulation|chip|chips|accelerator|bubble|slop|tool|tools|search|browser|assistant|lab|labs|datacenter|infra|infrastructure|research)\b", re.I)),
    ("ai-phrase", re.compile(r"\b(?:agentic|coding agents?|ai agents?|multi-?agent|computer use|tool use|model context protocol|vibe coding|prompt injection|prompt engineering|jailbreak(?:ing|s)?|context window|kv cache|speculative decoding|mechanistic interpretability|constitutional ai|ai safety|ai alignment|ai policy|ai regulation|ai copyright|ai bubble|ai slop|ai chip|ai accelerator|ai data ?center)\b", re.I)),
    ("training-ml", re.compile(r"\b(?:fine-?tun(?:e|ed|ing)|pre-?train(?:ed|ing)|post-?train(?:ed|ing)|reinforcement learning|supervised learning|unsupervised learning|self-?supervised|distillation|quantiz(?:e|ed|ation)|synthetic data|attention mechanism|transformer architecture|backpropagation|gradient descent|embeddings?|vector database|semantic search|tokeniz(?:er|ation)|hallucinat(?:e|es|ing|ion|ions))\b", re.I)),
    ("generative-media", re.compile(r"\b(?:text-to-(?:speech|image|video|audio|3d)|speech-to-text|image generation|video generation|voice cloning|stable diffusion|midjourney|dall-?e|whisper|flux\.?\d?|elevenlabs)\b", re.I)),
    ("ai-tools-orgs", re.compile(r"\b(?:openai|anthropic|deepmind|hugging ?face|huggingface|perplexity|cohere|langchain|langgraph|llamaindex|llama\.cpp|ollama|openclaw|claude code|codex cli|github copilot|copilot|cursor ide|windsurf|devin|notebooklm|lmarena|chatbot|chatbots|deepseek|mistral|qwen|nvidia|cerebras|tenstorrent|groq)\b", re.I)),
    ("robotics-autonomy", re.compile(r"\b(?:robotics|humanoid robots?|humanoid|embodied ai|autonomous vehicles?|self-?driving|waymo|boston dynamics|unitree|figure ai|robotic arm|quadruped robot|autonomous drones?)\b", re.I)),
    ("cv-nlp", re.compile(r"\b(?:computer vision|natural language processing|speech recognition|machine translation|object detection|image segmentation)\b", re.I)),
]

# Separate tighter pattern for "language model" / "foundation model" so plain "model" never false-positives
STRICT_MODEL_PATTERN = re.compile(
    r"\b(?:large language|language|foundation|frontier|reasoning|world|diffusion|multimodal|vision|embedding|open[- ]?weights?|ai|ml)\s+models?\b",
    re.I,
)

# Replace the overly broad "language-model" entry in CASE_INSENSITIVE_PATTERNS
CASE_INSENSITIVE_PATTERNS = [
    (name, STRICT_MODEL_PATTERN if name == "language-model" else pat)
    for name, pat in CASE_INSENSITIVE_PATTERNS
]

# Explicit negative filters to reject obvious non-AI false positives when only a
# weak keyword matched (for example, "Adobe Illustrator" or "Airbnb").
FALSE_POSITIVE_HINTS = re.compile(
    r"\b(?:adobe illustrator|amnesty international|airlines?|airbnb|airport)\b",
    re.I,
)

ALGOLIA_QUERIES = [
    "AI",
    "LLM",
    "Claude",
    "OpenAI",
    "machine learning",
    "robotics",
]


def http_get_json(url: str, timeout: int = DEFAULT_TIMEOUT, retries: int = 2) -> Any:
    """Fetch JSON from a URL with simple retry logic."""
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(0.4 * (attempt + 1))
    raise RuntimeError(f"GET {url} failed: {last_err}") from last_err


def fetch_firebase_item(item_id: int) -> dict[str, Any] | None:
    """Fetch a single HN item from the official Firebase API."""
    url = f"{FIREBASE_BASE}/item/{item_id}.json"
    try:
        data = http_get_json(url, timeout=DEFAULT_TIMEOUT, retries=2)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    return data


def extract_domain(url: str | None) -> str:
    """Extract normalized hostname from a URL."""
    if not url:
        return "news.ycombinator.com"
    parsed = urllib.parse.urlparse(url)
    host = (parsed.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host or "news.ycombinator.com"


def clean_html_text(raw_html: str | None, max_chars: int = 400) -> str:
    """Strip HTML tags from HN comment/post HTML and truncate cleanly."""
    if not raw_html:
        return ""
    text = raw_html
    # Convert paragraph and line break tags into readable separators
    text = re.sub(r"(?i)<\s*p\s*>", "\n", text)
    text = re.sub(r"(?i)<\s*br\s*/?\s*>", "\n", text)
    # Remove remaining HTML tags
    text = re.sub(r"<[^>]+>", "", text)
    # Decode HTML entities
    text = html.unescape(text)
    # Collapse excess whitespace while preserving single spaces
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= max_chars:
        return text
    truncated = text[: max_chars - 3].rsplit(" ", 1)[0].rstrip(" ,;:-")
    if len(truncated) < max_chars // 2:
        truncated = text[: max_chars - 3].rstrip()
    return truncated + "..."


def match_ai_story(title: str, url: str | None, domain: str) -> list[str]:
    """Return list of matched AI topic labels/keywords, or empty list if not AI."""
    matched: list[str] = []
    seen_labels: set[str] = set()

    def add_match(label: str) -> None:
        if label not in seen_labels:
            seen_labels.add(label)
            matched.append(label)

    # Check domain against pure AI labs/orgs
    for ai_dom in AI_DOMAINS:
        if domain == ai_dom or domain.endswith("." + ai_dom):
            add_match(f"domain:{ai_dom}")
            break

    # Check title against case-sensitive & case-insensitive AI patterns
    for label, pattern in CASE_SENSITIVE_PATTERNS:
        if pattern.search(title):
            add_match(label)

    for label, pattern in CASE_INSENSITIVE_PATTERNS:
        if pattern.search(title):
            add_match(label)

    # Also check URL path for strong AI terms if title didn't trigger yet
    if not matched and url:
        path = urllib.parse.urlparse(url).path.replace("-", " ").replace("_", " ")
        for label, pattern in CASE_INSENSITIVE_PATTERNS:
            if label in {"artificial-intelligence", "machine-learning", "deep-learning", "ai-tools-orgs", "robotics-autonomy"}:
                if pattern.search(path):
                    add_match(f"url:{label}")

    # Filter obvious false positive when only generic "AI" matched alongside e.g. Adobe Illustrator
    if matched == ["AI"] and FALSE_POSITIVE_HINTS.search(title):
        return []

    return matched


def is_ai_domain(domain: str) -> bool:
    """Return True if domain matches or is a subdomain of a known AI_DOMAINS entry."""
    return any(domain == ai_dom or domain.endswith("." + ai_dom) for ai_dom in AI_DOMAINS)


def load_seen_ids(history_path: pathlib.Path | None) -> set[int]:
    """Load previously curated story IDs from history.json if present.

    Compatible with flat lists (seen_ids / ids / story_ids / curated_ids),
    digest arrays (digests / stories / items), rolling dated entries
    (entries: [{"id": 123, "date": "YYYY-MM-DD", ...}]), and date-keyed maps
    (seen_by_date: {"YYYY-MM-DD": [123, ...]}).
    """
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

    def collect_from_seq(seq: Any) -> None:
        if not isinstance(seq, list):
            return
        for entry in seq:
            if isinstance(entry, (int, str)):
                add_id(entry)
            elif isinstance(entry, dict):
                add_id(entry.get("id"))
                add_id(entry.get("story_id"))
                for nested_key in ("story_ids", "seen_ids", "ids", "stories", "items", "entries"):
                    if nested_key in entry:
                        collect_from_seq(entry[nested_key])

    if isinstance(data, list):
        collect_from_seq(data)
    elif isinstance(data, dict):
        for key in ("seen_ids", "ids", "story_ids", "curated_ids", "stories", "items", "entries", "digests"):
            if key in data:
                collect_from_seq(data[key])
        seen_by_date = data.get("seen_by_date")
        if isinstance(seen_by_date, dict):
            for date_val in seen_by_date.values():
                if isinstance(date_val, list):
                    collect_from_seq(date_val)
                elif isinstance(date_val, dict):
                    for nested_val in date_val.values():
                        collect_from_seq(nested_val)
    return seen


def determine_reference_timestamp(firebase_items: list[dict[str, Any]]) -> tuple[float, bool]:
    """Determine reference current UTC timestamp.

    Normally uses the local system clock, but if the live HN feed's newest
    timestamps diverge by > 1 hour (e.g. skewed local clock), automatically
    anchors to the live HN server timestamp so recency filters remain accurate.
    """
    system_now = time.time()
    valid_times = [
        int(it["time"])
        for it in firebase_items
        if isinstance(it.get("time"), (int, float)) and it["time"] > 0
    ]
    if not valid_times:
        return system_now, False
    latest_hn_ts = float(max(valid_times))
    if abs(system_now - latest_hn_ts) > 3600:
        return latest_hn_ts, True
    return max(system_now, latest_hn_ts), False


def fetch_algolia_candidate_ids(
    cutoff_ts: int,
    mode: str = "ai",
    rising_cutoff_ts: int | None = None,
    rising_min_points: int = 15,
) -> dict[int, set[str]]:
    """Query Algolia HN Search API for recent high-scoring stories (and AI hits in ai mode)."""
    found: dict[int, set[str]] = {}

    def record(hit: dict[str, Any], tag: str) -> None:
        obj_id = hit.get("objectID")
        if obj_id and str(obj_id).isdigit():
            sid = int(obj_id)
            found.setdefault(sid, set()).add(tag)

    # 1. Recent high-scoring stories across all of HN in the time window
    params_recent = urllib.parse.urlencode(
        {
            "tags": "story",
            "numericFilters": f"created_at_i>{cutoff_ts},points>=25",
            "hitsPerPage": 100,
        }
    )
    try:
        res = http_get_json(f"{ALGOLIA_SEARCH_BY_DATE_URL}?{params_recent}")
        for hit in res.get("hits", []):
            record(hit, "algolia_recent_top")
    except Exception as exc:
        print(f"[warn] Algolia recent search failed: {exc}", file=sys.stderr)

    # 1b. Fresh rising/breaking stories in the short window (<6h, >=15 pts)
    if rising_cutoff_ts is not None:
        params_rising = urllib.parse.urlencode(
            {
                "tags": "story",
                "numericFilters": f"created_at_i>{rising_cutoff_ts},points>={rising_min_points}",
                "hitsPerPage": 80,
            }
        )
        try:
            res = http_get_json(f"{ALGOLIA_SEARCH_BY_DATE_URL}?{params_rising}")
            for hit in res.get("hits", []):
                record(hit, "algolia_rising")
        except Exception as exc:
            print(f"[warn] Algolia rising search failed: {exc}", file=sys.stderr)

    # 2. Mode-specific popularity/relevance queries in window
    if mode == "overall":
        params_popular = urllib.parse.urlencode(
            {
                "tags": "story",
                "numericFilters": f"created_at_i>{cutoff_ts},points>=50",
                "hitsPerPage": 100,
            }
        )
        try:
            res = http_get_json(f"{ALGOLIA_SEARCH_URL}?{params_popular}")
            for hit in res.get("hits", []):
                record(hit, "algolia_popular")
        except Exception as exc:
            print(f"[warn] Algolia popular search failed: {exc}", file=sys.stderr)
        return found

    # Targeted AI keyword searches sorted by relevance/popularity in window
    for query in ALGOLIA_QUERIES:
        params_q = urllib.parse.urlencode(
            {
                "query": query,
                "tags": "story",
                "numericFilters": f"created_at_i>{cutoff_ts},points>=15",
                "hitsPerPage": 35,
            }
        )
        try:
            res = http_get_json(f"{ALGOLIA_SEARCH_URL}?{params_q}")
            for hit in res.get("hits", []):
                record(hit, f"algolia_query:{query}")
        except Exception as exc:
            print(f"[warn] Algolia query '{query}' failed: {exc}", file=sys.stderr)

    return found


def fetch_top_comments(
    story_item: dict[str, Any],
    max_comments: int = 5,
    max_probe: int = 12,
    max_chars: int = 400,
) -> list[dict[str, Any]]:
    """Fetch top 3-5 clean top-level comments for a story."""
    kids = story_item.get("kids")
    if not isinstance(kids, list) or not kids:
        return []

    probe_ids = [int(k) for k in kids[:max_probe] if isinstance(k, int)]
    if not probe_ids:
        return []

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(probe_ids))) as pool:
        fetched = list(pool.map(fetch_firebase_item, probe_ids))

    comments: list[dict[str, Any]] = []
    for item in fetched:
        if not item:
            continue
        if item.get("deleted") or item.get("dead"):
            continue
        if item.get("type") != "comment":
            continue
        cleaned = clean_html_text(item.get("text"), max_chars=max_chars)
        if not cleaned or len(cleaned) < 20:
            continue
        created_ts = item.get("time")
        created_iso = (
            dt.datetime.fromtimestamp(created_ts, tz=dt.timezone.utc).isoformat()
            if isinstance(created_ts, (int, float))
            else None
        )
        comments.append(
            {
                "id": item.get("id"),
                "author": item.get("by") or "unknown",
                "text": cleaned,
                "created_at_iso": created_iso,
            }
        )
        if len(comments) >= max_comments:
            break

    return comments


def compute_velocity_per_hour(points: int, comments_count: int, age_hours: float) -> float:
    """Compute engagement velocity per hour for breaking/rising story detection."""
    return round((points + 1.35 * comments_count) / max(age_hours, 0.5), 2)


def compute_rising_score(
    velocity_per_hour: float,
    domain: str,
    top_rank: int | None,
) -> float:
    """Rank rising/breaking stories by velocity with a small boost for AI domains or top-15 placement."""
    boost = 1.0
    if is_ai_domain(domain):
        boost += 0.15
    if top_rank is not None and top_rank <= 15:
        boost += 0.15
    return round(velocity_per_hour * boost, 3)


def compute_rank_score(
    points: int,
    comments_count: int,
    age_hours: float,
    sources: set[str],
    matched_keywords: list[str],
) -> float:
    """Rank candidates balancing HN engagement, discussion depth, and freshness."""
    engagement = points + 1.35 * comments_count
    freshness_boost = 1.0 / math.pow(max(age_hours, 0.5) + 3.0, 0.45)
    source_bonus = 1.0
    if "topstories" in sources:
        source_bonus += 0.15
    if "beststories" in sources:
        source_bonus += 0.10
    specificity_bonus = 1.0 + min(len(matched_keywords), 4) * 0.04
    return round(engagement * freshness_boost * source_bonus * specificity_bonus, 3)


def collect_candidates(
    hours: int = 48,
    limit: int = 25,
    history_path: pathlib.Path | None = None,
    include_seen: bool = False,
    top_n: int = 250,
    best_n: int = 180,
    comments_per_story: int = 5,
    max_comment_chars: int = 400,
    mode: str = "ai",
    rising_slots: int = 5,
    rising_max_age_hours: float = 6.0,
    rising_min_points: int = 15,
) -> dict[str, Any]:
    """Collect, filter, rank, and enrich live HN candidates ('ai' or 'overall')."""
    if mode not in {"ai", "overall"}:
        raise ValueError(f"Unsupported mode: {mode!r} (expected 'ai' or 'overall')")

    seen_ids = load_seen_ids(history_path)

    print("[1/5] Fetching HN Firebase topstories, beststories, and newest reference...")
    top_ids_raw = http_get_json(f"{FIREBASE_BASE}/topstories.json")
    best_ids_raw = http_get_json(f"{FIREBASE_BASE}/beststories.json")
    new_ids_raw = http_get_json(f"{FIREBASE_BASE}/newstories.json")

    id_sources: dict[int, set[str]] = {}
    top_rank_by_id: dict[int, int] = {}
    for rank_idx, sid in enumerate((top_ids_raw or [])[:top_n], start=1):
        sid_int = int(sid)
        id_sources.setdefault(sid_int, set()).add("topstories")
        top_rank_by_id.setdefault(sid_int, rank_idx)
    for sid in (best_ids_raw or [])[:best_n]:
        id_sources.setdefault(int(sid), set()).add("beststories")

    probe_new_ids = [int(sid) for sid in (new_ids_raw or [])[:10]]
    initial_ids = list(id_sources.keys())
    fetch_batch = list(dict.fromkeys(probe_new_ids + initial_ids))

    print(f"[2/5] Fetching {len(fetch_batch)} Firebase story items in parallel...")
    items_by_id: dict[int, dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
        for item in pool.map(fetch_firebase_item, fetch_batch):
            if item and isinstance(item.get("id"), int):
                items_by_id[item["id"]] = item

    ref_ts, clock_skew_adjusted = determine_reference_timestamp(list(items_by_id.values()))
    cutoff_ts = int(ref_ts - hours * 3600)
    rising_cutoff_ts = int(ref_ts - rising_max_age_hours * 3600) if rising_slots > 0 else None
    ref_dt = dt.datetime.fromtimestamp(ref_ts, tz=dt.timezone.utc)
    if clock_skew_adjusted:
        print(f"[info] Local clock differs from live HN feed; anchored window to HN time {ref_dt.isoformat()}")

    print(f"[3/5] Querying Algolia HN Search API ({mode} mode) for stories after {dt.datetime.fromtimestamp(cutoff_ts, tz=dt.timezone.utc).isoformat()}...")
    algolia_sources = fetch_algolia_candidate_ids(
        cutoff_ts,
        mode=mode,
        rising_cutoff_ts=rising_cutoff_ts,
        rising_min_points=rising_min_points,
    )
    extra_ids: list[int] = []
    for sid, tags in algolia_sources.items():
        id_sources.setdefault(sid, set()).update(tags)
        if sid not in items_by_id:
            extra_ids.append(sid)

    if extra_ids:
        print(f"      Fetching {len(extra_ids)} additional Algolia stories from Firebase for canonical metadata...")
        with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
            for item in pool.map(fetch_firebase_item, extra_ids):
                if item and isinstance(item.get("id"), int):
                    items_by_id[item["id"]] = item

    if mode == "ai":
        print("[4/5] Filtering for recent AI/ML/LLM/robotics/hardware/policy stories...")
    else:
        print("[4/5] Ranking recent Hacker News stories across all topics...")
    matched_items: list[dict[str, Any]] = []
    excluded_seen_count = 0
    total_scanned = 0

    for sid, sources in id_sources.items():
        item = items_by_id.get(sid)
        if not item:
            continue
        if item.get("type") != "story":
            continue
        if item.get("deleted") or item.get("dead"):
            continue
        title = (item.get("title") or "").strip()
        if not title:
            continue
        created_ts = item.get("time")
        if not isinstance(created_ts, (int, float)):
            continue
        if created_ts < cutoff_ts:
            continue

        total_scanned += 1
        url = item.get("url")
        domain = extract_domain(url)
        if mode == "ai":
            matched_keywords = match_ai_story(title, url, domain)
            if not matched_keywords:
                continue
        else:
            matched_keywords = []

        already_seen = sid in seen_ids
        if already_seen and not include_seen:
            excluded_seen_count += 1
            continue

        points = int(item.get("score") or 0)
        comments_count = int(item.get("descendants") or 0)
        age_hours = round(max(0.0, (ref_ts - float(created_ts)) / 3600.0), 2)
        rank_score = compute_rank_score(points, comments_count, age_hours, sources, matched_keywords)
        velocity_per_hour = compute_velocity_per_hour(points, comments_count, age_hours)
        top_rank = top_rank_by_id.get(sid)
        rising_score = compute_rising_score(velocity_per_hour, domain, top_rank)
        rising_eligible = age_hours < rising_max_age_hours and points >= rising_min_points
        matched_items.append(
            {
                "id": sid,
                "rank_score": rank_score,
                "velocity_per_hour": velocity_per_hour,
                "rising_score": rising_score,
                "rising_eligible": rising_eligible,
                "is_rising": False,
                "points": points,
                "comments_count": comments_count,
                "age_hours": age_hours,
                "item": item,
                "matched_keywords": matched_keywords,
                "sources": sources,
            }
        )

    effective_rising_slots = max(0, min(rising_slots, limit))
    rising_pool = [row for row in matched_items if row["rising_eligible"]]
    rising_pool.sort(
        key=lambda row: (row["rising_score"], row["velocity_per_hour"], row["points"]),
        reverse=True,
    )
    rising_selected = rising_pool[:effective_rising_slots]
    rising_ids = {row["id"] for row in rising_selected}
    for row in rising_selected:
        row["is_rising"] = True

    # Sort descending by rank score, then points, and fill remaining mature slots without duplicates
    matched_items.sort(key=lambda row: (row["rank_score"], row["points"]), reverse=True)
    mature_quota = max(0, limit - len(rising_selected))
    mature_selected = [row for row in matched_items if row["id"] not in rising_ids][:mature_quota]

    selected = mature_selected + rising_selected
    selected.sort(
        key=lambda row: (row["rank_score"], row["velocity_per_hour"], row["points"]),
        reverse=True,
    )

    mode_label = "AI" if mode == "ai" else "overall"
    print(
        f"[5/5] Fetching top {comments_per_story} comments for {len(selected)} {mode_label} candidates "
        f"({len(rising_selected)} rising / {len(mature_selected)} mature)..."
    )
    candidates: list[dict[str, Any]] = []

    def build_candidate(row: dict[str, Any]) -> dict[str, Any]:
        item = row["item"]
        sid = row["id"]
        hn_url = HN_ITEM_WEB_URL.format(item_id=sid)
        raw_url = (item.get("url") or "").strip()
        url = raw_url if raw_url else hn_url
        domain = extract_domain(raw_url)
        created_ts = float(item["time"])
        created_at_iso = dt.datetime.fromtimestamp(created_ts, tz=dt.timezone.utc).isoformat()
        comments = fetch_top_comments(
            item,
            max_comments=comments_per_story,
            max_chars=max_comment_chars,
        )
        candidate: dict[str, Any] = {
            "id": sid,
            "title": (item.get("title") or "").strip(),
            "url": url,
            "domain": domain,
            "hn_url": hn_url,
            "points": row["points"],
            "comments_count": row["comments_count"],
            "author": item.get("by") or "unknown",
            "created_at_iso": created_at_iso,
            "age_hours": row["age_hours"],
            "already_seen": sid in seen_ids,
            "rank_score": row["rank_score"],
            "velocity_per_hour": row["velocity_per_hour"],
            "is_rising": row["is_rising"],
            "sources": sorted(row["sources"]),
            "matched_keywords": row["matched_keywords"],
            "top_comments": comments,
        }
        story_text = clean_html_text(item.get("text"), max_chars=500)
        if story_text:
            candidate["story_text"] = story_text
        return candidate

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        candidates = list(pool.map(build_candidate, selected))

    system_now_iso = dt.datetime.now(tz=dt.timezone.utc).isoformat()
    total_matched = len(matched_items) + excluded_seen_count
    payload: dict[str, Any] = {
        "mode": mode,
        "fetched_at_utc": ref_dt.isoformat(),
        "system_clock_utc": system_now_iso,
        "clock_skew_adjusted": clock_skew_adjusted,
        "window_hours": hours,
        "sources": ["hn_firebase_topstories", "hn_firebase_beststories", "hn_algolia_search"],
        "total_recent_stories_scanned": total_scanned,
        "total_matched": total_matched,
    }
    if mode == "ai":
        payload["total_ai_matched"] = total_matched
    payload.update(
        {
            "excluded_seen_count": excluded_seen_count,
            "rising_slots_requested": effective_rising_slots,
            "rising_count": len(rising_selected),
            "candidate_count": len(candidates),
            "candidates": candidates,
        }
    )
    return payload


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Collect live Hacker News stories from the past 24-48 hours (AI or overall)."
    )
    parser.add_argument(
        "--mode",
        choices=("ai", "overall"),
        default="ai",
        help="Collection mode: 'ai' for AI/ML stories (default) or 'overall' for all Hacker News topics",
    )
    parser.add_argument(
        "--out",
        type=pathlib.Path,
        default=pathlib.Path("data/raw_candidates.json"),
        help="Output JSON path (default: data/raw_candidates.json)",
    )
    parser.add_argument(
        "--history",
        type=pathlib.Path,
        default=pathlib.Path("history.json"),
        help="Optional history.json path containing already-seen story IDs (default: history.json)",
    )
    parser.add_argument(
        "--include-seen",
        action="store_true",
        help="Include stories already present in history.json (flagged with already_seen=true)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=25,
        help="Maximum number of candidates to output (default: 25)",
    )
    parser.add_argument(
        "--rising-slots",
        type=int,
        default=5,
        help="Dedicated slots within --limit reserved for rising/breaking stories (<6h, >=15 pts) ranked by velocity (default: 5)",
    )
    parser.add_argument(
        "--hours",
        type=int,
        default=48,
        help="Lookback window in hours (default: 48)",
    )
    parser.add_argument(
        "--comments",
        type=int,
        default=5,
        help="Number of top-level HN comments to fetch per story (default: 5)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    payload = collect_candidates(
        hours=args.hours,
        limit=args.limit,
        history_path=args.history,
        include_seen=args.include_seen,
        comments_per_story=args.comments,
        mode=args.mode,
        rising_slots=args.rising_slots,
    )

    out_path: pathlib.Path = args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    mode_label = "AI" if args.mode == "ai" else "overall"
    print(
        f"Saved {payload['candidate_count']} {mode_label} candidates "
        f"({payload['rising_count']} rising, matched {payload['total_matched']} out of {payload['total_recent_stories_scanned']} recent stories) "
        f"to {out_path}"
    )
    for idx, c in enumerate(payload["candidates"][:10], start=1):
        rising_tag = " [RISING]" if c.get("is_rising") else ""
        print(
            f"  {idx:2d}. [{c['points']:4d} pts | {c['comments_count']:3d} cmts | {c['age_hours']:4.1f}h | {c['velocity_per_hour']:5.1f}/h]{rising_tag} "
            f"{c['title']} ({c['domain']}) [{len(c['top_comments'])} comments]"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
