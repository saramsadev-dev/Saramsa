"""Insights: the findings each analysis run narrates, as a reviewable list (approve / ignore, by
hand or by the project's auto-review rules), the breakdown of a run by a context attribute, and
trends of sentiment and features across runs.

Everything is computed from finished runs through the analysis slice's exports; only what users
decide is stored (``insight_reviews``, ``insight_rules``). No public interface for other slices yet.
"""
