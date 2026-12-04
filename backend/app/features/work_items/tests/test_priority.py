"""Priority of generated work items: reach x severity, scored per item, rationed across the generation."""

from __future__ import annotations

import random
from collections import Counter

from app.features.work_items.generation.priority import ItemScore, PriorityPolicy, prioritize, score_item
from app.features.work_items.tests.priority_batches import APP_REVIEWS, SUPPORT_TICKETS, evidence

_RANK = ["low", "medium", "high", "critical"]


def _score(item_type: str, severity: str, category: str, n: int, n_paid: int = 0, n_low: int = 0, *, total: int = 1000) -> ItemScore:
    return score_item(severity, category, item_type, evidence(n, n_paid, n_low), customers=n, total_comments=total)


def _run(rows, *, total: int = 1000, policy: PriorityPolicy | None = None) -> tuple[list[ItemScore], list[str], list]:
    scores = [_score(*row, total=total) for row in rows]
    results = prioritize(scores, policy)
    return scores, [p for p, _ in results], [b for _, b in results]


def _assert_monotonic(scores: list[ItemScore], priorities: list[str]) -> None:
    """Within one type, severity and category, an item with at least the customers and the score
    of another never gets a lower priority."""
    for a, pa in zip(scores, priorities):
        for b, pb in zip(scores, priorities):
            same = (a.item_type, a.severity, a.category) == (b.item_type, b.severity, b.category)
            if same and a.customers >= b.customers and a.score >= b.score:
                assert _RANK.index(pa) >= _RANK.index(pb), (a, pa, b, pb)


def test_a_small_critical_severity_item_is_not_critical_and_a_large_issue_outranks_it():
    # The staging complaint: a 4-comment "critical" item was Critical while a 100-comment issue ranked lower.
    scores, priorities, breakdowns = _run([
        ("bug", "critical", "data_integrity", 4, 0, 3),
        ("improvement", "moderate", "support", 100, 0, 60),
        ("bug", "moderate", "ux", 2),
    ])

    assert priorities[0] != "critical"
    assert "Critical needs at least 10 customers" in breakdowns[0].explanation
    assert scores[1].score > scores[0].score  # listed first: same or higher priority, higher impact
    assert _RANK.index(priorities[1]) >= _RANK.index(priorities[0])


def test_critical_needs_reach_relative_to_the_run_and_an_absolute_floor():
    policy = PriorityPolicy()
    assert policy.critical_min(969) == 10 and policy.high_min(969) == 4  # 1% and 0.4% of the comments
    assert policy.critical_min(30) == 8 and policy.high_min(30) == 3  # small uploads: the absolute floors

    _, priorities, breakdowns = _run([("bug", "major", "reliability", 12), ("bug", "major", "reliability", 9)], total=969)
    assert priorities == ["critical", "high"]
    assert "12 customers cited this (1.2% of the 969 feedback comments" in breakdowns[0].explanation
    assert "High, not critical: Critical needs at least 10 customers" in breakdowns[1].explanation


def test_one_report_is_never_high_unless_it_is_a_safety_issue_with_several():
    _, priorities, breakdowns = _run([
        ("bug", "critical", "money_movement", 1),
        ("bug", "critical", "money_movement", 2),
        ("bug", "moderate", "ux", 1),
        ("bug", "major", "reliability", 1),
        ("bug", "minor", "ux", 40),
    ])

    assert priorities == ["medium", "high", "low", "medium", "medium"]
    assert breakdowns[1].floors_caps_applied == ["S1", "M1", "E1"]
    assert "is at least high" in breakdowns[1].explanation
    assert "Medium: a single report, but of critical harm" in breakdowns[0].explanation


def test_critical_is_at_most_a_tenth_of_the_drafts():
    rows = [("bug", "major", "reliability", n) for n in range(40, 10, -1)]  # 30 drafts, all past the reach bar
    _, priorities, breakdowns = _run(rows)

    assert priorities[:3] == ["critical"] * 3 and "critical" not in priorities[3:]
    assert "went to higher-impact items" in breakdowns[3].explanation


