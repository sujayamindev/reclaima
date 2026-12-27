"""Integration-style service tests for receipt, notification, and deletion flows."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models import (
    ClaimDefectImage,
    ClaimDocument,
    Receipt,
    ReceiptImage,
    ReceiptLineItem,
    ReceiptStatus,
    User,
)
from app.models.notification_preference import UserNotificationPreferences
from app.schemas import ReceiptCreate, ReceiptLineItemUpdate, ReceiptUpdate
from app.services.deletion_service import DeletionService
from app.services.notification_service import NotificationService, _reminder_hour
from app.services.receipt_service import ReceiptService
from app.services.s3_service import MockS3Service
from app.services.user_service import UserService


class _DummyLLM:
    def clean_receipt_notes(self, text: str) -> str:
        return f"clean:{text}"


class _StubTextract:
    def __init__(self, responses_by_token: dict[str, dict] | None = None) -> None:
        self.responses_by_token = responses_by_token or {}

    def analyze_document(self, s3_object_key: str) -> dict:
        for token, result in self.responses_by_token.items():
            if token in s3_object_key:
                return result
        return {"status": "failed", "extracted_data": {}}


class _StubProductImageService:
    def search_product_image_sync(self, query: str):
        return {"imageUrl": f"https://img.local/{query.replace(' ', '-')}"}


def _create_user(db_session, uid: str = "test-firebase-uid") -> User:
    user = User(
        id=str(uuid.uuid4()),
        firebase_uid=uid,
        email=f"{uid}@example.com",
        display_name="Test User",
        fcm_token="fcm-token-1",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def _make_receipt_service(
    textract_map: dict[str, dict] | None = None,
) -> ReceiptService:
    service = ReceiptService.__new__(ReceiptService)
    service.llm_service = _DummyLLM()
    service.s3_service = MockS3Service("unit-test-bucket")
    service.textract_service = _StubTextract(textract_map)
    service.product_image_service = _StubProductImageService()
    return service


def test_receipt_crud_and_list_flow(db_session) -> None:
    user = _create_user(db_session)
    service = _make_receipt_service()

    manual = service.create_receipt(
        db_session,
        str(user.id),
        ReceiptCreate(store_name="Manual Store", total_amount=45.6),
    )
    assert manual.status == ReceiptStatus.MANUAL_ENTRY

    with_images = service.create_receipt(
        db_session,
        str(user.id),
        ReceiptCreate(
            store_name="Image Store",
            s3_object_key="users/u/r/front.jpg",
            back_image_s3_key="users/u/r/back.jpg",
        ),
    )
    assert with_images.status == ReceiptStatus.COMPLETED
    assert len(with_images.images) == 2

    receipts, total = service.list_receipts(db_session, str(user.id), skip=0, limit=50)
    assert total == 2
    assert len(receipts) == 2

    updated = service.update_receipt(
        db_session,
        str(manual.id),
        str(user.id),
        ReceiptUpdate(store_name="Renamed Store"),
    )
    assert updated is not None
    assert updated.store_name == "Renamed Store"

    assert service.get_receipt_image_url(db_session, str(with_images.id), str(user.id))
    assert service.delete_receipt(db_session, str(manual.id), str(user.id))


def test_extract_ocr_from_file_and_multi_file_merge(db_session) -> None:
    user = _create_user(db_session, uid="ocr-user")
    service = _make_receipt_service(
        textract_map={
            "front_": {
                "status": "success",
                "extracted_data": {
                    "store_name": "Front Store",
                    "purchase_date": "2026-01-10",
                    "total_amount": "100.25",
                    "line_items": [{"item_description": "Front Item", "quantity": 1}],
                    "remarks": "front note",
                },
            },
            "back_": {
                "status": "success",
                "extracted_data": {
                    "line_items": [{"item_description": "Back Item", "quantity": 1}],
                    "warranty_notes": "back warranty",
                },
            },
            "single": {
                "status": "success",
                "extracted_data": {
                    "store_name": "Single Store",
                    "purchase_date": "bad-date",
                    "total_amount": "not-number",
                    "line_items": [{"item_description": "Only Item", "quantity": 1}],
                },
            },
        }
    )

    single = service.extract_ocr_from_file(
        user_id=str(user.id),
        file_content=b"front",
        file_name="single.jpg",
        content_type="image/jpeg",
    )
    assert single["ocr_status"] == "success"
    assert single["store_name"] == "Single Store"
    assert single["purchase_date"] is None
    assert single["total_amount"] is None

    merged = service.extract_ocr_from_files(
        user_id=str(user.id),
        front_image_data=(b"f", "scan.jpg", "image/jpeg"),
        back_image_data=(b"b", "scan.jpg", "image/jpeg"),
    )
    assert merged["ocr_status"] == "success"
    assert merged["store_name"] == "Front Store"
    assert merged["s3_object_key"] is not None
    assert merged["back_image_s3_key"] is not None
    assert len(merged["line_items"]) == 2


def test_process_ocr_and_line_item_crud(db_session) -> None:
    user = _create_user(db_session, uid="ocr-process-user")
    service = _make_receipt_service(
        textract_map={
            "success": {
                "status": "success",
                "extracted_data": {
                    "store_name": "OCR Store",
                    "purchase_date": "2026-02-01",
                    "total_amount": "150.00",
                    "currency": "USD",
                    "remarks": "raw remarks",
                    "warranty_notes": "raw warranty",
                    "product_name": "Laptop Pro",
                    "warranty_period_months": 24,
                    "line_items": [
                        {
                            "row_index": 0,
                            "item_description": "Laptop Pro",
                            "quantity": 2,
                            "unit_price": 75.0,
                            "warranty_period_months": 24,
                        }
                    ],
                },
            },
            "failed": {"status": "failed", "extracted_data": {}},
        }
    )

    receipt = Receipt(
        id=str(uuid.uuid4()),
        user_id=str(user.id),
        s3_object_key="users/u/success.jpg",
        status=ReceiptStatus.PROCESSING,
        store_name="Before",
        purchase_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    db_session.add(receipt)
    db_session.commit()

    processed = service.process_ocr(db_session, str(receipt.id), str(user.id))
    assert processed is not None
    assert processed.status == ReceiptStatus.COMPLETED
    assert processed.store_name == "OCR Store"
    assert len(processed.line_items) == 2
    assert processed.line_items[0].product_image_url.startswith("https://img.local")

    created_item = service.create_line_item(
        db_session,
        str(receipt.id),
        str(user.id),
        ReceiptLineItemUpdate(
            item_description="Mouse",
            product_name="Wireless Mouse",
            warranty_period_months=12,
            return_period_days=14,
            unit_price=25.50,
        ),
    )
    assert created_item is not None
    assert created_item.warranty_expiry_date is not None

    updated_item = service.update_line_item(
        db_session,
        str(receipt.id),
        str(created_item.id),
        str(user.id),
        ReceiptLineItemUpdate(product_name="Wireless Mouse V2", return_period_days=30),
    )
    assert updated_item is not None
    assert updated_item.return_expiry_date is not None

    claim = ClaimDocument(
        id=str(uuid.uuid4()),
        receipt_id=str(receipt.id),
        line_item_id=str(created_item.id),
        issue_description="Broken",
    )
    db_session.add(claim)
    db_session.commit()

    assert service.delete_line_item(
        db_session, str(receipt.id), str(created_item.id), str(user.id)
    )

    failed_receipt = Receipt(
        id=str(uuid.uuid4()),
        user_id=str(user.id),
        s3_object_key="users/u/failed.jpg",
        status=ReceiptStatus.PROCESSING,
    )
    db_session.add(failed_receipt)
    db_session.commit()

    failed = service.process_ocr(db_session, str(failed_receipt.id), str(user.id))
    assert failed is not None
    assert failed.status == ReceiptStatus.OCR_FAILED


def test_notification_service_and_reminder_logic(db_session) -> None:
    user = _create_user(db_session, uid="notify-user")
    service = NotificationService()

    prefs = service.get_or_create_preferences(db_session, str(user.id))
    assert prefs.user_id == str(user.id)

    prefs = service.update_preferences(
        db_session,
        str(user.id),
        {
            "warranty_reminders_enabled": True,
            "return_reminders_enabled": True,
            "warranty_lead_days": 5,
        },
    )
    assert prefs.warranty_lead_days == 5

    service.update_fcm_token(db_session, str(user.id), "new-token")
    db_user = db_session.query(User).filter(User.id == str(user.id)).first()
    assert db_user is not None
    assert db_user.fcm_token == "new-token"

    receipt = Receipt(
        id=str(uuid.uuid4()),
        user_id=str(user.id),
        store_name="Notify Store",
        purchase_date=datetime.now(timezone.utc) - timedelta(days=1),
        status=ReceiptStatus.COMPLETED,
    )
    db_session.add(receipt)
    db_session.flush()

    warranty_target = datetime.now(timezone.utc) + timedelta(days=5)
    return_target = datetime.now(timezone.utc) + timedelta(days=3)

    warranty_item = ReceiptLineItem(
        id=str(uuid.uuid4()),
        receipt_id=str(receipt.id),
        row_index=0,
        item_description="Warranty Product",
        warranty_expiry_date=warranty_target,
        warranty_period_months=12,
    )
    return_item = ReceiptLineItem(
        id=str(uuid.uuid4()),
        receipt_id=str(receipt.id),
        row_index=1,
        item_description="Return Product",
        return_expiry_date=return_target,
        return_period_days=30,
    )
    disabled_warranty_item = ReceiptLineItem(
        id=str(uuid.uuid4()),
        receipt_id=str(receipt.id),
        row_index=2,
        item_description="Disabled Warranty",
        warranty_expiry_date=warranty_target,
        warranty_period_months=12,
        warranty_reminder_enabled=False,
    )
    disabled_return_item = ReceiptLineItem(
        id=str(uuid.uuid4()),
        receipt_id=str(receipt.id),
        row_index=3,
        item_description="Disabled Return",
        return_expiry_date=return_target,
        return_period_days=30,
        return_reminder_enabled=False,
    )
    db_session.add(warranty_item)
    db_session.add(return_item)
    db_session.add(disabled_warranty_item)
    db_session.add(disabled_return_item)
    db_session.commit()

    sent_payloads = []

    def _capture_send(**kwargs):
        sent_payloads.append(kwargs)
        return True

    service.send_fcm = _capture_send  # type: ignore[assignment]

    now = datetime.now(timezone.utc).replace(hour=3)
    service._send_expiry_reminders(db_session, kind="warranty", now=now)
    service._send_expiry_reminders(db_session, kind="return", now=now)

    # Should only send 2 payloads (1 warranty, 1 return), not 4.
    assert len(sent_payloads) == 2
    assert any(p["data"]["type"] == "warranty" for p in sent_payloads)
    assert any(p["data"]["type"] == "return" for p in sent_payloads)


def test_deletion_service_hard_delete_job(db_session) -> None:
    user = _create_user(db_session, uid="delete-user")
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=40)

    receipt = Receipt(
        id=str(uuid.uuid4()),
        user_id=str(user.id),
        s3_object_key="old-receipt-key",
        store_name="Old Store",
        status=ReceiptStatus.COMPLETED,
        deleted_at=old,
    )
    db_session.add(receipt)
    db_session.flush()

    receipt_img_front = ReceiptImage(
        id=str(uuid.uuid4()),
        receipt_id=str(receipt.id),
        s3_object_key="old-receipt-front-key",
        image_type="FRONT",
    )
    receipt_img_back = ReceiptImage(
        id=str(uuid.uuid4()),
        receipt_id=str(receipt.id),
        s3_object_key="old-receipt-back-key",
        image_type="BACK",
    )
    db_session.add(receipt_img_front)
    db_session.add(receipt_img_back)

    item = ReceiptLineItem(
        id=str(uuid.uuid4()),
        receipt_id=str(receipt.id),
        row_index=0,
        item_description="Old Item",
        deleted_at=old,
    )
    db_session.add(item)
    db_session.flush()

    claim = ClaimDocument(
        id=str(uuid.uuid4()),
        receipt_id=str(receipt.id),
        line_item_id=str(item.id),
        issue_description="Old issue",
        generated_pdf_s3_key="old-claim-pdf",
        deleted_at=old,
    )
    db_session.add(claim)
    db_session.flush()

    claim_img = ClaimDefectImage(
        id=str(uuid.uuid4()),
        claim_id=str(claim.id),
        s3_object_key="old-claim-defect-img",
    )
    db_session.add(claim_img)

    user.deleted_at = old  # type: ignore[assignment]
    db_session.commit()

    s3 = MockS3Service("delete-bucket")
    s3.upload_file(b"r", "old-receipt-key", "image/jpeg")
    s3.upload_file(b"c", "old-claim-pdf", "application/pdf")
    s3.upload_file(b"rf", "old-receipt-front-key", "image/jpeg")
    s3.upload_file(b"rb", "old-receipt-back-key", "image/jpeg")
    s3.upload_file(b"ci", "old-claim-defect-img", "image/jpeg")

    deletion = DeletionService(s3)
    results = deletion.run_hard_delete_job(db_session)

    assert results["claims"] == 1
    assert results["line_items"] == 1
    assert results["receipts"] == 1
    assert results["users"] == 1
    assert results["total"] == 4

    assert not s3.file_exists("old-receipt-key")
    assert not s3.file_exists("old-claim-pdf")
    assert not s3.file_exists("old-receipt-front-key")
    assert not s3.file_exists("old-receipt-back-key")
    assert not s3.file_exists("old-claim-defect-img")


@pytest.mark.parametrize(
    ("start", "end", "offset", "expected"),
    [
        (None, None, 330, 3),
        # 03:00 UTC is 08:30 in Sri Lanka, so the default quiet hours are over.
        (22, 8, 330, 3),
        # Sent when quiet hours end instead of being dropped.
        (22, 10, 330, 5),
        (22, 8, None, 8),
        (22, 8, -300, 13),
        (3, 2, 0, 2),
    ],
)
def test_quiet_hours_delay_reminders(start, end, offset, expected) -> None:
    prefs = UserNotificationPreferences(
        quiet_hours_start=start, quiet_hours_end=end, utc_offset_minutes=offset
    )
    assert _reminder_hour(prefs) == expected


def test_reminder_is_sent_once_a_day_with_quiet_hours(db_session) -> None:
    user = _create_user(db_session, uid="quiet-user")
    service = NotificationService()
    service.update_fcm_token(db_session, str(user.id), "token")
    service.update_preferences(
        db_session,
        str(user.id),
        {"quiet_hours_start": 22, "quiet_hours_end": 10, "utc_offset_minutes": 330},
    )
    midnight = datetime.now(timezone.utc).replace(hour=0)
    receipt = Receipt(
        id=str(uuid.uuid4()), user_id=str(user.id), status=ReceiptStatus.COMPLETED
    )
    db_session.add(receipt)
    db_session.flush()
    db_session.add(
        ReceiptLineItem(
            id=str(uuid.uuid4()),
            receipt_id=str(receipt.id),
            row_index=0,
            item_description="Mouse",
            warranty_expiry_date=midnight + timedelta(days=30),
        )
    )
    db_session.commit()

    sent_hours = []
    for hour in range(24):
        service.send_fcm = lambda **_: sent_hours.append(hour)  # type: ignore
        service._send_expiry_reminders(
            db_session, kind="warranty", now=midnight.replace(hour=hour)
        )
    assert sent_hours == [5]


def test_quiet_hours_can_be_turned_off(db_session) -> None:
    user = _create_user(db_session, uid="quiet-off-user")
    service = NotificationService()
    service.update_preferences(
        db_session, str(user.id), {"quiet_hours_start": 22, "quiet_hours_end": 8}
    )
    prefs = service.update_preferences(
        db_session,
        str(user.id),
        {
            "quiet_hours_start": None,
            "quiet_hours_end": None,
            "warranty_lead_days": None,
        },
    )
    assert prefs.quiet_hours_start is None
    assert prefs.quiet_hours_end is None
    assert prefs.warranty_lead_days == 30


class _FailingS3(MockS3Service):
    """S3 that can't delete the given files."""

    def __init__(self, broken):
        super().__init__("bucket")
        self.broken = broken

    def delete_files_bulk(self, object_keys):
        results = super().delete_files_bulk(
            [k for k in object_keys if k not in self.broken]
        )
        return results | {k: False for k in object_keys if k in self.broken}


