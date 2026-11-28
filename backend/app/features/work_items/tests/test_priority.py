"""Priority of generated work items: scored per item, rationed across the whole generation."""

from __future__ import annotations

import random
from collections import Counter

from app.features.work_items.generation.priority import ItemScore, is_emergency, prioritize, score_item
from app.features.work_items.tests.priority_batches import APP_REVIEWS, SUPPORT_TICKETS, evidence

_RANK = ["low", "medium", "high", "critical"]


def _score(item_type: str, severity: str, category: str, n: int, n_paid: int = 0, n_low: int = 0) -> ItemScore:
    return score_item(severity, category, item_type, evidence(n, n_paid, n_low))


def _run(rows) -> tuple[list[ItemScore], list[str], list]:
    scores = [_score(*row) for row in rows]
    results = prioritize(scores)
    return scores, [p for p, _ in results], [b for _, b in results]


def _assert_never_inverted(scores: list[ItemScore], priorities: list[str]) -> None:
    """Within one type and severity, a higher score never gets a lower priority. (Across
    severities it may: Critical goes to critical-severity items before major ones.)"""
    for a, pa in zip(scores, priorities):
        for b, pb in zip(scores, priorities):
            if a.item_type == b.item_type and a.severity == b.severity and a.score > b.score:
                assert _RANK.index(pa) >= _RANK.index(pb), (a, pa, b, pb)


def test_a_large_app_review_run_keeps_critical_to_its_top_few_items():
    # Fixed thresholds made this run 15 critical / 2 high / 2 medium / 3 low.
    scores, priorities, _ = _run(APP_REVIEWS)

    assert Counter(priorities) == {"critical": 3, "high": 6, "medium": 10, "low": 3}
    by_score = sorted(zip(scores, priorities), key=lambda pair: pair[0].score, reverse=True)
    assert [p for _, p in by_score[:3]] == ["critical"] * 3
    # The three are the most-reported crash and data-loss bugs: the model's severity plus the safety boost.
    assert {(s.category, s.n_evidence) for s, _ in by_score[:3]} == {("crash", 84), ("crash", 72), ("data_integrity", 35)}
    _assert_never_inverted(scores, priorities)


def test_a_support_ticket_run_no_longer_inverts_a_floored_item_over_a_higher_scoring_one():
    # Fixed thresholds made this run 7 critical / 7 high / 11 medium.
    scores, priorities, _ = _run(SUPPORT_TICKETS)

    assert Counter(priorities) == {"critical": 3, "high": 7, "medium": 15}
    _assert_never_inverted(scores, priorities)
    # The reported pair: a 4-comment billing bug (critical via the F1 floor at 10.80) and a
    # 21-comment bug (high at 10.84). The safety rule is now a boost, so the billing bug is
    # ranked above the other on the same ordering, and both are high.
    billing, reliability = scores[3], scores[7]
    assert billing.score > reliability.score
    assert (priorities[3], priorities[7]) == ("high", "high")


def test_priority_never_inverts_score_within_a_type_and_severity():
    rng = random.Random(7)
    types = ["bug", "improvement", "feature_request", "strength"]
    severities = ["critical", "major", "moderate", "minor"]
    categories = ["crash", "billing", "ux", "reliability", "feature_gap"]
    for _ in range(200):
        rows = []
        for _ in range(rng.randint(1, 25)):
            n = rng.choice([1, 1, 2, 3, 5, 8, 20, 60, 150])
            rows.append((rng.choice(types), rng.choice(severities), rng.choice(categories), n, rng.randint(0, n), rng.randint(0, n)))
        scores, priorities, _ = _run(rows)
        _assert_never_inverted(scores, priorities)
        assert priorities.count("critical") <= max(1, round(len(rows) / 8)) + 3  # + ties, + one emergency
        # Every run with a genuine emergency has at least one Critical emergency.
        emergencies = [p for s, p in zip(scores, priorities) if is_emergency(s)]
        assert not emergencies or "critical" in emergencies


def test_a_small_run_with_one_genuine_emergency_still_gets_a_critical():
    rows = [
        ("bug", "critical", "money_movement", 1),
        ("improvement", "moderate", "ux", 4),
        ("bug", "moderate", "performance", 3),
        ("feature_request", "moderate", "feature_gap", 2),
    ]
    _, priorities, breakdowns = _run(rows)

    assert priorities == ["critical", "medium", "medium", "low"]
    assert breakdowns[0].floors_caps_applied == ["S1", "R1"]
    assert "Ranked 1 of 4" in breakdowns[0].explanation


def test_a_run_without_an_emergency_has_no_critical():
    # Major issues with a handful of comments each: high at most, however few items there are.
    _, priorities, breakdowns = _run([("bug", "major", "reliability", 3, 1, 1), ("bug", "major", "ux", 2)])

    assert priorities == ["high", "medium"]
    assert "Critical needs a score of at least 12" in breakdowns[0].explanation


