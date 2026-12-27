"""
Export service - Gives users a copy of everything stored about them.
"""

import re
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy.orm import Session, selectinload

from app.models import Receipt, User
from app.models.claim_document import ClaimDocument
from app.models.receipt_image import ReceiptImage
from app.models.receipt_line_item import ReceiptLineItem

# Long enough for the app to download every file on a slow connection.
FILE_LINK_SECONDS = 3600

# Internal details that mean nothing outside the service.
_SKIPPED_COLUMNS = {
    "user_id",
    "receipt_id",
    "firebase_uid",
    "fcm_token",
    "s3_object_key",
    "generated_pdf_s3_key",
    "ocr_raw_response",
    "ocr_retry_count",
    "last_ocr_attempt_at",
    "synced_at",
    "deleted_at",
}


def _columns(row: Any) -> dict[str, Any]:
    """Return a database row as a dict, without the internal columns."""
    return {
        column.key: getattr(row, column.key)
        for column in row.__table__.columns
        if column.key not in _SKIPPED_COLUMNS
    }


def _folder_name(receipt: Receipt) -> str:
    """Name a receipt's folder so that it can be recognised, and is unique."""
    date = f"{receipt.purchase_date:%Y-%m-%d}" if receipt.purchase_date else "undated"
    # Keeps letters of every script, including the marks that Sinhala and Tamil use.
    store = re.sub(r'[\x00-\x1f<>:"/\\|?*.\s]+', "_", str(receipt.store_name or ""))
    return "_".join(
        part for part in (date, store.strip("_")[:40], str(receipt.id)[:8]) if part
    )


def export_user_data(db: Session, user: User, s3_service: Any) -> dict[str, Any]:
    """
    Collect a user's data, with temporary links to their files.

    The app downloads the files itself and puts everything in a ZIP file, so
    large accounts don't tie up the server. ``files`` holds each file's path in
    that ZIP and its link.

    Defect photos are left out, because they are in the claim PDFs.
    """
    receipts = (
        db.query(Receipt)
        .options(
            selectinload(Receipt.images),
            selectinload(Receipt.line_items),
            selectinload(Receipt.claim_documents),
        )
        .filter(Receipt.user_id == user.id, Receipt.deleted_at.is_(None))
        .order_by(Receipt.created_at)
        .all()
    )

    files: list[dict[str, str]] = []

    def add_file(folder: str, name: str, key: Any) -> str:
        path = f"files/{folder}/{name}{PurePosixPath(key).suffix.lower()}"
        url = s3_service.generate_presigned_url(key, expiration=FILE_LINK_SECONDS)
        files.append({"path": path, "url": url})
        return path

    def export_claim(claim: ClaimDocument, folder: str) -> dict[str, Any]:
        data = _columns(claim)
        if claim.generated_pdf_s3_key:
            name = f"claim_{str(claim.id)[:8]}"
            data["pdf"] = add_file(folder, name, claim.generated_pdf_s3_key)
        return data

    def export_receipt(receipt: Receipt) -> dict[str, Any]:
        folder = _folder_name(receipt)
        images: list[ReceiptImage] = [i for i in receipt.images if not i.deleted_at]
        keys = {image.s3_object_key: str(image.image_type).lower() for image in images}
        if receipt.s3_object_key:
            keys.setdefault(receipt.s3_object_key, "receipt")
        items: list[ReceiptLineItem] = receipt.line_items
        claims: list[ClaimDocument] = receipt.claim_documents
        return {
            **_columns(receipt),
            "images": [add_file(folder, name, key) for key, name in keys.items()],
            "items": [_columns(item) for item in items if not item.deleted_at],
            "claims": [
                export_claim(claim, folder) for claim in claims if not claim.deleted_at
            ],
        }

    preferences = user.notification_preferences
    data = {
        "exported_at": datetime.now(timezone.utc),
        "profile": _columns(user),
        "notification_settings": _columns(preferences) if preferences else None,
        "receipts": [export_receipt(receipt) for receipt in receipts],
    }
    return {"data": data, "files": files}
