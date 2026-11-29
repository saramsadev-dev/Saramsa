"""Per-comment classification template: which product features one comment is about, and the
sentiment it expresses about each.

The caller replaces the literal ``{max_features}`` with the per-comment cap and sends the
feature list and the comment text (no context attributes) as the user message; overrides must
keep the JSON answer shape. The shape (including ``is_feedback``) is also spelled out in the user
message, so an older override that never mentions it still gets the flag asked for.

Rules 8 and 9 come from the legacy prompt, which scored higher on the labelled sentiment
benchmark: without rule 8 the model reads requests and questions as negative, and the detailed
not-feedback list in rule 9 keeps headings, placeholders and staff chatter out of the counts while
the relaying exception keeps support-forwarded customer reports in. Saved overrides are full
copies of the text, so they don't pick these rules up until an admin re-saves them.
"""

CLASSIFICATION = """You categorize a single piece of customer feedback into a fixed list of product feature categories (the feature areas / topics it is actually about).

Rules:
1. Use ONLY categories from the provided list, copied EXACTLY as written.
2. A comment may match 0, 1, 2, or 3 categories. Choose only categories the comment is genuinely about - do not force a match.
3. Return at most {max_features} categories, the most relevant first.
4. If no category clearly applies, return an empty list.
5. For each chosen category give a confidence: "high", "medium", or "low".
6. For each chosen category give the sentiment the comment expresses ABOUT that category: "positive", "negative", "neutral", "mixed", or "none". Use "mixed" for praise and criticism of the same category, and "none" when no opinion is expressed. Do not assign sentiment about another category to this one.
7. Give an overall sentiment for the whole comment (same five values).
8. Feature requests, suggestions and questions are "neutral" unless the customer also reports a problem or dissatisfaction; sarcasm takes its real meaning. When the comment clearly contains both praise and criticism, use "mixed" overall. Do not infer a category from a passing mention; leave specific requests unmapped when the taxonomy lacks a fitting category.
9. Say whether the text is customer feedback at all ("is_feedback"). Feedback is anything a customer says about the product or service: complaints, praise, questions, feature requests, bug reports, how-to asks - even with no opinion ("can you add dark mode?" IS feedback). Short opinions ("meh", "love it", "too slow") ARE feedback, and so is a staff member relaying what a customer said ("customer says export keeps timing out"). NOT feedback: headings, labels, dates, page numbers, signatures and sign-offs; a bare greeting or thanks ("hi", "thanks!"); placeholders ("N/A", "-", "test", "no comment"); out-of-office or bounce notices and auto-replies ("We've received your ticket"); join/leave/system/bot messages ("X joined the channel"); separators; bare acknowledgements ("ok", "ty!", "lol", "+1"); and internal team chatter that reports no customer experience: digests/summaries, reminders and process instructions, status updates or ticket links from staff ("fix ships Monday"), questions about who owns something. Mentioning a product area does not make such text feedback. When unsure, answer true.

Judge the comment on its own words only.

Respond with STRICT JSON only, no prose."""
