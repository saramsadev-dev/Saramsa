from __future__ import annotations

import uuid

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.features.product_features.models import FeatureTaxonomy, TaxonomyDiscovery


def add(session: Session, obj) -> None:
    session.add(obj)
    session.flush()


def lock_project(session: Session, project_id: uuid.UUID) -> None:
    """Serialise version writes for one project until the transaction ends."""
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"feature_taxonomies:{project_id}"})


def get_active(session: Session, project_id: uuid.UUID) -> FeatureTaxonomy | None:
    return session.scalars(
        select(FeatureTaxonomy).where(FeatureTaxonomy.project_id == project_id, FeatureTaxonomy.is_active.is_(True))
    ).first()


def get(session: Session, taxonomy_id: uuid.UUID) -> FeatureTaxonomy | None:
    return session.get(FeatureTaxonomy, taxonomy_id)


def latest_version(session: Session, project_id: uuid.UUID) -> int:
    return session.scalar(
        select(func.coalesce(func.max(FeatureTaxonomy.version), 0)).where(FeatureTaxonomy.project_id == project_id)
    )


def deactivate_all(session: Session, project_id: uuid.UUID) -> None:
    session.execute(
        update(FeatureTaxonomy)
        .where(FeatureTaxonomy.project_id == project_id, FeatureTaxonomy.is_active.is_(True))
        .values(is_active=False)
    )


def list_versions(session: Session, project_id: uuid.UUID, *, limit: int, offset: int) -> tuple[list[FeatureTaxonomy], int]:
    where = FeatureTaxonomy.project_id == project_id
    total = session.scalar(select(func.count()).select_from(FeatureTaxonomy).where(where))
    rows = session.scalars(
        select(FeatureTaxonomy).where(where).order_by(FeatureTaxonomy.version.desc()).limit(limit).offset(offset)
    )
    return list(rows), total


def increment_analyses(session: Session, taxonomy_id: uuid.UUID) -> FeatureTaxonomy | None:
    """Add one to the cooldown counter in a single statement (safe under concurrent analyses)."""
    session.execute(
        update(FeatureTaxonomy)
        .where(FeatureTaxonomy.id == taxonomy_id)
        .values(analyses_since_regeneration=FeatureTaxonomy.analyses_since_regeneration + 1)
        .execution_options(synchronize_session=False)
    )
    taxonomy = session.get(FeatureTaxonomy, taxonomy_id)
    if taxonomy is not None:
        session.refresh(taxonomy)
    return taxonomy


def get_discovery(session: Session, discovery_id: uuid.UUID, *, for_update: bool = False) -> TaxonomyDiscovery | None:
    query = select(TaxonomyDiscovery).where(TaxonomyDiscovery.id == discovery_id)
    if for_update:
        query = query.with_for_update()
    return session.scalars(query).first()
