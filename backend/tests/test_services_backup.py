"""Tests for database backups."""

import subprocess
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.services import backup_service
from app.services.s3_service import MockS3Service


@pytest.fixture()
def s3(monkeypatch):
    service = MockS3Service("bucket")
    monkeypatch.setattr(backup_service, "_s3_service", lambda: service)
    monkeypatch.setattr(
        settings, "DATABASE_URL", "postgresql://user:secret@host:5432/live"
    )
    return service


@pytest.fixture()
def commands(monkeypatch):
    """Record the commands that would run, and return their input as output."""
    calls = []

    def _run(command, input, capture_output, env):
        calls.append(SimpleNamespace(args=command, input=input, env=env))
        return SimpleNamespace(returncode=0, stdout=input or b"dump", stderr=b"")

    monkeypatch.setattr(subprocess, "run", _run)
    return calls


def test_backup_is_uploaded_without_showing_the_password(s3, commands) -> None:
    key = backup_service.backup_database()

    assert key.startswith("backups/database/")
    assert s3.get_file(key) == b"dump"
    assert commands[0].args[0] == "pg_dump"
    assert commands[0].args[-1] == "--dbname=postgresql://user@host:5432/live"
    assert commands[0].env["PGPASSWORD"] == "secret"


def test_restore_uses_the_latest_backup_and_a_new_database(
    s3, commands, monkeypatch
) -> None:
    statements = []

    class _Connection:
        dialect = SimpleNamespace(
            identifier_preparer=SimpleNamespace(quote=lambda name: f'"{name}"')
        )

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def exec_driver_sql(self, statement):
            statements.append(statement)

    monkeypatch.setattr(
        backup_service,
        "create_engine",
        lambda *_, **__: SimpleNamespace(connect=_Connection, dispose=lambda: None),
    )
    with pytest.raises(RuntimeError, match="no backups"):
        backup_service.restore_database("copy")

    s3.upload_file(b"old", "backups/database/1.dump")
    s3.upload_file(b"--\nSET transaction_timeout = 0;\nnew", "backups/database/2.dump")
    assert backup_service.restore_database("copy") == "backups/database/2.dump"
    assert statements == ['CREATE DATABASE "copy" TEMPLATE template0']
    assert commands[-1].args[-1].endswith("/copy")
    assert commands[-1].input == b"--\nnew"

    with pytest.raises(RuntimeError, match="Could not download"):
        backup_service.restore_database("copy", "backups/database/missing.dump")


def test_scheduled_backup_logs_failures(s3, monkeypatch, caplog) -> None:
    monkeypatch.setattr(settings, "USE_MOCK_AWS", True)
    backup_service.run_database_backup()
    assert s3.storage == {}

    monkeypatch.setattr(settings, "USE_MOCK_AWS", False)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_, **__: SimpleNamespace(returncode=1, stdout=b"", stderr=b"no disk"),
    )
    backup_service.run_database_backup()
    assert "pg_dump failed: no disk" in caplog.text
    assert s3.storage == {}
