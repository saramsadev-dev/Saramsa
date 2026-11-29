"""A deterministic stand-in for Azure OpenAI, for end-to-end tests and CI (``LLM_PROVIDER=fake``).

It answers every task the app sends (keyed on ``UsageContext.task_type``) with valid JSON in the
shape that task's parser expects, derived from the prompt by keyword rules, so the same input
always gives the same output and no network call is made:

- "crash", "slow", "freezes"... -> the *Performance* feature, negative;
- "love", "great", "easy"...    -> positive;
- "joined the channel", "out of office", a bare "thanks"... -> ``is_feedback: false``.

Calls still report a usage record (provider ``fake``, model ``fake-llm``, tokens estimated from
the text length, zero cost), so quotas, the usage ring and ``llm_usage`` behave as with the real
model. ``Settings`` refuses ``LLM_PROVIDER=fake`` when ``ENVIRONMENT`` is staging or production.

This module must not import features (``app.infrastructure`` boundary): it reads prompts as text.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from collections.abc import Callable
from typing import Any

FAKE_PROVIDER = "fake"
FAKE_MODEL = "fake-llm"
FAKE_EMBEDDING_MODEL = "fake-embedding"
EMBEDDING_DIMENSIONS = 16

Messages = list[dict[str, Any]]

# --- Keyword rules -------------------------------------------------------------------------------

#: (feature name, what it covers, trigger words). Order is the discovery order.
FEATURES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("Performance", "App speed, crashes, freezes and loading times",
     ("crash", "slow", "freez", "lag", "loading", "load time", "battery", "hang")),
    ("Pricing", "Prices, plans, charges and refunds",
     ("price", "pricing", "expensive", "cost", "subscription", "refund", "charged", "billing")),
    ("Login", "Signing in, passwords and accounts",
     ("login", "log in", "sign in", "signin", "password", "logged out")),
    ("Search", "Finding things: search and filters",
     ("search", "filter", "can't find", "cannot find")),
    ("Notifications", "Push notifications, alerts and reminders",
     ("notification", "alert", "reminder")),
    ("Customer Support", "Help from the support team",
     ("support", "customer service", "help desk", "response time")),
    ("Dark Mode", "The dark theme and display settings",
     ("dark mode", "dark theme", "night mode")),
    ("Export", "Exporting data and reports",
     ("export", "download report", "pdf")),
)
FALLBACK_FEATURE = ("Core App", "Everything else about the app", ())

NEGATIVE = ("crash", "slow", "freez", "bug", "broken", "hate", "terrible", "awful", "expensive",
            "can't", "cannot", "error", "fail", "worst", "annoying", "lag", "useless", "frustrat",
            "charged twice", "logged out", "never works", "doesn't work", "does not work")
POSITIVE = ("love", "great", "awesome", "excellent", "amazing", "fantastic", "helpful", "easy",
            "nice", "perfect", "smooth", "fast", "happy", "best")
REQUEST = ("wish", "please add", "would be nice", "would love", "should", "feature request",
           "it would be great", "add a", "add an", "support for")
NOT_FEEDBACK = ("joined the channel", "left the channel", "has joined", "was added to",
                "out of office", "auto-reply", "automatic reply", "this is an automated",
                "do not reply", "set the channel topic")
_BARE = re.compile(r"^\W*(thanks|thank you|thx|ty|\+1|ok|okay|test)\W*$", re.IGNORECASE)
CRITICAL = ("data loss", "lost all", "charged twice", "can't log in", "cannot log in", "can't sign in",
            "crashes on launch", "deleted my")


def _lower(text: str) -> str:
    return " ".join(str(text or "").lower().split())


def _has(text: str, words: tuple[str, ...]) -> bool:
    low = _lower(text)
    return any(w in low for w in words)


def is_feedback(text: str) -> bool:
    return not (_has(text, NOT_FEEDBACK) or _BARE.match(text.strip() or "x"))


def sentiment(text: str) -> str:
    """negative beats positive (a complaint that is polite is still a complaint)."""
    if _has(text, NEGATIVE):
        return "negative"
    if _has(text, POSITIVE):
        return "positive"
    if _has(text, REQUEST):
        return "neutral"
    return "none"


def features_in(text: str) -> list[str]:
    return [name for name, _, words in FEATURES if _has(text, words)]


def _feature(name: str) -> tuple[str, str, tuple[str, ...]]:
    return next((f for f in FEATURES if f[0].lower() == name.lower()), FALLBACK_FEATURE)


# --- Prompt reading ------------------------------------------------------------------------------


def _text_of(messages: Messages) -> tuple[str, str]:
    """(system text, user text). A plain-string prompt arrives as one system message."""
    system = "\n".join(str(m.get("content") or "") for m in messages if m.get("role") == "system")
    user = "\n".join(str(m.get("content") or "") for m in messages if m.get("role") != "system")
    return system, user


def _between(text: str, start: str, end: str | None = None) -> str:
    i = text.find(start)
    if i < 0:
        return ""
    i += len(start)
    j = text.find(end, i) if end else -1
    return text[i:] if j < 0 else text[i:j]


def _json_after(text: str, marker: str) -> Any:
    i = text.find(marker)
    if i < 0:
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(text[i + len(marker):].lstrip())
    except ValueError:
        return None
    return value


def _bullets(block: str, pattern: str = r"^\s*(?:-|\d+\.)\s+(.*)$") -> list[str]:
    return [m.group(1).strip() for m in re.finditer(pattern, block, re.MULTILINE) if m.group(1).strip()]


def _words(text: str, n: int) -> str:
    words = re.findall(r"[A-Za-z0-9']+", text)
    return " ".join(words[:n])


# --- Task handlers -------------------------------------------------------------------------------

_TEXT_NAME = re.compile(r"comment|feedback|review|text|message|description|body|content", re.IGNORECASE)
_ID_NAME = re.compile(r"(^|_|\b)id$|^id|uuid|ticket", re.IGNORECASE)
_SEED_NAME = re.compile(r"feature|category|topic|module|area", re.IGNORECASE)


def column_classification(system: str, user: str) -> dict[str, Any]:
    """The longest prose column (preferring feedback-like names) is the text; ids are noise."""
    headers_line = _between(user, "Columns: ", "\n")
    try:
        headers = [str(h) for h in ast.literal_eval(headers_line.strip())]
    except (ValueError, SyntaxError):
        headers = []
    sample = _json_after(user, "rows (JSON):") or []
    rows = [r for r in sample if isinstance(r, dict)]

    def avg_len(column: str) -> float:
        values = [str(r.get(column) or "") for r in rows]
        return sum(len(v) for v in values) / len(values) if values else 0.0

    noise = [h for h in headers if _ID_NAME.search(h)]
    candidates = [h for h in headers if h not in noise]
    named = [h for h in candidates if _TEXT_NAME.search(h)]
    pool = named or candidates
    primary = max(pool, key=avg_len) if pool else None
    if primary is None or avg_len(primary) < 8:
        return {"primary_text": [], "context": [], "noise": headers, "taxonomy_seed_column": None}
    context = [h for h in candidates if h != primary]
    seed = next((h for h in context if _SEED_NAME.search(h)), None)
    return {"primary_text": [primary], "context": context, "noise": noise, "taxonomy_seed_column": seed}


def _discover(comments: list[str]) -> list[dict[str, Any]]:
    found = {name for c in comments for name in features_in(c)}
    picked = [f for f in FEATURES if f[0] in found] or [FALLBACK_FEATURE]
    return [{"name": n, "description": d, "keywords": list(w[:5])} for n, d, w in picked]


def taxonomy_discovery(system: str, user: str) -> dict[str, Any]:
    """Every rule feature some comment mentions; ``Core App`` when none does."""
    if "Candidate aspects:" in user:  # cluster method: refine the candidates
        names = [line.split(":", 1)[0].strip() for line in _bullets(_between(user, "Candidate aspects:"))]
        return {"identified_domain": "software", "aspects": [n for n in names if n]}
    if '{"name": "<aspect>"' in system:  # cluster method: label one cluster
        comments = _bullets(_between(user, "Comments in this cluster:"))
        return _discover(comments)[0]
    if "Customer comments:" in system + user:  # sample method (one string prompt)
        prompt = system + "\n" + user
        comments = _bullets(_between(prompt, "Customer comments:", "Return ONLY valid JSON"), r"^\s*\d+\.\s+(.*)$")
    else:  # cluster method: outliers or "direct"
        comments = _bullets(user)
    return {"identified_domain": "software", "aspects": _discover(comments)}


def analysis_classification(system: str, user: str) -> dict[str, Any]:
    listed = _json_after(user, 'Feature categories (answer with their "name" values):') or []
    known = {str(f.get("name")).lower(): str(f.get("name")) for f in listed if isinstance(f, dict)}
    text = _between(user, 'Feedback comment:\n"""\n', '\n"""')
    feedback = is_feedback(text)
    overall = sentiment(text) if feedback else "none"
    matched = [
        {"aspect": known[name.lower()], "confidence": "high", "sentiment": overall}
        for name in features_in(text)
        if name.lower() in known
    ][:3]
    if feedback and not matched and FALLBACK_FEATURE[0].lower() in known:
        matched = [{"aspect": known[FALLBACK_FEATURE[0].lower()], "confidence": "medium", "sentiment": overall}]
    return {"matched": matched if feedback else [], "overall_sentiment": overall, "is_feedback": feedback}


def analysis_narration(system: str, user: str) -> dict[str, Any]:
    prompt = system + "\n" + user
    start = prompt.find('{"overall"')
    try:
        data, _ = json.JSONDecoder().raw_decode(prompt[start:]) if start >= 0 else ({}, 0)
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    features = [f for f in data.get("features") or [] if isinstance(f, dict)]
    insights = []
    features_out = []
    for f in sorted(features, key=lambda f: -int((f.get("metrics") or {}).get("comment_count") or 0)):
        metrics = f.get("metrics") or {}
        count = int(metrics.get("comment_count") or 0)
        neg = round(float(metrics.get("neg_pct") or 0) * 100)
        pos = round(float(metrics.get("pos_pct") or 0) * 100)
        name = str(f.get("name") or f.get("aspect_key"))
        insights.append(f"{name}: {count} comments, {neg}% negative and {pos}% positive.")
        keywords = [k for k in f.get("keywords") or [] if isinstance(k, str)] or list(_feature(name)[2][:3])
        features_out.append({
            "aspect_key": f.get("aspect_key"),
            "description": f"Customers mention {name.lower()} in {count} comments ({neg}% negative).",
            "keywords": keywords[:5],
        })
    return {"insights": insights[:5] or ["No feature had enough feedback to summarise."], "features": features_out,
            "work_items": []}


_COMMENT_LINE = re.compile(r"^\[(C\d+)\]\s+(?:\[[^\]]*\]\s+)?(.*)$", re.MULTILINE)


def work_item_generation(system: str, user: str) -> dict[str, Any]:
    """A bug for the negative comments, a feature request for the asks, and (when allowed) a
    strength for praise; titles quote the first comment so items of different features differ."""
    prompt = system + "\n" + user
    header = re.search(r"^Product feature: (.+) \(([^()]*)\)\s*$", prompt, re.MULTILINE)
    feature = header.group(1).strip() if header else "the product"
    comments = _COMMENT_LINE.findall(prompt)
    valid = _json_after(prompt, "evidence_ids may ONLY contain ids from this list:")
    if isinstance(valid, list):
        comments = [(ref, text) for ref, text in comments if ref in valid]
    strengths_allowed = 'You MAY include at most ONE item of type "strength"' in prompt

    negative = [(r, t) for r, t in comments if sentiment(t) == "negative"]
    requests = [(r, t) for r, t in comments if _has(t, REQUEST) and (r, t) not in negative]
    positive = [(r, t) for r, t in comments if sentiment(t) == "positive"]
    items: list[dict[str, Any]] = []
    if negative:
        critical = any(_has(t, CRITICAL) for _, t in negative)
        crash = any(_has(t, ("crash", "freez")) for _, t in negative)
        items.append({
            "title": f"{feature}: fix \"{_words(negative[0][1], 6)}\"",
            "type": "bug",
            "category": "crash" if crash else "performance" if feature == "Performance" else "ux",
            "severity": "critical" if critical else "major" if crash else "moderate",
            "evidence_ids": [r for r, _ in negative],
            "description": f"{len(negative)} comment(s) report problems with {feature.lower()}.",
            "acceptance_criteria": [f"The {feature.lower()} problems quoted in the evidence no longer occur",
                                    "A regression test covers the reported case"],
            "business_value": f"Addresses {len(negative)} negative comment(s) about {feature.lower()}.",
        })
    if requests:
        items.append({
            "title": f"{feature}: add \"{_words(requests[0][1], 6)}\"",
            "type": "feature_request",
            "category": "feature_gap",
            "severity": "moderate",
            "evidence_ids": [r for r, _ in requests],
            "description": f"{len(requests)} comment(s) ask for changes to {feature.lower()}.",
            "acceptance_criteria": ["The requested capability is available"],
            "business_value": f"Requested in {len(requests)} comment(s).",
        })
    if not items and positive and strengths_allowed:
        items.append({
            "title": f"{feature}: keep \"{_words(positive[0][1], 6)}\"",
            "type": "strength",
            "category": "ux",
            "severity": "minor",
            "evidence_ids": [r for r, _ in positive],
            "description": f"{len(positive)} comment(s) praise {feature.lower()}.",
            "acceptance_criteria": ["Changes to this area keep the praised behaviour"],
            "business_value": f"Praised in {len(positive)} comment(s).",
        })
    if not items and comments:
        items.append({
            "title": f"{feature}: review \"{_words(comments[0][1], 6)}\"",
            "type": "improvement",
            "category": "other",
            "severity": "minor",
            "evidence_ids": [r for r, _ in comments],
            "description": f"{len(comments)} comment(s) mention {feature.lower()}.",
            "acceptance_criteria": ["The feedback has been reviewed"],
            "business_value": f"Mentioned in {len(comments)} comment(s).",
        })
    return {"work_items": items}


def work_item_merge(system: str, user: str) -> dict[str, Any]:
    """Never merges: the code-side guardrails still dedupe near-identical items."""
    return {"merge_groups": []}


def work_item_rewrite(system: str, user: str) -> dict[str, Any]:
    prompt = system + "\n" + user
    instruction = _between(prompt, "Instruction: ", "\n").strip().lower()
    current = _json_after(prompt, "Current work item (JSON):") or {}
    title = str(current.get("title") or "Work item")
    description = str(current.get("description") or "")
    criteria = [str(c) for c in current.get("acceptance_criteria") or [] if str(c).strip()]
    if "short" in instruction or "concise" in instruction:
        description = re.split(r"(?<=[.!?])\s", description, maxsplit=1)[0]
        criteria = criteria[:2]
    else:
        description = (description + " (Rewritten: " + instruction + ")").strip()
    return {"title": title, "description": description, "acceptance_criteria": criteria}


HANDLERS: dict[str, Callable[[str, str], dict[str, Any]]] = {
    "column_classification": column_classification,
    "taxonomy_discovery": taxonomy_discovery,
    "analysis_classification": analysis_classification,
    "analysis_gap_review": lambda system, user: {"assignments": []},
    "analysis_narration": analysis_narration,
    "work_item_generation": work_item_generation,
    "work_item_merge": work_item_merge,
    "work_item_rewrite": work_item_rewrite,
}


def answer(messages: Messages, task_type: str) -> str:
    """The fake model's reply (a JSON object as text) to ``messages`` sent for ``task_type``."""
    system, user = _text_of(messages)
    handler = HANDLERS.get(task_type)
    return json.dumps(handler(system, user) if handler else {}, ensure_ascii=False)


def estimate_tokens(text: str) -> int:
    """About four characters per token, at least one."""
    return max(1, len(text) // 4)


def embed_text(text: str) -> list[float]:
    """A unit vector: one dimension per rule feature the text mentions, the rest from a hash, so
    comments about the same feature land close together."""
    vector = [0.0] * EMBEDDING_DIMENSIONS
    for i, (name, _, words) in enumerate(FEATURES):
        if _has(text, words):
            vector[i] += 1.0
    digest = hashlib.sha256(_lower(text).encode()).digest()
    for i in range(len(FEATURES), EMBEDDING_DIMENSIONS):
        vector[i] = digest[i] / 2550.0
    norm = sum(v * v for v in vector) ** 0.5 or 1.0
    return [v / norm for v in vector]
