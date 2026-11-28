"""The deterministic fake LLM (``LLM_PROVIDER=fake``): settings guard, usage reporting and the
JSON each task answers with. The prompts here mirror the real ones' markers; the features'
parsers are exercised against the fake end to end in
``app/features/work_items/tests/test_fake_llm_pipeline.py``."""

from __future__ import annotations

import json
import uuid

import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.infrastructure.llm import UsageContext, complete, embed, fake, register_usage_listener, unregister_usage_listener


@pytest.fixture
def fake_provider(monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_provider", "fake")


@pytest.fixture
def records():
    seen = []
    register_usage_listener(seen.append)
    yield seen
    unregister_usage_listener(seen.append)


def _ask(task_type: str, user: str, system: str = "system") -> dict:
    return json.loads(fake.answer([{"role": "system", "content": system}, {"role": "user", "content": user}], task_type))


# --- Settings ------------------------------------------------------------------------------------


def test_the_real_provider_is_the_default():
    assert Settings(database_url="postgresql://x/y").llm_provider == "azure"


def test_the_fake_provider_is_refused_in_production():
    with pytest.raises(ValidationError, match="LLM_PROVIDER=fake"):
        Settings(database_url="postgresql://x/y", environment="production", secret_key="s", llm_provider="fake")
    assert Settings(database_url="postgresql://x/y", environment="test", llm_provider="fake").llm_provider == "fake"


# --- Usage reporting -----------------------------------------------------------------------------


def test_a_fake_completion_makes_no_request_and_reports_one_usage_record(fake_provider, records, monkeypatch):
    from app.infrastructure.llm import client

    monkeypatch.setattr(client, "get_client", lambda: pytest.fail("the fake must not build an Azure client"))
    ctx = UsageContext(task_type="work_item_merge", workspace_id=uuid.uuid4(), project_id=uuid.uuid4())

    result = complete("These are draft work items ...", context=ctx, json_mode=True)

    assert json.loads(result.text) == {"merge_groups": []}
    assert records == [result.usage]
    record = result.usage
    assert (record.provider, record.model, record.operation) == ("fake", "fake-llm", "chat")
    assert record.success and record.context == ctx
    assert record.input_tokens > 0 and record.output_tokens > 0
    assert record.total_tokens == record.input_tokens + record.output_tokens
    assert record.total_cost == 0


def test_fake_embeddings_are_deterministic_unit_vectors_and_report_usage(fake_provider, records):
    texts = ["The app crashes", "The app crashes", "Love the pricing"]

    vectors = embed(texts, context=UsageContext(task_type="taxonomy_discovery"))

    assert len(vectors) == 3 and all(len(v) == fake.EMBEDDING_DIMENSIONS for v in vectors)
    assert vectors[0] == vectors[1] != vectors[2]
    assert all(abs(sum(x * x for x in v) - 1) < 1e-9 for v in vectors)
    assert len(records) == 1 and records[0].operation == "embedding" and records[0].provider == "fake"


# --- Keyword rules -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "sentiment", "is_feedback"),
    [
        ("The app crashes every time I open it", "negative", True),
        ("I love the new dashboard", "positive", True),
        ("Please add a CSV export", "neutral", True),
        ("Where is the settings page?", "none", True),
        ("alice joined the channel", "none", False),
        ("Thanks!", "none", False),
        ("Out of office until Monday", "none", False),
    ],
)
def test_classification_follows_the_keyword_rules(text, sentiment, is_feedback):
    features = json.dumps([{"name": "Performance"}, {"name": "Pricing"}, {"name": "Core App"}])
    user = (
        f'Feature categories (answer with their "name" values):\n{features}\n\n'
        f'Feedback comment:\n"""\n{text}\n"""\n\nReturn JSON exactly in this shape: ...'
    )
    answer = _ask("analysis_classification", user)
    assert answer["overall_sentiment"] == sentiment
    assert answer["is_feedback"] is is_feedback
    if "crash" in text:
        assert answer["matched"] == [{"aspect": "Performance", "confidence": "high", "sentiment": "negative"}]
    if not is_feedback:
        assert answer["matched"] == []


def test_classification_only_names_listed_features():
    user = 'Feature categories (answer with their "name" values):\n[{"name": "Pricing"}]\n\nFeedback comment:\n"""\nIt crashes\n"""'
    assert _ask("analysis_classification", user)["matched"] == []


def test_column_classification_picks_the_prose_column_and_drops_ids():
    rows = [{"id": f"FB{i}", "comment": f"The app crashes when I open report {i}", "plan": "Pro", "feature_area": "Reports"}
            for i in range(3)]
    user = f"Columns: {list(rows[0])}\n\nFirst 3 rows (JSON):\n{json.dumps(rows, indent=2)}\n\nClassify every column ..."
    assert _ask("column_classification", user) == {
        "primary_text": ["comment"], "context": ["plan", "feature_area"], "noise": ["id"],
        "taxonomy_seed_column": "feature_area",
    }


