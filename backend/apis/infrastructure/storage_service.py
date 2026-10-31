import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from apis.db import session_scope, utcnow
from authentication.models import PasswordResetToken, UserAccount
from feedback_analysis.models import (
    Analysis,
    CommentExtraction,
    IngestionSchedule,
    Insight,
    InsightReview,
    InsightRule,
    Taxonomy,
    Upload,
    UsageRecord,
    UserData,
)
from integrations.models import Project, ProjectRole
from work_items.models import UserStory, WorkItemCandidate, WorkItemQualityRule


def _now_iso() -> str:
    return utcnow().isoformat()


def _as_dt(value: Any):
    if not value:
        return utcnow()
    if isinstance(value, datetime):
        return value
    try:
        dt = datetime.fromisoformat(str(value))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception as exc:
        raise ValueError(f"Invalid datetime value: {value!r}") from exc


def _upsert(s, model, filters: Dict[str, Any], defaults: Dict[str, Any]):
    """SQLAlchemy equivalent of Django's ``update_or_create``."""
    obj = s.scalars(select(model).filter_by(**filters)).first()
    if obj is None:
        obj = model(**filters, **defaults)
        s.add(obj)
    else:
        for key, value in defaults.items():
            setattr(obj, key, value)
    s.flush()
    return obj


def _first(s, model, *where, order_by=None):
    stmt = select(model).where(*where)
    if order_by is not None:
        stmt = stmt.order_by(*order_by) if isinstance(order_by, (list, tuple)) else stmt.order_by(order_by)
    return s.scalars(stmt.limit(1)).first()


def _all(s, model, *where, order_by=None):
    stmt = select(model).where(*where)
    if order_by is not None:
        stmt = stmt.order_by(*order_by) if isinstance(order_by, (list, tuple)) else stmt.order_by(order_by)
    return list(s.scalars(stmt))


def _uuid_list(values) -> List[uuid.UUID]:
    out = []
    for v in values:
        try:
            out.append(v if isinstance(v, uuid.UUID) else uuid.UUID(str(v)))
        except (ValueError, AttributeError, TypeError):
            continue
    return out


def _with_column_defaults(model, values: Dict[str, Any]) -> Dict[str, Any]:
    """Fill Python-side column defaults for Core inserts (bulk insert skips them)."""
    out = dict(values)
    for col in model.__table__.columns:
        if col.key in out or col.default is None:
            continue
        arg = col.default.arg
        out[col.key] = arg(None) if col.default.is_callable else arg
    return out


