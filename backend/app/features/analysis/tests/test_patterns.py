from app.features.analysis.patterns import sources_for_patterns, verified_patterns


def test_recurring_pattern_requires_two_different_comments_with_exact_excerpts_in_the_same_scope():
    sources = {
        "S1": {"id": "a", "feature": "sync", "sentiment": "negative", "text": "Sync requires a new login."},
        "S2": {"id": "b", "feature": "sync", "sentiment": "negative", "text": "Have to reconnect every day."},
        "S3": {"id": "c", "feature": "sync", "sentiment": "positive", "text": "Sync works beautifully."},
    }
    a, b, c = [{"ref": r, "quote": v["text"]} for r, v in sources.items()]
    bad = {"ref": "S2", "quote": "Never actually said"}
    raw = [None, {}, {"label": "Generic", "evidence": [None, a, bad]},
           {"label": "Duplicates", "evidence": [a, a]}, {"label": "Opposite tone", "evidence": [a, c]},
           {"label": "Account sync", "evidence": [a, b]}, {"label": "Repeated sign-in", "evidence": [a, b]}]
    expected = {"label": "Repeated sign-in", "feature_key": "sync", "sentiment": "negative",
                "evidence": {"a": a["quote"], "b": b["quote"]}}
    assert verified_patterns(raw, sources, {"sync": "Account sync"}) == [expected]
    assert verified_patterns(None, sources, {}) == []


def test_sampling_retains_both_tones_and_avoids_repeated_identical_text():
    def sample(key, text):
        return {"feedback_item_id": key, "text": text}

    comments = {"positive": [sample("a", "Very fast"), sample("b", " Very fast "), sample("c", "Quick results")],
                "negative": [sample("d", "Loses data"), sample("e", "Drops my rows")]}
    features = [{"key": "export", "sample_comments": comments, "sentiment_counts": {"positive": 3, "negative": 2}},
                {"key": "other", "sample_comments": {}, "sentiment_counts": {}}]
    sources = sources_for_patterns(features)
    assert [(s["id"], s["sentiment"]) for s in sources.values()] == [
        ("a", "positive"), ("c", "positive"), ("d", "negative"), ("e", "negative")]
