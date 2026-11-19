"""Migrations hold a session-level advisory lock, which needs a direct connection:
Neon's pooler (PgBouncer, transaction mode) hands each transaction to any server
connection, so lock and unlock could land on different sessions."""

from app.core.db import direct_database_url


def test_neon_pooled_host_becomes_the_direct_endpoint_keeping_the_query():
    pooled = (
        "postgresql://owner:pw@ep-young-sound-az2wybph-pooler.c-3.ap-southeast-1.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )
    assert direct_database_url(pooled) == (
        "postgresql://owner:pw@ep-young-sound-az2wybph.c-3.ap-southeast-1.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )


def test_urls_without_a_pooler_host_are_left_unchanged():
    for url in (
        "postgresql://saramsa:saramsa@localhost:5432/saramsa_test",
        "postgresql://owner:pw@ep-young-sound-az2wybph.c-3.ap-southeast-1.aws.neon.tech/neondb?sslmode=require",
        "postgresql://user:my-pooler-password@db.example.com/app",
    ):
        assert direct_database_url(url) == url
