"""Many items per receipt, data export, and what the logs leave out."""

import logging
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.security import get_current_user
from app.main import app
from app.models import Receipt, ReceiptImage, ReceiptStatus, User
from app.models.claim_document import ClaimDocument
from app.models.receipt_line_item import ReceiptLineItem
from app.schemas import MAX_ITEMS_PER_RECEIPT
from app.services.receipt_service import receipt_service
from app.services.textract_service import RealTextractService

EMAIL = "private.person@example.com"


@pytest.fixture()
def user(db_session):
    user = User(id="user-1", firebase_uid="uid-1", email=EMAIL, display_name="Nimal")
    db_session.add(user)
    db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: {"uid": "uid-1"}
    yield user
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture()
def client(db_session, monkeypatch):
    # Background work opens its own session. Point it at the test database.
    factory = sessionmaker(bind=db_session.get_bind())
    lookup = receipt_service.add_missing_product_images
    monkeypatch.setattr(
        receipt_service,
        "add_missing_product_images",
        lambda receipt_id: lookup(receipt_id, factory),
    )
    return TestClient(app, raise_server_exceptions=False)


def _items(count):
    return [{"productName": f"Item {i}"} for i in range(count)]


# ── Items ────────────────────────────────────────────────────────────────────


def test_receipt_is_saved_with_all_its_items(client, user, db_session):
    items = _items(30)
    items[29] |= {"warrantyPeriodMonths": 12, "returnPeriodDays": 14, "unitPrice": 5}

    response = client.post(
        "/api/v1/receipts",
        json={"purchaseDate": "2026-01-31T00:00:00Z", "lineItems": items},
    )

    assert response.status_code == 201
    saved = response.json()["lineItems"]
    assert [i["productName"] for i in saved] == [i["productName"] for i in items]
    assert saved[29]["warrantyExpiryDate"].startswith("2027-01-31")
    assert saved[29]["returnExpiryDate"].startswith("2026-02-14")
    assert saved[29]["unitPrice"] == 5
    db_session.expire_all()
    pictures = db_session.query(ReceiptLineItem.product_image_url).all()
    assert len(pictures) == 30 and all(url for (url,) in pictures)


def test_too_many_items_are_refused_instead_of_dropped(client, user, db_session):
    items = _items(MAX_ITEMS_PER_RECEIPT + 1)

    response = client.post("/api/v1/receipts", json={"lineItems": items})

    assert response.status_code == 422
    assert db_session.query(Receipt).count() == 0


def test_receipt_without_items_still_works(client, user):
    response = client.post("/api/v1/receipts", json={"storeName": "Shop"})

    assert response.status_code == 201
    assert response.json()["lineItems"] == []


@pytest.mark.parametrize(
    ("quantities", "expected"),
    [([1] * 25, 25), ([12, 3], 15), ([None, 0, -1], 3), ([99, 99], 100)],
)
def test_scan_keeps_more_than_ten_items(
    user, db_session, monkeypatch, quantities, expected
):
    receipt = Receipt(
        id="r1", user_id="user-1", s3_object_key="k", status=ReceiptStatus.UPLOADED
    )
    db_session.add(receipt)
    db_session.commit()
    rows = [
        {"row_index": i, "item_description": f"Item {i}", "quantity": quantity}
        for i, quantity in enumerate(quantities)
    ]
    monkeypatch.setattr(
        receipt_service.textract_service,
        "analyze_document",
        lambda key: {"status": "success", "extracted_data": {"line_items": rows}},
    )

    processed = receipt_service.process_ocr(db_session, "r1", "user-1")

    assert len(processed.line_items) == expected


def _expense(fields):
    return {
        "ExpenseDocuments": [
            {
                "SummaryFields": [],
                "LineItemGroups": [
                    {
                        "LineItems": [
                            {
                                "LineItemExpenseFields": [
                                    {
                                        "Type": {"Text": kind},
                                        "ValueDetection": {"Text": text},
                                    }
                                    for kind, text in fields.items()
                                ]
                            }
                        ]
                    }
                ],
            }
        ]
    }


@pytest.mark.parametrize(
    ("text", "quantity"),
    [
        ("3", 3),
        ("12 PC", 12),
        ("2.00", 2),
        ("0.45 kg", 1),
        ("0", 1),
        ("each", 1),
        ("4796001234567", 1),
    ],
)
def test_quantity_is_read_as_whole_units(text, quantity):
    service = RealTextractService.__new__(RealTextractService)
    service.llm_service = None

    extracted = service._parse_textract_response(
        _expense({"ITEM": "Kettle", "QUANTITY": text})
    )

    assert extracted["line_items"][0]["quantity"] == quantity


# ── Export ───────────────────────────────────────────────────────────────────


def _receipt(receipt_id, user_id="user-1", **fields):
    return Receipt(
        id=receipt_id, user_id=user_id, status=ReceiptStatus.COMPLETED, **fields
    )


