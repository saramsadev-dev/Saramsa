from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import ConfigDict, Field

from app.core.schemas import ApiModel

WorkItemType = Literal["bug", "story", "feature", "task"]
Priority = Literal["critical", "high", "medium", "low"]
Severity = Literal["critical", "major", "moderate", "minor"]
ReviewStatus = Literal["pending", "approved", "dismissed", "snoozed", "merged"]
PushStatus = Literal["not_pushed", "pushed", "failed"]
StoryStatus = Literal["queued", "running", "completed", "failed"]
DismissReason = Literal["not_relevant", "already_known", "will_not_fix", "duplicate"]
Tracker = Literal["azure", "jira", "asana", "linear"]


# --- User stories -------------------------------------------------------------------------------


class UserStoryIn(ApiModel):
    analysis_run_id: uuid.UUID
    title: str | None = Field(None, min_length=1, max_length=200)
    #: Generate again although the run already has a completed generation (409 otherwise).
    #: Never overrides a generation still queued or running.
    regenerate: bool = False


class UserStoryUpdate(ApiModel):
    title: str = Field(min_length=1, max_length=200)


class GenerationReport(ApiModel):
    comments: int = 0
    features_considered: int = 0
    analyst_failures: int = 0
    proposed: int = 0
    dropped_no_citation: int = 0
    flagged_conflicting_entities: int = 0
    invalid_ids_stripped: int = 0
    vocab_fixes: int = 0
    capped_dropped: int = 0
    merged_pairs: list[dict] = Field(default_factory=list)
    semantic_merges: list[dict] = Field(default_factory=list)
    evidence_review: dict[str, int] = Field(default_factory=dict)
    #: The near-duplicate pass: candidate groups, confirmation calls, drafts before and after.
    condense: dict = Field(default_factory=dict)
    #: Reach attribution: uncited comments considered, sent to the model, credited; calls, failures.
    attribution: dict = Field(default_factory=dict)
    llm_calls: int = 0


