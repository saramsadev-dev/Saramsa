"""Product features: the areas of the product a project's feedback is classified into (the UI's
"features"; legacy called them the taxonomy or aspects), kept as a versioned feature taxonomy
per project.

Public interface for other slices (the analysis slice):

- ``get_active_taxonomy(session, project_id) -> TaxonomyInfo | None``: the active version.
  ``TaxonomyInfo``: ``id``, ``project_id``, ``version``, ``source`` (``discovered`` / ``seeded`` /
  ``extended`` / ``edited``), ``method``, ``domain``, ``features: tuple[ProductFeature, ...]``,
  ``dataset_id``, ``last_regenerated_at``, ``analyses_since_regeneration``, ``created_by_id``,
  ``created_at``. ``ProductFeature``: ``key`` (stable id to store per comment), ``name`` (display
  name, exactly as discovered or typed: use it in prompts and on screen as is), ``description``
  (one-line scope to show the classifier), ``keywords`` (customer words for it).
- ``get_taxonomy(session, taxonomy_id) -> TaxonomyInfo | None``: any version, active or not.
- ``discover_taxonomy(session, project_id, dataset_id, *, context, extend=False) -> TaxonomyInfo``:
  discover the features in a dataset (read through ``feedback.iter_items``) and save them as the
  new active version; ``extend=True`` appends new ones instead of replacing. Does not commit.
  Raises ``DiscoveryFailed`` (502) when the model finds nothing usable.
- ``should_regenerate(taxonomy, mapping_rate, *, force=False, now=None) -> Regeneration``
  (``KEEP`` / ``EXTEND`` / ``REPLACE``) after classifying; ``is_cooldown_active(taxonomy, *, now=None)``.
- ``record_analysis(session, taxonomy_id) -> TaxonomyInfo``: count one analysis that used the
  taxonomy towards the re-discovery cooldown. Does not commit.
"""

from app.features.product_features.discovery import DiscoveryFailed
from app.features.product_features.service import (
    COOLDOWN_ANALYSES,
    COOLDOWN_HOURS,
    ProductFeature,
    Regeneration,
    TaxonomyInfo,
    discover_taxonomy,
    extend_analysis_taxonomy,
    feature_key,
    get_active_taxonomy,
    get_taxonomy,
    is_cooldown_active,
    record_analysis,
    should_regenerate,
)

__all__ = [
    "COOLDOWN_ANALYSES",
    "COOLDOWN_HOURS",
    "DiscoveryFailed",
    "ProductFeature",
    "Regeneration",
    "TaxonomyInfo",
    "discover_taxonomy",
    "extend_analysis_taxonomy",
    "feature_key",
    "get_active_taxonomy",
    "get_taxonomy",
    "is_cooldown_active",
    "record_analysis",
    "should_regenerate",
]