def test_praise_is_low_and_a_feature_request_at_most_high_however_much_evidence():
    _, priorities, breakdowns = _run([
        ("strength", "major", "ux", 150, 150, 0),
        ("feature_request", "critical", "billing", 150, 150, 0),
        ("bug", "major", "reliability", 2),
    ])

    assert priorities == ["low", "high", "medium"]
    assert breakdowns[0].floors_caps_applied == ["C2"]
    assert "Critical is only for bugs and improvements" in breakdowns[1].explanation


def test_volume_never_lets_a_lesser_issue_deny_an_emergency_critical():
    # A moderate bug with 150 low-rated paid reports outscores a single-comment critical bug; the
    # critical-severity one still gets Critical, the moderate one is high.
    scores, priorities, breakdowns = _run([("bug", "moderate", "ux", 150, 150, 150), ("bug", "critical", "reliability", 1)])

    assert scores[0].score > scores[1].score >= 12
    assert priorities == ["high", "critical"]
    assert breakdowns[1].floors_caps_applied == ["R1"]
    assert "critical-severity ones first, then major ones, and this is one" in breakdowns[1].explanation


def test_critical_slots_go_to_critical_severity_before_major():
    # One slot (4 items): a heavily reported major bug outscores a single-comment critical one.
    scores, priorities, breakdowns = _run([
        ("bug", "major", "reliability", 100, 50, 50),
        ("bug", "critical", "ux", 1),
        ("bug", "moderate", "ux", 2),
        ("improvement", "minor", "ux", 2),
    ])

    assert scores[0].score > scores[1].score
    assert priorities[:2] == ["high", "critical"]
    assert "went to critical-severity items first, then to higher-scoring major ones" in breakdowns[0].explanation


def test_a_safety_emergency_gets_critical_even_past_the_slot_count():
    # One slot (4 items), taken by a higher-scoring critical-severity reliability bug; the single
    # billing emergency still gets Critical, as one extra.
    scores, priorities, breakdowns = _run([
        ("bug", "critical", "reliability", 20, 10, 0),
        ("bug", "critical", "billing", 1),
        ("bug", "critical", "performance", 1),
        ("bug", "moderate", "ux", 2),
    ])

    assert scores[0].score > scores[1].score > scores[2].score
    assert priorities == ["critical", "critical", "high", "low"]
    assert breakdowns[1].floors_caps_applied == ["S1", "E1"]
    assert "is an emergency and always gets Critical" in breakdowns[1].explanation
    # Only one extra: the slot count is exceeded by one emergency, not by every one.
    _, priorities, _ = _run([
        ("bug", "critical", "reliability", 20, 10, 0),
        ("bug", "critical", "billing", 1),
        ("bug", "critical", "crash", 1, 0, 1),
        ("bug", "moderate", "ux", 2),
    ])
    assert priorities.count("critical") == 2


def test_no_extra_critical_when_an_emergency_already_has_a_slot():
    _, priorities, breakdowns = _run([
        ("bug", "critical", "crash", 20, 10, 0),
        ("bug", "critical", "billing", 1),
        ("bug", "moderate", "ux", 2),
        ("bug", "moderate", "ux", 3),
    ])

    assert priorities[:2] == ["critical", "high"]
    assert "went to higher-scoring critical-severity items" in breakdowns[1].explanation


def test_high_is_rationed_and_items_past_it_are_medium():
    rows = [("bug", "major", "reliability", n) for n in (40, 30, 20, 15, 12, 10, 8, 6)]
    _, priorities, breakdowns = _run(rows)

    # 8 items: one Critical slot, critical + high at most 3.
    assert priorities == ["critical", "high", "high", "medium", "medium", "medium", "medium", "medium"]
    assert breakdowns[3].floors_caps_applied == ["R2"]
    assert "High is limited to the top 3 items" in breakdowns[3].explanation


def test_equal_scores_share_a_rationed_slot():
    rows = [("bug", "critical", "reliability", 8, 0, 8)] * 2 + [("bug", "moderate", "ux", 2)] * 6
    _, priorities, _ = _run(rows)

    assert priorities[:2] == ["critical", "critical"]


def test_the_breakdown_shows_the_arithmetic_and_the_ranking():
    _, _, breakdowns = _run([("bug", "critical", "crash", 3, 1, 0), ("bug", "major", "ux", 1)])
    first = breakdowns[0]

    # 8 x (1 + log2(4)/2 = 2) x (1 + 0.5/3) x 1.25 = 23.33
    assert first.severity_weight == 8 and first.volume_factor == 2 and first.score == 23.3333
    assert first.explanation.startswith(
        "critical severity (weight 8) x volume factor 2.00 from 3 comment(s) x segment multiplier 1.17 "
        "(paid share 33%, low-rating share 0%) x safety boost 1.25 (critical crash) = score 23.3"
    )
    assert first.explanation.endswith("-> critical priority (S1, R1 applied).")
