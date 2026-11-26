"""FitClub PM AI Radar деректерін жинақтау және UI үшін пішімдеу модулі."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


PERIOD_ORDER = ("week-13", "sprint-1", "sprint-2")
PERIOD_TABS = {
    "week-13": "13-апта Live срезі",
    "sprint-1": "Sprint 1 (прогон)",
    "sprint-2": "Sprint 2 (WIP=1)",
}


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _build_radar_rows(facts: dict[str, Any]) -> list[dict[str, Any]]:
    """Build a unified sortable table of stale, blocked, aging, ops, and drift items."""
    rows: list[dict[str, Any]] = []

    for item in facts.get("stale_in_progress", []):
        rows.append(
            {
                "number": item["number"],
                "title": item["title"],
                "category": "In Progress > 3 күн",
                "severity_rank": 1,
                "severity_label": "Жоғары",
                "age_days": item.get("in_progress_days", 0.0),
                "action": "Бүгін WIP күйін тексеру немесе бөлшектеу",
                "url": item["url"],
            }
        )

    for item in facts.get("blocked_items", []):
        rows.append(
            {
                "number": item["number"],
                "title": item["title"],
                "category": "Блокталған",
                "severity_rank": 1,
                "severity_label": "Жоғары",
                "age_days": item.get("blocked_days", 0.0),
                "action": "Тапсырыс беруші шешімін эскалациялау",
                "url": item["url"],
            }
        )

    for item in facts.get("open_ops_actions", []):
        rows.append(
            {
                "number": item["number"],
                "title": item["title"],
                "category": "ЛЗ11 Ops әрекеті",
                "severity_rank": 2,
                "severity_label": "Жоғары",
                "age_days": item.get("age_days", 0.0),
                "action": "I3 релизіне дейін postmortem әрекетін жабу",
                "url": item["url"],
            }
        )

    for item in facts.get("aging_mvp_p1", []):
        rows.append(
            {
                "number": item["number"],
                "title": item["title"],
                "category": f"MVP P1 ({item.get('epic', '—')})",
                "severity_rank": 2,
                "severity_label": "Кешіккен I2",
                "age_days": item.get("age_days", 0.0),
                "action": "M3 (16.12.2026) көлемінде қалдыру не жылжыту",
                "url": item["url"],
            }
        )

    for item in facts.get("governance_drift", []):
        rows.append(
            {
                "number": item["number"],
                "title": item["title"],
                "category": "Трекер гигиенасы",
                "severity_rank": 3,
                "severity_label": "Орташа",
                "age_days": item.get("age_days", 0.0),
                "action": f"Дайын құжат сілтемесін тіркеп жабу ({item.get('existing_artifact', 'docs/')})",
                "url": item["url"],
            }
        )

    rows.sort(key=lambda r: (r["severity_rank"], -float(r["age_days"]), r["number"]))
    return rows


def load_pm_radar_context(repo_root: Path) -> dict[str, Any]:
    """Load facts, local/cloud LLM reports, verification summary, and manual baselines."""
    artifacts_dir = repo_root / "artifacts" / "pm-assistant"
    reports_dir = repo_root / "docs" / "pm-ai" / "reports"
    manual_data = _read_json(artifacts_dir / "manual-baseline.json") or {
        "measurements": [],
        "average_manual_minutes": 16.83,
        "development_effort_hours": 5.5,
    }
    verification = _read_json(artifacts_dir / "verification-summary.json") or {
        "runs": [],
        "totals_by_prompt": {},
        "time_measurement_minutes": {},
    }

    manual_by_period = {
        m.get("period"): m for m in manual_data.get("measurements", []) if m.get("period")
    }
    verif_by_key = {
        (r.get("period"), r.get("prompt_version")): r
        for r in verification.get("runs", [])
        if r.get("period") and r.get("prompt_version")
    }

    periods: list[dict[str, Any]] = []
    for key in PERIOD_ORDER:
        facts = _read_json(artifacts_dir / f"{key}-facts.json")
        if not facts:
            continue

        run_v2 = _read_json(artifacts_dir / f"{key}-run-v2.json")
        run_v1 = _read_json(artifacts_dir / f"{key}-run-v1.json")
        report_v2_path = reports_dir / f"{key}-v2.md"
        report_v1_path = reports_dir / f"{key}-v1.md"

        report_v2 = (
            run_v2.get("report_markdown")
            if run_v2
            else (report_v2_path.read_text(encoding="utf-8") if report_v2_path.exists() else None)
        )
        report_v1 = (
            run_v1.get("report_markdown")
            if run_v1
            else (report_v1_path.read_text(encoding="utf-8") if report_v1_path.exists() else None)
        )

        periods.append(
            {
                "key": key,
                "tab_label": PERIOD_TABS.get(key, key),
                "facts": facts,
                "facts_pretty": json.dumps(facts, ensure_ascii=False, indent=2),
                "radar_rows": _build_radar_rows(facts),
                "run_v2": run_v2,
                "run_v1": run_v1,
                "report_v2": report_v2,
                "report_v1": report_v1,
                "manual": manual_by_period.get(key),
                "verif_v1": verif_by_key.get((key, "v1")),
                "verif_v2": verif_by_key.get((key, "v2")),
            }
        )

    live_runs_count = sum(
        1 for p in periods for r in (p.get("run_v1"), p.get("run_v2")) if r is not None
    )

    return {
        "periods": periods,
        "has_data": len(periods) > 0,
        "manual_baseline": manual_data,
        "verification": verification,
        "live_runs_count": live_runs_count,
        "expected_runs_count": len(PERIOD_ORDER) * 2,
    }
