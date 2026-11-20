"""Project overview: read models across projects. For the projects list, per project the newest
finished analysis run's sentiment and comment count and the open work items, for a page of
projects in one request; for the navbar's analyses menu, the workspace's running and recently
ended analysis runs. It owns no tables; it reads through the analysis, work_items and projects exports.

No public interface for other slices.
"""
