"""Each project's product features: the areas its feedback is classified into.

A project has a versioned feature taxonomy with exactly one active version. Every change adds a
version and keeps the old ones: discovery from a dataset (``discovered``), the first discovery
seeded from an upload's category column (``seeded``, no model call), new features appended by
the analysis (``extended``), and edits by people (``edited``).

Re-discovery is damped by a cooldown so the taxonomy doesn't flip-flop between similar domains:
after the model *replaces* an existing taxonomy, another replacement needs both
``COOLDOWN_HOURS`` hours and ``COOLDOWN_ANALYSES`` analyses that used it. The first discovery,
extensions and edits don't arm it. ``should_regenerate`` turns an analysis' mapping rate into
keep / extend / replace; users can force a re-discovery through the API.

Viewers read the taxonomy; editors edit it and start discoveries (route dependencies).
"""

from __future__ import annotations

import dataclasses
import enum
import logging
import re
import uuid
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError, Conflict, NotFound, ValidationFailed
from app.features.billing import QuotaKind, check_quota
from app.features.feedback import get_dataset, iter_items
from app.features.product_features import repository as repo
from app.features.product_features.discovery import TASK_TYPE, FeatureDraft, clean_keywords, discover_features
from app.features.product_features.models import FeatureTaxonomy, TaxonomyDiscovery
from app.features.product_features.schemas import DiscoveryIn, DiscoveryOut, TaxonomyIn, TaxonomyOut
from app.features.projects import ProjectContext, get_project
from app.infrastructure.llm import UsageContext
from app.jobs import enqueue

logger = logging.getLogger(__name__)

DISCOVER_JOB = "product_features.discover"

COOLDOWN_HOURS = 24
COOLDOWN_ANALYSES = 3
#: Mapping-rate bands (share of comments the taxonomy could classify).
SEVERE_MISMATCH_BELOW = 0.10
REPLACE_BELOW = 0.30
EXTEND_BELOW = 0.70
#: A category column with more distinct values than this is not a usable taxonomy seed.
MAX_SEEDED_FEATURES = 30


class CooldownActive(Conflict):
    code = "cooldown_active"
    default_message = "The features were re-discovered recently; wait for the cooldown or force it"


class Regeneration(enum.StrEnum):
    """What an analysis should do with the taxonomy after classifying."""

    KEEP = "keep"
    EXTEND = "extend"  # discover again and append the new features (``discover_taxonomy(extend=True)``)
    REPLACE = "replace"  # discover again and replace (``discover_taxonomy``)


@dataclasses.dataclass(frozen=True)
class ProductFeature:
    """One feature the analysis classifies comments into. ``name`` is the display name, exactly as
    discovered or typed; ``key`` is stable across renames."""

    key: str
    name: str
    description: str
    keywords: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class TaxonomyInfo:
    """A taxonomy version as other slices see it."""

    id: uuid.UUID
    project_id: uuid.UUID
    version: int
    source: str
    method: str | None
    domain: str | None
    features: tuple[ProductFeature, ...]
    dataset_id: uuid.UUID | None
    last_regenerated_at: datetime | None
    analyses_since_regeneration: int
    created_by_id: uuid.UUID | None
    created_at: datetime


# --- Keys and conversions ------------------------------------------------------------------------


def feature_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "feature"


def _info(row: FeatureTaxonomy) -> TaxonomyInfo:
    return TaxonomyInfo(
        id=row.id,
        project_id=row.project_id,
        version=row.version,
        source=row.source,
        method=row.method,
        domain=row.domain,
        features=tuple(
            ProductFeature(
                key=f["key"], name=f["name"], description=f.get("description", ""), keywords=tuple(f.get("keywords", []))
            )
            for f in row.features
        ),
        dataset_id=row.dataset_id,
        last_regenerated_at=row.last_regenerated_at,
        analyses_since_regeneration=row.analyses_since_regeneration,
        created_by_id=row.created_by_id,
        created_at=row.created_at,
    )


def _out(row: FeatureTaxonomy) -> TaxonomyOut:
    return TaxonomyOut(
        id=row.id,
        project_id=row.project_id,
        version=row.version,
        is_active=row.is_active,
        source=row.source,
        method=row.method,
        domain=row.domain,
        features=row.features,
        dataset_id=row.dataset_id,
        last_regenerated_at=row.last_regenerated_at,
        analyses_since_regeneration=row.analyses_since_regeneration,
        cooldown_active=row.is_active and is_cooldown_active(_info(row)),
        created_by_id=row.created_by_id,
        created_at=row.created_at,
    )


