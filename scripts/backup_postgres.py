#!/usr/bin/env python3
"""Create an atomic PostgreSQL custom-format dump using environment credentials."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import tempfile

from psycopg.conninfo import conninfo_to_dict, make_conninfo


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--compose", action="store_true", help="Dump the local compose.yaml postgres service")
    parser.add_argument("--compose-file", default="compose.yaml")
    parser.add_argument("--database", default="fitclub", help="Compose database name")
    parser.add_argument("--user", default="fitclub", help="Compose database user")
    parser.add_argument("--keep", type=int, default=7, help="Number of successful dumps to retain")
    args = parser.parse_args()
    if args.keep < 1:
        parser.error("--keep must be positive")

    env = os.environ.copy()
    if args.compose:
        command = [
            "docker", "compose", "-f", args.compose_file, "exec", "-T", "postgres",
            "pg_dump", "--username", args.user, "--dbname", args.database, "--format=custom",
        ]
    else:
        url = env.get("FITCLUB_DATABASE_URL", "")
        if url.startswith("postgresql+psycopg://"):
            url = url.replace("postgresql+psycopg://", "postgresql://", 1)
        if not url.startswith(("postgresql://", "postgres://")):
            parser.error("Set FITCLUB_DATABASE_URL to a PostgreSQL connection URL")
        try:
            settings = conninfo_to_dict(url)
        except Exception:
            parser.error("FITCLUB_DATABASE_URL is invalid")
        password = settings.pop("password", None)
        if password is not None:
            env["PGPASSWORD"] = password
        env["PGDATABASE"] = make_conninfo(**settings)
        command = ["pg_dump", "--format=custom", "--no-password"]

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".fitclub-pg-", suffix=".partial", dir=output_dir)
    temporary_path = Path(temporary_name)
    name = datetime.now(timezone.utc).strftime("fitclub-pg-%Y%m%dT%H%M%S%fZ")
    output_path = output_dir / (name + ".dump")
    try:
        with os.fdopen(descriptor, "wb") as output:
            result = subprocess.run(command, env=env, stdout=output, stderr=subprocess.PIPE, check=False)
            output.flush()
            os.fsync(output.fileno())
        if result.returncode or temporary_path.stat().st_size == 0:
            # Database URLs and passwords can appear in tool errors.
            print("Backup failed. Check PostgreSQL connectivity and pg_dump compatibility.")
            return 1
        temporary_path.replace(output_path)
    except OSError:
        print("Backup failed. Check pg_dump/Docker availability and output directory permissions.")
        return 1
    finally:
        temporary_path.unlink(missing_ok=True)

    backups = sorted(output_dir.glob("fitclub-pg-*.dump"), reverse=True)
    for old_backup in backups[args.keep:]:
        old_backup.unlink()
    print(f"Backup created: {output_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
