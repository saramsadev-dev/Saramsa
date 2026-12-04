"""User-story generation stays bounded on large uploads, and an overlapping attempt cannot replace
or fail the result of the attempt that owns the story."""

from __future__ import annotations

import uuid

from sqlalchemy import text

from app.core.db import SessionLocal
from app.features.analysis import ExtractionInfo, FeatureSentiment
from app.features.prompts import default_prompt
from app.features.work_items import service
from app.features.work_items.generation.pipeline import JsonModel, build_themes, generate, representative_refs
from app.features.work_items.generation.schemas import EvidenceRecord
from app.features.work_items.models import UserStory
from app.features.work_items.tests.fixtures import wi  # noqa: F401 (fixture)


def _rows(count: int, *, feature: str | None = "checkout") -> list[ExtractionInfo]:
    features = (FeatureSentiment(key=feature, sentiment="negative", confidence=None),) if feature else ()
    return [
        ExtractionInfo(uuid.uuid4(), f"Checkout problem number {i}: the pay button {'x' * (i % 7)}", {},
                       "negative" if i % 3 else "positive", features)
        for i in range(count)
    ]


def _record(ref: str, text: str) -> EvidenceRecord:
    return EvidenceRecord(ref=ref, feedback_item_id=uuid.uuid4(), text=text, metadata={}, author=None)


# --- sampling ------------------------------------------------------------------------------------


def test_representative_refs_keeps_complaints_and_specific_comments_once():
    records = {
        "C1": _record("C1", "Love it"),
        "C2": _record("C2", "The export to PDF cuts off long comments on page two"),
        "C3": _record("C3", "the export to pdf cuts off long comments   on page two"),  # duplicate text
        "C4": _record("C4", "Mixed: fast, but search misses accents"),
        "C5": _record("C5", "ok"),
    }
    sentiments = {"C1": "positive", "C2": "negative", "C3": "negative", "C4": "mixed", "C5": "neutral"}

    chosen = representative_refs(list(records), records, sentiments, 3)

    assert chosen == ["C2", "C4", "C5"]  # complaint, mixed, then neutral; duplicate C3 and praise left out
    assert representative_refs(list(records), records, sentiments, None) == list(records)
    assert representative_refs(["C1", "C2"], records, sentiments, 5) == ["C1", "C2"]


def test_build_themes_reads_at_most_the_limit_per_feature():
    rows = _rows(100)
    features = [{"key": "checkout", "name": "Checkout"}]

    _, unbounded = build_themes(rows, features)
    _, bounded = build_themes(rows, features, max_records_per_feature=36)

    assert sum(len(t.refs) for t in unbounded) == 100
    assert sum(len(t.refs) for t in bounded) == 36
    assert len(bounded) == 3  # three analyst calls instead of nine


def test_generation_calls_stay_bounded_as_the_upload_grows():
    template = default_prompt("work_items")

    def calls_for(count: int, **limits) -> int:
        calls = []

        def llm(prompt: str) -> dict:
            calls.append(prompt)
            return {}

        generate(_rows(count), [{"key": "checkout", "name": "Checkout"}], template=template,
                 analyst_llm=llm, merge_llm=llm, **limits)
        return len(calls)

    limits = dict(max_records_per_feature=36, max_unmapped_records=15, max_coverage_records=60)
    small, large = calls_for(200, **limits), calls_for(1000, **limits)

    assert large == small  # bounded: more comments, same number of model calls
    assert large <= 3 + 60 // 12  # three sampled batches plus the capped coverage sweep
    assert calls_for(200) > small  # unbounded reads every comment twice


def test_json_model_passes_the_effort_and_output_limits(monkeypatch):
    seen = {}

    class Result:
        text = "{}"

    def fake_complete(prompt, **kw):
        seen.update(kw)
        return Result()

    monkeypatch.setattr("app.features.work_items.generation.pipeline.complete", fake_complete)
    from app.infrastructure.llm import UsageContext

    JsonModel(reasoning_effort="low", max_output_tokens=6000).bind(UsageContext(task_type="t"))("prompt")

    assert seen["reasoning_effort"] == "low" and seen["max_output_tokens"] == 6000


# --- overlapping attempts ------------------------------------------------------------------------


def _requeue(story_id: uuid.UUID) -> None:
    with SessionLocal() as s:
        s.execute(text("update user_stories set status = 'queued' where id = :i"), {"i": story_id})
        s.commit()


def _story(story_id: uuid.UUID) -> UserStory:
    with SessionLocal() as s:
        return s.get(UserStory, story_id)


def test_an_older_attempt_does_not_replace_the_newer_attempts_result(wi, monkeypatch):  # noqa: F811
    story_id = uuid.UUID(wi.generated()["id"])
    _requeue(story_id)
    attempts = []

    def overlapping(session, story):
        attempts.append(1)
        if len(attempts) == 1:
            # A retry starts and finishes while this first attempt is still generating.
            with SessionLocal() as inner:
                assert service.execute_generation(inner, story_id) == "completed"
            return [], {"from": "first attempt"}, {}
        return [], {"from": "second attempt"}, {}

    monkeypatch.setattr(service, "_generate", overlapping)
    with SessionLocal() as s:
        assert service.execute_generation(s, story_id) == "completed"

    story = _story(story_id)
    assert story.status == "completed"
    assert story.report == {"from": "second attempt"}  # the older attempt discarded its result


def test_an_older_attempt_that_fails_does_not_fail_a_completed_story(wi, monkeypatch):  # noqa: F811
    story_id = uuid.UUID(wi.generated()["id"])
    _requeue(story_id)
    attempts = []

    def overlapping(session, story):
        attempts.append(1)
        if len(attempts) == 1:
            with SessionLocal() as inner:
                assert service.execute_generation(inner, story_id) == "completed"
            raise service.GenerationFailed("timed out")
        return [], {"from": "second attempt"}, {}

    monkeypatch.setattr(service, "_generate", overlapping)
    with SessionLocal() as s:
        assert service.execute_generation(s, story_id) == "completed"

    story = _story(story_id)
    assert story.status == "completed" and story.error is None