def _feature_dicts(drafts: list[FeatureDraft], *, taken: set[str] | None = None) -> list[dict]:
    """Discovered features with keys unique among themselves and ``taken`` ("Log in" and "Log-in"
    both slug to ``log_in``)."""
    used: set[str] = set(taken or ())
    out = []
    for draft in drafts:
        base = key = feature_key(draft.name)
        n = 2
        while key in used:
            key, n = f"{base}_{n}", n + 1
        used.add(key)
        out.append({"key": key, "name": draft.name, "description": draft.description, "keywords": list(draft.keywords)})
    return out


def _as_uuid(value: uuid.UUID | str | None) -> uuid.UUID | None:
    return None if value is None else value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


# --- Cooldown and the regeneration decision ------------------------------------------------------


def is_cooldown_active(taxonomy: TaxonomyInfo, *, now: datetime | None = None) -> bool:
    """True while a replacement of ``taxonomy`` would be too soon after the last one: fewer than
    ``COOLDOWN_HOURS`` hours or fewer than ``COOLDOWN_ANALYSES`` analyses since it."""
    if taxonomy.last_regenerated_at is None:
        return False
    elapsed = (now or utcnow()) - taxonomy.last_regenerated_at
    return elapsed < timedelta(hours=COOLDOWN_HOURS) or taxonomy.analyses_since_regeneration < COOLDOWN_ANALYSES


def should_regenerate(
    taxonomy: TaxonomyInfo | None, mapping_rate: float | None, *, force: bool = False, now: datetime | None = None
) -> Regeneration:
    """What to do after an analysis classified ``mapping_rate`` (0-1) of its comments.

    - 70% or more mapped: keep.
    - 30-70%: extend with newly discovered features.
    - 10-30% (domain drift): replace, or extend while the cooldown is active.
    - under 10% (catastrophic mismatch): replace, whatever the cooldown.
    ``force`` always replaces; no taxonomy at all means discover one.
    """
    if force or taxonomy is None:
        return Regeneration.REPLACE
    if mapping_rate is None or mapping_rate >= EXTEND_BELOW:
        return Regeneration.KEEP
    if mapping_rate < SEVERE_MISMATCH_BELOW:
        return Regeneration.REPLACE
    if mapping_rate >= REPLACE_BELOW:
        return Regeneration.EXTEND
    return Regeneration.EXTEND if is_cooldown_active(taxonomy, now=now) else Regeneration.REPLACE


# --- Reading and writing versions (no commit: callers commit) ------------------------------------


def get_active_taxonomy(session: Session, project_id: uuid.UUID) -> TaxonomyInfo | None:
    row = repo.get_active(session, project_id)
    return _info(row) if row else None


def get_taxonomy(session: Session, taxonomy_id: uuid.UUID) -> TaxonomyInfo | None:
    """Any version by id, active or not (an analysis keeps using the version it started with)."""
    row = repo.get(session, taxonomy_id)
    return _info(row) if row else None


def record_analysis(session: Session, taxonomy_id: uuid.UUID) -> TaxonomyInfo:
    """Count one analysis that used this taxonomy towards the cooldown. Does not commit."""
    row = repo.increment_analyses(session, taxonomy_id)
    if row is None:
        raise NotFound("Feature taxonomy not found")
    return _info(row)


def _save_version(
    session: Session,
    project_id: uuid.UUID,
    *,
    features: list[dict],
    source: str,
    method: str | None,
    domain: str | None,
    dataset_id: uuid.UUID | None,
    created_by_id: uuid.UUID | None,
    regenerated: bool,
    activate: bool = True,
) -> FeatureTaxonomy:
    """Add the next version and make it the active one. A regeneration starts a new cooldown;
    anything else carries the previous version's cooldown bookkeeping over."""
    repo.lock_project(session, project_id)
    previous = repo.get_active(session, project_id)
    if regenerated:
        last_regenerated_at, analyses = utcnow(), 0
    elif previous is not None:
        last_regenerated_at, analyses = previous.last_regenerated_at, previous.analyses_since_regeneration
    else:
        last_regenerated_at, analyses = None, 0
    version = repo.latest_version(session, project_id) + 1
    if activate:
        repo.deactivate_all(session, project_id)
    row = FeatureTaxonomy(
        project_id=project_id,
        version=version,
        is_active=activate,
        source=source,
        method=method,
        domain=domain,
        features=features,
        dataset_id=dataset_id,
        last_regenerated_at=last_regenerated_at,
        analyses_since_regeneration=analyses,
        created_by_id=created_by_id,
    )
    repo.add(session, row)
    logger.info(
        "Saved feature taxonomy version",
        extra={"project_id": str(project_id), "version": version, "source": source, "feature_count": len(features)},
    )
    return row