def test_records_are_kept_until_their_files_are_deleted(db_session) -> None:
    old = datetime.now(timezone.utc) - timedelta(days=40)
    user = _create_user(db_session, uid="retry-user")
    prefix = f"users/{user.id}"
    keys = [f"{prefix}/receipts/a/r.jpg", f"{prefix}/claims/c/claim.pdf"]
    receipt = Receipt(
        id=str(uuid.uuid4()),
        user_id=str(user.id),
        s3_object_key=keys[0],
        status=ReceiptStatus.COMPLETED,
        deleted_at=old,
    )
    db_session.add(receipt)
    db_session.flush()
    item = ReceiptLineItem(
        id=str(uuid.uuid4()),
        receipt_id=str(receipt.id),
        row_index=0,
        item_description="Item",
        deleted_at=old,
    )
    db_session.add(item)
    db_session.flush()
    db_session.add(
        ClaimDocument(
            id=str(uuid.uuid4()),
            receipt_id=str(receipt.id),
            line_item_id=str(item.id),
            issue_description="Issue",
            generated_pdf_s3_key=keys[1],
            deleted_at=old,
        )
    )
    user.deleted_at = old  # type: ignore[assignment]
    db_session.commit()

    s3 = _FailingS3(broken={keys[1]})
    for key in [*keys, f"{prefix}/receipts/b/unsaved.jpg"]:
        s3.upload_file(b"x", key)

    assert DeletionService(s3).run_hard_delete_job(db_session)["total"] == 0
    assert db_session.query(ClaimDocument).count() == 1

    s3.broken = set()
    DeletionService(s3).run_hard_delete_job(db_session)
    assert db_session.query(User).count() == 0
    assert db_session.query(ClaimDocument).count() == 0
    assert s3.storage == {}


