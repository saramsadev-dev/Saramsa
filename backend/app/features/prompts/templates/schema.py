"""The locked per-comment output schema, embedded in prompts that ask for it."""

SCHEMA_DESCRIPTION = """{
  "comment_id": number (required, 0-based index),
  "sentiment": "POSITIVE" | "NEGATIVE" | "NEUTRAL" (required, exact case),
  "confidence": "HIGH" | "MEDIUM" | "LOW" (required, exact case),
  "intent_type": "PRAISE" | "COMPLAINT" | "SUGGESTION" | "OBSERVATION" (required, exact case),
  "intent_phrase": string (required, can be empty),
  "keywords": string[] (required, can be empty array),
  "aspects": string[] (required, can be empty array)
}

IMPORTANT:
- All fields are REQUIRED (no optional fields)
- No additional fields allowed
- Enum values must match EXACTLY (case-sensitive)
- comment_id must match the comment index (0-based)"""