def extend_analysis_taxonomy(session: Session, pinned: TaxonomyInfo, additions: list[ProductFeature],
                             dataset_id: uuid.UUID, user_id: uuid.UUID | None) -> TaxonomyInfo:
    """Preserve pinned keys. A concurrent project edit keeps its active version."""
    if not additions:
        return pinned
    repo.lock_project(session, pinned.project_id)
    current = repo.get_active(session, pinned.project_id)
    row = _save_version(session, pinned.project_id,
                        features=[dataclasses.asdict(f) for f in (*pinned.features, *additions)],
                        source="extended", method=pinned.method, domain=pinned.domain, dataset_id=dataset_id,
                        created_by_id=user_id, regenerated=False, activate=current is not None and current.id == pinned.id)
    return _info(row)


def discover_taxonomy(
    session: Session,
    project_id: uuid.UUID,
    dataset_id: uuid.UUID,
    *,
    context: UsageContext,
    extend: bool = False,
) -> TaxonomyInfo:
    """Discover the features in a dataset and save them as the project's new active version.

    Without a taxonomy yet, an upload's category column (2+ distinct labels, at most
    ``MAX_SEEDED_FEATURES``) is used as is, with no model call. Otherwise the model discovers
    them (``DISCOVERY_METHOD``). ``extend`` appends the newly found features to the active
    version instead of replacing it; replacing an existing taxonomy starts a cooldown.
    Model calls are billed to ``context`` (as ``taxonomy_discovery``); ``context.user_id`` is
    recorded as the creator. Does not commit. Raises ``NotFound`` for a dataset outside the
    project, ``DiscoveryFailed`` (502) when the model finds nothing usable, ``LlmError``.
    """
    dataset = get_dataset(session, dataset_id, project_id=project_id)
    active = repo.get_active(session, project_id)
    created_by_id = _as_uuid(context.user_id)

    texts: list[str] = []
    seeds: dict[str, str] = {}
    for item in iter_items(session, dataset.id):
        texts.append(item.text)
        if dataset.category_key:
            label = " ".join(str(item.attributes.get(dataset.category_key) or "").split())
            if label:
                seeds.setdefault(label.lower(), label)

    if active is None and 2 <= len(seeds) <= MAX_SEEDED_FEATURES:
        row = _save_version(
            session, project_id,
            features=_feature_dicts([FeatureDraft(name=label) for label in seeds.values()]),
            source="seeded", method=None, domain=None, dataset_id=dataset.id,
            created_by_id=created_by_id, regenerated=False,
        )
        return _info(row)

    result = discover_features(texts, context=dataclasses.replace(context, task_type=TASK_TYPE))
    if extend and active is not None:
        known = {f["key"] for f in active.features} | {f["name"].lower() for f in active.features}
        added = [d for d in result.features if feature_key(d.name) not in known and d.name.lower() not in known]
        features = [dict(f) for f in active.features] + _feature_dicts(added, taken={f["key"] for f in active.features})
        row = _save_version(
            session, project_id, features=features, source="extended", method=result.method,
            domain=active.domain or result.domain, dataset_id=dataset.id,
            created_by_id=created_by_id, regenerated=False,
        )
    else:
        row = _save_version(
            session, project_id, features=_feature_dicts(result.features), source="discovered",
            method=result.method, domain=result.domain, dataset_id=dataset.id,
            created_by_id=created_by_id, regenerated=active is not None,
        )
    return _info(row)


# --- HTTP-facing operations ----------------------------------------------------------------------


def get_active_out(session: Session, ctx: ProjectContext) -> TaxonomyOut:
    row = repo.get_active(session, ctx.id)
    if row is None:
        raise NotFound("This project has no features yet: discover them from a dataset or add them")
    return _out(row)


def list_versions(session: Session, ctx: ProjectContext, *, limit: int, offset: int) -> dict:
    rows, total = repo.list_versions(session, ctx.id, limit=limit, offset=offset)
    return {"items": [_out(r) for r in rows], "total": total, "limit": limit, "offset": offset}


