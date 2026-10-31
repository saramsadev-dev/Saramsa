"""Analysis and taxonomy repositories backed by SQLAlchemy.

(Ported from the Django ORM implementation; every public method keeps its
signature and return shape. Each call is its own unit of work, or joins the
enclosing ``apis.db.atomic()`` block.)
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import cast, delete, select, update
from sqlalchemy.dialects.postgresql import JSONB

from apis.db import session_scope, utcnow
from feedback_analysis.models import Analysis, Insight, InsightReview, InsightRule, Taxonomy, Upload, UserData
from integrations.models import Project
from work_items.models import UserStory, WorkItemCandidate

logger = logging.getLogger(__name__)

EXCLUDED_ANALYSIS_HISTORY_TYPES = {"slack_feedback", "slack_feedback_item"}


def _parse_dt(value: Any):
    if not value:
        return utcnow()
    if isinstance(value, datetime):
        return value
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return utcnow()


def _merge_payload(base: Dict[str, Any], extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    merged = dict(base or {})
    if extra:
        merged.update(extra)
    return merged


def _update_or_create(s, model, filters: Dict[str, Any], defaults: Dict[str, Any]):
    """Equivalent of Django's ``update_or_create`` (select, then update or insert)."""
    obj = s.scalars(select(model).filter_by(**filters).limit(1)).first()
    if obj is None:
        obj = model(**filters, **defaults)
        s.add(obj)
    else:
        for key, value in defaults.items():
            setattr(obj, key, value)
    s.flush()
    return obj


def _doc_from_analysis(obj: Analysis) -> Dict[str, Any]:
    payload = _merge_payload(
        obj.payload,
        {
            "id": str(obj.id),
            "projectId": obj.project_id,
            "userId": obj.user_id,
            "type": obj.type,
            "analysis_type": obj.analysis_type,
            "quarter": obj.quarter,
            "display_number": obj.display_number,  # Permanent sequence number for UI
            "status": obj.status,
            "error": obj.error,
            "task_id": obj.task_id,
            "completed_at": obj.completed_at.isoformat() if obj.completed_at else None,
            "result": obj.result or {},
            "comments": obj.comments or [],
            "dimensions": obj.dimensions or [],
            "createdAt": obj.created_at.isoformat() if obj.created_at else None,
            "updatedAt": obj.updated_at.isoformat() if obj.updated_at else None,
        },
    )
    return payload


def _doc_from_insight(obj: Insight) -> Dict[str, Any]:
    payload = _merge_payload(
        obj.payload,
        {
            "id": str(obj.id),
            "projectId": obj.project_id,
            "userId": obj.user_id,
            "type": obj.type,
            "analysis_type": obj.analysis_type,
            "analysis_date": obj.analysis_date.isoformat() if obj.analysis_date else None,
            "createdAt": obj.created_at.isoformat() if obj.created_at else None,
            "updatedAt": obj.updated_at.isoformat() if obj.updated_at else None,
        },
    )
    return payload


def _doc_from_taxonomy(obj: Taxonomy) -> Dict[str, Any]:
    payload = _merge_payload(
        obj.payload,
        {
            "id": str(obj.id),
            "projectId": obj.project_id,
            "project_id": obj.project_id,
            "type": obj.type,
            "version": obj.version,
            "status": obj.status,
            "is_pinned": obj.is_pinned,
            "taxonomy": obj.taxonomy or {},
            "createdAt": obj.created_at.isoformat() if obj.created_at else None,
            "updatedAt": obj.updated_at.isoformat() if obj.updated_at else None,
            "created_at": obj.created_at.isoformat() if obj.created_at else None,
            "updated_at": obj.updated_at.isoformat() if obj.updated_at else None,
        },
    )
    return payload


def _doc_from_user_story(obj: UserStory, s) -> Dict[str, Any]:
    candidates = s.scalars(
        select(WorkItemCandidate)
        .where(WorkItemCandidate.user_story_id == obj.id)
        .order_by(WorkItemCandidate.created_at.desc())
    ).all()
    payload = _merge_payload(
        obj.payload,
        {
            "id": str(obj.id),
            "projectId": obj.project_id,
            "userId": obj.user_id,
            "type": obj.type,
            "status": obj.status,
            "title": obj.title,
            "description": obj.description,
            "generated_at": obj.generated_at.isoformat() if obj.generated_at else None,
            "work_items": [c.to_dict() for c in candidates],
            "createdAt": obj.created_at.isoformat() if obj.created_at else None,
            "updatedAt": obj.updated_at.isoformat() if obj.updated_at else None,
        },
    )
    return payload


