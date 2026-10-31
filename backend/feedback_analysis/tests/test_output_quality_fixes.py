"""Guards for the output-quality fixes found by the eval harness (eval/)."""

import json
from unittest.mock import patch

from aiCore.services.llm_aspect_service import LLMAspectService
from feedback_analysis.services.aspect_suggestion_service import AspectSuggestionService


# ---------------------------------------------------------------- discovery

def test_discovery_sample_is_deterministic_deduplicated_and_spread():
    svc = AspectSuggestionService()
    comments = [f"comment number {i} about topic {i % 40}" for i in range(1000)] + ["dup"] * 50
    a = svc._sample_comments(comments)
    b = svc._sample_comments(list(comments))
    assert a == b
    assert len(a) == svc.sample_size_max
    assert len(set(a)) == len(a)
    # evenly spread: first and last parts of the file are both represented
    assert any("number 0 " in c for c in a) and any("number 99" in c for c in a)


def test_discovery_sample_truncates_long_comments():
    svc = AspectSuggestionService()
    out = svc._sample_comments(["word " * 400])
    assert len(out[0]) <= svc.sample_char_limit + 3


def test_discovery_rejects_intent_buckets_and_keeps_descriptions():
    svc = AspectSuggestionService()
    result = svc._validate_aspect_suggestions({
        "identified_domain": "food delivery",
        "aspects": [
            {"name": "Delivery Time", "description": "how long orders take"},
            {"name": "Feature Requests", "description": "asks for new features"},
            {"name": "Bugs & Stability", "description": "crashes"},
            {"name": "Refunds", "description": "money back for bad orders"},
            {"name": "delivery time", "description": "duplicate"},
            {"name": "Rider Behaviour", "description": "courier conduct"},
            {"name": "Packaging", "description": "spills, containers"},
            {"name": "App Performance", "description": "crashes, slowness"},
            {"name": "Promotions", "description": "codes and offers"},
        ],
    })
    assert result["suggested_aspects"] == [
        "Delivery Time", "Refunds", "Rider Behaviour", "Packaging", "App Performance", "Promotions"]
    assert result["aspect_descriptions"]["Refunds"] == "money back for bad orders"


def test_discovery_still_accepts_legacy_string_list():
    svc = AspectSuggestionService()
    result = svc._validate_aspect_suggestions({
        "identified_domain": "x", "suggested_aspects": ["A", "B", "C", "D", "E", "F"]})
    assert result["suggested_aspects"] == ["A", "B", "C", "D", "E", "F"]
    assert result["aspect_descriptions"] == {}


def test_discovery_prompt_forbids_comment_type_buckets():
    prompt = AspectSuggestionService()._build_aspect_suggestion_prompt(["the app crashes"])
    assert "Feature Requests" in prompt and "NOT a type of comment" in prompt
    assert '"description"' in prompt


# ---------------------------------------------------------------- classifier

def _svc():
    svc = LLMAspectService.__new__(LLMAspectService)
    svc.max_aspects = 3
    return svc


def test_classifier_prompt_shows_descriptions_and_rules():
    svc = _svc()
    svc._descriptions = {"Refunds": "money back for bad orders", "Delivery Time": ""}
    system, user = (m["content"] for m in svc._build_messages("late again", ["Refunds", "Delivery Time"]))
    assert "- Refunds: money back for bad orders" in user
    assert "- Delivery Time\n" in user + "\n"
    assert "is_feedback" in system and "is_feedback" in user
    assert "Feature requests, suggestions and questions" in system


def test_classifier_parses_not_feedback():
    svc = _svc()
    r = svc._parse(json.dumps({"is_feedback": False, "matched": [], "overall_sentiment": "none"}),
                   0, "Page 3 of 9", ["Billing"], {"billing": "Billing"})
    assert r["not_feedback"] is True
    r = svc._parse(json.dumps({"matched": [{"aspect": "Billing", "sentiment": "negative"}],
                               "overall_sentiment": "negative"}), 1, "overcharged", ["Billing"], {"billing": "Billing"})
    assert r["not_feedback"] is False and r["matched_aspects"] == ["Billing"]


def test_pipeline_excludes_non_feedback_from_stats():
    from feedback_analysis.services.local_processing_service import LocalProcessingService

    svc = LocalProcessingService.__new__(LocalProcessingService)
    results = [
        {"comment_id": 0, "comment_text": "Interview 7 - Ops Manager", "matched_aspects": ["UNMAPPED"],
         "aspect_scores": {}, "overall_sentiment": "NONE", "aspect_sentiments": {}, "not_feedback": True},
        {"comment_id": 1, "comment_text": "billing is wrong", "matched_aspects": ["Billing"],
         "aspect_scores": {"Billing": 0.9}, "overall_sentiment": "NEGATIVE",
         "aspect_sentiments": {"Billing": "NEGATIVE"}},
    ]
    matches = svc._apply_llm_sentiment(results)
    assert [m.comment_id for m in matches] == [1]


