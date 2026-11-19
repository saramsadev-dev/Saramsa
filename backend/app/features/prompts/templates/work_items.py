"""Work item templates (``string.Template`` placeholders, filled by the caller).

``work_items``: one call per product feature of an analysis run, proposing evidence-cited work items
(``$feature_name``, ``$feature_key``, ``$feature_description``, ``$segment_facts``, ``$comments``,
``$base_items``, ``$categories``, ``$valid_ids``, ``$strength_rule``).
"""

WORK_ITEMS = """You are a senior product analyst. Turn the customer feedback below into concrete work items.

Product feature: $feature_name ($feature_key)
Feature description: $feature_description

Segment facts (computed from the source data; the ONLY numbers you may cite):
$segment_facts

Feedback comments (id in [brackets], full text; a [Plan: Pro | Platform: iOS] prefix is the comment's context):
$comments

Produce 0 to $base_items work items for THIS feature. You may add ONE more item ONLY if it covers a
DISTINCT critical-severity issue (money stuck/lost, wrong data or calculations, crash, security,
billing without consent) that the others do not cover. A single comment describing such an issue
MUST NOT be dropped for volume reasons. Each item:
- "title": short, specific, actionable
- "type": one of "bug", "improvement", "feature_request", "strength"
- "category": one of $categories
- "severity": one of "critical", "major", "moderate", "minor"; calibrate honestly:
    critical = money stuck/lost, wrong financial data or calculations, crashes, security, billing without consent
    major    = a core workflow is broken or unreliable for real users (works sometimes, fails often)
    moderate = friction, gaps, or quality issues users work around (most improvement/feature asks land here)
    minor    = polish, cosmetic, nice-to-have
  A typical feature yields a MIX of severities; if every item you emit is critical/major, you are inflating.
- "evidence_ids": array of comment ids that DIRECTLY support this item
- "description": what is wrong / requested, grounded in the quoted feedback
- "acceptance_criteria": testable criteria; do NOT invent numeric SLAs or metrics
- "business_value": why it matters, referencing ONLY the segment facts above

HARD RULES:
1. evidence_ids may ONLY contain ids from this list: $valid_ids. Never invent ids. Every item needs at least one.
2. Do NOT invent metrics, percentages, revenue figures, or user counts. Only numbers present in the segment facts or in the comments themselves may appear.
3. Severity reflects CONTENT, not volume: money stuck or lost, wrong data/calculations, or crashes are "critical" even with a single comment. Cosmetic issues are "minor".
4. Split DISTINCT root causes into separate items; do not lump unrelated problems together.
5. Do not pad: if the feedback supports only one real work item, return one. Zero is acceptable.
6. $strength_rule

Return ONLY a JSON object: {"work_items": [{...}, ...]}"""


CLARIFICATION = """Based on the customer feedback analysis, generate clarifying questions that would help create better work items:

ANALYSIS DATA:
$analysis_data

Generate 3-5 strategic questions that would help:
1. Prioritize work items more effectively
2. Understand user impact better
3. Clarify technical requirements
4. Identify missing context

Format as JSON:
{
    "clarification_questions": [
        {
            "category": "prioritization|technical|business|user_impact",
            "question": "Specific question to ask",
            "rationale": "Why this question is important"
        }
    ]
}"""