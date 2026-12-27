"""
Mock AWS S3 Service for development.
Simulates S3 operations without requiring real AWS credentials.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)


def loggable_key(object_key: str) -> str:
    """Return an S3 key without its file name, which the user may have chosen."""
    return object_key.rpartition("/")[0]


class MockS3Service:
    """Mock S3 service for development without AWS credentials."""

    def __init__(self, bucket_name: str):
        """
        Initialize mock S3 service.

        Args:
            bucket_name: S3 bucket name (simulated)
        """
        self.bucket_name = bucket_name
        self.storage: dict[str, bytes] = {}  # In-memory storage
        self.modified: dict[str, datetime] = {}
        logger.info(f"MockS3Service initialized for bucket: {bucket_name}")

    def upload_file(
        self,
        file_content: bytes,
        object_key: str,
        content_type: str = "application/octet-stream",
        tags: dict[str, str] | None = None,
    ) -> str:
        """
        Mock upload file to S3.

        Args:
            file_content: File content as bytes
            object_key: S3 object key (path)
            content_type: MIME type of the file
            tags: Optional object tags (ignored in mock)

        Returns:
            Object key of uploaded file
        """
        # Store file in memory
        self.storage[object_key] = file_content
        self.modified[object_key] = datetime.now(timezone.utc)

        logger.info(
            f"[MOCK] Uploaded file to S3: {loggable_key(object_key)} ({len(file_content)} bytes, {content_type})"
        )

        return object_key

    def generate_presigned_url(
        self,
        object_key: str,
        expiration: int = 86400,  # 1 day (24 hours)
        operation: str = "get_object",
    ) -> str:
        """
        Mock generate pre-signed URL for S3 object.

        Args:
            object_key: S3 object key
            expiration: URL expiration time in seconds (default: 1 day)
            operation: Operation type (get_object, put_object)

        Returns:
            Mock pre-signed URL
        """
        # Generate mock pre-signed URL
        mock_url = f"https://mock-s3.amazonaws.com/{self.bucket_name}/{object_key}?expires={expiration}"

        logger.info(
            f"[MOCK] Generated pre-signed URL for: {loggable_key(object_key)} (expires in {expiration}s)"
        )

        return mock_url

    def get_file(self, object_key: str) -> Optional[bytes]:
        """
        Mock get file from S3.

        Args:
            object_key: S3 object key

        Returns:
            File content as bytes or None if not found
        """
        file_content = self.storage.get(object_key)

        if file_content:
            logger.info(
                f"[MOCK] Retrieved file from S3: {loggable_key(object_key)} ({len(file_content)} bytes)"
            )
        else:
            logger.warning(f"[MOCK] File not found in S3: {loggable_key(object_key)}")

        return file_content

    def delete_file(self, object_key: str) -> bool:
        """
        Mock delete file from S3.

        Args:
            object_key: S3 object key

        Returns:
            True if deleted, False if not found
        """
        if object_key in self.storage:
            del self.storage[object_key]
            logger.info(f"[MOCK] Deleted file from S3: {loggable_key(object_key)}")
            return True
        else:
            logger.warning(
                f"[MOCK] File not found for deletion: {loggable_key(object_key)}"
            )
            return False

    def delete_files_bulk(self, object_keys: list[str]) -> dict[str, bool]:
        """
        Mock delete multiple files from S3.

        Args:
            object_keys: List of S3 object keys to delete

        Returns:
            Dictionary mapping object_key -> success status
        """
        results = {}
        for key in object_keys:
            # Like S3, report a missing file as deleted.
            self.delete_file(key)
            results[key] = True

        successful = sum(1 for v in results.values() if v)
        logger.info(
            f"[MOCK] Bulk delete: {successful}/{len(object_keys)} files deleted"
        )

        return results

    def file_exists(self, object_key: str) -> bool:
        """
        Check if file exists in mock S3.

        Args:
            object_key: S3 object key

        Returns:
            True if file exists, False otherwise
        """
        exists = object_key in self.storage
        logger.debug(f"[MOCK] File exists check: {loggable_key(object_key)} = {exists}")
        return exists

    def list_files(self, prefix: str) -> list[tuple[str, datetime]]:
        """Return the key and last-modified time of every file under a prefix."""
        return [(k, self.modified[k]) for k in self.storage if k.startswith(prefix)]


class RealS3Service:
    """Real AWS S3 service using boto3."""

    def __init__(self, bucket_name: str, region: str = "us-east-1"):
        """
        Initialize real S3 service with boto3.

        Args:
            bucket_name: S3 bucket name
            region: AWS region (default: us-east-1)
        """
        import boto3  # type: ignore[import-not-found,import-untyped]
        from botocore.exceptions import (
            ClientError,  # type: ignore[import-not-found,import-untyped]
        )

        self.bucket_name = bucket_name
        self.s3_client = boto3.client("s3", region_name=region)
        self.ClientError = ClientError
        logger.info(
            f"RealS3Service initialized for bucket: {bucket_name} in region: {region}"
        )

    def upload_file(
        self,
        file_content: bytes,
        object_key: str,
        content_type: str = "application/octet-stream",
        tags: dict[str, str] | None = None,
    ) -> str:
        """
        Upload file to real S3.

        Args:
            file_content: File content as bytes
            object_key: S3 object key (path)
            content_type: MIME type of the file
            tags: Optional object tags (used for S3 lifecycle rule targeting)

        Returns:
            Object key of uploaded file
        """
        try:
            kwargs: dict = {
                "Bucket": self.bucket_name,
                "Key": object_key,
                "Body": file_content,
                "ContentType": content_type,
            }
            if tags:
                kwargs["Tagging"] = "&".join(f"{k}={v}" for k, v in tags.items())
            self.s3_client.put_object(**kwargs)
            logger.info(
                f"Uploaded file to S3: {loggable_key(object_key)} ({len(file_content)} bytes)"
            )
            return object_key
        except self.ClientError as e:
            logger.error(f"Failed to upload file to S3: {e}")
            raise

    def generate_presigned_url(
        self,
        object_key: str,
        expiration: int = 86400,  # 1 day (24 hours)
        operation: str = "get_object",
    ) -> str:
        """
        Generate pre-signed URL for S3 object.

        Args:
            object_key: S3 object key
            expiration: URL expiration time in seconds
            operation: Operation type (get_object, put_object)

        Returns:
            Pre-signed URL
        """
        try:
            url = self.s3_client.generate_presigned_url(
                operation,
                Params={"Bucket": self.bucket_name, "Key": object_key},
                ExpiresIn=expiration,
            )
            logger.debug(f"Generated pre-signed URL for: {loggable_key(object_key)}")
            return url
        except self.ClientError as e:
            logger.error(f"Failed to generate pre-signed URL: {e}")
            raise

    def get_file(self, object_key: str) -> Optional[bytes]:
        """
        Get file from S3.

        Args:
            object_key: S3 object key

        Returns:
            File content as bytes or None if not found
        """
        try:
            response = self.s3_client.get_object(
                Bucket=self.bucket_name, Key=object_key
            )
            content = response["Body"].read()
            logger.info(f"Retrieved file from S3: {loggable_key(object_key)}")
            return content
        except self.ClientError as e:
            if e.response["Error"]["Code"] == "NoSuchKey":
                logger.warning(f"File not found in S3: {loggable_key(object_key)}")
                return None
            logger.error(f"Failed to get file from S3: {e}")
            raise

    def delete_file(self, object_key: str) -> bool:
        """
        Delete file from S3.

        Args:
            object_key: S3 object key

        Returns:
            True if deleted
        """
        try:
            self.s3_client.delete_object(Bucket=self.bucket_name, Key=object_key)
            logger.info(f"Deleted file from S3: {loggable_key(object_key)}")
            return True
        except self.ClientError as e:
            logger.error(f"Failed to delete file from S3: {e}")
            raise

    def delete_files_bulk(self, object_keys: list[str]) -> dict[str, bool]:
        """
        Delete multiple files from S3 in bulk.

        Args:
            object_keys: List of S3 object keys to delete

        Returns:
            Dictionary mapping object_key -> success status
        """
        if not object_keys:
            return {}

        results = {}

        try:
            # S3 allows batch delete of up to 1000 objects
            # Split into chunks if needed
            chunk_size = 1000
            for i in range(0, len(object_keys), chunk_size):
                chunk = object_keys[i : i + chunk_size]

                # Prepare delete request
                delete_request = {"Objects": [{"Key": key} for key in chunk]}

                response = self.s3_client.delete_objects(
                    Bucket=self.bucket_name, Delete=delete_request
                )

                # Mark successful deletions
                for deleted in response.get("Deleted", []):
                    results[deleted["Key"]] = True

                # Mark failed deletions
                for error in response.get("Errors", []):
                    results[error["Key"]] = False
                    logger.error(
                        f"Failed to delete {loggable_key(error['Key'])}: {error.get('Message', 'Unknown error')}"
                    )

            # Mark any keys not in response as failed
            for key in object_keys:
                if key not in results:
                    results[key] = False

            successful = sum(1 for v in results.values() if v)
            logger.info(
                f"Bulk delete: {successful}/{len(object_keys)} files deleted from S3"
            )

        except self.ClientError as e:
            logger.error(f"Failed to bulk delete files from S3: {e}")
            # Mark all as failed
            for key in object_keys:
                results[key] = False

        return results

    def file_exists(self, object_key: str) -> bool:
        """
        Check if file exists in S3.

        Args:
            object_key: S3 object key

        Returns:
            True if file exists
        """
        try:
            self.s3_client.head_object(Bucket=self.bucket_name, Key=object_key)
            return True
        except self.ClientError:
            return False

    def list_files(self, prefix: str) -> list[tuple[str, datetime]]:
        """Return the key and last-modified time of every file under a prefix."""
        pages = self.s3_client.get_paginator("list_objects_v2").paginate(
            Bucket=self.bucket_name, Prefix=prefix
        )
        return [
            (item["Key"], item["LastModified"])
            for page in pages
            for item in page.get("Contents", [])
        ]


def get_s3_service(bucket_name: str, use_mock: bool = True, region: str = "us-east-1"):
    """
    Factory function to get S3 service (mock or real).

    Args:
        bucket_name: S3 bucket name
        use_mock: If True, return mock service; if False, return real service
        region: AWS region (default: us-east-1)

    Returns:
        S3 service instance (mock or real)
    """
    if use_mock:
        return MockS3Service(bucket_name)
    else:
        return RealS3Service(bucket_name, region)
