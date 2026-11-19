"""Adapters to external systems (LLM, email, observability).

Never imports from ``app.features``: features depend on infrastructure, not the
other way round. Infrastructure that needs to tell a feature something (e.g.
LLM usage for billing) exposes a listener hook the feature registers with.
"""
