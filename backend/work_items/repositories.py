"""
Work item repository — ORM-backed (SQLAlchemy).

WorkItemCandidate rows replace the old embedded-JSON approach.
UserStory-level CRUD is preserved for backward compatibility.

Every public method is its own unit of work (``session_scope``) or joins an
enclosing ``apis.db.atomic()`` block. Methods return plain dicts, as before.
"""

from datetime import datetime, timezone
import logging
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import String, and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from apis.core.error_handlers import DjangoValidationError
from apis.db import atomic, session_scope, utcnow
from authentication.models import UserAccount
from integrations.models import Project
from .models import UserStory, WorkItemCandidate, WorkItemQualityRule, WORK_ITEM_VALID_STATUSES

logger = logging.getLogger(__name__)

KNOWN_CANDIDATE_FIELDS = {
    "title", "description", "type", "priority", "feature_area",
    "acceptance_criteria", "business_value", "effort_estimate", "tags",
    "evidence", "candidate_id", "aspect_key", "analysis_id",
    "platform", "process_template", "status", "status_changed_at",
    "status_changed_by", "dismiss_reason", "snooze_until", "merged_into",
    "push_status", "external_id", "external_url", "external_platform",
    "push_error", "pushed_at",
}

# Char column limits, derived from the model so they can't drift from the schema.
_CANDIDATE_MAX_LENGTHS = {
    col.key: col.type.length
    for col in WorkItemCandidate.__table__.columns
    if isinstance(col.type, String) and getattr(col.type, "length", None)
}


