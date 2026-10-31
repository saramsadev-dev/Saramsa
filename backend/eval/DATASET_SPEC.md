# Evaluation dataset spec

Each dataset lives in `backend/eval/datasets/<name>/` and contains:

* `build.py` — deterministic generator (`random.seed(<fixed>)`), run with
  `backend/.venv/Scripts/python.exe build.py` from that folder. It writes the two files below.
  Comments are composed from **hand-written, realistic content banks** you author in
  the script (not lorem ipsum, not obviously templated). Combine banks so the result
  reads like real customers wrote it: varied length (3–120 words), typos, slang,
  emojis, sarcasm, run-on sentences, specific details (amounts, versions, places,
  times). No more than ~10% near-duplicates.
* the **input file** in the dataset's format (exact name given in the task), as a
  real export from that source would look.
* `labels.json` — the reference ("Claude") labels:

```json
{
  "dataset": "app_reviews_csv",
  "domain": "food-delivery mobile app",
  "format": "CSV app-store review export",
  "input_file": "input.csv",
  "taxonomy": [{"aspect": "Delivery Time", "description": "how long orders take; late/early arrival"}],
  "items": [
    {"id": "r0001",
     "text": "exact feedback text as it appears in the file (the part a human would call the feedback)",
     "is_feedback": true,
     "aspects": [{"aspect": "Delivery Time", "sentiment": "negative"}],
     "overall": "negative"}
  ]
}
```

Rules:

* `taxonomy`: 8–14 aspects natural for the domain, each with a one-line description.
  Every item's aspects come from it. An item may have 1–3 aspects.
* Exactly the target number of `is_feedback: true` items. Where the format naturally
  contains non-feedback text (headers, signatures, bot/system messages, "N/A", "no
  comment", greetings, quoted reply chains, page headers), include it in the file and
  list the standalone noise lines as items with `is_feedback: false`, `aspects: []`,
  `overall: "neutral"` (≈3–6% of items; not needed for clean formats).
* `sentiment` / `overall` ∈ positive | negative | neutral; `overall` may also be `mixed`
  (genuinely both). ≈20% multi-aspect items, ≈8–12% mixed, ≈10% neutral (questions,
  suggestions, factual statements), a few sarcastic ones (label the real sentiment).
* Skewed aspect distribution (long tail): top aspect 18–30% of items, at least two
  aspects under 4%.
* Overall sentiment mix must be realistic for the source and differ between datasets
  (support tickets/complaints mostly negative; app reviews bimodal; NPS mixed; etc.).
* English only.
* `text` must equal the feedback text in the file (for multi-line sources such as
  emails, the body without headers/signature/quoted replies — the signature/quote
  lines themselves appear as separate `is_feedback: false` items only if they are
  on their own lines in a line-based format).
* After building, verify: the file opens with the standard library / openpyxl /
  python-docx / pypdf, the feedback count matches the target, the aspect distribution
  rules hold. Print a short summary (counts per aspect and per sentiment).
