#!/usr/bin/env python3
"""FitClub веб-серверін Render және Docker орталарында іске қосу скрипті."""

from __future__ import annotations

import os
import secrets
import subprocess
import sys


def _run_flask_cli(env: dict[str, str], *command: str) -> None:
    subprocess.run([sys.executable, "-m", "flask", "--app", "fitclub", *command], env=env, check=True)


def main() -> None:
    env = os.environ.copy()
    port = env.get("PORT", "5000").strip() or "5000"
    workers = env.get("WEB_CONCURRENCY", "2").strip() or "2"
    auto_init = env.get("RENDER") == "true" or env.get("FITCLUB_AUTO_INIT") == "1"

    if auto_init:
        env.setdefault("FITCLUB_DATABASE_URL", "sqlite:////data/fitclub.db")
        env.setdefault("FITCLUB_ADMIN_LOGIN", "admin")
        if not env.get("FITCLUB_SECRET_KEY") or env["FITCLUB_SECRET_KEY"] == "development-only-change-me":
            env["FITCLUB_SECRET_KEY"] = secrets.token_hex(32)
        os.environ.update(env)

        if env["FITCLUB_DATABASE_URL"].startswith(("postgresql", "postgres://")):
            _run_flask_cli(env, "db", "upgrade")
            if env.get("FITCLUB_ADMIN_LOGIN") and env.get("FITCLUB_ADMIN_PASSWORD"):
                _run_flask_cli(env, "init-admin")
        else:
            _run_flask_cli(env, "init-db")
        if env.get("FITCLUB_SEED_DEMO", "1") == "1":
            _run_flask_cli(env, "seed-demo")
        _run_flask_cli(env, "check-db")

    os.execvp(
        "gunicorn",
        [
            "gunicorn",
            "--bind",
            f"0.0.0.0:{port}",
            "--workers",
            workers,
            "--access-logfile",
            "-",
            "fitclub:create_app()",
        ],
    )


if __name__ == "__main__":
    main()
