"""Cluster-based discovery (``DISCOVERY_METHOD=cluster``): embed every comment, reduce (UMAP),
cluster (HDBSCAN), name each cluster, then merge the names. UMAP and HDBSCAN run for real on
embeddings the fake Azure endpoint derives from each comment's topic."""

from __future__ import annotations

import random

import pytest

from app.core.config import get_settings

TOPICS = {
    "checkout": [
        "The checkout page froze when I tried to pay with my card",
        "Paying at checkout failed twice before the order went through",
        "Checkout keeps asking for my billing address again",
        "The pay button at checkout does nothing on my phone",
    ],
    "delivery": [
        "My delivery arrived an hour late and the food was cold",
        "The delivery driver could not find my building again",
        "Delivery tracking showed the wrong location the whole time",
        "Late delivery for the third week in a row now",
    ],
    "login": [
        "I cannot log in since the password reset email never arrives",
        "Login fails with an unknown error on the website",
        "Two factor login codes expire before I can type them",
        "The app logs me out every few minutes and I must log in again",
    ],
}
NAMES = {"checkout": "Checkout", "delivery": "Delivery Tracking", "login": "Login"}
AXES = {"checkout": 0, "delivery": 1, "login": 2}


def _topic(text: str) -> str | None:
    lowered = text.lower()
    return next((t for t in TOPICS if t[:5] in lowered or (t == "login" and "log in" in lowered)), None)


def _embed(text: str) -> list[float]:
    """A tight cloud per topic along its own axis; deterministic per text."""
    rng = random.Random(text)
    vector = [rng.gauss(0, 0.02) for _ in range(32)]
    vector[AXES[_topic(text)]] += 10.0
    return vector


def _chat(system: str, user: str) -> dict:
    lines = [line[2:] for line in user.splitlines() if line.startswith("- ")]
    if "label a cluster" in system:
        topics = {_topic(line) for line in lines}
        topic = topics.pop() if len(topics) == 1 else "mixed"
        name = NAMES.get(topic, "Mixed Bag")
        return {"name": name, "description": f"comments about {topic}", "keywords": [topic]}
    if "did not fit the main themes" in system:
        return {"aspects": []}
    if "finalize" in system:
        names = [line.split(":")[0] for line in lines]
        return {"identified_domain": "online ordering", "aspects": names + ["Overall Experience"]}
    if "recurring" in system:
        return {"identified_domain": "online ordering", "aspects": [
            {"name": "Checkout", "description": "paying", "keywords": ["pay"]},
            {"name": "Login", "description": "signing in", "keywords": ["password"]},
        ]}
    raise AssertionError(f"Unexpected prompt: {system[:80]}")


@pytest.fixture
def cluster_azure(routed_azure, monkeypatch):
    monkeypatch.setattr(get_settings(), "discovery_method", "cluster")
    routed_azure.embed_fn = _embed
    routed_azure.chat_fn = _chat
    return routed_azure


def _comments(per_topic: int) -> list[str]:
    out = []
    for i in range(per_topic):
        for texts in TOPICS.values():
            out.append(f"{texts[i % len(texts)]} (ticket {i})")
    return out


@pytest.mark.slow
def test_cluster_discovery_groups_similar_comments_into_features(setup, cluster_azure, usage_records):
    comments = _comments(20)  # 60 comments, 3 topics, interleaved
    dataset_id = setup.paste(comments)

    discovery = setup.discover(dataset_id).json()

    assert discovery["status"] == "succeeded", discovery
    taxonomy = setup.active().json()
    assert taxonomy["method"] == "cluster"
    assert taxonomy["domain"] == "online ordering"
    assert sorted(f["name"] for f in taxonomy["features"]) == ["Checkout", "Delivery Tracking", "Login"]
    checkout = next(f for f in taxonomy["features"] if f["name"] == "Checkout")
    assert checkout["description"] == "comments about checkout"
    assert checkout["keywords"] == ["checkout"]

    # Every comment was embedded, and every cluster the model named held one topic only.
    assert sorted(cluster_azure.embedded) == sorted(comments)
    label_calls = [user for system, user in cluster_azure.chats if "label a cluster" in system]
    assert len(label_calls) == 3
    for user in label_calls:
        topics = {_topic(line) for line in user.splitlines() if line.startswith("- ")}
        assert len(topics) == 1
    assert {r.operation for r in usage_records} == {"embedding", "chat"}
    assert {r.task_type for r in usage_records} == {"taxonomy_discovery"}


def test_a_small_dataset_skips_clustering_and_induces_directly(setup, cluster_azure):
    dataset_id = setup.paste(_comments(3))  # 9 comments: below DISCOVERY_MIN_FOR_CLUSTER

    assert setup.discover(dataset_id).json()["status"] == "succeeded"

    taxonomy = setup.active().json()
    assert taxonomy["method"] == "direct"
    assert [f["name"] for f in taxonomy["features"]] == ["Checkout", "Login"]
    assert cluster_azure.embedded == []