def test_export_contains_only_the_users_own_data(client, user, db_session):
    now = datetime(2026, 5, 1, tzinfo=timezone.utc)
    other = User(id="user-2", firebase_uid="uid-2", email="other@example.com")
    db_session.add_all(
        [
            other,
            _receipt("theirs00", "user-2", store_name="Theirs"),
            _receipt("deleted0", store_name="Deleted", deleted_at=now),
            _receipt(
                "mine0000",
                store_name="සතොස / ../Main",
                purchase_date=now,
                total_amount=1250.5,
                s3_object_key="users/user-1/a/front_x.JPG",
                ocr_raw_response="raw",
            ),
            ReceiptImage(
                id="i1",
                receipt_id="mine0000",
                s3_object_key="users/user-1/a/front_x.JPG",
                image_type="FRONT",
            ),
            ReceiptImage(
                id="i2",
                receipt_id="mine0000",
                s3_object_key="users/user-1/a/back_x.png",
                image_type="BACK",
            ),
            ReceiptLineItem(id="l1", receipt_id="mine0000", product_name="TV"),
            ReceiptLineItem(
                id="l2", receipt_id="mine0000", product_name="Gone", deleted_at=now
            ),
            ClaimDocument(
                id="claim000",
                receipt_id="mine0000",
                line_item_id="l1",
                issue_description="Broken",
                generated_pdf_s3_key="users/user-1/claims/c/claim.pdf",
            ),
        ]
    )
    db_session.commit()

    response = client.get("/api/v1/auth/me/export")

    assert response.status_code == 200
    body = response.json()
    assert body["data"]["profile"]["email"] == EMAIL
    (receipt,) = body["data"]["receipts"]
    assert receipt["store_name"] == "සතොස / ../Main"
    assert [i["product_name"] for i in receipt["items"]] == ["TV"]
    assert receipt["claims"][0]["issue_description"] == "Broken"
    folder = "files/2026-05-01_සතොස_Main_mine0000"
    paths = [
        f"{folder}/back.png",
        f"{folder}/front.jpg",
        f"{folder}/claim_claim000.pdf",
    ]
    assert [f["path"] for f in body["files"]] == paths
    assert receipt["images"] + [receipt["claims"][0]["pdf"]] == paths
    assert all("expires=3600" in f["url"] for f in body["files"])
    for hidden in ("Theirs", "other@", "Deleted", "Gone", "uid-1", "ocr_raw"):
        assert hidden not in response.text


def test_export_of_an_empty_account(client, user):
    body = client.get("/api/v1/auth/me/export").json()

    assert body["data"]["receipts"] == [] and body["files"] == []


def test_export_needs_an_account(client):
    app.dependency_overrides[get_current_user] = lambda: {"uid": "nobody"}
    assert client.get("/api/v1/auth/me/export").status_code == 404
    app.dependency_overrides.pop(get_current_user, None)
    assert client.get("/api/v1/auth/me/export").status_code == 401


# ── Logs ─────────────────────────────────────────────────────────────────────


def test_logs_leave_out_personal_details(client, db_session, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    app.dependency_overrides[get_current_user] = lambda: {
        "uid": "uid-9",
        "email": EMAIL,
    }
    details = {
        "store_name": "Secret Store",
        "vendor_phone": "0112345678",
        "vendor_email": "shop@secret.example",
        "vendor_address": "42 Hidden Lane",
        "purchase_date": "not-a-date-77",
        "line_items": [{"item_description": "Private Kettle"}],
    }
    monkeypatch.setattr(
        receipt_service.textract_service,
        "analyze_document",
        lambda key: {"status": "success", "extracted_data": dict(details)},
    )
    try:
        client.post("/api/v1/auth/register", json={"full_name": "Hidden Name"})
        scan = client.post(
            "/api/v1/receipts/ocr-extract",
            files={
                "front_image": ("my-secret-file.png", b"\x89PNG\r\n\x1a\n", "image/png")
            },
        )
        assert scan.json()["ocrStatus"] == "success"
        created = client.post(
            "/api/v1/receipts",
            json={
                "storeName": "Secret Store",
                "s3ObjectKey": scan.json()["s3ObjectKey"],
                "lineItems": [{"productName": "Private Kettle"}] * 2,
            },
        )
        assert created.status_code == 201
        bad = client.post("/api/v1/receipts", json={"totalAmount": "bad-value-55"})
        assert bad.status_code == 422
        client.post("/api/v1/products/image-search", json={"query": "Private Kettle"})
        client.get("/api/v1/auth/me/export")
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    # What the test client itself logs doesn't come from the app.
    logs = "\n".join(
        r.getMessage() for r in caplog.records if r.name.startswith(("app", "httpx"))
    )
    assert "Created receipt" in logs
    for private in (
        EMAIL,
        "Hidden",
        "Secret",
        "secret",
        "0112345678",
        "not-a-date",
        "Kettle",
        "bad-value",
    ):
        assert private not in logs


def test_database_errors_do_not_log_the_data(client, user, caplog, monkeypatch):
    def fail(*args):
        raise IntegrityError("INSERT", {"email": EMAIL}, Exception(f"({EMAIL}) exists"))

    monkeypatch.setattr(receipt_service, "create_receipt", fail)

    assert client.post("/api/v1/receipts", json={}).status_code == 500

    assert "Database error on /api/v1/receipts" in caplog.text
    assert EMAIL not in caplog.text
