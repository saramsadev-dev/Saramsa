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

def test_support_verifier_prunes_same_feature_quote_about_a_different_problem(monkeypatch):
    import json
    from types import SimpleNamespace
    from app.features.analysis import patterns
    from app.infrastructure.llm import UsageContext

    texts = {"a": "The fan is noisy.", "b": "The unit never cools the room.", "c": "It blows warm air all day."}
    candidate = {"feature_key": "air_conditioning", "sentiment": "negative",
                 "label": "The unit fails to cool", "evidence": texts}
    verdict = ["Q2", "Q3"]

    def complete(messages, *, context, **options):
        assert context.task_type == "analysis_pattern_verification"
        payload = json.loads(messages[1]["content"])[0]
        assert payload["quote"] == texts["a"]
        return SimpleNamespace(text=json.dumps({"supported": verdict}))

    monkeypatch.setattr(patterns, "complete", complete)
    context = UsageContext("narration")
    result = patterns.validate_support([candidate], texts, context=context)
    assert result == [dict(candidate, evidence={k: texts[k] for k in ("b", "c")})]
    for verdict in (["Q2", "Q2"], ["Q2", "unknown"], "bad response", None):
        assert not patterns.validate_support([candidate], texts, context=context)


def test_failed_pattern_support_call_does_not_break_narration(monkeypatch):
    from types import SimpleNamespace
    from app.features.analysis import patterns
    from app.infrastructure.llm import UsageContext

    def fail(*args, **kwargs):
        raise patterns.LlmError("service unavailable")

    monkeypatch.setattr(patterns, "complete", fail)
    ctx = UsageContext("narration")
    assert patterns.validate_support([], {}, context=ctx) == []
    texts = {"a": "Slow download", "b": "Downloads timed out"}
    candidate = {"feature_key": "download", "label": "Slow downloads", "sentiment": "negative", "evidence": texts}
    assert not patterns.validate_support([candidate], texts, context=ctx)
    monkeypatch.setattr(patterns, "complete", lambda *a, **k: SimpleNamespace(text="malformed"))
    assert not patterns.validate_support([candidate], texts, context=ctx)

def test_narrate_returns_summary_when_independent_citation_review_is_malformed(monkeypatch):
    import json
    from types import SimpleNamespace
    from app.features.analysis import narration, patterns
    from app.infrastructure.llm import UsageContext

    comments = [{"feedback_item_id": "a", "text": "The bill arrived late."},
                {"feedback_item_id": "b", "text": "My bill was delayed."}]
    results = {"overall": {}, "features": [{"key": "billing", "name": "Billing", "keywords": [], "comment_count": 2,
               "sentiment": {"negative": 100, "positive": 0}, "sentiment_counts": {"negative": 2},
               "sample_comments": {"negative": comments}}]}
    answer = {"insights": ["Bills arrived late."], "features": [{"aspect_key": "billing", "description": "Delayed bills"}],
              "recurring_patterns": [{"label": "Bills arrive late", "evidence": [
                  {"ref": f"S{i}", "quote": row["text"]} for i, row in enumerate(comments, 1)]}]}
    monkeypatch.setattr(narration, "complete", lambda *_, **kw: SimpleNamespace(text=json.dumps(answer)))
    monkeypatch.setattr(patterns, "complete", lambda *_, **kw: SimpleNamespace(text="null"))
    result = narration.narrate("{narration_input}", results, [], {}, context=UsageContext("narration"))
    assert result["recurring_patterns"] == []
    assert result["insights"] == ["Bills arrived late."]
    assert result["features"]["billing"]["description"] == "Delayed bills"