def _contains_comments(doc: Dict[str, Any]) -> bool:
    if doc.get("original_comments") or doc.get("feedback"):
        return True
    analysis_data = doc.get("analysisData") if isinstance(doc.get("analysisData"), dict) else {}
    result_data = doc.get("result") if isinstance(doc.get("result"), dict) else {}
    return bool(
        analysis_data.get("original_comments")
        or analysis_data.get("feedback")
        or result_data.get("original_comments")
        or result_data.get("feedback")
    )


def _first_analysis(s, *where):
    return s.scalars(select(Analysis).where(*where).limit(1)).first()


class AnalysisRepository:
    """Repository for analysis operations."""

    def __init__(self):
        self.entity_type = "analysis"

    def _normalize_analysis_id(self, analysis_id: str) -> str:
        normalized_id = analysis_id
        if normalized_id and not normalized_id.startswith("insight_"):
            if normalized_id.startswith("analysis_"):
                normalized_id = normalized_id.replace("analysis_", "insight_", 1)
            else:
                normalized_id = f"insight_{normalized_id}"
        return normalized_id

    def create(self, data: Dict[str, Any]) -> Dict[str, Any]:
        try:
            data = dict(data)
            data["type"] = self.entity_type
            item_id = str(data["id"])
            with session_scope() as s:
                obj = _update_or_create(
                    s,
                    Analysis,
                    {"id": item_id},
                    {
                        "project_id": str(data.get("projectId")) if data.get("projectId") else None,
                        "user_id": str(data.get("userId")) if data.get("userId") else None,
                        "type": data.get("type", self.entity_type),
                        "analysis_type": data.get("analysis_type") or data.get("analysisType", ""),
                        "quarter": data.get("quarter", ""),
                        "result": data.get("result") or data.get("analysisData") or {},
                        "comments": data.get("comments") or [],
                        "payload": data,
                        "created_at": _parse_dt(data.get("createdAt")),
                        "updated_at": _parse_dt(data.get("updatedAt")),
                    },
                )
                return _doc_from_analysis(obj)
        except Exception as e:
            logger.error(f"Error creating analysis: {e}")
            raise

    def get_by_id(self, analysis_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            obj = s.get(Analysis, str(analysis_id))
            return _doc_from_analysis(obj) if obj else None

    def get_latest_by_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            obj = s.scalars(
                select(Analysis).where(Analysis.project_id == str(project_id)).order_by(Analysis.created_at.desc()).limit(1)
            ).first()
            return _doc_from_analysis(obj) if obj else None

    def get_latest_personal_by_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            obj = s.scalars(
                select(Analysis)
                .where(Analysis.user_id == str(user_id), Analysis.type == self.entity_type)
                .order_by(Analysis.created_at.desc())
                .limit(1)
            ).first()
            return _doc_from_analysis(obj) if obj else None

    def get_by_project(self, project_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        with session_scope() as s:
            rows = s.scalars(
                select(Analysis).where(Analysis.project_id == str(project_id)).order_by(Analysis.created_at.desc()).limit(limit)
            ).all()
            return [_doc_from_analysis(row) for row in rows]

    def get_recent_by_project(self, project_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        with session_scope() as s:
            rows = s.scalars(
                select(Analysis)
                .where(
                    Analysis.project_id == str(project_id),
                    Analysis.type.not_in(EXCLUDED_ANALYSIS_HISTORY_TYPES),
                    Analysis.result != cast({}, JSONB),
                )
                .order_by(Analysis.created_at.desc())
                .limit(limit)
            ).all()
            return [_doc_from_analysis(row) for row in rows]

    def get_cumulative_data_by_user(self, user_id: str) -> Dict[str, Any]:
        try:
            with session_scope() as s:
                analyses = [
                    _doc_from_analysis(row)
                    for row in s.scalars(
                        select(Analysis)
                        .where(Analysis.user_id == str(user_id), Analysis.type == self.entity_type)
                        .order_by(Analysis.created_at)
                    )
                ]
            if not analyses:
                return {
                    "total_analyses": 0,
                    "total_comments": 0,
                    "quarters_covered": [],
                    "latest_quarter": None,
                    "analyses_history": [],
                    "all_comments": [],
                }

            all_comments: List[Any] = []
            quarters = set()
            for analysis in analyses:
                all_comments.extend(analysis.get("comments") or [])
                if analysis.get("quarter"):
                    quarters.add(analysis.get("quarter"))

            return {
                "total_analyses": len(analyses),
                "total_comments": len(all_comments),
                "quarters_covered": list(quarters),
                "latest_quarter": analyses[-1].get("quarter"),
                "analyses_history": analyses,
                "all_comments": all_comments,
            }
        except Exception as e:
            logger.error(f"Error getting cumulative data for user {user_id}: {e}")
            return {
                "total_analyses": 0,
                "total_comments": 0,
                "quarters_covered": [],
                "latest_quarter": None,
                "analyses_history": [],
                "all_comments": [],
            }

    def get_analysis_by_id(self, analysis_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        try:
            normalized = self._normalize_analysis_id(analysis_id)
            with session_scope() as s:
                obj = _first_analysis(s, Analysis.id == normalized, Analysis.user_id == str(user_id))
                if not obj and normalized != analysis_id:
                    obj = _first_analysis(s, Analysis.id == str(analysis_id), Analysis.user_id == str(user_id))
                if obj:
                    return _doc_from_analysis(obj)
            logger.warning(f"Analysis {analysis_id} not found for user {user_id}")
            return None
        except Exception as e:
            logger.error(f"Error getting analysis by ID: {e}")
            return None

    def delete_analysis(self, analysis_id: str, user_id: str) -> bool:
        """Delete an analysis by ID (owner-only)."""
        try:
            normalized = self._normalize_analysis_id(analysis_id)
            with session_scope() as s:
                deleted = s.execute(
                    delete(Analysis).where(Analysis.id == normalized, Analysis.user_id == str(user_id))
                ).rowcount
                if not deleted and normalized != analysis_id:
                    deleted = s.execute(
                        delete(Analysis).where(Analysis.id == str(analysis_id), Analysis.user_id == str(user_id))
                    ).rowcount
            return deleted > 0
        except Exception as e:
            logger.error(f"Error deleting analysis {analysis_id}: {e}")
            return False

    def get_analysis_by_id_any(self, analysis_id: str) -> Optional[Dict[str, Any]]:
        try:
            normalized = self._normalize_analysis_id(analysis_id)
            with session_scope() as s:
                obj = s.get(Analysis, normalized)
                if not obj and normalized != analysis_id:
                    obj = s.get(Analysis, str(analysis_id))
                return _doc_from_analysis(obj) if obj else None
        except Exception as e:
            logger.error(f"Error getting analysis by ID (any user): {e}")
            return None

    def get_all_insights(self) -> List[Dict[str, Any]]:
        with session_scope() as s:
            rows = s.scalars(
                select(Insight)
                .where(Insight.type == "insight")
                .order_by(Insight.analysis_date.desc().nulls_first(), Insight.created_at.desc())
            )
            return [_doc_from_insight(row) for row in rows]

    def get_insight_by_id(self, insight_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            obj = s.get(Insight, str(insight_id))
            return _doc_from_insight(obj) if obj else None

    def get_insights_by_type(self, analysis_type: str) -> List[Dict[str, Any]]:
        with session_scope() as s:
            rows = s.scalars(
                select(Insight)
                .where(Insight.type == "insight", Insight.analysis_type == analysis_type)
                .order_by(Insight.analysis_date.desc().nulls_first(), Insight.created_at.desc())
            )
            return [_doc_from_insight(row) for row in rows]

    def get_insight_rules_for_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            obj = s.scalars(select(InsightRule).where(InsightRule.project_id == str(project_id)).limit(1)).first()
            if not obj:
                return None
            return _merge_payload(obj.payload, {"id": str(obj.id), "projectId": obj.project_id, "type": obj.type})

    def upsert_insight_rules_for_project(self, project_id: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        rule_id = str(data.get("id") or f"insight_rule:{project_id}")
        with session_scope() as s:
            obj = _update_or_create(
                s,
                InsightRule,
                {"project_id": str(project_id)},
                {
                    "id": rule_id,
                    "type": data.get("type", "insight_rule"),
                    "payload": data,
                    "updated_at": utcnow(),
                },
            )
            return _merge_payload(obj.payload, {"id": str(obj.id), "projectId": obj.project_id, "type": obj.type})

    def get_insight_reviews_for_project(self, project_id: str) -> List[Dict[str, Any]]:
        with session_scope() as s:
            rows = s.scalars(
                select(InsightReview).where(InsightReview.project_id == str(project_id)).order_by(InsightReview.updated_at.desc())
            )
            return [
                _merge_payload(row.payload, {"id": str(row.id), "projectId": row.project_id, "status": row.status, "type": row.type})
                for row in rows
            ]

    def upsert_insight_review(self, project_id: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        review_id = str(data.get("id") or f"insight_review:{project_id}:{data.get('insightId') or 'default'}")
        with session_scope() as s:
            obj = _update_or_create(
                s,
                InsightReview,
                {"id": review_id},
                {
                    "project_id": str(project_id),
                    "type": data.get("type", "insight_review"),
                    "status": data.get("status", ""),
                    "payload": data,
                    "updated_at": utcnow(),
                },
            )
            return _merge_payload(obj.payload, {"id": str(obj.id), "projectId": obj.project_id, "status": obj.status, "type": obj.type})

    def get_work_items_by_project(self, project_id: str) -> Optional[List[Dict[str, Any]]]:
        with session_scope() as s:
            rows = s.scalars(
                select(UserStory).where(UserStory.project_id == str(project_id)).order_by(UserStory.created_at.desc())
            ).all()
            return [_doc_from_user_story(row, s) for row in rows]

    def get_deep_analysis_by_project(self, project_id: str) -> Optional[List[Dict[str, Any]]]:
        with session_scope() as s:
            rows = s.scalars(
                select(Analysis)
                .where(Analysis.project_id == str(project_id), Analysis.analysis_type == "deep_analysis")
                .order_by(Analysis.created_at.desc())
            )
            return [_doc_from_analysis(row) for row in rows]

    def save_analysis_data(self, analysis_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        try:
            item_id = self._normalize_analysis_id(
                str(analysis_data.get("id") or f"insight_{utcnow().timestamp()}")
            )

            # Build result dict from top-level keys if not already nested
            result_dict = analysis_data.get("result") or analysis_data.get("analysisData")
            if not result_dict:
                # Extract analysis results from top-level keys
                result_dict = {}
                for key in ["overall", "features", "counts", "insights", "pipeline_work_items",
                           "work_items", "negative_keywords", "positive_keywords",
                           "pipeline_metadata", "processing_time", "model_info"]:
                    if key in analysis_data:
                        result_dict[key] = analysis_data[key]

            with session_scope() as s:
                obj = _update_or_create(
                    s,
                    Analysis,
                    {"id": item_id},
                    {
                        "project_id": str(analysis_data.get("projectId")) if analysis_data.get("projectId") else None,
                        "user_id": str(analysis_data.get("userId")) if analysis_data.get("userId") else None,
                        "type": analysis_data.get("type", "analysis"),
                        "analysis_type": analysis_data.get("analysis_type") or analysis_data.get("analysisType", ""),
                        "quarter": analysis_data.get("quarter", ""),
                        "result": result_dict,
                        "comments": analysis_data.get("comments") or analysis_data.get("original_comments") or analysis_data.get("feedback") or [],
                        "dimensions": analysis_data.get("dimensions") or [],
                        "payload": analysis_data,
                        "status": Analysis.STATUS_COMPLETED,
                        "completed_at": utcnow(),
                        "updated_at": utcnow(),
                    },
                )
                return _doc_from_analysis(obj)
        except Exception as e:
            logger.error(f"Error saving analysis data: {e}")
            return None

    def mark_analysis_status(
        self,
        analysis_id: str,
        status: str,
        *,
        task_id: Optional[str] = None,
        error: Optional[str] = None,
        project_id: Optional[str] = None,
        user_id: Optional[str] = None,
        comments: Optional[List[Any]] = None,
        dimensions: Optional[List[Any]] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Durably upsert the analysis lifecycle status.

        Creates a stub row when none exists yet so a terminal state (notably a
        failure that happens before any result is saved) is recorded in Neon and
        survives Redis eviction. Only the listed fields are written, so updating
        an existing row never clobbers its result/payload.

        `comments`/`dimensions`/`payload` let the failure path persist the run's
        inputs so a fully-failed analysis (which never reached save) can still be
        retriggered from its durable record.
        """
        defaults: Dict[str, Any] = {"status": status, "updated_at": utcnow()}
        if task_id:
            defaults["task_id"] = str(task_id)
        if error is not None:
            defaults["error"] = str(error)[:2000]
        if project_id:
            defaults["project_id"] = str(project_id)
        if user_id:
            defaults["user_id"] = str(user_id)
        if comments is not None:
            defaults["comments"] = comments
        if dimensions is not None:
            defaults["dimensions"] = dimensions
        if payload is not None:
            defaults["payload"] = payload
        if status in Analysis.TERMINAL_STATUSES:
            defaults["completed_at"] = utcnow()
        try:
            # Normalize so the status row is the SAME row the result saves under
            # (results are stored under the insight_-prefixed id).
            with session_scope() as s:
                _update_or_create(s, Analysis, {"id": self._normalize_analysis_id(str(analysis_id))}, defaults)
        except Exception as e:
            # Status tracking must never mask the real task outcome.
            logger.error(f"Error marking analysis {analysis_id} status={status}: {e}")

    def get_status_by_task_id(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Durable lifecycle status for a Celery task id, or None if no row exists."""
        with session_scope() as s:
            row = s.execute(
                select(Analysis.id, Analysis.status, Analysis.error, Analysis.completed_at)
                .where(Analysis.task_id == str(task_id))
                .order_by(Analysis.created_at.desc())
                .limit(1)
            ).first()
        if not row:
            return None
        return {
            "id": str(row.id),
            "status": row.status,
            "error": row.error,
            "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        }

    def analysis_has_result(self, analysis_id: str) -> bool:
        """True if this analysis already has saved results — the durable 'done' signal
        for the task-re-delivery idempotency guard (see TaskService).

        Results are stored under the normalized (``insight_``) id, so normalize the
        lookup; fall back to the raw id for any legacy rows.
        """
        normalized = self._normalize_analysis_id(str(analysis_id))
        with session_scope() as s:
            found = s.execute(select(Analysis.result).where(Analysis.id == normalized)).first()
            if not found and normalized != str(analysis_id):
                found = s.execute(select(Analysis.result).where(Analysis.id == str(analysis_id))).first()
        if not found or not isinstance(found[0], dict):
            return False
        result = found[0]
        return bool(result.get("features") or result.get("insights"))

    def update_project_last_analysis(self, project_id: str, analysis_id: str) -> bool:
        with session_scope() as s:
            updated = s.execute(
                update(Project)
                .where(Project.id == str(project_id))
                .values(last_analysis_id=str(analysis_id), updated_at=utcnow())
            ).rowcount
        return updated > 0

    def update_analysis(self, project_id: str, analysis_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        try:
            if not analysis_data or not analysis_data.get("id"):
                return None
            payload = dict(analysis_data)
            payload["projectId"] = str(project_id)
            with session_scope() as s:
                obj = _update_or_create(
                    s,
                    Analysis,
                    {"id": str(payload["id"])},
                    {
                        "project_id": str(project_id),
                        "user_id": str(payload.get("userId")) if payload.get("userId") else None,
                        "type": payload.get("type", "analysis"),
                        "analysis_type": payload.get("analysis_type") or payload.get("analysisType", ""),
                        "quarter": payload.get("quarter", ""),
                        "result": payload.get("result") or payload.get("analysisData") or {},
                        "comments": payload.get("comments") or [],
                        "dimensions": payload.get("dimensions") or [],
                        "payload": payload,
                        "updated_at": utcnow(),
                    },
                )
                return _doc_from_analysis(obj)
        except Exception as e:
            logger.error(f"Error updating analysis {analysis_data.get('id') if analysis_data else None}: {e}")
            return None

    def get_analysis_history_for_project(self, project_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        """Get analysis history for a project, limited to most recent records.

        Args:
            project_id: The project ID to fetch history for
            limit: Maximum number of records to return (default 20, matches frontend MAX_HISTORY_RUNS)
        """
        with session_scope() as s:
            rows = s.scalars(
                select(Analysis)
                .where(Analysis.project_id == str(project_id), Analysis.type.not_in(EXCLUDED_ANALYSIS_HISTORY_TYPES))
                .order_by(Analysis.created_at.desc())
                .limit(limit)  # CRITICAL: Limit to prevent loading 100+ records
            )
            return [_doc_from_analysis(row) for row in rows]

    def get_analysis_history_list_lightweight(
        self, project_id: str, offset: int = 0, limit: int = 20
    ) -> List[Dict[str, Any]]:
        """
        Get lightweight analysis history list for sidebar display.

        Fetches only minimal fields to reduce payload size:
        - id, created_at, updated_at (always needed)
        - status, display_number, task_id, completed_at

        Excludes heavy fields:
        - comments array (can be 10k+ items, ~500KB+)
        - dimensions array (large structured data)
        - payload/result JSON blobs (can be several MB on imported files)

        This reduces payload size by ~95% compared to full document.

        Args:
            project_id: The project ID to fetch history for
            offset: Number of records to skip (for pagination)
            limit: Maximum number of records to return (default 20)

        Returns:
            List of minimal analysis documents with only essential fields
        """
        # Pull only the small `result.counts` sub-object server-side instead of
        # transferring the multi-MB `result` blob. Canonical shape (task_service):
        #   result.counts = {total, positive, negative, neutral, failed}
        counts = Analysis.result["counts"]
        with session_scope() as s:
            rows = s.execute(
                select(
                    Analysis.id,
                    Analysis.created_at,
                    Analysis.updated_at,
                    Analysis.status,          # durable lifecycle status (partial/failed/completed)
                    Analysis.display_number,  # permanent sequence number for UI
                    Analysis.task_id,         # useful for polling/reconciliation
                    Analysis.completed_at,
                    counts["total"].astext.label("_c_total"),
                    counts["positive"].astext.label("_c_positive"),
                    counts["negative"].astext.label("_c_negative"),
                    counts["neutral"].astext.label("_c_neutral"),
                )
                .where(Analysis.project_id == str(project_id), Analysis.type.not_in(EXCLUDED_ANALYSIS_HISTORY_TYPES))
                .order_by(Analysis.created_at.desc())
                .offset(offset)
                .limit(limit)
            ).all()

        def _as_int(value: Any) -> int:
            try:
                return int(value)
            except (TypeError, ValueError):
                return 0

        # Build lightweight documents
        docs = []
        for obj in rows:
            created_at = obj.created_at.isoformat() if obj.created_at else None
            total = _as_int(obj._c_total)
            positive = _as_int(obj._c_positive)
            negative = _as_int(obj._c_negative)
            neutral = _as_int(obj._c_neutral)
            # Percentage is over the classified (sentiment-bucketed) comments, which
            # can be fewer than total on a partial run — matches the prior serializer.
            classified = positive + negative + neutral
            positive_pct = round((positive / classified) * 100, 1) if classified > 0 else 0.0
            doc = {
                "id": str(obj.id),
                "createdAt": created_at,
                "updatedAt": obj.updated_at.isoformat() if obj.updated_at else None,
                "status": obj.status or "",
                "display_number": obj.display_number,
                "task_id": obj.task_id,
                "completed_at": obj.completed_at.isoformat() if obj.completed_at else None,
                "name": f"Analysis {obj.display_number}" if obj.display_number else "",
                "comments_count": total,
                "positive_pct": positive_pct,
            }
            docs.append(doc)

        return docs

    def get_analysis_by_quarter(self, project_id: str, quarter: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            obj = s.scalars(
                select(Analysis)
                .where(Analysis.project_id == str(project_id), Analysis.quarter == quarter)
                .order_by(Analysis.created_at.desc())
                .limit(1)
            ).first()
            return _doc_from_analysis(obj) if obj else None

    def get_cumulative_analysis_for_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        analyses = self.get_analysis_history_for_project(project_id)
        if not analyses:
            return None
        all_comments: List[Any] = []
        for item in analyses:
            all_comments.extend(item.get("comments") or [])
        return {
            "projectId": str(project_id),
            "total_analyses": len(analyses),
            "total_comments": len(all_comments),
            "analyses_history": analyses,
            "all_comments": all_comments,
            "latest_analysis_id": analyses[0].get("id"),
        }

    @staticmethod
    def _doc_from_user_data(obj: UserData) -> Dict[str, Any]:
        return _merge_payload(
            obj.payload,
            {
                "id": str(obj.id),
                "userId": obj.user_id,
                "projectId": obj.project_id,
                "type": obj.type,
                "createdAt": obj.created_at.isoformat() if obj.created_at else None,
                "updatedAt": obj.updated_at.isoformat() if obj.updated_at else None,
            },
        )

    def get_latest_personal_user_data(self, user_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            obj = s.scalars(
                select(UserData).where(UserData.user_id == str(user_id)).order_by(UserData.created_at.desc()).limit(1)
            ).first()
            return self._doc_from_user_data(obj) if obj else None

    def get_user_data_by_project(self, user_id: str, project_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            obj = s.scalars(
                select(UserData)
                .where(UserData.user_id == str(user_id), UserData.project_id == str(project_id))
                .order_by(UserData.created_at.desc())
                .limit(1)
            ).first()
            return self._doc_from_user_data(obj) if obj else None

    def get_latest_analysis_by_project(self, project_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        try:
            candidates: List[Dict[str, Any]] = []

            def _light(row) -> Dict[str, Any]:
                return _merge_payload(
                    row.payload,
                    {
                        "id": str(row.id),
                        "projectId": row.project_id,
                        "userId": row.user_id,
                        "createdAt": row.created_at.isoformat() if row.created_at else None,
                        "updatedAt": row.updated_at.isoformat() if row.updated_at else None,
                    },
                )

            with session_scope() as s:
                analysis_rows = s.scalars(
                    select(Analysis)
                    .where(Analysis.project_id == str(project_id), Analysis.user_id == str(user_id))
                    .order_by(Analysis.created_at.desc())
                    .limit(50)
                )
                candidates.extend(_doc_from_analysis(row) for row in analysis_rows)

                user_data_rows = s.scalars(
                    select(UserData)
                    .where(UserData.project_id == str(project_id), UserData.user_id == str(user_id))
                    .order_by(UserData.created_at.desc())
                    .limit(50)
                )
                candidates.extend(_light(row) for row in user_data_rows)

                upload_rows = s.scalars(
                    select(Upload)
                    .where(Upload.project_id == str(project_id), Upload.user_id == str(user_id))
                    .order_by(Upload.created_at.desc())
                    .limit(50)
                )
                candidates.extend(_light(row) for row in upload_rows)

            candidates.sort(key=lambda x: x.get("createdAt") or x.get("analysis_date") or "", reverse=True)
            for doc in candidates:
                if _contains_comments(doc):
                    return doc
            return candidates[0] if candidates else None
        except Exception as e:
            logger.error(f"Error in get_latest_analysis_by_project: {e}")
            return None

    def query_items(self, container_name: str, query: str, parameters: List[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        logger.warning("query_items called in ORM mode; query string is ignored")
        with session_scope() as s:
            if container_name == "analysis":
                docs = [_doc_from_analysis(row) for row in s.scalars(select(Analysis).order_by(Analysis.created_at.desc()))]
            elif container_name == "insights":
                docs = [_doc_from_insight(row) for row in s.scalars(select(Insight).order_by(Insight.created_at.desc()))]
            elif container_name == "taxonomies":
                docs = [_doc_from_taxonomy(row) for row in s.scalars(select(Taxonomy).order_by(Taxonomy.created_at.desc()))]
            elif container_name == "user_stories":
                rows = s.scalars(select(UserStory).order_by(UserStory.created_at.desc())).all()
                docs = [_doc_from_user_story(row, s) for row in rows]
            else:
                return []

        if not parameters:
            return docs

        filtered: List[Dict[str, Any]] = []
        for doc in docs:
            ok = True
            for p in parameters:
                key = str(p.get("name", "")).lstrip("@")
                val = p.get("value")
                variants = [key, f"{key}Id", key.replace("_id", "Id"), key.replace("Id", "_id")]
                if not any(str(doc.get(v)) == str(val) for v in variants):
                    ok = False
                    break
            if ok:
                filtered.append(doc)
        return filtered

    def patch_user_story(self, user_story_id: str, partition_key: str, patch_operations: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        try:
            with session_scope() as s:
                obj = s.get(UserStory, str(user_story_id))
                if not obj:
                    return None
                payload = dict(obj.payload or {})
                for op in patch_operations or []:
                    if str(op.get("op", "")).lower() not in {"add", "replace", "set"}:
                        continue
                    path = str(op.get("path", "")).strip("/")
                    if not path:
                        continue
                    payload[path] = op.get("value")
                obj.payload = payload
                obj.updated_at = utcnow()
                s.flush()
                return _doc_from_user_story(obj, s)
        except Exception as e:
            logger.error(f"Error patching user story {user_story_id}: {e}")
            return None


class ProjectTaxonomyRepository:
    """Repository for project taxonomy operations."""

    def __init__(self):
        self.entity_type = "taxonomy"

    def create(self, data: Dict[str, Any]) -> Dict[str, Any]:
        try:
            payload = dict(data)
            payload["type"] = self.entity_type
            taxonomy_id = str(payload["id"])
            with session_scope() as s:
                obj = _update_or_create(
                    s,
                    Taxonomy,
                    {"id": taxonomy_id},
                    {
                        "project_id": str(payload.get("projectId") or payload.get("project_id")) if (payload.get("projectId") or payload.get("project_id")) else None,
                        "type": self.entity_type,
                        "version": int(payload.get("version") or 1),
                        "status": payload.get("status", "active"),
                        "is_pinned": bool(payload.get("is_pinned", False)),
                        "taxonomy": payload.get("taxonomy") or {"aspects": payload.get("aspects", [])},
                        "payload": payload,
                        "created_at": _parse_dt(payload.get("created_at") or payload.get("createdAt")),
                        "updated_at": _parse_dt(payload.get("updated_at") or payload.get("updatedAt")),
                    },
                )
                return _doc_from_taxonomy(obj)
        except Exception as e:
            logger.error(f"Error creating taxonomy: {e}")
            raise

    def update(self, taxonomy_id: str, project_id: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        try:
            payload = dict(data)
            payload["projectId"] = str(project_id)
            with session_scope() as s:
                obj = _update_or_create(
                    s,
                    Taxonomy,
                    {"id": str(taxonomy_id)},
                    {
                        "project_id": str(project_id),
                        "type": payload.get("type", self.entity_type),
                        "version": int(payload.get("version") or 1),
                        "status": payload.get("status", "active"),
                        "is_pinned": bool(payload.get("is_pinned", False)),
                        "taxonomy": payload.get("taxonomy") or {"aspects": payload.get("aspects", [])},
                        "payload": payload,
                        "updated_at": utcnow(),
                    },
                )
                return _doc_from_taxonomy(obj)
        except Exception as e:
            logger.error(f"Error updating taxonomy {taxonomy_id}: {e}")
            return None

    def get_by_id(self, taxonomy_id: str, project_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            obj = s.scalars(
                select(Taxonomy).where(Taxonomy.id == str(taxonomy_id), Taxonomy.project_id == str(project_id)).limit(1)
            ).first()
            return _doc_from_taxonomy(obj) if obj else None

    def get_pinned_by_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            obj = s.scalars(
                select(Taxonomy)
                .where(Taxonomy.project_id == str(project_id), Taxonomy.type == self.entity_type, Taxonomy.is_pinned.is_(True))
                .order_by(Taxonomy.version.desc(), Taxonomy.created_at.desc())
                .limit(1)
            ).first()
            return _doc_from_taxonomy(obj) if obj else None

    def get_active_by_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            obj = s.scalars(
                select(Taxonomy)
                .where(Taxonomy.project_id == str(project_id), Taxonomy.type == self.entity_type, Taxonomy.status == "active")
                .order_by(Taxonomy.version.desc(), Taxonomy.created_at.desc())
                .limit(1)
            ).first()
            return _doc_from_taxonomy(obj) if obj else None

    def get_latest_version(self, project_id: str) -> int:
        with session_scope() as s:
            latest = s.scalars(
                select(Taxonomy.version)
                .where(Taxonomy.project_id == str(project_id), Taxonomy.type == self.entity_type)
                .order_by(Taxonomy.version.desc())
                .limit(1)
            ).first()
        return int(latest) if latest is not None else 0

    def archive_others_for_project(self, project_id: str, keep_taxonomy_id: str) -> None:
        with session_scope() as s:
            s.execute(
                update(Taxonomy)
                .where(
                    Taxonomy.project_id == str(project_id),
                    Taxonomy.type == self.entity_type,
                    Taxonomy.status == "active",
                    Taxonomy.id != str(keep_taxonomy_id),
                )
                .values(status="archived", is_pinned=False, updated_at=utcnow())
            )
