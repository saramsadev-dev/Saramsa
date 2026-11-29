"""Uploading a feedback file: every supported format becomes one dataset of feedback items."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime
from pathlib import Path

import pytest
from docx import Document
from openpyxl import Workbook
from sqlalchemy import text

from app.core.config import get_settings
from app.features.identity.tests.fixtures import auth_headers

FIXTURES = Path(__file__).resolve().parent / "fixtures"

FEEDBACK = [
    "The new dashboard layout is wonderful and feels much faster on my laptop.",
    "However the export button keeps failing on Safari with a generic error message.",
    "I would love to see better keyboard shortcuts for the comment review queue.",
]


def upload(client, setup, filename: str, content: bytes, *, user=None, name: str | None = None):
    data = {"name": name} if name else None
    return client.post(
        f"{setup.url}/feedback-uploads",
        headers=auth_headers(user or setup.owner),
        files={"file": (filename, content)},
        data=data,
    )


def items_of(client, setup, dataset_id, user=None) -> list[dict]:
    resp = client.get(
        f"{setup.url}/feedback-items",
        headers=auth_headers(user or setup.owner),
        params={"datasetId": dataset_id, "limit": 500},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


def texts_of(client, setup, dataset_id) -> list[str]:
    return [i["text"] for i in items_of(client, setup, dataset_id)]


def xlsx_bytes(rows: list[list]) -> bytes:
    wb = Workbook()
    for row in rows:
        wb.active.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def docx_bytes(build) -> bytes:
    doc = Document()
    build(doc)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# --- Line formats (no column detection) ------------------------------------------------


def test_text_file_becomes_one_item_per_non_empty_line(client, project_setup):
    raw = ("﻿" + FEEDBACK[0] + "\r\n\r\n   " + FEEDBACK[1] + "   \r" + FEEDBACK[2] + "\n\n").encode()

    resp = upload(client, project_setup, "notes.txt", raw)

    assert resp.status_code == 201, resp.text
    dataset = resp.json()
    assert dataset["kind"] == "upload"
    assert dataset["name"] == "notes.txt"
    assert dataset["itemCount"] == 3
    assert dataset["upload"]["filename"] == "notes.txt"
    assert dataset["upload"]["format"] == "txt"
    assert dataset["upload"]["sizeBytes"] == len(raw)
    assert dataset["upload"]["textColumns"] == []
    assert texts_of(client, project_setup, dataset["id"]) == FEEDBACK


def test_text_file_in_windows_encoding_keeps_its_real_characters(client, project_setup):
    raw = "The app\x92s export \x93just works\x94 now \x97 thank you for fixing the Safari bug.".encode("latin-1")

    resp = upload(client, project_setup, "notes.txt", raw)

    assert resp.status_code == 201, resp.text
    assert texts_of(client, project_setup, resp.json()["id"]) == [
        "The app’s export “just works” now — thank you for fixing the Safari bug."
    ]


def test_a_dataset_can_be_named_at_upload(client, project_setup):
    resp = upload(client, project_setup, "notes.txt", FEEDBACK[0].encode(), name="March survey")

    assert resp.status_code == 201, resp.text
    assert resp.json()["name"] == "March survey"


def test_pdf_becomes_one_item_per_extracted_line(client, project_setup):
    resp = upload(client, project_setup, "feedback.pdf", (FIXTURES / "mock_feedback.pdf").read_bytes())

    assert resp.status_code == 201, resp.text
    assert resp.json()["upload"]["format"] == "pdf"
    assert texts_of(client, project_setup, resp.json()["id"]) == FEEDBACK


@pytest.mark.parametrize(
    ("fixture", "message"),
    [
        ("mock_feedback_encrypted.pdf", "encrypted"),
        ("mock_feedback_scanned.pdf", "no extractable text"),
    ],
)
def test_unreadable_pdfs_are_rejected_with_the_reason(client, project_setup, fixture, message):
    resp = upload(client, project_setup, "feedback.pdf", (FIXTURES / fixture).read_bytes())

    assert resp.status_code == 422
    assert message in resp.json()["error"]["message"]


def test_docx_paragraphs_soft_breaks_and_table_cells_become_items(client, project_setup):
    def build(doc):
        doc.add_paragraph(FEEDBACK[0])
        doc.add_paragraph("   ")
        table = doc.add_table(rows=1, cols=2)
        table.cell(0, 0).text = FEEDBACK[1]
        table.cell(0, 1).text = FEEDBACK[2]

    resp = upload(client, project_setup, "feedback.docx", docx_bytes(build))

    assert resp.status_code == 201, resp.text
    assert texts_of(client, project_setup, resp.json()["id"]) == FEEDBACK

    softbreak = upload(client, project_setup, "b.docx", (FIXTURES / "mock_feedback_softbreak.docx").read_bytes())
    assert texts_of(client, project_setup, softbreak.json()["id"]) == ["first line", "second line"]

    nested = upload(client, project_setup, "c.docx", (FIXTURES / "mock_feedback_nested_table.docx").read_bytes())
    assert {"Outer cell text", "Inner left", "Inner right"} <= set(texts_of(client, project_setup, nested.json()["id"]))


def test_docx_that_decompresses_past_the_cap_is_rejected(client, project_setup):
    # The central directory can lie about sizes; the cap counts bytes actually inflated.
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", b"\x00" * (60 * 1024 * 1024))

    resp = upload(client, project_setup, "bomb.docx", buf.getvalue())

    assert resp.status_code == 422
    assert "too large" in resp.json()["error"]["message"]


def test_json_array_of_strings_becomes_items_without_asking_the_model(client, project_setup, fake_azure):
    resp = upload(client, project_setup, "feedback.json", json.dumps(FEEDBACK + ["", "  "]).encode())

    assert resp.status_code == 201, resp.text
    assert texts_of(client, project_setup, resp.json()["id"]) == FEEDBACK
    assert fake_azure.requests == []


def test_json_object_with_a_list_of_comments_uses_that_list(client, project_setup):
    resp = upload(client, project_setup, "feedback.json", json.dumps({"source": "survey", "comments": FEEDBACK}).encode())

    assert resp.status_code == 201, resp.text
    assert texts_of(client, project_setup, resp.json()["id"]) == FEEDBACK


def test_invalid_json_is_rejected(client, project_setup):
    resp = upload(client, project_setup, "feedback.json", b"{not json")

    assert resp.status_code == 422
    assert "JSON" in resp.json()["error"]["message"]


# --- Tabular formats (column detection) ----------------------------------------------


def test_csv_text_column_is_detected_and_context_columns_kept_as_attributes(
    client, project_setup, classifier_reply, fake_azure
):
    classifier_reply(["comment"], context=["plan", "rating"], noise=["id"])
    csv = (
        "id,comment,plan,rating\r\n"
        f'FB001,"{FEEDBACK[1]}",Pro,2\r\n'
        f'FB002,"{FEEDBACK[0]}",Free,5\r\n'
        "FB003,,Pro,3\r\n"
        f'FB004,"{FEEDBACK[2]}",,\r\n'
    ).encode()

    resp = upload(client, project_setup, "export.csv", csv)

    assert resp.status_code == 201, resp.text
    dataset = resp.json()
    assert dataset["itemCount"] == 3
    assert dataset["upload"]["format"] == "csv"
    assert dataset["upload"]["textColumns"] == ["comment"]
    assert dataset["upload"]["contextColumns"] == ["plan", "rating"]
    assert dataset["upload"]["warnings"] == ["1 row had no feedback text and was skipped"]
    items = items_of(client, project_setup, dataset["id"])
    assert [(i["text"], i["attributes"]) for i in items] == [
        (FEEDBACK[1], {"plan": "Pro", "rating": "2"}),
        (FEEDBACK[0], {"plan": "Free", "rating": "5"}),
        (FEEDBACK[2], {}),
    ]
    # One classification call that shows the model the headers and sample rows.
    [request] = fake_azure.requests
    prompt = json.dumps(json.loads(request.content)["messages"])
    assert "comment" in prompt and "FB001" in prompt


def test_classification_is_charged_to_the_projects_workspace(client, db, project_setup, classifier_reply):
    classifier_reply(["comment"])

    resp = upload(client, project_setup, "export.csv", f'comment\r\n"{FEEDBACK[0]}"\r\n'.encode())

    assert resp.status_code == 201, resp.text
    rows = db.execute(text("select task_type, workspace_id, project_id from llm_usage")).all()
    assert rows == [("column_classification", project_setup.workspace.id, project_setup.project.id)]


def test_explicit_product_and_location_identifiers_are_preserved_even_if_model_calls_them_noise(client, project_setup, classifier_reply):
    classifier_reply(["comment"], noise=["product_id", "store_name", "reviewer_id"])
    content = b'comment,product_id,store_name,reviewer_id\n"Too tight",P123,Central,person-1\n'
    resp = upload(client, project_setup, "feedback.csv", content)
    assert resp.status_code == 201, resp.text
    item = items_of(client, project_setup, resp.json()["id"])[0]
    assert item["attributes"] == {"product_id": "P123", "store_name": "Central"}


def test_a_table_upload_is_refused_when_the_token_quota_is_used_up(client, db, project_setup, fake_azure, monkeypatch):
    monkeypatch.setattr(get_settings(), "quota_llm_tokens_per_month", 0)

    resp = upload(client, project_setup, "export.csv", f'comment\r\n"{FEEDBACK[0]}"\r\n'.encode())

    assert resp.status_code == 429
    assert resp.json()["error"]["code"] == "quota_exceeded"
    assert fake_azure.requests == []
    assert db.execute(text("select count(*) from feedback_datasets")).scalar() == 0


def test_a_text_upload_needs_no_tokens(client, project_setup, monkeypatch):
    monkeypatch.setattr(get_settings(), "quota_llm_tokens_per_month", 0)

    resp = upload(client, project_setup, "notes.txt", FEEDBACK[0].encode())

    assert resp.status_code == 201, resp.text


def test_several_text_columns_are_joined_with_their_labels(client, project_setup, classifier_reply):
    classifier_reply(["description", "additional_comments"], context=["short_description"])
    csv = (
        "short_description,description,additional_comments\r\n"
        f'Export,"{FEEDBACK[1]}","{FEEDBACK[2]}"\r\n'
        f'Layout,"{FEEDBACK[0]}",\r\n'
    ).encode()

    resp = upload(client, project_setup, "tickets.csv", csv)

    assert resp.status_code == 201, resp.text
    assert texts_of(client, project_setup, resp.json()["id"]) == [
        f"Description: {FEEDBACK[1]}\n\nAdditional Comments: {FEEDBACK[2]}",
        f"Description: {FEEDBACK[0]}",
    ]


def test_csv_in_windows_encoding_decodes(client, project_setup, classifier_reply):
    classifier_reply(["comment"])
    csv = 'comment\r\n"The app\x92s export \x93just works\x94 now, thank you for fixing it."\r\n'.encode("latin-1")

    resp = upload(client, project_setup, "export.csv", csv)

    assert resp.status_code == 201, resp.text
    assert texts_of(client, project_setup, resp.json()["id"]) == [
        "The app’s export “just works” now, thank you for fixing it."
    ]


def test_xlsx_rows_keep_typed_attributes(client, project_setup, classifier_reply):
    classifier_reply(["Feedback"], context=["Rating", "Score", "Submitted", "Module"], taxonomy_seed_column="Module")
    content = xlsx_bytes(
        [
            ["Feedback", "Rating", "Score", "Submitted", "Module"],
            [FEEDBACK[0], 5, 4.5, datetime(2026, 3, 1, 9, 30), "Billing"],
            [FEEDBACK[1], 2.0, None, None, None],
            [None, 3, 1.0, None, "Reports"],
        ]
    )

    resp = upload(client, project_setup, "survey.xlsx", content)

    assert resp.status_code == 201, resp.text
    dataset = resp.json()
    assert dataset["upload"]["format"] == "xlsx"
    assert dataset["upload"]["categoryColumn"] == "Module"
    items = items_of(client, project_setup, dataset["id"])
    assert [(i["text"], i["attributes"]) for i in items] == [
        (FEEDBACK[0], {"rating": 5, "score": 4.5, "submitted": "2026-03-01T09:30:00", "module": "Billing"}),
        (FEEDBACK[1], {"rating": 2}),
    ]


@pytest.mark.parametrize(
    ("column", "values"),
    [
        ("Priority", ["urgent", "low"]),
        ("Plan", ["Plus (Monthly)", "Free Trial"]),
        ("Category", ["High", "Low"]),
        ("Store", ["App Store", "Google Play"]),
    ],
)
def test_a_segmenting_column_is_never_the_feature_column(client, project_setup, classifier_reply, column, values):
    # The model sometimes names priority/plan/status as the "category" column; seeding features
    # from it gives a dashboard of urgent/normal/high/low. It stays an attribute instead.
    classifier_reply(["Feedback"], taxonomy_seed_column=column)
    content = xlsx_bytes([["Feedback", column], [FEEDBACK[0], values[0]], [FEEDBACK[1], values[1]]])

    resp = upload(client, project_setup, "tickets.xlsx", content)

    assert resp.status_code == 201, resp.text
    dataset = resp.json()
    assert dataset["upload"]["categoryColumn"] is None
    key = column.lower()
    assert [i["attributes"].get(key) for i in items_of(client, project_setup, dataset["id"])] == values


def test_a_column_with_only_a_couple_of_values_is_not_the_feature_column(client, project_setup, classifier_reply):
    # An app-review export's "Origin" (App Store / Google Play) is named by no blocked word, but
    # two values across a full sample segment the feedback; they are not product areas.
    classifier_reply(["Feedback"], taxonomy_seed_column="Origin")
    origins = ["App Store", "Google Play"] * 4
    rows = [["Feedback", "Origin"]] + [[f"{FEEDBACK[i % 2]} ({i})", o] for i, o in enumerate(origins)]

    resp = upload(client, project_setup, "reviews.xlsx", xlsx_bytes(rows))

    assert resp.status_code == 201, resp.text
    assert resp.json()["upload"]["categoryColumn"] is None


def test_excel_content_with_a_csv_name_is_read_as_excel(client, project_setup, classifier_reply):
    classifier_reply(["Feedback"])

    resp = upload(client, project_setup, "export.csv", xlsx_bytes([["Feedback"], [FEEDBACK[0]]]))

    assert resp.status_code == 201, resp.text
    assert texts_of(client, project_setup, resp.json()["id"]) == [FEEDBACK[0]]


def test_json_array_of_objects_is_classified_like_a_table(client, project_setup, classifier_reply):
    classifier_reply(["review"], context=["stars"])
    rows = [{"id": 1, "review": FEEDBACK[0], "stars": 5}, {"id": 2, "review": FEEDBACK[1], "stars": None}]

    resp = upload(client, project_setup, "reviews.json", json.dumps(rows).encode())

    assert resp.status_code == 201, resp.text
    items = items_of(client, project_setup, resp.json()["id"])
    assert [(i["text"], i["attributes"]) for i in items] == [(FEEDBACK[0], {"stars": 5}), (FEEDBACK[1], {})]


def test_table_without_a_feedback_column_is_rejected(client, project_setup, classifier_reply):
    classifier_reply([], context=["plan"], noise=["id"])

    resp = upload(client, project_setup, "export.csv", b"id,plan\r\n1,Pro\r\n")

    assert resp.status_code == 422
    assert "feedback text column" in resp.json()["error"]["message"]
    assert resp.json()["error"]["details"]["columns"] == ["id", "plan"]


def test_model_naming_columns_that_do_not_exist_counts_as_no_feedback_column(client, project_setup, classifier_reply):
    classifier_reply(["not_a_column"])

    resp = upload(client, project_setup, "export.csv", f'comment\r\n"{FEEDBACK[0]}"\r\n'.encode())

    assert resp.status_code == 422


def test_unparseable_model_answer_counts_as_no_feedback_column(client, project_setup, classifier_reply):
    classifier_reply([], raw="I think the comment column holds the feedback.")

    resp = upload(client, project_setup, "export.csv", f'comment\r\n"{FEEDBACK[0]}"\r\n'.encode())

    assert resp.status_code == 422


def test_a_failed_classification_call_fails_the_upload_instead_of_guessing(client, db, project_setup, fake_azure):
    fake_azure.reply(400, {"error": {"message": "bad request", "code": "invalid"}})

    resp = upload(client, project_setup, "export.csv", f'comment\r\n"{FEEDBACK[0]}"\r\n'.encode())

    assert resp.status_code == 502
    assert db.execute(text("select count(*) from feedback_datasets")).scalar() == 0


def test_csv_with_only_a_header_is_rejected(client, project_setup):
    resp = upload(client, project_setup, "export.csv", b"id,comment\r\n")

    assert resp.status_code == 422
    assert "no rows" in resp.json()["error"]["message"]


# --- Rejections -------------------------------------------------------------------------


def test_empty_file_is_rejected(client, project_setup):
    resp = upload(client, project_setup, "notes.txt", b"")

    assert resp.status_code == 422
    assert resp.json()["error"]["message"] == "The file is empty"


def test_whitespace_only_text_file_is_rejected(client, project_setup):
    resp = upload(client, project_setup, "notes.txt", b"  \r\n \n")

    assert resp.status_code == 422


def test_file_over_the_size_limit_is_rejected(client, project_setup, monkeypatch):
    monkeypatch.setattr(get_settings(), "upload_max_bytes", 100)

    resp = upload(client, project_setup, "notes.txt", b"x" * 101)

    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "file_too_large"


@pytest.mark.parametrize("filename", ["virus.exe", "noextension", "old.xls"])
def test_unsupported_file_types_are_rejected(client, project_setup, filename):
    resp = upload(client, project_setup, filename, b"whatever")

    assert resp.status_code == 415
    assert resp.json()["error"]["code"] == "unsupported_file_type"
    if filename.endswith(".xls"):
        assert ".xlsx" in resp.json()["error"]["message"]


def test_missing_file_is_a_validation_error(client, project_setup):
    resp = client.post(f"{project_setup.url}/feedback-uploads", headers=auth_headers(project_setup.owner))

    assert resp.status_code == 422


def test_non_english_feedback_is_rejected(client, db, project_setup):
    french = (
        "Le nouveau tableau de bord est magnifique et beaucoup plus rapide sur mon ordinateur portable.\n"
        "Cependant le bouton d'exportation échoue toujours sur Safari avec un message d'erreur générique.\n"
    )

    resp = upload(client, project_setup, "notes.txt", french.encode())

    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "unsupported_language"
    assert "French" in resp.json()["error"]["message"]
    assert db.execute(text("select count(*) from feedback_items")).scalar() == 0


def test_too_many_comments_are_rejected(client, project_setup, monkeypatch):
    monkeypatch.setattr(get_settings(), "feedback_max_items_per_upload", 2)

    resp = upload(client, project_setup, "notes.txt", "\n".join(FEEDBACK).encode())

    assert resp.status_code == 422
    assert "at most 2" in resp.json()["error"]["message"]


# --- PII masking -------------------------------------------------------------------------


def test_pii_is_masked_in_stored_items_when_enabled(client, project_setup, fake_pii):
    fake_pii.redact = {"jane.doe@example.com": "********************"}
    lines = [f"{FEEDBACK[0]} Contact me at jane.doe@example.com please.", FEEDBACK[1]]

    resp = upload(client, project_setup, "notes.txt", "\n".join(lines).encode())

    assert resp.status_code == 201, resp.text
    items = items_of(client, project_setup, resp.json()["id"])
    assert [i["text"] for i in items] == [f"{FEEDBACK[0]} Contact me at ******************** please.", FEEDBACK[1]]
    assert all(i["piiMasked"] for i in items)
    [request] = fake_pii.requests
    assert request.headers["Ocp-Apim-Subscription-Key"] == "pii-key"
    assert json.loads(request.content)["kind"] == "PiiEntityRecognition"


def test_pii_masking_covers_feedback_text_not_context_columns(client, project_setup, fake_pii, classifier_reply):
    fake_pii.redact = {"Jane Doe": "********"}
    classifier_reply(["comment"], context=["customer"])
    csv = f'comment,customer\r\n"Jane Doe says: {FEEDBACK[0]}",Jane Doe\r\n'.encode()

    resp = upload(client, project_setup, "export.csv", csv)

    [item] = items_of(client, project_setup, resp.json()["id"])
    assert item["text"] == f"******** says: {FEEDBACK[0]}"
    assert item["attributes"] == {"customer": "Jane Doe"}


def test_pii_masking_sends_at_most_five_documents_per_request(client, project_setup, fake_pii):
    lines = [f"{FEEDBACK[i % 3]} (comment number {i})" for i in range(12)]

    resp = upload(client, project_setup, "notes.txt", "\n".join(lines).encode())

    assert resp.status_code == 201, resp.text
    sizes = [len(json.loads(r.content)["analysisInput"]["documents"]) for r in fake_pii.requests]
    assert sizes == [5, 5, 2]


def test_a_failing_pii_service_stores_the_text_unmasked_and_flags_it(client, project_setup, fake_pii):
    fake_pii.fail = True

    resp = upload(client, project_setup, "notes.txt", FEEDBACK[0].encode())

    assert resp.status_code == 201, resp.text
    [item] = items_of(client, project_setup, resp.json()["id"])
    assert item["text"] == FEEDBACK[0]
    assert item["piiMasked"] is False


def test_items_are_not_flagged_masked_when_masking_is_off(client, project_setup):
    resp = upload(client, project_setup, "notes.txt", FEEDBACK[0].encode())

    [item] = items_of(client, project_setup, resp.json()["id"])
    assert item["piiMasked"] is False


# --- Access ------------------------------------------------------------------------------


def test_viewers_cannot_upload_but_editors_can(client, project_setup, make_user, add_member, add_project_member):
    viewer, editor = make_user(), make_user()
    for user, role in ((viewer, "viewer"), (editor, "editor")):
        add_member(project_setup.workspace.id, user)
        add_project_member(project_setup.project.id, user, role)

    assert upload(client, project_setup, "notes.txt", FEEDBACK[0].encode(), user=viewer).status_code == 403
    resp = upload(client, project_setup, "notes.txt", FEEDBACK[0].encode(), user=editor)
    assert resp.status_code == 201
    assert resp.json()["createdById"] == str(editor.id)


def test_people_outside_the_workspace_cannot_upload(client, project_setup, make_user):
    assert upload(client, project_setup, "notes.txt", FEEDBACK[0].encode(), user=make_user()).status_code == 403
