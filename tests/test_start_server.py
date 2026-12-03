"""Startup and backup failures must not leave a partially completed operation."""

import subprocess
from unittest.mock import patch

import pytest

from scripts import backup_postgres, start_server


@pytest.mark.parametrize("database_url, expected", [
    ("sqlite:////data/fitclub.db", [("init-db",), ("seed-demo",), ("check-db",)]),
    ("postgresql://localhost/fitclub", [("db", "upgrade"), ("seed-demo",), ("check-db",)]),
])
def test_auto_init_selects_schema_setup(database_url, expected):
    env = {"RENDER": "true", "FITCLUB_DATABASE_URL": database_url, "PORT": "8123"}
    with patch.dict("os.environ", env, clear=True), patch.object(start_server, "_run_flask_cli") as cli, patch.object(start_server.os, "execvp") as execute:
        start_server.main()
    assert [call.args[1:] for call in cli.call_args_list] == expected
    assert "0.0.0.0:8123" in execute.call_args.args[1]


def test_postgres_initializes_admin_after_migrations():
    env = {
        "RENDER": "true", "FITCLUB_DATABASE_URL": "postgresql://localhost/fitclub",
        "FITCLUB_ADMIN_LOGIN": "admin", "FITCLUB_ADMIN_PASSWORD": "test-only-password",
        "FITCLUB_SEED_DEMO": "0",
    }
    with patch.dict("os.environ", env, clear=True), patch.object(start_server, "_run_flask_cli") as cli, patch.object(start_server.os, "execvp"):
        start_server.main()
    assert [call.args[1:] for call in cli.call_args_list] == [("db", "upgrade"), ("init-admin",), ("check-db",)]


def test_migration_failure_prevents_server_start():
    with patch.dict("os.environ", {"RENDER": "true", "FITCLUB_DATABASE_URL": "postgresql://localhost/db"}, clear=True):
        with patch.object(start_server, "_run_flask_cli", side_effect=subprocess.CalledProcessError(1, "flask")):
            with patch.object(start_server.os, "execvp") as execute:
                with pytest.raises(subprocess.CalledProcessError):
                    start_server.main()
                execute.assert_not_called()


def test_compose_start_without_auto_init_skips_schema_changes():
    with patch.dict("os.environ", {}, clear=True), patch.object(start_server, "_run_flask_cli") as cli, patch.object(start_server.os, "execvp") as execute:
        start_server.main()
    cli.assert_not_called()
    execute.assert_called_once()


@pytest.mark.parametrize("returncode", [0, 1])
def test_backup_credentials_atomicity_and_retention(tmp_path, returncode):
    for number in range(7):
        (tmp_path / f"fitclub-pg-2000010{number + 1}.dump").write_bytes(b"old dump")
    url = "postgresql://test:private-password@localhost/fitclub?sslmode=require"

    def dump(command, *, env, stdout, stderr, check):
        assert "private-password" not in " ".join(command)
        assert "private-password" not in env["PGDATABASE"]
        assert env["PGPASSWORD"] == "private-password"
        assert "sslmode=require" in env["PGDATABASE"]
        stdout.write(b"PGDMPtest archive")
        return subprocess.CompletedProcess(command, returncode, stderr=b"private-password")

    with patch.dict("os.environ", {"FITCLUB_DATABASE_URL": url}, clear=True):
        with patch("sys.argv", ["backup_postgres.py", "--output-dir", str(tmp_path)]):
            with patch.object(backup_postgres.subprocess, "run", side_effect=dump):
                assert backup_postgres.main() == returncode
    assert len(list(tmp_path.glob("*.dump"))) == 7
    assert not list(tmp_path.glob("*.partial"))
    assert (tmp_path / "fitclub-pg-20000101.dump").exists() == bool(returncode)