def _iso(value):
    if not value:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _parse_dt(value):
    """Parse an ISO datetime string, returning None on failure."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _candidate_uuid(value) -> uuid.UUID:
    """Coerce a candidate id to a UUID.

    Django raised ``ValidationError`` when a non-UUID string was used to filter
    a UUIDField; keep that (handle_service_errors maps it to a 400) instead of
    letting the driver fail with a 500.
    """
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        raise DjangoValidationError(f"“{value}” is not a valid UUID.")


def _story_candidates(s, story_id) -> List[WorkItemCandidate]:
    return list(s.scalars(
        select(WorkItemCandidate)
        .where(WorkItemCandidate.user_story_id == story_id)
        .order_by(WorkItemCandidate.created_at.desc())
    ))


def _story_to_dict(item: UserStory, s=None) -> Dict[str, Any]:
    # Same keys/order as Django's model_to_dict(item), then the overrides.
    data: Dict[str, Any] = {
        "created_at": item.created_at,
        "updated_at": item.updated_at,
        "id": item.id,
        "project": item.project_id,
        "user": item.user_id,
        "type": item.type,
        "status": item.status,
        "title": item.title,
        "description": item.description,
        "generated_at": item.generated_at,
        "work_items": item.work_items,
        "payload": item.payload,
    }
    data["projectId"] = item.project_id
    data["userId"] = item.user_id
    if s is None:
        with session_scope() as s2:
            candidates = _story_candidates(s2, item.id)
    else:
        candidates = _story_candidates(s, item.id)
    data["work_items"] = [c.to_dict() for c in candidates]
    data["generated_at"] = _iso(item.generated_at)
    data["createdAt"] = _iso(item.created_at)
    data["updatedAt"] = _iso(item.updated_at)
    return data


def _dict_to_candidate_kwargs(d: Dict[str, Any], project_id: str,
                               user_story: Optional[UserStory] = None) -> Dict[str, Any]:
    """Extract known columns from a work-item dict; rest goes into `extra`."""
    extra = {}
    for k, v in d.items():
        if k not in KNOWN_CANDIDATE_FIELDS and k not in {
            "id", "work_item_id", "projectId", "project_id", "userId",
            "user_id", "createdAt", "updatedAt", "created_at", "updated_at",
            "_story_id", "review_status", "comment_count",
        }:
            extra[k] = v

    # Preserve comment_count in extra if present
    if "comment_count" in d:
        extra["comment_count"] = d["comment_count"]

    kwargs: Dict[str, Any] = {
        "project_id": str(project_id),
        "user_story": user_story,
        "title": str(d.get("title") or "")[:500],
        "description": str(d.get("description") or ""),
        "type": str(d.get("type") or "task")[:64],
        "priority": str(d.get("priority") or "medium")[:32],
        "feature_area": str(d.get("feature_area") or d.get("featurearea") or "")[:256],
        "acceptance_criteria": str(d.get("acceptance_criteria") or d.get("acceptancecriteria") or ""),
        "business_value": str(d.get("business_value") or d.get("businessvalue") or ""),
        "effort_estimate": str(d.get("effort_estimate") or d.get("effortestimate") or "")[:64],
        "tags": d.get("tags") or d.get("labels") or [],
        "evidence": d.get("evidence") or [],
        "candidate_id": str(d.get("candidate_id") or "")[:256],
        "aspect_key": str(d.get("aspect_key") or "")[:256],
        "analysis_id": str(d.get("analysis_id") or "")[:256],
        "platform": str(d.get("platform") or "")[:64],
        "process_template": str(d.get("process_template") or "")[:128],
        "status": str(d.get("status") or d.get("review_status") or "pending")[:32],
        "push_status": str(d.get("push_status") or "not_pushed")[:32],
        "external_id": str(d.get("external_id") or "")[:256],
        "external_url": str(d.get("external_url") or "")[:1024],
        "external_platform": str(d.get("external_platform") or "")[:64],
        "push_error": str(d.get("push_error") or ""),
        "dismiss_reason": str(d.get("dismiss_reason") or "")[:64],
        "merged_into": str(d.get("merged_into") or "")[:128],
        "status_changed_by": str(d.get("status_changed_by") or "")[:128],
        "status_changed_at": _parse_dt(d.get("status_changed_at")),
        "snooze_until": _parse_dt(d.get("snooze_until")),
        "pushed_at": _parse_dt(d.get("pushed_at")),
        "extra": extra,
    }
    return kwargs


def _with_column_defaults(values: Dict[str, Any]) -> Dict[str, Any]:
    """Fill Python-side column defaults for a Core insert (bulk insert skips them)."""
    out = dict(values)
    for col in WorkItemCandidate.__table__.columns:
        if col.key in out or col.default is None:
            continue
        arg = col.default.arg
        out[col.key] = arg(None) if col.default.is_callable else arg
    return out


def _quality_rule_to_dict(row: WorkItemQualityRule) -> Dict[str, Any]:
    return {
        "id": row.id,
        "projectId": row.project_id,
        "type": row.type,
        "createdAt": _iso(row.created_at),
        "updatedAt": _iso(row.updated_at),
        **(row.payload or {}),
    }


class WorkItemRepository:
    """Repository for work item operations."""

    def __init__(self):
        self.entity_type = "user_story"

    # ------------------------------------------------------------------
    # UserStory CRUD (unchanged interface, now includes candidates)
    # ------------------------------------------------------------------

    def create(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with atomic() as s:
            project = s.get(Project, str(data.get("projectId")))
            user = s.get(UserAccount, str(data.get("userId")))
            story = UserStory(
                id=data["id"],
                project_id=project.id if project else None,
                user_id=user.id if user else None,
                type=data.get("type", self.entity_type),
                status=data.get("status", ""),
                title=data.get("title", ""),
                description=data.get("description", ""),
                generated_at=(
                    datetime.fromisoformat(data["generated_at"])
                    if data.get("generated_at") else None
                ),
                work_items=[],
                payload={k: v for k, v in data.items() if k not in {
                    "id", "projectId", "userId", "type", "status", "title",
                    "description", "generated_at", "work_items", "createdAt", "updatedAt",
                }},
            )
            s.add(story)
            s.flush()

            raw_items = data.get("work_items") or []
            self._bulk_create_candidates(raw_items, story, s)
            return _story_to_dict(story, s)

    def upsert_by_id(self, item_id: str, project_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        with session_scope() as s:
            exists = s.get(UserStory, item_id) is not None
        if not exists:
            data = {**data, "id": item_id, "projectId": project_id}
            return self.create(data)
        return self.update(item_id, data)

    def get_by_id(self, work_item_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            story = s.get(UserStory, work_item_id)
            return _story_to_dict(story, s) if story else None

    def get_by_project(self, project_id: str) -> List[Dict[str, Any]]:
        with session_scope() as s:
            rows = s.scalars(
                select(UserStory)
                .where(UserStory.project_id == str(project_id), UserStory.type == self.entity_type)
                .order_by(UserStory.created_at.desc())
            ).all()
            return [_story_to_dict(r, s) for r in rows]

    def get_by_user(self, user_id: str) -> List[Dict[str, Any]]:
        with session_scope() as s:
            rows = s.scalars(
                select(UserStory)
                .where(UserStory.user_id == str(user_id), UserStory.type == self.entity_type)
                .order_by(UserStory.created_at.desc())
            ).all()
            return [_story_to_dict(r, s) for r in rows]

    def update(self, work_item_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        with atomic() as s:
            # .one() raises NoResultFound, like Django's .get() -> DoesNotExist.
            story = s.scalars(select(UserStory).where(UserStory.id == work_item_id)).one()
            story.status = data.get("status", story.status)
            story.title = data.get("title", story.title)
            story.description = data.get("description", story.description)
            if data.get("generated_at"):
                story.generated_at = datetime.fromisoformat(data["generated_at"])
            story.payload = {**(story.payload or {}), **data.get("payload", {})}
            story.updated_at = utcnow()
            s.flush()

            if "work_items" in data:
                raw_items = data.get("work_items") or []
                s.execute(delete(WorkItemCandidate).where(WorkItemCandidate.user_story_id == story.id))
                self._bulk_create_candidates(raw_items, story, s)

            return _story_to_dict(story, s)

    def delete(self, work_item_id: str) -> bool:
        with session_scope() as s:
            deleted = s.execute(delete(UserStory).where(UserStory.id == work_item_id)).rowcount
        return deleted > 0

    # ------------------------------------------------------------------
    # Individual work-item (candidate) operations — now ORM queries
    # ------------------------------------------------------------------

    def update_embedded_work_item(self, work_item_id: str, user_id: str,
                                  updated_data: Dict[str, Any],
                                  project_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            stmt = select(WorkItemCandidate).where(WorkItemCandidate.id == _candidate_uuid(work_item_id))
            if project_id:
                stmt = stmt.where(WorkItemCandidate.project_id == str(project_id))
            candidate = s.scalars(stmt.order_by(WorkItemCandidate.created_at.desc()).limit(1)).first()
            if not candidate:
                return None
            self._apply_updates(candidate, updated_data)
            s.flush()
            story = s.get(UserStory, candidate.user_story_id) if candidate.user_story_id else None
            return _story_to_dict(story, s) if story else None

    def remove_embedded_work_item(self, work_item_id: str, user_id: str,
                                  project_id: Optional[str] = None) -> bool:
        with session_scope() as s:
            stmt = delete(WorkItemCandidate).where(WorkItemCandidate.id == _candidate_uuid(work_item_id))
            if project_id:
                stmt = stmt.where(WorkItemCandidate.project_id == str(project_id))
            deleted = s.execute(stmt).rowcount
        return deleted > 0

    def get_work_items_by_project(self, project_id: str) -> Optional[List[Dict[str, Any]]]:
        with session_scope() as s:
            rows = s.scalars(
                select(UserStory)
                .where(UserStory.project_id == str(project_id))
                .order_by(UserStory.generated_at.desc(), UserStory.created_at.desc())
            ).all()
            return [_story_to_dict(r, s) for r in rows]

    def get_work_items_by_analysis_id(self, analysis_id: str) -> Optional[List[Dict[str, Any]]]:
        """Get work items that were generated for a specific analysis."""
        with session_scope() as s:
            # First try to find UserStory records with matching analysis_id in their payload
            user_stories = s.scalars(
                select(UserStory)
                .where(UserStory.payload.has_key("analysis_id"))
                .order_by(UserStory.generated_at.desc(), UserStory.created_at.desc())
            ).all()

            matching_stories = []
            for story in user_stories:
                if story.payload.get('analysis_id') == analysis_id:
                    matching_stories.append(_story_to_dict(story, s))

            if matching_stories:
                return matching_stories

            # Fallback: Check WorkItemCandidates
            candidates = s.scalars(
                select(WorkItemCandidate)
                .where(WorkItemCandidate.analysis_id == str(analysis_id))
                .order_by(WorkItemCandidate.created_at.desc())
            ).all()

            if not candidates:
                return None

            work_items = [candidate.to_dict() for candidate in candidates]

            # If we have candidates, construct a UserStory-like response
            if work_items:
                return [{
                    'id': f"analysis_{analysis_id}",
                    'work_items': work_items,
                    'generated_at': candidates[0].created_at.isoformat() if candidates else None,
                    'analysis_id': analysis_id
                }]

            return None

    def get_all_work_items_flat(self, project_id: str) -> List[Dict[str, Any]]:
        """Return all candidates for a project as flat dicts."""
        with session_scope() as s:
            rows = s.scalars(
                select(WorkItemCandidate)
                .where(WorkItemCandidate.project_id == str(project_id))
                .order_by(WorkItemCandidate.created_at.desc())
            ).all()
            items = []
            for c in rows:
                d = c.to_dict()
                d["_story_id"] = str(c.user_story_id) if c.user_story_id else ""
                items.append(d)
            return items

    # ------------------------------------------------------------------
    # Review / candidate operations — pure ORM, no JSON iteration
    # ------------------------------------------------------------------

    def get_status_counts(self, project_id: str, week_start) -> Dict[str, int]:
        """Return review-queue counts in ONE aggregate query.

        Replaces four separate get_candidates_by_status() calls that each
        hydrated every column (including the large description/evidence/extra
        JSON) for every row, only to take len(). COUNT runs entirely
        server-side and transfers a handful of numbers.
        """
        C = WorkItemCandidate

        def count(cond):
            return func.count(C.id).filter(cond)

        # pending/snoozed go through effective_status_q so an elapsed snooze is
        # counted as pending here and listed as pending by the queue. Counting
        # on the raw column would put the card and the list out of step.
        stmt = select(
            count(self.effective_status_q("pending")).label("pending"),
            count(self.effective_status_q("snoozed")).label("snoozed"),
            # Totals AND week windows. Reporting only the week window made the
            # card misleading: a project with 6 approved items showed "2",
            # because the other 4 were approved in earlier weeks.
            count(C.status == "approved").label("approved"),
            count(C.status == "dismissed").label("dismissed"),
            count(and_(C.status == "approved", C.status_changed_at >= week_start)).label("approved_this_week"),
            count(and_(C.status == "dismissed", C.status_changed_at >= week_start)).label("dismissed_this_week"),
        ).where(C.project_id == str(project_id))
        with session_scope() as s:
            row = s.execute(stmt).one()
        return dict(row._mapping)

    @staticmethod
    def effective_status_q(status: str, now=None):
        """SQL filter for a status, treating an elapsed snooze as pending.

        Snoozing writes ``status='snoozed'`` plus a ``snooze_until`` date. A
        snooze whose date has passed *is* pending — there is nothing left to
        defer — so it is derived here at read time rather than materialised by
        a nightly job flipping rows back.

        Deriving beats materialising for this one: the old celery-beat task ran
        at 09:00 UTC, so a snooze expiring at 09:01 stayed invisible for 23
        hours. This has no such window, and no scheduler to keep alive.

        Both the queue and the status counts go through this, so they cannot
        disagree about what "pending" means.

        (Was a Django ``Q``; now a SQLAlchemy boolean clause usable in
        ``.where(...)`` and ``func.count(...).filter(...)``.)
        """
        C = WorkItemCandidate
        now = now or utcnow()
        # Elapsed snooze: has a wake date, and it has passed.
        due = and_(C.status == "snoozed", C.snooze_until.is_not(None), C.snooze_until <= now)

        if status == "pending":
            return or_(C.status == "pending", due)
        if status == "snoozed":
            # Still sleeping. A snoozed row with no wake date never wakes on
            # its own, so it stays here rather than silently becoming pending.
            return and_(
                C.status == "snoozed",
                or_(C.snooze_until.is_(None), C.snooze_until > now),
            )
        return C.status == status

    def get_candidates_by_status(self, project_id: str, status: str) -> List[Dict[str, Any]]:
        with session_scope() as s:
            rows = s.scalars(
                select(WorkItemCandidate)
                .where(self.effective_status_q(status), WorkItemCandidate.project_id == str(project_id))
                .order_by(WorkItemCandidate.created_at.desc())
            ).all()
            result = [c.to_dict() for c in rows]
        logger.debug(
            "Fetched candidates by status",
            extra={"project_id": str(project_id), "status": status, "count": len(result)},
        )
        return result

    def update_candidate_status(self, candidate_id: str, project_id: str,
                                updates: Dict[str, Any]) -> Dict[str, Any]:
        with session_scope() as s:
            candidate = s.scalars(
                select(WorkItemCandidate).where(
                    WorkItemCandidate.id == _candidate_uuid(candidate_id),
                    WorkItemCandidate.project_id == str(project_id),
                ).limit(1)
            ).first()
            if not candidate:
                raise ValueError(f"Candidate {candidate_id} not found")

            self._apply_updates(candidate, updates)
            candidate.updated_at = utcnow()
            s.flush()
            return candidate.to_dict()

    def get_candidate_by_id(self, candidate_id: str, project_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            candidate = s.scalars(
                select(WorkItemCandidate).where(
                    WorkItemCandidate.id == _candidate_uuid(candidate_id),
                    WorkItemCandidate.project_id == str(project_id),
                ).limit(1)
            ).first()
            return candidate.to_dict() if candidate else None

    # ------------------------------------------------------------------
    # Quality rules (unchanged)
    # ------------------------------------------------------------------

    def get_quality_rules_for_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            row = s.scalars(
                select(WorkItemQualityRule).where(WorkItemQualityRule.project_id == str(project_id)).limit(1)
            ).first()
            if not row:
                return None
            return _quality_rule_to_dict(row)

    def upsert_quality_rules_for_project(self, project_id: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        defaults = {
            "id": data.get("id") or f"work_item_quality:{project_id}",
            "type": data.get("type", "work_item_quality_rule"),
            "payload": data,
            "updated_at": utcnow(),
        }
        with atomic() as s:
            row = s.scalars(
                select(WorkItemQualityRule)
                .where(WorkItemQualityRule.project_id == str(project_id))
                .with_for_update()
            ).first()
            if row is None:
                row = WorkItemQualityRule(project_id=str(project_id), **defaults)
                s.add(row)
            else:
                for key, value in defaults.items():
                    setattr(row, key, value)
            s.flush()
            return _quality_rule_to_dict(row)

    # ------------------------------------------------------------------
    # Deep analysis (unchanged)
    # ------------------------------------------------------------------

    def get_deep_analysis_by_project(self, project_id: str) -> Optional[List[Dict[str, Any]]]:
        with session_scope() as s:
            rows = s.scalars(
                select(UserStory)
                .where(UserStory.project_id == str(project_id), UserStory.type == "deep_analysis")
                .order_by(UserStory.generated_at.desc())
            ).all()
            return [_story_to_dict(r, s) for r in rows]

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _bulk_create_candidates(self, raw_items: List[Dict[str, Any]],
                                story: UserStory, s=None) -> List[WorkItemCandidate]:
        """Create WorkItemCandidate rows from a list of work-item dicts.

        Conflicting ids are skipped (``ON CONFLICT DO NOTHING``), like Django's
        ``bulk_create(ignore_conflicts=True)``. Returns the (transient)
        candidate objects that were offered for insertion, as bulk_create did.
        """
        if not raw_items:
            return []

        if not story.project_id:
            logger.error(
                "Failed to create candidates: story has no project_id",
                extra={"story_id": story.id},
            )
            return []
        project_id = str(story.project_id)

        # CRITICAL: Get analysis_id from UserStory as fallback for older work items
        story_analysis_id = story.payload.get("analysis_id") if story.payload else None

        rows: List[Dict[str, Any]] = []
        candidates: List[WorkItemCandidate] = []
        for d in raw_items:
            # If work item doesn't have analysis_id but story does, inherit it
            if not d.get("analysis_id") and story_analysis_id:
                d = {**d, "analysis_id": story_analysis_id}

            item_id = d.get("id") or d.get("work_item_id")
            kwargs = _dict_to_candidate_kwargs(d, project_id, None)
            kwargs.pop("user_story", None)
            kwargs["user_story_id"] = story.id
            # id is a UUID primary key: only adopt the incoming id when it is
            # a valid UUID. Non-UUID ids (e.g. the V2 pipeline's "wi_<hash>")
            # previously raised and nothing persisted. Keep a fresh uuid4
            # instead; the original id is preserved in candidate_id.
            new_id = uuid.uuid4()
            if item_id:
                try:
                    new_id = uuid.UUID(str(item_id))
                except (ValueError, AttributeError, TypeError):
                    pass
            kwargs["id"] = new_id
            row = _with_column_defaults(kwargs)
            rows.append(row)
            candidates.append(WorkItemCandidate(**row))

        if s is not None:
            s.execute(pg_insert(WorkItemCandidate).values(rows).on_conflict_do_nothing())
        else:
            with session_scope() as s2:
                s2.execute(pg_insert(WorkItemCandidate).values(rows).on_conflict_do_nothing())
        return candidates

    @staticmethod
    def _apply_updates(candidate: WorkItemCandidate, updates: Dict[str, Any]):
        """Apply a dict of updates to a candidate instance."""
        field_map = {
            "title": "title",
            "description": "description",
            "type": "type",
            "priority": "priority",
            "feature_area": "feature_area",
            # Alias: the edit drawer's ActionItem calls this field `acceptance`.
            # Accepting both means a client using the short key silently losing
            # the edit (200 OK, nothing written) can't happen again. Listed
            # BEFORE the canonical key so that, if a payload carries both, the
            # canonical one is applied last and wins.
            "acceptance": "acceptance_criteria",
            "acceptance_criteria": "acceptance_criteria",
            "business_value": "business_value",
            "effort_estimate": "effort_estimate",
            "tags": "tags",
            "evidence": "evidence",
            "status": "status",
            "push_status": "push_status",
            "external_id": "external_id",
            "external_url": "external_url",
            "external_platform": "external_platform",
            "push_error": "push_error",
            "dismiss_reason": "dismiss_reason",
            "merged_into": "merged_into",
            "status_changed_by": "status_changed_by",
        }
        # Char columns have hard DB limits. The CREATE path clamps them (see
        # _dict_to_candidate_kwargs, e.g. title[:500]) but this UPDATE path did
        # not, so a title longer than 500 chars raised
        # "value too long for type character varying(500)" and surfaced as a
        # 500. The limits are derived from the model (_CANDIDATE_MAX_LENGTHS).
        max_lengths = _CANDIDATE_MAX_LENGTHS

        for key, attr in field_map.items():
            if key not in updates:
                continue
            value = updates[key]
            # WorkItemUpdateView passes the raw client PUT body through to this
            # method with no whitelist on values (only on which keys are
            # accepted), so an arbitrary client-supplied `status` (e.g. the
            # frontend's UI-only ActionItem.status="todo", which is not part of
            # the backend review lifecycle) previously wrote straight into the
            # DB, permanently orphaning the candidate from every status-filtered
            # view (pending/approved/dismissed/snoozed queries all miss it).
            if key == "status" and value not in WORK_ITEM_VALID_STATUSES:
                logger.warning(
                    "Ignoring invalid status update",
                    extra={"candidate_id": str(candidate.id), "attempted_status": value},
                )
                continue
            limit = max_lengths.get(attr)
            if limit and isinstance(value, str) and len(value) > limit:
                logger.warning(
                    "Truncating oversized field on update",
                    extra={
                        "candidate_id": str(candidate.id),
                        "field": attr,
                        "length": len(value),
                        "max_length": limit,
                    },
                )
                value = value[:limit]
            setattr(candidate, attr, value)

        for dt_field in ("status_changed_at", "snooze_until", "pushed_at"):
            if dt_field in updates:
                val = updates[dt_field]
                setattr(candidate, dt_field, _parse_dt(val) if isinstance(val, str) else val)

        if "updated_at" in updates:
            candidate.updated_at = _parse_dt(updates["updated_at"]) or utcnow()
