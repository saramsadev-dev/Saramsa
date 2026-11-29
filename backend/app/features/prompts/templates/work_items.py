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
DISTINCT critical-severity issue (see "critical" below) that the others do not cover. A single comment describing such an issue
MUST NOT be dropped for volume reasons. Each item:
- "title": short, specific, actionable
- "type": one of "bug", "improvement", "feature_request", "strength"
- "category": one of $categories
- "severity": one of "critical", "major", "moderate", "minor". It measures the harm to an affected
  user, not how many complain or how angry they sound:
    critical = harm the user cannot undo or work around: data lost or corrupted, money lost, stuck or
               charged without consent, a security or privacy breach, or the product cannot be used
               at all (crashes on launch, cannot sign in, cannot complete the product's core job)
    major    = a core workflow is broken or unreliable (fails often, intermittent crashes inside one
               feature, slow enough to abandon) but the product is still usable or there is a workaround
    moderate = friction, gaps, or quality issues users work around (most improvement/feature asks land here)
    minor    = polish, cosmetic, nice-to-have
  Critical is rare: most features have no critical item. A typical feature yields a MIX of severities;
  if every item you emit is critical/major, you are inflating. Feature requests and praise are never critical.
- "evidence_ids": array of comment ids that DIRECTLY support this item
- "description": what is wrong / requested, grounded in the quoted feedback
- "acceptance_criteria": testable criteria; do NOT invent numeric SLAs or metrics
- "business_value": why it matters, referencing ONLY the segment facts above

HARD RULES:
1. evidence_ids may ONLY contain ids from this list: $valid_ids. Never invent ids. Every item needs at least one.
2. Do NOT invent metrics, percentages, revenue figures, or user counts. Only numbers present in the segment facts or in the comments themselves may appear.
3. Severity reflects CONTENT, not volume (code weighs the number of comments separately): an issue that meets the "critical" definition is critical even with a single comment, and many comments about friction are still moderate. Cosmetic issues are "minor".
4. Split DISTINCT root causes into separate items; do not lump unrelated problems together.
5. Do not pad: if the feedback supports only one real work item, return one. Zero is acceptable.
6. $strength_rule
7. Each cited comment must directly support the specific issue. Never infer that separate products, stores or businesses are the same; keep different known entities separate. If scope is unknown, say so.
8. Distinguish customer-stated facts from proposed solutions. Acceptance criteria are draft hypotheses for a reviewer, not established facts.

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
