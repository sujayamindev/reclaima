"""
Database backups.

A scheduler job backs the database up to S3 every day. A lifecycle rule in
infra/aws_s3.tf deletes each backup after 30 days.

Can also be run by hand in the scheduler container:

    python -m app.services.backup_service backup
    python -m app.services.backup_service restore <new-database> [<key>]
"""

import logging
import os
import subprocess  # nosec B404
import sys
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url

from app.core.config import settings
from app.services.s3_service import get_s3_service

logger = logging.getLogger(__name__)

BACKUP_PREFIX = "backups/database/"


def _run(
    command: List[str], url: Optional[URL] = None, stdin: Optional[bytes] = None
) -> bytes:
    """Run a PostgreSQL tool, on a database if a URL is given; return its output."""
    env = dict(os.environ)
    if url is not None:
        dsn = URL.create(
            "postgresql", url.username, None, url.host, url.port, url.database
        ).render_as_string()
        command = [*command, "--no-password", f"--dbname={dsn}"]
        # In the environment, because `ps` shows a command's arguments.
        env["PGPASSWORD"] = str(url.password or "")
    result = subprocess.run(  # nosec B603
        command,
        input=stdin,
        capture_output=True,
        env=env,
    )
    if result.returncode != 0:
        raise RuntimeError(f"{command[0]} failed: {result.stderr.decode()[-2000:]}")
    return result.stdout


def _s3_service():
    return get_s3_service(
        bucket_name=settings.AWS_S3_BUCKET,
        use_mock=settings.USE_MOCK_AWS,
        region=settings.AWS_REGION,
    )


def backup_database() -> str:
    """Back up the database to S3 and return the key of the backup."""
    dump = _run(["pg_dump", "--format=custom"], make_url(settings.DATABASE_URL))
    key = f"{BACKUP_PREFIX}{datetime.now(timezone.utc):%Y-%m-%dT%H%M%SZ}.dump"
    _s3_service().upload_file(dump, key, "application/octet-stream")
    logger.info(f"Database backed up to {key} ({len(dump)} bytes)")
    return key


def restore_database(new_database: str, key: Optional[str] = None) -> str:
    """
    Restore a backup into a new database, next to the live one.

    Args:
        new_database: Name of the database to create. It must not exist yet, so
            this can never overwrite live data.
        key: Backup to restore (default: the latest)

    Returns:
        Key of the restored backup
    """
    s3 = _s3_service()
    if key is None:
        backups = s3.list_files(BACKUP_PREFIX)
        if not backups:
            raise RuntimeError("There are no backups")
        key = max(backups, key=lambda backup: backup[1])[0]
    dump = s3.get_file(key)
    if not dump:
        raise RuntimeError(f"Could not download {key}")
    sql = _run(["pg_restore", "--no-owner", "--file=-"], stdin=dump)
    # Written by pg_dump 17, and unknown to older servers. It is in the header,
    # so the first match can't be data.
    sql = sql.replace(b"\nSET transaction_timeout = 0;\n", b"\n", 1)

    url = make_url(settings.DATABASE_URL)
    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            name = connection.dialect.identifier_preparer.quote(new_database)
            connection.exec_driver_sql(f"CREATE DATABASE {name} TEMPLATE template0")
    finally:
        engine.dispose()

    _run(
        ["psql", "--quiet", "--single-transaction", "--set=ON_ERROR_STOP=1"],
        url.set(database=new_database),
        stdin=sql,
    )
    return key


def run_database_backup() -> None:
    """Daily scheduler job. Failures are logged as errors, which go to Sentry."""
    if settings.USE_MOCK_AWS:
        logger.info("Skipping the database backup: S3 is mocked")
        return
    try:
        backup_database()
    except Exception as exc:
        logger.exception(f"Database backup failed: {exc}")


if __name__ == "__main__":  # pragma: no cover
    if sys.argv[1:] == ["backup"]:
        print("Backed up to", backup_database())
    elif sys.argv[1:2] == ["restore"] and len(sys.argv) in (3, 4):
        print("Restored", restore_database(*sys.argv[2:]), "into", sys.argv[2])
    else:
        sys.exit("Usage: backup | restore <new-database> [<key>]")