def test_high_is_rationed_and_items_past_it_are_medium():
    rows = [("bug", "moderate", "reliability", n) for n in (40, 30, 20, 15, 12, 10, 8, 6)]
    _, priorities, breakdowns = _run(rows)

    # 8 drafts: critical + high at most max(3, 30%) = 3; moderate severity is never Critical.
    assert priorities == ["high", "high", "high", "medium", "medium", "medium", "medium", "medium"]
    assert breakdowns[3].floors_caps_applied == ["H1", "R2"]
    assert "High is limited to the top 3 items" in breakdowns[3].explanation


def test_praise_is_low_and_a_feature_request_at_most_high_however_much_evidence():
    _, priorities, breakdowns = _run([
        ("strength", "major", "ux", 150, 150, 0),
        ("feature_request", "critical", "billing", 150, 150, 0),
        ("bug", "major", "reliability", 2),
    ])

    assert priorities == ["low", "high", "medium"]
    assert breakdowns[0].floors_caps_applied[-1] == "C2"
    assert "Critical is only for bugs and improvements" in breakdowns[1].explanation


def test_equal_scores_share_a_rationed_slot():
    rows = [("bug", "major", "reliability", 20, 0, 8)] * 2 + [("bug", "moderate", "ux", 2)] * 6
    _, priorities, _ = _run(rows)

    assert priorities[:2] == ["critical", "critical"]


def test_priority_is_monotonic_in_reach_and_critical_stays_rare():
    rng = random.Random(7)
    types = ["bug", "improvement", "feature_request", "strength"]
    severities = ["critical", "major", "moderate", "minor"]
    categories = ["crash", "billing", "ux", "reliability", "feature_gap"]
    for _ in range(200):
        rows = []
        for _ in range(rng.randint(1, 40)):
            n = rng.choice([1, 1, 2, 3, 5, 8, 20, 60, 150])
            rows.append((rng.choice(types), rng.choice(severities), rng.choice(categories), n, rng.randint(0, n), rng.randint(0, n)))
        scores, priorities, _ = _run(rows)
        _assert_monotonic(scores, priorities)
        ties = max(Counter(s.score for s in scores).values())
        assert priorities.count("critical") <= max(1, len(rows) // 10) + ties - 1
        for score, priority in zip(scores, priorities):
            if priority == "critical":
                assert score.customers >= 10


def test_real_style_batches_put_the_most_reported_issues_first():
    for batch in (APP_REVIEWS, SUPPORT_TICKETS):
        scores, priorities, _ = _run(batch)
        assert priorities.count("critical") <= max(1, len(batch) // 10)
        order = sorted(range(len(batch)), key=lambda i: (-_RANK.index(priorities[i]), -scores[i].score))
        top = [scores[i].customers for i in order[:3]]
        # The head of the list is what many customers report, the most reported defect included.
        assert min(top) >= 10, top
        most = max(range(len(batch)), key=lambda i: (scores[i].item_type in ("bug", "improvement"), scores[i].customers))
        assert most in order[:3]
        _assert_monotonic(scores, priorities)


def test_the_breakdown_shows_reach_and_the_arithmetic():
    _, _, breakdowns = _run([("bug", "critical", "crash", 3, 1, 0), ("bug", "major", "ux", 1)], total=200)
    first = breakdowns[0]

    # 4 x 3 customers x (1 + 0.5/3) x 1.25 = 17.5
    assert first.severity_weight == 4 and first.score == 17.5
    assert first.customer_count == 3 and first.total_comments == 200 and first.reach == 0.015
    assert first.explanation.startswith(
        "3 customers cited this (1.5% of the 200 feedback comments in this generation). "
        "Impact: critical severity (weight 4) x 3 customers x segment multiplier 1.17 "
        "(paid share 33%, low-rating share 0%) x safety boost 1.25 (critical crash) = score 17.5."
    )
    assert first.explanation.endswith("-> high priority (S1, H1 applied).")
    assert "1 customer cited this" in breakdowns[1].explanation