class StorageService:
    """ORM-backed data service (SQLAlchemy). Each public method is its own unit
    of work, or joins the enclosing ``apis.db.atomic()`` block."""

    def __init__(self):
        self.is_enabled = True
        self.client = {"engine": "sqlalchemy"}
        self.database = {"name": "postgresql"}
        self.containers = {
            "users": UserAccount,
            "password_resets": PasswordResetToken,
            "projects": Project,
            "project_roles": ProjectRole,
            "analysis": Analysis,
            "uploads": Upload,
            "user_data": UserData,
            "insights": Insight,
            "taxonomies": Taxonomy,
            "usage": UsageRecord,
            "comment_extractions": CommentExtraction,
            "ingestion_schedules": IngestionSchedule,
            "user_stories": UserStory,
            "insight_rules": InsightRule,
            "insight_reviews": InsightReview,
            "work_item_quality_rules": WorkItemQualityRule,
        }
        self._stats = {"queries": 0, "writes": 0}

    def _now(self):
        return _now_iso()

    def create_database_if_not_exists(self):
        return True

    def create_all_containers(self):
        return True

    def get_performance_stats(self):
        return dict(self._stats)

    def reset_stats(self):
        self._stats = {"queries": 0, "writes": 0}

    def get_container_stats(self):
        with session_scope() as s:
            return {k: {"count": s.scalar(select(func.count()).select_from(v))} for k, v in self.containers.items()}

    @staticmethod
    def _candidates_for(s, story_id):
        return _all(s, WorkItemCandidate, WorkItemCandidate.user_story_id == story_id,
                    order_by=WorkItemCandidate.created_at.desc())

    def _doc(self, container: str, obj, s=None):
        if not obj:
            return None
        if hasattr(obj, "payload") and isinstance(obj.payload, dict):
            d = dict(obj.payload)
        elif hasattr(obj, "extra") and isinstance(obj.extra, dict):
            d = dict(obj.extra)
        else:
            d = {}
        d["id"] = str(obj.id)
        if hasattr(obj, "created_at") and obj.created_at:
            d.setdefault("createdAt", obj.created_at.isoformat())
        if hasattr(obj, "updated_at") and obj.updated_at:
            d.setdefault("updatedAt", obj.updated_at.isoformat())
        if hasattr(obj, "project_id"):
            d.setdefault("projectId", obj.project_id)
        if hasattr(obj, "user_id"):
            d.setdefault("userId", obj.user_id)
        if hasattr(obj, "organization_id"):
            d.setdefault("organizationId", obj.organization_id)
        if container == "users":
            d.update({
                "email": obj.email,
                "password": obj.password,
                "first_name": obj.first_name,
                "last_name": obj.last_name,
                "is_active": obj.is_active,
                "is_staff": obj.is_staff,
                "profile": obj.profile or {},
                "type": "user",
                "date_joined": obj.date_joined.isoformat() if obj.date_joined else None,
            })
        if container == "user_stories":
            if s is None:
                with session_scope() as inner:
                    candidates = self._candidates_for(inner, obj.id)
            else:
                candidates = self._candidates_for(s, obj.id)
            d.update({
                "type": obj.type,
                "status": obj.status,
                "title": obj.title,
                "description": obj.description,
                "generated_at": obj.generated_at.isoformat() if obj.generated_at else None,
                "work_items": [c.to_dict() for c in candidates],
            })
        if container == "project_roles":
            d.update({
                "role": obj.role,
                "actorId": obj.actor_id,
            })
        return d

    def get_document(self, container_name: str, item_id: str, partition_key: Optional[str] = None):
        model = self.containers.get(container_name)
        if not model:
            return None
        with session_scope() as s:
            return self._doc(container_name, s.get(model, str(item_id)), s)

    def create_document(self, container_name: str, data: Dict[str, Any]):
        return self.update_document(container_name, str(data["id"]), str(data.get("projectId") or data.get("userId") or data["id"]), data)

    def update_document(self, container_name: str, item_id: str, partition_key: str, data: Dict[str, Any]):
        self._stats["writes"] += 1
        with session_scope() as s:
            return self._update_document(s, container_name, item_id, data)

    def _update_document(self, s, container_name: str, item_id: str, data: Dict[str, Any]):
        if container_name == "users":
            obj = _upsert(s, UserAccount, {"id": str(item_id)}, {
                "email": data.get("email", f"{item_id}@local.invalid"),
                "password": data.get("password", ""),
                "first_name": data.get("first_name", ""),
                "last_name": data.get("last_name", ""),
                "is_active": data.get("is_active", True),
                "is_staff": data.get("is_staff", False),
                "date_joined": _as_dt(data.get("date_joined") or data.get("createdAt")),
                "profile": data.get("profile") or {},
                "extra": data,
                "updated_at": utcnow(),
            })
            return self._doc(container_name, obj, s)
        if container_name == "projects":
            obj = _upsert(s, Project, {"id": str(item_id)}, {
                "user_id": str(data.get("userId")) if data.get("userId") else None,
                "name": data.get("name", ""),
                "description": data.get("description", ""),
                "status": data.get("status", "active"),
                "external_links": data.get("externalLinks") or [],
                "metadata_": data,
                "updated_at": utcnow(),
            })
            return self._doc(container_name, obj, s)
        if container_name == "analysis":
            obj = _upsert(s, Analysis, {"id": str(item_id)}, {
                "project_id": str(data.get("projectId")) if data.get("projectId") else None,
                "user_id": str(data.get("userId")) if data.get("userId") else None,
                "type": data.get("type", "analysis"),
                "analysis_type": data.get("analysis_type", ""),
                "quarter": data.get("quarter", ""),
                "result": data.get("result") or {},
                "comments": data.get("comments") or [],
                "payload": data,
                "updated_at": utcnow(),
            })
            return self._doc(container_name, obj, s)
        if container_name == "user_stories":
            from work_items.repositories import _dict_to_candidate_kwargs
            raw_items = data.get("work_items") or []
            obj = _upsert(s, UserStory, {"id": str(item_id)}, {
                "project_id": str(data.get("projectId")) if data.get("projectId") else None,
                "user_id": str(data.get("userId")) if data.get("userId") else None,
                "type": data.get("type", "user_story"),
                "status": data.get("status", ""),
                "title": data.get("title", ""),
                "description": data.get("description", ""),
                "generated_at": _as_dt(data.get("generated_at")) if data.get("generated_at") else None,
                "work_items": [],
                "payload": data,
                "updated_at": utcnow(),
            })
            if raw_items:
                project_id = str(data.get("projectId") or obj.project_id or "")
                s.execute(delete(WorkItemCandidate).where(WorkItemCandidate.user_story_id == obj.id))
                rows = []
                for d in raw_items:
                    item_id_val = d.get("id") or d.get("work_item_id")
                    kwargs = _dict_to_candidate_kwargs(d, project_id, None)
                    kwargs.pop("user_story", None)
                    kwargs["user_story_id"] = obj.id
                    try:
                        kwargs["id"] = uuid.UUID(str(item_id_val)) if item_id_val else uuid.uuid4()
                    except (ValueError, AttributeError, TypeError):
                        kwargs["id"] = uuid.uuid4()
                    rows.append(_with_column_defaults(WorkItemCandidate, kwargs))
                if rows:
                    s.execute(pg_insert(WorkItemCandidate).values(rows).on_conflict_do_nothing())
            return self._doc(container_name, obj, s)
        model = self.containers.get(container_name)
        if not model:
            return data
        obj = s.get(model, str(item_id))
        if obj is None:
            obj = model(id=str(item_id))
            s.add(obj)
            s.flush()
        return self._doc(container_name, obj, s)

    def delete_document(self, container_name: str, item_id: str, partition_key: Optional[str] = None):
        return self.delete_item(container_name, item_id, partition_key or item_id)

    def delete_item(self, container_type: str, item_id: str, partition_key: str):
        model = self.containers.get(container_type)
        if not model:
            return False
        with session_scope() as s:
            deleted = s.execute(delete(model).where(model.id == str(item_id))).rowcount
        return deleted > 0

    def save_analysis_data(self, analysis_data: Dict[str, Any]):
        item_id = str(analysis_data.get("id") or f"insight_{utcnow().timestamp()}")
        return self.update_document("analysis", item_id, str(analysis_data.get("projectId") or analysis_data.get("userId") or item_id), analysis_data)

    def get_analysis_data(self, analysis_id: str):
        return self.get_document("analysis", analysis_id, analysis_id)

    def get_latest_analysis_for_project(self, project_id: str):
        with session_scope() as s:
            obj = _first(s, Analysis, Analysis.project_id == str(project_id), order_by=Analysis.created_at.desc())
            return self._doc("analysis", obj, s)

    def get_latest_personal_analysis(self, user_id: str):
        with session_scope() as s:
            obj = _first(s, Analysis, Analysis.user_id == str(user_id), order_by=Analysis.created_at.desc())
            return self._doc("analysis", obj, s)

    def get_analysis_history_for_project(self, project_id: str):
        with session_scope() as s:
            rows = _all(s, Analysis, Analysis.project_id == str(project_id), order_by=Analysis.created_at.desc())
            return [self._doc("analysis", r, s) for r in rows]

    def get_analysis_by_quarter(self, project_id: str, quarter: str):
        with session_scope() as s:
            obj = _first(s, Analysis, Analysis.project_id == str(project_id), Analysis.quarter == quarter,
                         order_by=Analysis.created_at.desc())
            return self._doc("analysis", obj, s)

    def get_cumulative_analysis_for_project(self, project_id: str):
        with session_scope() as s:
            rows = [self._doc("analysis", r, s) for r in _all(
                s, Analysis, Analysis.project_id == str(project_id), order_by=Analysis.created_at)]
        return {"items": rows, "count": len(rows)} if rows else None

    def get_latest_personal_user_data(self, user_id: str):
        with session_scope() as s:
            obj = _first(s, UserData, UserData.user_id == str(user_id), order_by=UserData.created_at.desc())
            return self._doc("user_data", obj, s)

    def get_user_data_by_project(self, user_id: str, project_id: str):
        with session_scope() as s:
            obj = _first(s, UserData, UserData.user_id == str(user_id), UserData.project_id == str(project_id),
                         order_by=UserData.created_at.desc())
            return self._doc("user_data", obj, s)

    def update_project_last_analysis(self, project_id: str, analysis_id: str):
        with session_scope() as s:
            p = s.get(Project, str(project_id))
            if not p:
                return False
            p.last_analysis_id = analysis_id
            p.last_analyzed_at = utcnow()
            p.updated_at = utcnow()
        return True

    def get_user_stories_by_user_and_project(self, user_id: str, project_id: str):
        with session_scope() as s:
            rows = _all(s, UserStory, UserStory.user_id == str(user_id), UserStory.project_id == str(project_id),
                        order_by=UserStory.created_at.desc())
            return [self._doc("user_stories", r, s) for r in rows]

    def get_user_stories_by_user(self, user_id: str):
        with session_scope() as s:
            rows = _all(s, UserStory, UserStory.user_id == str(user_id), order_by=UserStory.created_at.desc())
            return [self._doc("user_stories", r, s) for r in rows]

    def get_user_stories_by_project(self, project_id: str):
        with session_scope() as s:
            rows = _all(s, UserStory, UserStory.project_id == str(project_id), order_by=UserStory.created_at.desc())
            return [self._doc("user_stories", r, s) for r in rows]

    def save_user_story(self, user_story_data: Dict[str, Any]):
        item_id = str(user_story_data.get("id") or f"user_story_{utcnow().timestamp()}")
        return self.update_document("user_stories", item_id, str(user_story_data.get("projectId") or user_story_data.get("userId") or item_id), user_story_data)

    @staticmethod
    def _story_filters(user_story_id, user_id, project_id):
        where = [UserStory.id == str(user_story_id)]
        if user_id is not None:
            where.append(UserStory.user_id == str(user_id))
        if project_id is not None:
            where.append(UserStory.project_id == str(project_id))
        return where

    def get_user_story(self, user_story_id: str, user_id: Optional[str] = None, project_id: Optional[str] = None):
        with session_scope() as s:
            obj = _first(s, UserStory, *self._story_filters(user_story_id, user_id, project_id))
            return self._doc("user_stories", obj, s)

    def get_user_story_by_id(self, user_story_id: str):
        with session_scope() as s:
            return self._doc("user_stories", s.get(UserStory, str(user_story_id)), s)

    def delete_user_story(self, user_story_id: str, user_id: Optional[str] = None, project_id: Optional[str] = None) -> bool:
        with session_scope() as s:
            deleted = s.execute(delete(UserStory).where(*self._story_filters(user_story_id, user_id, project_id))).rowcount
        return deleted > 0

    def bulk_delete_user_stories(self, ids: List[str], user_id: Optional[str] = None, project_id: Optional[str] = None) -> Dict[str, Any]:
        where = [UserStory.id.in_([str(i) for i in ids])]
        if user_id is not None:
            where.append(UserStory.user_id == str(user_id))
        if project_id is not None:
            where.append(UserStory.project_id == str(project_id))
        with session_scope() as s:
            found_ids = list(s.scalars(select(UserStory.id).where(*where)))
            # Django's delete() count included the cascaded candidate rows.
            cascaded = 0
            if found_ids:
                cascaded = s.scalar(select(func.count()).select_from(WorkItemCandidate).where(
                    WorkItemCandidate.user_story_id.in_(found_ids))) or 0
            deleted = s.execute(delete(UserStory).where(*where)).rowcount + cascaded
        missing = [i for i in ids if i not in found_ids]
        return {"deleted": deleted, "not_found": missing}

    def patch_user_story(self, user_story_id: str, partition_key: str, patch_operations: List[Dict[str, Any]]):
        with session_scope() as s:
            obj = s.get(UserStory, str(user_story_id))
            doc = self._doc("user_stories", obj, s) if obj else None
        if not doc:
            return None
        for op in patch_operations:
            if op.get("op") == "replace":
                key = str(op.get("path", "")).strip("/")
                if key:
                    doc[key] = op.get("value")
        return self.update_document("user_stories", user_story_id, partition_key, doc)

    def update_embedded_work_item(self, work_item_id: str, user_id: str, updated_data: Dict[str, Any], project_id: Optional[str] = None):
        from work_items.repositories import WorkItemRepository
        repo = WorkItemRepository()
        return repo.update_embedded_work_item(work_item_id, user_id, updated_data, project_id=project_id)

    def delete_embedded_work_items(self, work_item_ids: List[str], user_id: str):
        ids = _uuid_list(work_item_ids)
        if not ids:
            return 0
        with session_scope() as s:
            return s.execute(delete(WorkItemCandidate).where(WorkItemCandidate.id.in_(ids))).rowcount

    def remove_embedded_work_item(self, work_item_id: str, user_id: str, project_id: Optional[str] = None):
        ids = _uuid_list([work_item_id])
        if not ids:
            return False
        where = [WorkItemCandidate.id == ids[0]]
        if project_id:
            where.append(WorkItemCandidate.project_id == str(project_id))
        with session_scope() as s:
            deleted = s.execute(delete(WorkItemCandidate).where(*where)).rowcount
        return deleted > 0

    def delete_work_items_from_user_story(self, user_story_id: str, work_item_ids: List[str], user_id: str):
        with session_scope() as s:
            story = _first(s, UserStory, UserStory.id == str(user_story_id), UserStory.user_id == str(user_id))
            if not story:
                return {"deleted_count": 0, "remaining_count": 0}
            ids = _uuid_list(work_item_ids)
            deleted = 0
            if ids:
                deleted = s.execute(delete(WorkItemCandidate).where(
                    WorkItemCandidate.user_story_id == story.id, WorkItemCandidate.id.in_(ids),
                )).rowcount
            remaining = s.scalar(select(func.count()).select_from(WorkItemCandidate).where(
                WorkItemCandidate.user_story_id == story.id))
        return {"deleted_count": deleted, "remaining_count": remaining}

    def get_work_items_by_project(self, project_id: str):
        with session_scope() as s:
            rows = _all(s, UserStory, UserStory.project_id == str(project_id),
                        order_by=[UserStory.generated_at.desc().nulls_last(), UserStory.created_at.desc()])
            return [self._doc("user_stories", r, s) for r in rows]

    def get_deep_analysis_by_project(self, project_id: str):
        with session_scope() as s:
            rows = _all(s, UserStory, UserStory.project_id == str(project_id), UserStory.type == "deep_analysis",
                        order_by=UserStory.generated_at.desc().nulls_last())
            return [self._doc("user_stories", r, s) for r in rows]

    def get_insight(self, insight_id: str):
        return self.get_document("insights", insight_id, insight_id)

    def get_insight_rules_for_project(self, project_id: str):
        with session_scope() as s:
            return self._doc("insight_rules", _first(s, InsightRule, InsightRule.project_id == str(project_id)), s)

    def upsert_insight_rules_for_project(self, project_id: str, data: Dict[str, Any]):
        item_id = str(data.get("id") or f"insight_rule:{project_id}")
        data = {**data, "projectId": project_id}
        return self.update_document("insight_rules", item_id, project_id, data)

    def get_insight_reviews_for_project(self, project_id: str):
        with session_scope() as s:
            rows = _all(s, InsightReview, InsightReview.project_id == str(project_id),
                        order_by=InsightReview.created_at.desc())
            return [self._doc("insight_reviews", r, s) for r in rows]

    def upsert_insight_review(self, project_id: str, data: Dict[str, Any]):
        item_id = str(data.get("id") or f"insight_review:{project_id}:{utcnow().timestamp()}")
        data = {**data, "projectId": project_id}
        return self.update_document("insight_reviews", item_id, project_id, data)

    def get_work_item_quality_rules_for_project(self, project_id: str):
        with session_scope() as s:
            obj = _first(s, WorkItemQualityRule, WorkItemQualityRule.project_id == str(project_id))
            return self._doc("work_item_quality_rules", obj, s)

    def upsert_work_item_quality_rules_for_project(self, project_id: str, data: Dict[str, Any]):
        item_id = str(data.get("id") or f"work_item_quality:{project_id}")
        data = {**data, "projectId": project_id}
        return self.update_document("work_item_quality_rules", item_id, project_id, data)

    def get_project_by_id_any(self, project_id: str):
        with session_scope() as s:
            return self._doc("projects", s.get(Project, str(project_id)), s)

    def get_project_role_for_user(self, project_id: str, user_id: str):
        with session_scope() as s:
            obj = _first(s, ProjectRole, ProjectRole.project_id == str(project_id), ProjectRole.user_id == str(user_id))
            return self._doc("project_roles", obj, s)

    def get_project_roles_for_project(self, project_id: str):
        with session_scope() as s:
            return [self._doc("project_roles", r, s) for r in _all(s, ProjectRole, ProjectRole.project_id == str(project_id))]

    def upsert_project_role(self, project_id: str, user_id: str, role: str, actor_id: Optional[str] = None):
        with session_scope() as s:
            obj = _upsert(s, ProjectRole,
                          {"project_id": str(project_id), "user_id": str(user_id)},
                          {"id": f"project_role:{project_id}:{user_id}", "role": role,
                           "actor_id": str(actor_id or ""), "updated_at": utcnow()})
            return self._doc("project_roles", obj, s)

    def delete_project_role(self, project_id: str, user_id: str):
        with session_scope() as s:
            deleted = s.execute(delete(ProjectRole).where(
                ProjectRole.project_id == str(project_id), ProjectRole.user_id == str(user_id))).rowcount
        return deleted > 0

    def get_project_ids_for_user(self, user_id: str):
        with session_scope() as s:
            return list(s.scalars(select(ProjectRole.project_id).where(ProjectRole.user_id == str(user_id))))

    def get_projects_by_ids(self, ids: List[str]):
        with session_scope() as s:
            return [self._doc("projects", p, s) for p in _all(s, Project, Project.id.in_([str(i) for i in ids]))]

    def get_ingestion_schedule_for_project(self, project_id: str):
        with session_scope() as s:
            obj = _first(s, IngestionSchedule, IngestionSchedule.project_id == str(project_id))
            return self._doc("ingestion_schedules", obj, s)

    def upsert_ingestion_schedule_for_project(self, project_id: str, data: Dict[str, Any]):
        item_id = str(data.get("id") or f"ingestion_schedule:{project_id}")
        with session_scope() as s:
            obj = _upsert(s, IngestionSchedule, {"project_id": str(project_id)}, {
                "id": item_id,
                "type": data.get("type", "ingestion_schedule"),
                "status": "active" if data.get("enabled", False) else "disabled",
                "payload": data,
                "updated_at": utcnow(),
            })
            return self._doc("ingestion_schedules", obj, s)

    def get_enabled_ingestion_schedules(self):
        with session_scope() as s:
            rows = _all(s, IngestionSchedule, IngestionSchedule.status == "active", order_by=IngestionSchedule.updated_at)
            return [self._doc("ingestion_schedules", r, s) for r in rows]


_storage_service = None


def get_storage_service() -> StorageService:
    global _storage_service
    if _storage_service is None:
        _storage_service = StorageService()
    return _storage_service


class _StorageServiceProxy:
    """Lazy proxy around the StorageService singleton.

    Modules import `storage_service` at module top-level; construction is
    deferred to first attribute access so importing never touches the models
    or the database. The proxy raises an explicit AttributeError that names
    itself, so typos like `storage_service.fooo()` produce a clear error.
    """

    def __getattr__(self, name):
        # Avoid forwarding dunders that are tested with hasattr() during
        # framework introspection; let the default AttributeError flow
        # so callers like `pickle` see the right shape.
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        try:
            return getattr(get_storage_service(), name)
        except AttributeError as exc:
            raise AttributeError(
                f"storage_service has no attribute {name!r} "
                "(check spelling; storage_service is a lazy proxy over StorageService)"
            ) from exc

    def __dir__(self):
        return dir(get_storage_service())


storage_service = _StorageServiceProxy()