def test_column_classification_finds_no_text_in_a_table_of_numbers():
    rows = [{"a": 1, "b": 2}]
    user = f"Columns: ['a', 'b']\n\nFirst 1 rows (JSON):\n{json.dumps(rows)}\n\nClassify"
    assert _ask("column_classification", user)["primary_text"] == []


def test_discovery_names_the_rule_features_the_comments_mention():
    prompt = (
        "You are an expert product analyst ...\n\nCustomer comments:\n1. The app crashes on launch\n"
        "2. Too expensive for what it does\n3. Love it\n\nReturn ONLY valid JSON in the following format: ..."
    )
    answer = json.loads(fake.answer([{"role": "system", "content": prompt}], "taxonomy_discovery"))
    assert [a["name"] for a in answer["aspects"]] == ["Performance", "Pricing"]
    assert answer["identified_domain"] == "software"
    assert all(a["description"] and a["keywords"] for a in answer["aspects"])


def test_discovery_falls_back_to_one_feature_when_no_rule_matches():
    prompt = "Customer comments:\n1. Hello there\n\nReturn ONLY valid JSON"
    answer = json.loads(fake.answer([{"role": "system", "content": prompt}], "taxonomy_discovery"))
    assert [a["name"] for a in answer["aspects"]] == ["Core App"]


def test_narration_describes_every_input_feature():
    narration_input = {
        "overall": {"positive": 50, "negative": 50},
        "features": [
            {"aspect_key": "performance", "name": "Performance", "metrics": {"comment_count": 4, "neg_pct": 0.75, "pos_pct": 0.25},
             "keywords": ["crashes on launch"]},
            {"aspect_key": "pricing", "name": "Pricing", "metrics": {"comment_count": 2, "neg_pct": 0.5, "pos_pct": 0.0},
             "keywords": []},
        ],
    }
    prompt = "## INPUT\n" + json.dumps(narration_input, ensure_ascii=True) + "\n## OUTPUT"
    answer = json.loads(fake.answer([{"role": "system", "content": prompt}], "analysis_narration"))
    assert answer["insights"][0] == "Performance: 4 comments, 75% negative and 25% positive."
    assert [f["aspect_key"] for f in answer["features"]] == ["performance", "pricing"]
    assert answer["features"][0]["keywords"] == ["crashes on launch"]
    assert answer["features"][1]["keywords"]  # rule keywords when the input has none


def test_work_item_generation_cites_only_valid_ids():
    prompt = (
        "Product feature: Performance (performance)\n\nFeedback comments (...):\n"
        "[C1] [plan: Pro] The app crashes on launch every morning\n"
        "[C2] It is slow to load reports\n"
        "[C3] Please add an offline mode\n"
        "[C9] Crash crash crash\n\n"
        'HARD RULES:\n1. evidence_ids may ONLY contain ids from this list: ["C1", "C2", "C3"]. Never invent ids.\n'
        '6. Do NOT output any item of type "strength" for this feature.'
    )
    items = json.loads(fake.answer([{"role": "system", "content": prompt}], "work_item_generation"))["work_items"]
    assert [(i["type"], i["evidence_ids"]) for i in items] == [("bug", ["C1", "C2"]), ("feature_request", ["C3"])]
    bug = items[0]
    assert bug["title"] == 'Performance: fix "The app crashes on launch every"'
    assert (bug["category"], bug["severity"]) == ("crash", "critical")  # "crashes on launch"


def test_work_item_generation_offers_a_strength_only_when_allowed():
    base = "Product feature: Pricing (pricing)\n[C1] I love the price\n[C2] Great value\n"
    allowed = base + 'You MAY include at most ONE item of type "strength" (something users love)'
    items = json.loads(fake.answer([{"role": "system", "content": allowed}], "work_item_generation"))["work_items"]
    assert [i["type"] for i in items] == ["strength"]
    forbidden = base + 'Do NOT output any item of type "strength" for this feature.'
    items = json.loads(fake.answer([{"role": "system", "content": forbidden}], "work_item_generation"))["work_items"]
    assert [i["type"] for i in items] == ["improvement"]


def test_rewrite_keeps_the_title_and_shortens_on_request():
    current = {"type": "bug", "title": "Fix crashes", "description": "It crashes. Often. On launch.",
               "acceptance_criteria": ["a", "b", "c"]}
    prompt = f"Instruction: Make it shorter\n\nCurrent work item (JSON):\n{json.dumps(current, indent=2)}\n\nCustomer comments behind it:\n- x"
    answer = json.loads(fake.answer([{"role": "system", "content": prompt}], "work_item_rewrite"))
    assert answer == {"title": "Fix crashes", "description": "It crashes.", "acceptance_criteria": ["a", "b"]}


def test_answers_are_deterministic_and_unknown_tasks_get_an_empty_object():
    messages = [{"role": "system", "content": "Customer comments:\n1. The app crashes\n\nReturn ONLY valid JSON"}]
    assert fake.answer(messages, "taxonomy_discovery") == fake.answer(messages, "taxonomy_discovery")
    assert fake.answer(messages, "something_new") == "{}"