def test_only_old_unsaved_scans_are_deleted(db_session) -> None:
    user = _create_user(db_session, uid="scan-user")
    folder = f"users/{user.id}/receipts"
    s3 = MockS3Service("bucket")
    old = datetime.now(timezone.utc) - timedelta(days=8)

    names = ["saved", "saved-back", "deleted", "unsaved", "recent"]
    keys = {name: f"{folder}/{name}/scan.jpg" for name in names}
    keys["claim"] = f"users/{user.id}/claims/c/claim.pdf"
    keys["other-environment"] = "users/unknown/receipts/s/scan.jpg"
    for name, key in keys.items():
        s3.upload_file(b"x", key)
        if name != "recent":
            s3.modified[key] = old

    saved = Receipt(
        id=str(uuid.uuid4()),
        user_id=str(user.id),
        s3_object_key=keys["saved"],
        status=ReceiptStatus.COMPLETED,
    )
    deleted = Receipt(
        id=str(uuid.uuid4()),
        user_id=str(user.id),
        s3_object_key=keys["deleted"],
        status=ReceiptStatus.COMPLETED,
        deleted_at=datetime.now(timezone.utc),
    )
    db_session.add_all([saved, deleted])
    db_session.flush()
    db_session.add(
        ReceiptImage(
            id=str(uuid.uuid4()),
            receipt_id=str(saved.id),
            s3_object_key=keys["saved-back"],
            image_type="BACK",
        )
    )
    db_session.commit()

    assert DeletionService(s3).delete_unsaved_scans(db_session) == 1
    assert set(keys.values()) - set(s3.storage) == {keys["unsaved"]}


def test_signing_in_again_restores_a_deleted_account(db_session) -> None:
    service = UserService()
    user = service.create_or_get_user(db_session, "uid-back", "back@example.com")
    service.delete_user(db_session, str(user.id))
    assert service.get_user_by_firebase_uid(db_session, "uid-back") is None

    restored = service.create_or_get_user(db_session, "uid-back", "back@example.com")
    assert restored.id == user.id
    assert service.get_user_by_firebase_uid(db_session, "uid-back") is not None