class UserStoryOut(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    analysis_run_id: uuid.UUID | None
    title: str
    status: StoryStatus
    error: str | None
    requested_by_id: uuid.UUID | None
    work_item_count: int
    #: How the generation went (zeros until it finished).
    report: GenerationReport
    created_at: datetime
    completed_at: datetime | None


# --- Work items ---------------------------------------------------------------------------------


class Evidence(ApiModel):
    feedback_item_id: uuid.UUID
    quote: str
    attributes: dict[str, str] = Field(default_factory=dict)
    #: Who wrote it, when the source said; None for most imports.
    author: str | None = None
    #: Near-identical copies of this comment folded into it (not counted again as evidence).
    duplicates: int = 0
    #: The feedback items those copies came from (empty on evidence stored before this existed).
    duplicate_ids: list[uuid.UUID] = Field(default_factory=list)


class Segments(ApiModel):
    plans: dict[str, int] = Field(default_factory=dict)
    personas: dict[str, int] = Field(default_factory=dict)
    platforms: dict[str, int] = Field(default_factory=dict)
    avg_rating: float | None = None


class PriorityBreakdown(ApiModel):
    severity: str
    severity_weight: float
    n_evidence: int
    volume_factor: float
    paid_share: float
    low_rating_share: float
    segment_multiplier: float
    score: float
    floors_caps_applied: list[str]
    explanation: str
    #: Reach (generations before reach-based priority have none): distinct feedback comments
    #: citing the item, their share of the generation's comments, and that total.
    customer_count: int | None = None
    reach: float | None = None
    total_comments: int | None = None


class ExternalRefOut(ApiModel):
    provider: str
    id: str
    key: str | None
    url: str | None


class WorkItemOut(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    user_story_id: uuid.UUID
    title: str
    description: str
    acceptance_criteria: str
    business_value: str
    effort: str
    type: WorkItemType
    priority: Priority
    severity: Severity
    category: str
    feature_key: str | None
    tags: list[str]
    evidence: list[Evidence]
    affected_segments: Segments
    priority_breakdown: PriorityBreakdown | None
    #: Distinct customer comments citing it: its evidence quotes plus their folded-in copies.
    customer_count: int = 0
    #: Sortable impact (reach x severity, ``priority_breakdown.score``; 0 when unknown).
    impact_score: float = 0.0
    #: 1-based rank by impact (priority, then impact score) within its generation, in list and
    #: detail responses (None in the responses of actions, and for a merged item). The list's
    #: default order is this order.
    impact_rank: int | None = None
    #: Effective status: a snooze that has run out reads as ``pending``.
    status: ReviewStatus
    snoozed_until: datetime | None
    dismiss_reason: DismissReason | None
    merged_into_id: uuid.UUID | None
    status_changed_at: datetime | None
    status_changed_by_id: uuid.UUID | None
    push_status: PushStatus
    push_error: str | None
    pushed_at: datetime | None
    #: The tracker item a push created.
    external: ExternalRefOut | None
    created_at: datetime
    updated_at: datetime


class WorkItemUpdate(ApiModel):
    #: An unknown field is an error, never silently skipped (an edit that "saved" but didn't).
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(None, min_length=1, max_length=500)
    description: str | None = Field(None, max_length=20_000)
    acceptance_criteria: str | None = Field(None, max_length=20_000)
    business_value: str | None = Field(None, max_length=20_000)
    effort: str | None = Field(None, max_length=64)
    type: WorkItemType | None = None
    priority: Priority | None = None
    feature_key: str | None = Field(None, max_length=100)
    tags: list[str] | None = Field(None, max_length=50)


class IdsIn(ApiModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


class BulkDeleteOut(ApiModel):
    deleted: list[uuid.UUID]
    not_found: list[uuid.UUID]


class BulkApproveOut(ApiModel):
    items: list[WorkItemOut]
    not_found: list[uuid.UUID]


class DismissIn(ApiModel):
    reason: DismissReason


class SnoozeIn(ApiModel):
    days: int = Field(ge=1, le=365)


class RewriteIn(ApiModel):
    #: What to change, e.g. "Make it shorter".
    instruction: str = Field(min_length=1, max_length=500)


class RewriteOut(ApiModel):
    """A proposed rewrite; nothing is saved (the client PATCHes it if the user keeps it)."""

    title: str
    description: str
    acceptance_criteria: str


class MergeIn(ApiModel):
    #: Absorbed into the target: marked ``merged``, its evidence added to the target's.
    source_id: uuid.UUID
    target_id: uuid.UUID


class StatsOut(ApiModel):
    pending: int
    snoozed: int
    approved: int
    dismissed: int
    approved_this_week: int
    dismissed_this_week: int


# --- Pushing ------------------------------------------------------------------------------------


class PushIn(ApiModel):
    #: Which linked tracker to push to; needed only when the project is linked to several.
    provider: Tracker | None = None


class BulkPushIn(IdsIn):
    provider: Tracker | None = None


class BulkPushOut(ApiModel):
    items: list[WorkItemOut]
    pushed: int
    failed: int
    #: Already pushed, merged or dismissed: left alone.
    skipped: int


# --- Quality rules ------------------------------------------------------------------------------


class QualityRules(ApiModel):
    require_acceptance_criteria: bool = True
    min_acceptance_criteria_length: int = Field(20, ge=0, le=5000)
    require_priority: bool = True
    require_tags: bool = False
    min_description_length: int = Field(30, ge=0, le=5000)
    allow_push_with_warnings: bool = False


class QualityIssue(ApiModel):
    code: Literal["missing_acceptance_criteria", "missing_priority", "missing_tags", "description_too_short"]
    message: str


class ItemQuality(ApiModel):
    id: uuid.UUID
    title: str
    issues: list[QualityIssue]


class QualityCheckOut(ApiModel):
    total_items: int
    items_with_issues: int
    issues: list[ItemQuality]
    allow_push_with_warnings: bool
