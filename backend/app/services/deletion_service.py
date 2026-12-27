"""
Hard Delete Service for GDPR Compliance.

Implements permanent deletion of soft-deleted records after retention period (30 days).
Includes S3 file cleanup to ensure complete data removal.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Set

from sqlalchemy import and_
from sqlalchemy.orm import Session

from app.models.claim_defect_image import ClaimDefectImage
from app.models.claim_document import ClaimDocument
from app.models.receipt import Receipt
from app.models.receipt_image import ReceiptImage
from app.models.receipt_line_item import ReceiptLineItem
from app.models.user import User

logger = logging.getLogger(__name__)


class DeletionService:
    """Service for hard deleting soft-deleted records after retention period."""

    def __init__(self, s3_service):
        """
        Initialize deletion service.

        Args:
            s3_service: S3 service instance for file cleanup
        """
        self.s3_service = s3_service
        self.retention_days = 30
        self.unsaved_scan_days = 7

    def get_retention_cutoff(self) -> datetime:
        """
        Get the cutoff datetime for hard deletion.

        Returns:
            Datetime 30 days ago from now
        """
        return datetime.now(timezone.utc) - timedelta(days=self.retention_days)

    def _delete_files(self, keys: List[str]) -> Set[str]:
        """
        Delete files from S3.

        Returns:
            Keys that could not be deleted. Their records must be kept, so the
            next run tries again instead of leaving files nobody can find.
        """
        if not keys:
            return set()
        results = self.s3_service.delete_files_bulk(keys)
        failed = {key for key in keys if not results.get(key)}
        logger.info(f"Deleted {len(keys) - len(failed)}/{len(keys)} files from S3")
        return failed

    def _claim_files(self, db: Session, claim: ClaimDocument) -> List[str]:
        """Return the S3 keys of a claim's PDF and defect images."""
        images = (
            db.query(ClaimDefectImage)
            .filter(ClaimDefectImage.claim_id == claim.id)
            .all()
        )
        keys = [claim.generated_pdf_s3_key, *(img.s3_object_key for img in images)]
        return [str(key) for key in keys if key]

    def _receipt_files(self, db: Session, receipt: Receipt) -> List[str]:
        """Return the S3 keys of a receipt and of any claims still attached to it."""
        images = (
            db.query(ReceiptImage).filter(ReceiptImage.receipt_id == receipt.id).all()
        )
        claims = (
            db.query(ClaimDocument).filter(ClaimDocument.receipt_id == receipt.id).all()
        )
        keys = [receipt.s3_object_key, *(img.s3_object_key for img in images)]
        claim_keys = [key for claim in claims for key in self._claim_files(db, claim)]
        return [str(key) for key in keys if key] + claim_keys

    def hard_delete_claims(self, db: Session) -> int:
        """
        Hard delete claim documents that were soft-deleted > 30 days ago.
        Also deletes associated PDF files and defect images from S3.

        Args:
            db: Database session

        Returns:
            Number of claims permanently deleted
        """
        cutoff = self.get_retention_cutoff()

        # Find claims to delete
        claims_to_delete = (
            db.query(ClaimDocument)
            .filter(
                and_(
                    ClaimDocument.deleted_at.isnot(None),
                    ClaimDocument.deleted_at < cutoff,
                )
            )
            .all()
        )

        if not claims_to_delete:
            logger.info("No claims to hard delete")
            return 0

        deleted_count = 0

        try:
            files = {str(c.id): self._claim_files(db, c) for c in claims_to_delete}
            failed = self._delete_files([k for keys in files.values() for k in keys])

            for claim in claims_to_delete:
                if failed.intersection(files[str(claim.id)]):
                    continue
                db.delete(claim)
                deleted_count += 1

            db.commit()
            logger.info(f"Hard deleted {deleted_count} claim documents")

        except Exception as e:
            db.rollback()
            logger.error(f"Failed to hard delete claims: {e}")
            raise

        return deleted_count

    def hard_delete_line_items(self, db: Session) -> int:
        """
        Hard delete line items that were soft-deleted > 30 days ago.

        Args:
            db: Database session

        Returns:
            Number of line items permanently deleted
        """
        cutoff = self.get_retention_cutoff()

        # Find line items to delete
        items_to_delete = (
            db.query(ReceiptLineItem)
            .filter(
                and_(
                    ReceiptLineItem.deleted_at.isnot(None),
                    ReceiptLineItem.deleted_at < cutoff,
                    # Deleting the item would also delete a claim that was kept
                    # because its files could not be deleted yet.
                    ~db.query(ClaimDocument)
                    .filter(
                        ClaimDocument.line_item_id == ReceiptLineItem.id,
                        ClaimDocument.deleted_at < cutoff,
                    )
                    .exists(),
                )
            )
            .all()
        )

        if not items_to_delete:
            logger.info("No line items to hard delete")
            return 0

        deleted_count = 0

        try:
            for item in items_to_delete:
                db.delete(item)
                deleted_count += 1

            db.commit()
            logger.info(f"Hard deleted {deleted_count} line items")

        except Exception as e:
            db.rollback()
            logger.error(f"Failed to hard delete line items: {e}")
            raise

        return deleted_count

    def hard_delete_receipts(self, db: Session) -> int:
        """
        Hard delete receipts that were soft-deleted > 30 days ago.
        Also deletes associated image files from S3.

        Args:
            db: Database session

        Returns:
            Number of receipts permanently deleted
        """
        cutoff = self.get_retention_cutoff()

        # Find receipts to delete
        receipts_to_delete = (
            db.query(Receipt)
            .filter(and_(Receipt.deleted_at.isnot(None), Receipt.deleted_at < cutoff))
            .all()
        )

        if not receipts_to_delete:
            logger.info("No receipts to hard delete")
            return 0

        deleted_count = 0

        try:
            files = {str(r.id): self._receipt_files(db, r) for r in receipts_to_delete}
            failed = self._delete_files([k for keys in files.values() for k in keys])

            for receipt in receipts_to_delete:
                if failed.intersection(files[str(receipt.id)]):
                    continue
                db.delete(receipt)
                deleted_count += 1

            db.commit()
            logger.info(f"Hard deleted {deleted_count} receipts")

        except Exception as e:
            db.rollback()
            logger.error(f"Failed to hard delete receipts: {e}")
            raise

        return deleted_count

    def hard_delete_users(self, db: Session) -> int:
        """
        Hard delete users that were soft-deleted > 30 days ago, with every file
        stored under their S3 prefix. That includes scans they never saved.

        Args:
            db: Database session

        Returns:
            Number of users permanently deleted
        """
        cutoff = self.get_retention_cutoff()

        # Find users to delete
        users_to_delete = (
            db.query(User)
            .filter(and_(User.deleted_at.isnot(None), User.deleted_at < cutoff))
            .all()
        )

        if not users_to_delete:
            logger.info("No users to hard delete")
            return 0

        deleted_count = 0

        try:
            for user in users_to_delete:
                # A receipt that is still here is waiting for its files.
                pending = (
                    db.query(Receipt.id)
                    .filter(Receipt.user_id == user.id, Receipt.deleted_at < cutoff)
                    .first()
                )
                stored = self.s3_service.list_files(f"users/{user.id}/")
                if pending or self._delete_files([key for key, _ in stored]):
                    logger.warning(f"Keeping user {user.id}: some files remain in S3")
                    continue
                db.delete(user)
                deleted_count += 1

            db.commit()
            logger.info(f"Hard deleted {deleted_count} users")

        except Exception as e:
            db.rollback()
            logger.error(f"Failed to hard delete users: {e}")
            raise

        return deleted_count

    def delete_unsaved_scans(self, db: Session) -> int:
        """
        Delete receipt scans that were uploaded but never saved.

        Files are uploaded when the app reads them, before the user saves the
        receipt. Only folders of users in this database are checked, so another
        environment that shares the bucket is not affected.

        Returns:
            Number of files deleted
        """
        cutoff = datetime.now(timezone.utc) - timedelta(days=self.unsaved_scan_days)
        deleted_count = 0

        for (user_id,) in db.query(User.id).all():
            old_files = [
                key
                for key, modified in self.s3_service.list_files(
                    f"users/{user_id}/receipts/"
                )
                if modified < cutoff
            ]
            if not old_files:
                continue

            # Includes soft-deleted receipts, which keep their files for 30 days.
            saved = {
                key
                for (key,) in db.query(Receipt.s3_object_key).filter(
                    Receipt.user_id == user_id
                )
            } | {
                key
                for (key,) in db.query(ReceiptImage.s3_object_key)
                .join(Receipt, Receipt.id == ReceiptImage.receipt_id)
                .filter(Receipt.user_id == user_id)
            }
            unsaved = [key for key in old_files if key not in saved]
            deleted_count += len(unsaved) - len(self._delete_files(unsaved))

        logger.info(f"Deleted {deleted_count} unsaved scans")
        return deleted_count

    def run_hard_delete_job(self, db: Session) -> Dict[str, int]:
        """
        Run complete hard delete job for all entity types.
        Deletes in order: claims → line_items → receipts → users (children first).

        Args:
            db: Database session

        Returns:
            Dictionary with counts of deleted records per entity type
        """
        logger.info("Starting hard delete job")
        start_time = datetime.now(timezone.utc)

        results = {"claims": 0, "line_items": 0, "receipts": 0, "users": 0, "total": 0}

        try:
            # Delete in order: children first to avoid FK constraints
            results["claims"] = self.hard_delete_claims(db)
            results["line_items"] = self.hard_delete_line_items(db)
            results["receipts"] = self.hard_delete_receipts(db)
            results["users"] = self.hard_delete_users(db)

            results["total"] = sum(
                [
                    results["claims"],
                    results["line_items"],
                    results["receipts"],
                    results["users"],
                ]
            )

            duration = (datetime.now(timezone.utc) - start_time).total_seconds()

            logger.info(
                f"Hard delete job completed in {duration:.2f}s. "
                f"Deleted: {results['total']} records "
                f"({results['users']} users, {results['receipts']} receipts, "
                f"{results['line_items']} line items, {results['claims']} claims)"
            )

        except Exception as e:
            logger.error(f"Hard delete job failed: {e}")
            raise

        return results


def run_hard_delete_cleanup() -> None:
    """
    Daily scheduler job — permanently delete records soft-deleted 30+ days ago.
    Includes S3 file cleanup for GDPR compliance.
    """
    from app.core.config import settings
    from app.db.session import SessionLocal
    from app.services.s3_service import get_s3_service

    db = SessionLocal()
    try:
        # Get S3 service
        s3_service = get_s3_service(
            bucket_name=settings.AWS_S3_BUCKET,
            use_mock=settings.USE_MOCK_AWS,
            region=settings.AWS_REGION,
        )

        # Create deletion service and run job
        service = DeletionService(s3_service)
        results = service.run_hard_delete_job(db)

        logger.info(
            f"Hard-delete cleanup: {results['total']} total records removed "
            f"({results['users']} users, {results['receipts']} receipts, "
            f"{results['line_items']} line items, {results['claims']} claims)"
        )
        service.delete_unsaved_scans(db)
    except Exception as exc:
        db.rollback()
        logger.exception(f"Hard-delete cleanup failed: {exc}")
    finally:
        db.close()
