"""Turning a run's per-comment extractions into its results: per-feature sentiment counts,
keywords, sample comments, overall shares and the context dimensions. Pure functions."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.features.product_features import ProductFeature

SAMPLES_PER_SENTIMENT = 10
KEYWORDS_PER_FEATURE = 10
MAX_DIMENSION_VALUES = 50
SENTIMENT_BUCKETS = ("positive", "negative", "neutral", "mixed", "none")

# Common English stopwords plus generic feedback filler, kept off keyword edges.
_STOPWORDS = frozenset("""
i me my myself we our ours ourselves you your yours yourself yourselves he him his himself she her
hers herself it its itself they them their theirs themselves what which who whom this that these
those am is are was were be been being have has had having do does did doing a an the and but if or
because as until while of at by for with about against between through during before after above
below to from up down in out on off over under again further then once here there when where why how
all both each few more most other some such no nor not only own same so than too very s t can will
just don should now d ll m o re ve y ain aren couldn didn doesn hadn hasn haven isn ma mightn mustn
needn shan shouldn wasn weren won wouldn also would could much really get got even still well back
like one two go going went come came make made take took know knew think thought want said say way
thing things lot every app application product service use used using user users feature features
please need needs needed work works working worked try tried trying time times able always never
anything something everything nothing someone anyone everyone see seen look looking find found give
given help helped put set new old first last many another often since already yet let keep start
started end seems seem actually maybe though however instead rather quite enough sure right left
getting button page screen click clicked clicking option options menu tab section update updated
good bad nice great useful helpful better best makes making gives giving feels feel looks reading
reads shows showing shown
""".split())
# Fine inside a phrase ("locked behind paywall"), meaningless alone.
_UNIGRAM_NOISE = frozenset("""
built building showing shown shows behind days day consistent consistently company companies various
overall recent recently current currently multiple several across within around along without basic
simple general certain particular specific given able making getting coming looking trying having
doing
""".split())
_BAD_BOUNDARY = _STOPWORDS | _UNIGRAM_NOISE


def three_way(sentiment: str) -> str:
    """Preserve distinct sentiment buckets; unknown values have no expressed opinion."""
    return sentiment if sentiment in SENTIMENT_BUCKETS else "none"


@dataclass(frozen=True)
class Record:
    """One classified comment with its text and context."""

    item_id: uuid.UUID
    text: str
    attributes: dict[str, Any]
    sentiment: str
    feature_keys: tuple[str, ...]
    feature_sentiments: dict[str, str]
    feature_confidences: dict[str, str] = field(default_factory=dict)
    #: False for text the classifier judged not customer feedback; see ``feedback_only``.
    is_feedback: bool = True


def feedback_only(records: Iterable[Record]) -> list[Record]:
    """The records that are customer feedback. Results are built from these alone: bot lines,
    auto-replies and bare "thanks" would otherwise inflate the comment count and dilute every
    sentiment share. ``sentiment == "none"`` is no substitute, since it also marks real questions
    and feature requests."""
    return [r for r in records if r.is_feedback]


def feedback_word_counts(records: Iterable[Record], *, limit: int = 10) -> dict[str, list[dict[str, Any]]]:
    """Count each English word at most once per feedback record and overall sentiment.

    These are words *in* feedback classified with a sentiment, not a claim that each
    word expresses that sentiment. Exclude mixed and no-opinion records entirely.
    """
    import re

    counts: dict[str, Counter] = {"positive": Counter(), "negative": Counter()}
    for record in records:
        if not record.is_feedback or record.sentiment not in counts:
            continue
        words = set(re.findall(r"[a-zA-Z]{3,}", record.text.lower())) - _BAD_BOUNDARY
        counts[record.sentiment].update(words)
    return {
        tone: [{"text": word, "count": count} for word, count in sorted(counter.items(), key=lambda x: (-x[1], x[0]))[:limit]]
        for tone, counter in counts.items()
    }


def extract_keywords(texts_by_feature: dict[str, list[str]], *, top_n: int = KEYWORDS_PER_FEATURE) -> dict[str, list[str]]:
    """Distinctive phrases per feature by cross-feature TF-IDF (each feature's comments are one
    document). Phrases (2-3 words) lead; single words only fill the remaining slots. A phrase may
    contain stopwords inside but not start or end on one; terms made only of the feature's own
    name words are skipped."""
    from sklearn.feature_extraction.text import TfidfVectorizer

    keys = [k for k, texts in texts_by_feature.items() if texts]
    result: dict[str, list[str]] = {k: [] for k in texts_by_feature}
    if not keys:
        return result
    corpus = [" ".join(texts_by_feature[k]) for k in keys]
    if len(corpus) == 1:
        corpus.append(corpus[0])  # IDF needs two documents
    try:
        # No stop_words here: sklearn drops them before forming n-grams, gluing words that were
        # never adjacent. Phrase edges are filtered below instead.
        vectorizer = TfidfVectorizer(
            token_pattern=r"[a-zA-Z]{3,}", ngram_range=(1, 3), max_features=1500, min_df=1, sublinear_tf=True
        )
        matrix = vectorizer.fit_transform(corpus)
    except ValueError:  # empty vocabulary
        return result
    terms = vectorizer.get_feature_names_out()
    for row_index, key in enumerate(keys):
        row = matrix[row_index].toarray().flatten()
        own_words = set(key.replace("_", " ").split())
        phrases: list[str] = []
        unigrams: list[str] = []
        for i in row.argsort()[::-1]:
            if row[i] <= 0:
                break
            term = str(terms[i])
            tokens = term.split()
            if set(tokens) <= own_words:
                continue
            if len(tokens) == 1:
                if term not in _BAD_BOUNDARY:
                    unigrams.append(term)
            elif tokens[0] not in _BAD_BOUNDARY and tokens[-1] not in _BAD_BOUNDARY:
                phrases.append(term)
        keywords: list[str] = []
        covered: set[str] = set()
        for phrase in phrases:
            if len(keywords) >= top_n:
                break
            tokens = set(phrase.split())
            if tokens <= covered:
                continue
            keywords.append(phrase)
            covered |= tokens
        for word in unigrams:
            if len(keywords) >= top_n:
                break
            if word not in covered:
                keywords.append(word)
                covered.add(word)
        result[key] = keywords
    return result


def _shares(counts: Counter, total: int) -> dict[str, float]:
    return {s: (counts.get(s, 0) / total * 100 if total else 0.0) for s in SENTIMENT_BUCKETS}


def _dimensions(records: Iterable[Record]) -> dict[str, dict[str, int]]:
    values: dict[str, Counter] = defaultdict(Counter)
    for record in records:
        for key, value in (record.attributes or {}).items():
            if value is None or str(value).strip() == "":
                continue
            values[key][" ".join(str(value).split())] += 1
    return {key: dict(counter.most_common(MAX_DIMENSION_VALUES)) for key, counter in sorted(values.items())}


def aggregate(
    features: Sequence[ProductFeature], records: Sequence[Record], *, items_total: int, failed: int
) -> dict[str, Any]:
    """The run's results (snake_case, as stored), before narration. Only feedback counts:
    ``totals.not_feedback`` comments are taken off ``items`` and appear nowhere else, so
    ``classified + failed == items`` still holds."""
    feedback = feedback_only(records)
    not_feedback = len(records) - len(feedback)
    records = feedback
    by_key = {f.key: f for f in features}
    overall: Counter = Counter()
    per_feature: dict[str, Counter] = defaultdict(Counter)
    texts: dict[str, list[str]] = {f.key: [] for f in features}
    samples: dict[str, dict[str, list[dict]]] = {}
    mapped = 0
    for record in records:
        overall[three_way(record.sentiment)] += 1
        keys = [k for k in record.feature_keys if k in by_key]
        if keys:
            mapped += 1
        for key in keys:
            sentiment = three_way(record.feature_sentiments.get(key, record.sentiment))
            per_feature[key][sentiment] += 1
            texts[key].append(record.text)
            bucket = samples.setdefault(key, {s: [] for s in SENTIMENT_BUCKETS})[sentiment]
            if len(bucket) < SAMPLES_PER_SENTIMENT and all(s["text"] != record.text for s in bucket):
                bucket.append({"feedback_item_id": str(record.item_id), "text": record.text})

    keywords = extract_keywords(texts)
    feature_results = []
    for feature in features:
        counts = per_feature.get(feature.key)
        if not counts:
            continue
        total = sum(counts.values())
        feature_results.append({
            "key": feature.key,
            "name": feature.name,
            "description": f"Customer feedback about {feature.name}.",
            "comment_count": total,
            "sentiment_counts": {s: counts.get(s, 0) for s in SENTIMENT_BUCKETS},
            "sentiment": _shares(counts, total),
            "keywords": keywords.get(feature.key, []),
            "sample_comments": samples[feature.key],
        })
    feature_results.sort(key=lambda f: -f["comment_count"])  # stable: taxonomy order breaks ties

    classified = len(records)
    word_counts = feedback_word_counts(records)
    return {
        "totals": {
            "items": items_total - not_feedback,
            "classified": classified,
            "failed": failed,
            "mapped": mapped,
            "unmapped": classified - mapped,
            "positive": overall.get("positive", 0),
            "negative": overall.get("negative", 0),
            "neutral": overall.get("neutral", 0),
            "mixed": overall.get("mixed", 0),
            "none": overall.get("none", 0),
            "not_feedback": not_feedback,
        },
        "overall": _shares(overall, classified),
        "features": feature_results,
        "positive_keywords": [item["text"] for item in word_counts["positive"]],
        "negative_keywords": [item["text"] for item in word_counts["negative"]],
        "keyword_counts": word_counts,
        "insights": [],
        "dimensions": _dimensions(records),
    }


def finish_keywords(results: dict[str, Any]) -> None:
    """Keep sentiment-specific word counts; never relabel narrated feature themes as sentiment."""
    if "keyword_counts" in results:
        return
    # Legacy callers without records cannot derive reliable sentiment-specific words.
    results["positive_keywords"] = []
    results["negative_keywords"] = []
    return


def mapping_rate(records: Sequence[Record]) -> float | None:
    """Share of classified feedback comments that matched a feature (None with none classified).
    Non-feedback is left out: it never matches, and counting it could trigger a needless
    rediscovery of the features."""
    records = feedback_only(records)
    if not records:
        return None
    return sum(1 for r in records if r.feature_keys) / len(records)
