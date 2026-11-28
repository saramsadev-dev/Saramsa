"""Write the per-format fixtures of the real-API integration suite (``fixtures/feedback.*``).

One list of 30 B2B SaaS feedback lines (a project-management / reporting product): clear
positives and negatives across seven themes, plus three lines that are not feedback (a channel
join, an out-of-office auto-reply, a ticket-closed system line). The same lines go into every
format, so the formats are compared on equal terms:

- CSV / XLSX / JSON: a table (``id, account, plan, comment``); the upload's column classifier
  must pick ``comment`` as the feedback text and keep ``plan`` as context.
- TXT / PDF / DOCX: one line (paragraph) per comment, no header.

Re-run after editing ``ROWS`` and commit the output (the files are small):

    python eval/real_api/make_fixtures.py

The PDF is written by hand (one text line per comment, Helvetica, landscape A4) so the suite
needs no PDF library; ``pypdf`` (the app's reader) extracts one line per comment from it.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"

#: (account, plan, comment, label) - label is "positive", "negative" or "not_feedback".
ROWS: list[tuple[str, str, str, str]] = [
    ("Acme Logistics", "Enterprise", "The dashboard takes over 20 seconds to load every morning and our team has stopped using it.", "negative"),
    ("Brightline Health", "Business", "Report exports to PDF time out whenever a report has more than a few thousand rows.", "negative"),
    ("Northwind Retail", "Enterprise", "Since the last release the search is lightning fast, great job on the performance work.", "positive"),
    ("Contoso Finance", "Business", "We were charged for 40 seats on the last invoice even though we only have 32 active users.", "negative"),
    ("Globex Media", "Starter", "The new pricing is too expensive for a team of five; the jump from Starter to Business is huge.", "negative"),
    ("Initech", "Business", "Switching to annual billing was easy and the invoices are now clear and itemised.", "positive"),
    ("Umbrella Labs", "Enterprise", "The Slack integration keeps disconnecting and we miss task notifications for days.", "negative"),
    ("Stark Systems", "Enterprise", "The Jira sync duplicates every issue it imports, so we now clean up our backlog by hand.", "negative"),
    ("Wayne Analytics", "Business", "Love the Salesforce integration, deals and projects stay in sync without any manual work.", "positive"),
    ("Hooli", "Enterprise", "SSO with Okta fails for about a third of our users with a SAML error on login.", "negative"),
    ("Pied Piper", "Business", "Role permissions are confusing: guests can see private projects they were never invited to.", "negative"),
    ("Vandelay Imports", "Starter", "Two-factor authentication setup was quick and painless, thank you.", "positive"),
    ("Soylent Foods", "Business", "Support answered my ticket within ten minutes and fixed our import problem the same day.", "positive"),
    ("Tyrell Robotics", "Enterprise", "Onboarding was excellent; our customer success manager walked the whole team through setup.", "positive"),
    ("Cyberdyne", "Business", "I waited four days for a reply from support about a billing error, which is unacceptable.", "negative"),
    ("Monarch Travel", "Business", "The mobile app crashes every time I try to attach a photo to a task on Android.", "negative"),
    ("Gringotts Bank", "Enterprise", "The iOS app is really polished now and offline mode works perfectly on flights.", "positive"),
    ("Oceanic Air", "Starter", "Push notifications on the mobile app arrive hours late or not at all.", "negative"),
    ("Dunder Paper", "Business", "The custom report builder is fantastic, our managers build their own weekly reports now.", "positive"),
    ("Prestige Worldwide", "Business", "Scheduled report emails stopped arriving last week and nobody told us why.", "negative"),
    ("Bluth Company", "Starter", "Exporting a project to CSV mangles every non-English character in the task names.", "negative"),
    ("Sterling Cooper", "Enterprise", "Gantt charts are slow to render once a project has more than 200 tasks.", "negative"),
    ("Kramerica", "Business", "The REST API documentation is clear and the webhooks have been rock solid for us.", "positive"),
    ("Los Pollos", "Business", "Please add a dark mode, our team works late and the white screens are harsh on the eyes.", "negative"),
    ("Wonka Industries", "Enterprise", "The audit log is exactly what our compliance team needed, a real step up.", "positive"),
    ("Aperture Science", "Business", "Our invoice in euros was converted at a terrible exchange rate without any warning.", "negative"),
    ("Black Mesa", "Enterprise", "Overall the product saves my team hours every week, we are very happy with it.", "positive"),
    ("Internal", "-", "Maria Lopez joined the #customer-feedback channel.", "not_feedback"),
    ("Internal", "-", "Automatic reply: I am out of the office until Monday 3 June with limited access to email.", "not_feedback"),
    ("Internal", "-", "Ticket #4821 was closed automatically after 7 days without activity.", "not_feedback"),
]

#: What a correct analysis of these rows must show (read by test_real_api.py).
EXPECTED = {
    "rows": len(ROWS),
    "planted_not_feedback": sum(1 for r in ROWS if r[3] == "not_feedback"),
    # The model may keep one borderline system line as feedback; two of three must be caught.
    "min_not_feedback": 2,
    "min_positive": 5,
    "min_negative": 8,
    # A feature "covers" a theme when its name, description or keywords contain one of the
    # words below; at least ``min_themes`` themes must be covered by the run's features.
    "min_themes": 4,
    "themes": {
        "performance": ["performance", "speed", "slow", "load", "fast", "latency", "render"],
        "billing": ["billing", "invoice", "pricing", "price", "seat", "payment", "charge", "cost", "plan"],
        "integrations": ["integration", "slack", "jira", "salesforce", "sync", "api", "webhook"],
        "reporting": ["report", "export", "dashboard", "csv", "pdf", "analytics", "gantt", "chart"],
        "access": ["sso", "saml", "login", "permission", "role", "authentication", "security", "access", "audit"],
        "support": ["support", "onboarding", "customer success", "help", "service"],
        "mobile": ["mobile", "ios", "android", "app", "notification", "offline"],
    },
}


def write_csv(path: Path) -> None:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["id", "account", "plan", "comment"])
    for i, (account, plan, comment, _) in enumerate(ROWS, start=1):
        w.writerow([i, account, plan, comment])
    path.write_text(buf.getvalue(), encoding="utf-8")


def write_xlsx(path: Path) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Feedback"
    ws.append(["id", "account", "plan", "comment"])
    for i, (account, plan, comment, _) in enumerate(ROWS, start=1):
        ws.append([i, account, plan, comment])
    wb.save(path)


def write_json(path: Path) -> None:
    rows = [{"id": i, "account": a, "plan": p, "comment": c} for i, (a, p, c, _) in enumerate(ROWS, start=1)]
    path.write_text(json.dumps({"responses": rows}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def write_txt(path: Path) -> None:
    path.write_text("\n".join(r[2] for r in ROWS) + "\n", encoding="utf-8")


def write_docx(path: Path) -> None:
    from docx import Document

    doc = Document()
    for _, _, comment, _ in ROWS:
        doc.add_paragraph(comment)
    doc.core_properties.title = "Customer feedback"
    doc.save(path)


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(path: Path) -> None:
    width, height, size, leading, top = 842, 595, 8, 17, 560
    lines = [r[2] for r in ROWS]
    ops = [f"BT /F1 {size} Tf {leading} TL 30 {top} Td"]
    for i, line in enumerate(lines):
        ops.append(("" if i == 0 else "T* ") + f"({_pdf_escape(line)}) Tj")
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] "
        f"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))


WRITERS = {"csv": write_csv, "xlsx": write_xlsx, "json": write_json, "txt": write_txt, "pdf": write_pdf, "docx": write_docx}


def main() -> None:
    FIXTURES.mkdir(exist_ok=True)
    for ext, writer in WRITERS.items():
        writer(FIXTURES / f"feedback.{ext}")
    (FIXTURES / "expected.json").write_text(json.dumps(EXPECTED, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {len(WRITERS)} fixtures ({len(ROWS)} rows each) to {FIXTURES}")


if __name__ == "__main__":
    main()
