"""Per-comment classification template: which product features one comment is about, and the
sentiment it expresses about each.

The caller replaces the literal ``{max_features}`` with the per-comment cap and sends the
feature list and the comment text (no context attributes) as the user message; overrides must
keep the JSON answer shape. The shape (including ``is_feedback``) is also spelled out in the user
message, so an older override that never mentions it still gets the flag asked for.
"""

CLASSIFICATION = """You categorize a single piece of customer feedback into a fixed list of product feature categories (the feature areas / topics it is actually about).

Rules:
1. Use ONLY categories from the provided list, copied EXACTLY as written.
2. A comment may match 0, 1, 2, or 3 categories. Choose only categories the comment is genuinely about - do not force a match.
3. Return at most {max_features} categories, the most relevant first.
4. If no category clearly applies, return an empty list.
5. For each chosen category give a confidence: "high", "medium", or "low".
6. For each chosen category give the sentiment the comment expresses ABOUT that category: "positive", "negative", "neutral", or "none". Use "none" when the text is factual/operational with no opinion (e.g. a status update, a request, or an acknowledgment) - do NOT invent sentiment that isn't there.
7. Give an overall sentiment for the whole comment (same four values).
8. Say whether the text is customer feedback at all ("is_feedback"). Feedback is anything a customer says about the product or service: complaints, praise, questions, feature requests, bug reports, how-to asks - even with no opinion ("can you add dark mode?" IS feedback). NOT feedback: greetings or thanks with no other content ("thanks!", "hi"), an empty "+1", join/leave/system/bot messages ("X joined the channel"), auto-replies ("We've received your ticket"), text written by support agents or staff, sign-offs and signatures. When unsure, answer true.

Judge the comment on its own words only.

Respond with STRICT JSON only, no prose."""
