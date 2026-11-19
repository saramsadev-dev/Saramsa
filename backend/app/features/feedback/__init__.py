"""Feedback: getting customer feedback into a project as datasets of feedback items, from file
uploads, pasted feedback and Slack channels (feedback sources), plus each project's import schedule.

Public interface for other slices (the analysis slice reads feedback only through these):

- ``get_dataset(session, dataset_id, *, project_id) -> DatasetInfo``: ``id``, ``project_id``,
  ``name``, ``kind`` (``upload`` / ``manual`` / ``source``), ``source_id``, ``item_count``,
  ``created_at``, ``category_key`` (the ``attributes`` key of an upload's feature/category column,
  or None). ``NotFound`` (404) unless the dataset belongs to ``project_id``.
- ``iter_items(session, dataset_id, *, batch_size=1000) -> Iterator[FeedbackItemInfo]``: every item
  in dataset order (``id``, ``text``, ``author``, ``posted_at``, ``attributes``, ``external_id``).
  ``attributes`` carries the context columns of an upload (plan, platform, rating...) by
  lower_snake key; compose them into the prompt as needed. Text is already PII-masked when
  masking is enabled.
- ``count_items(session, dataset_id) -> int``.
- ``get_items(session, item_ids) -> dict[uuid, FeedbackItemInfo]``: the items that still exist, by id
  (one query; for showing a page of analysed comments).
"""

from app.features.feedback.service import (
    DatasetInfo,
    FeedbackItemInfo,
    count_items,
    get_dataset,
    get_items,
    iter_items,
)

__all__ = ["DatasetInfo", "FeedbackItemInfo", "count_items", "get_dataset", "get_items", "iter_items"]