# ---------------------------------------------------------------- taxonomy resolution

def test_new_project_uses_llm_discovery_before_templates():
    from feedback_analysis.services.task_service import TaskService

    svc = TaskService.__new__(TaskService)
    discovered = {"aspects": [{"label": "Receipt Scanning", "description": "OCR of receipts"}]}

    class _Tax:
        def get_active_taxonomy(self, project_id, comments=None):
            return None if comments is None else discovered

    with patch("feedback_analysis.services.task_service.get_taxonomy_service", return_value=_Tax()), \
         patch("feedback_analysis.services.domain_templates.detect_domain_from_comments") as detect:
        taxonomy, aspects = svc._resolve_taxonomy(["hotel room was clean"] * 10, "p1")
    assert aspects == ["Receipt Scanning"]
    detect.assert_not_called()


def test_template_is_only_a_fallback_when_discovery_fails():
    from feedback_analysis.services.task_service import TaskService

    svc = TaskService.__new__(TaskService)

    class _Tax:
        def get_active_taxonomy(self, project_id, comments=None):
            if comments is None:
                return None
            raise RuntimeError("azure down")

        def create_initial_taxonomy(self, project_id, aspects, **kw):
            return {"aspects": [{"label": a} for a in aspects], "source": kw.get("source")}

    with patch("feedback_analysis.services.task_service.get_taxonomy_service", return_value=_Tax()), \
         patch("feedback_analysis.services.domain_templates.detect_domain_from_comments",
               return_value=[("hospitality", 0.9)]), \
         patch("feedback_analysis.services.domain_templates.get_template_aspects", return_value=["Rooms", "Staff"]):
        taxonomy, aspects = svc._resolve_taxonomy(["hotel room was clean"] * 10, "p1")
    assert aspects == ["Rooms", "Staff"] and taxonomy["source"] == "template"


# ---------------------------------------------------------------- work-item themes

def test_v2_discovery_prompt_reuses_dashboard_area_names():
    from work_items.v2.clustering import discover_themes
    from work_items.v2.schemas import EvidenceRecord

    seen = {}

    def llm(prompt, max_tokens):
        seen["prompt"] = prompt
        return json.dumps({"identified_domain": "ride hailing",
                           "themes": [{"key": "cancellations", "label": "Cancellations", "description": "x"}]})

    records = [EvidenceRecord(id=f"R{i}", text="driver cancelled again", metadata={}) for i in range(2)]
    themes, _ = discover_themes(records, "Acme", llm,
                                known_areas=[{"name": "Cancellations", "description": "rides cancelled"}])
    assert "- Cancellations: rides cancelled" in seen["prompt"]
    assert "EXACTLY" in seen["prompt"] and themes[0].label == "Cancellations"

    discover_themes(records, "Acme", llm)
    assert "dashboard already groups" not in seen["prompt"]


def test_known_areas_reads_both_payload_shapes_and_skips_empty_features():
    from work_items.services.devops_service import DevOpsService

    feats = [{"name": "Refunds", "description": "money back", "comment_count": "12"},
             {"name": "Ghost", "comment_count": 0}, {"name": ""}]
    expected = [{"name": "Refunds", "description": "money back"}]
    assert DevOpsService._known_areas({"features": feats}) == expected
    assert DevOpsService._known_areas({"analysisData": {"features": feats}}) == expected
    assert DevOpsService._known_areas(None) == []


def test_discovery_retries_with_larger_budget_when_first_call_fails():
    import asyncio

    calls = []

    async def fake(prompt, max_tokens=None, **kw):
        calls.append(max_tokens)
        if len(calls) == 1:
            return object()  # handle_service_errors returns an error Response, not a tuple
        aspects = [{"name": n, "description": "d"} for n in
                   ["Refunds", "Delivery Time", "Packaging", "Rider Behaviour", "Promotions", "App Performance"]]
        return json.dumps({"identified_domain": "food delivery", "aspects": aspects}), {}

    svc = AspectSuggestionService()
    with patch("feedback_analysis.services.aspect_suggestion_service.generate_completions", fake):
        result = asyncio.run(svc.suggest_aspects(["late order"] * 20))
    assert calls == list(svc.discovery_token_budgets)
    assert "Refunds" in result["suggested_aspects"]
