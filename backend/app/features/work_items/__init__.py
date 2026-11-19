"""Work items: actionable items generated from a finished analysis run (grouped in user stories),
reviewed (approve / dismiss / snooze / merge) and pushed to the project's linked tracker.

Public interface for other slices:

- ``count_open_work_items(session, project_ids) -> dict[project_id, int]``: work items per project
  that are not dismissed or merged into another, in one query. No access check: callers filter
  the project ids first.
"""

from app.features.work_items.service import count_open_work_items

__all__ = ["count_open_work_items"]
