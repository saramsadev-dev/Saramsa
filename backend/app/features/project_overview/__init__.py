"""Project overview: a read model for the projects list. Per project, the newest finished
analysis run's sentiment and comment count and the open work items, for a page of projects in
one request. It owns no tables; it reads through the analysis, work_items and projects exports.

No public interface for other slices.
"""
