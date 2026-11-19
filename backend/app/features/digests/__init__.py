"""Digests: a weekly email per user and workspace summarising the analyses that finished in the
projects the user can see. Users opt in per workspace; the ``digests.send_due`` job (Mondays
09:00 UTC) sends the due ones. Content is read from the analysis slice's exports.

No public interface for other slices.
"""
