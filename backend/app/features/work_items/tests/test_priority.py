"""Priority of generated work items: scored per item, rationed across the whole generation."""

from __future__ import annotations

import random
from collections import Counter

from app.features.work_items.generation.priority import ItemScore, prioritize, score_item
from app.features.work_items.tests.priority_batches import APP_REVIEWS, SUPPORT_TICKETS, evidence

_RANK = ["low", "medium", "high", "critical"]


def _score(item_type: str, severity: str, category: str, n: int, n_paid: int = 0, n_low: int = 0) -> ItemScore:
    return score_item(severity, category, item_type, evidence(n, n_paid, n_low))


def _run(rows) -> tuple[list[ItemScore], list[str], list]:
    scores = [_score(*row) for row in rows]
    results = prioritize(scores)
    return scores, [p for p, _ in results], [b for _, b in results]


def _assert_never_inverted(scores: list[ItemScore], priorities: list[str]) -> None:
    for a, pa in zip(scores, priorities):
        for b, pb in zip(scores, priorities):
            if a.item_type == b.item_type and a.score > b.score:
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


def test_priority_never_inverts_score_within_a_type():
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
        assert priorities.count("critical") <= max(1, round(len(rows) / 8)) + 2  # + ties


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


def test_a_capped_item_holds_the_lower_scoring_items_of_its_type():
    # A moderate bug with 150 low-rated paid reports outscores a single-comment critical bug; the
    # moderate one can't be critical, so the lower-scoring one isn't either.
    scores, priorities, breakdowns = _run([("bug", "moderate", "ux", 150, 150, 150), ("bug", "critical", "reliability", 1)])

    assert scores[0].score > scores[1].score >= 12
    assert priorities == ["high", "high"]
    assert breakdowns[1].floors_caps_applied == ["M1"]
    assert "does not outrank a higher-scoring bug" in breakdowns[1].explanation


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