def edit_taxonomy(session: Session, ctx: ProjectContext, body: TaxonomyIn) -> TaxonomyOut:
    """Save the user's features (names, descriptions, keywords) as the new active version."""
    active = repo.get_active(session, ctx.id)
    limit = max(50, len(active.features) if active else 0)
    if len(body.features) > limit:
        raise ValidationFailed(f"At most {limit} features are allowed for this project")
    features: list[dict] = []
    names: set[str] = set()
    keys: set[str] = set()
    for f in body.features:
        key = f.key or feature_key(f.name)
        if f.name.lower() in names:
            raise ValidationFailed(f"Feature '{f.name}' is listed twice", details={"name": f.name})
        if key in keys:
            raise ValidationFailed(f"Two features have the key '{key}'; rename one of them", details={"key": key})
        names.add(f.name.lower())
        keys.add(key)
        features.append({"key": key, "name": f.name, "description": f.description, "keywords": list(clean_keywords(f.keywords))})

    if body.domain is not None:
        domain = body.domain or None
    else:
        domain = active.domain if active else None
    row = _save_version(
        session, ctx.id, features=features, source="edited", method=None, domain=domain,
        dataset_id=None, created_by_id=ctx.user.id, regenerated=False,
    )
    session.commit()
    return _out(row)


def _discovery_out(row: TaxonomyDiscovery) -> DiscoveryOut:
    return DiscoveryOut.model_validate(row)


def request_discovery(session: Session, ctx: ProjectContext, body: DiscoveryIn) -> DiscoveryOut:
    """Queue a discovery of the features in a dataset (``product_features.discover``)."""
    get_dataset(session, body.dataset_id, project_id=ctx.id)
    active = repo.get_active(session, ctx.id)
    if active is not None and not body.force:
        info = _info(active)
        if is_cooldown_active(info):
            raise CooldownActive(
                details={
                    "lastRegeneratedAt": info.last_regenerated_at.isoformat(),
                    "availableAfter": (info.last_regenerated_at + timedelta(hours=COOLDOWN_HOURS)).isoformat(),
                    "analysesNeeded": max(0, COOLDOWN_ANALYSES - info.analyses_since_regeneration),
                }
            )
    check_quota(session, ctx.workspace_id, QuotaKind.LLM_TOKENS)

    discovery = TaxonomyDiscovery(
        project_id=ctx.id, dataset_id=body.dataset_id, force=body.force, status="queued", requested_by_id=ctx.user.id
    )
    repo.add(session, discovery)
    session.commit()
    enqueue(DISCOVER_JOB, {"discovery_id": str(discovery.id)})
    session.refresh(discovery)
    return _discovery_out(discovery)


def get_discovery(session: Session, ctx: ProjectContext, discovery_id: uuid.UUID) -> DiscoveryOut:
    row = repo.get_discovery(session, discovery_id)
    if row is None or row.project_id != ctx.id:
        raise NotFound("Discovery not found")
    return _discovery_out(row)


def run_discovery(session: Session, discovery_id: uuid.UUID) -> str | None:
    """The job: run a queued discovery and record the outcome. Finished ones are left alone.
    Returns the final status (None for an unknown discovery)."""
    row = repo.get_discovery(session, discovery_id, for_update=True)
    if row is None or row.status in ("succeeded", "failed"):
        return row.status if row else None
    row.status = "running"
    session.commit()

    project = get_project(session, row.project_id)
    try:
        if project is None or row.dataset_id is None:
            raise NotFound("The project or dataset no longer exists")
        context = UsageContext(
            task_type=TASK_TYPE, workspace_id=project.workspace_id, project_id=project.id, user_id=row.requested_by_id
        )
        taxonomy = discover_taxonomy(session, project.id, row.dataset_id, context=context)
    except Exception as exc:
        session.rollback()
        row = repo.get_discovery(session, discovery_id)
        row.status = "failed"
        row.error = (exc.message if isinstance(exc, AppError) else "Unexpected error while discovering features")[:2000]
        row.finished_at = utcnow()
        session.commit()
        if not isinstance(exc, AppError):
            raise
        logger.warning("Feature discovery failed: %s", row.error, extra={"discovery_id": str(discovery_id)})
        return row.status
    row.status = "succeeded"
    row.taxonomy_id = taxonomy.id
    row.finished_at = utcnow()
    session.commit()
    return row.status
