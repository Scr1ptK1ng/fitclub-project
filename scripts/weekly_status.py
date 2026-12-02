#!/usr/bin/env python3
"""FitClub ЛЗ13 — Детерминистік GitHub фактілер жинағышы және бұлтты PM AI-ассистенті.

Негізгі қағида:
1. Барлық сандарды, күндерді, cycle time, p85, тапсырма жасын (age) және трекер гигиенасын
   тек осы Python скрипті есептейді.
2. Сыртқы бұлтты LLM провайдеріне жіберілер алдында барлық мәтіндер дербес деректер мен
   құпия кілттер сүзгісінен (`sanitize_for_cloud_llm`) өтеді.
3. Тілдік модель тек дайын `facts.json` сөздігінің айналасында қазақ тіліндегі статус-есеп
   мәтінін құрастырады.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPO = "Scr1ptK1ng/fitclub-project"
GITHUB_API = "https://api.github.com"
DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "qwen2.5:3b"
DEFAULT_LLAMA_CPP_URL = "http://127.0.0.1:11435"
DEFAULT_LLAMA_CPP_MODEL = "qwen2.5:1.5b"
SYSTEM_PROMPT_KK = (
    "Сен FitClub ақпараттық жүйесі жобасының PM AI-көмекшісісің. "
    "Тек таза қазақ тілінде, іскерлік Markdown форматында жауап бер. "
    "Ешқашан JSON кодын жазба, нұсқаулық мәтінін қайталама және берілмеген санды ойдан қоспа."
)

STATUS_LABELS = {
    "status:backlog": "Backlog",
    "status:ready": "Ready",
    "status:in-progress": "In Progress",
    "status:review": "Review",
    "status:test": "Test",
    "status:waiting-customer": "Waiting for customer",
    "status:done": "Done",
}

# Репозиторийде нақты артефактісі бар, бірақ трекерде ашық қалуы мүмкін басқарушылық issue-лер картасы
KNOWN_ARTIFACT_MAP: dict[int, tuple[str, str]] = {
    1: ("docs/requirements/backlog.md", "ЛЗ4 талаптар мен бэклог құжаты main-де бар"),
    11: ("docs/requirements/stakeholders.md", "ЛЗ4/ЛЗ5 рөлдер мен RACI матрицасы main-де бар"),
    13: ("docs/adr/0001-model-postavki.md", "ADR-001 құжаты main-де жарияланған"),
    14: ("docs/security/raid-log.md", "ЛЗ7 RAID тізілімі (24 тәуекел) main-де бар"),
    33: ("docs/flow/two-sprint-report.md", "ЛЗ9 екі спринт есебі аяқталып main-де жарияланған"),
}

SECRET_PATTERNS = [
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{16,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"\bgsk_[0-9A-Za-z]{20,}\b"),
    re.compile(r"\bsk-(?:or-v1-)?[A-Za-z0-9\-_]{16,}\b"),
]
EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+7|8)[\s\-()]?\d{3}[\s\-()]?\d{3}[\s\-()]?\d{2}[\s\-()]?\d{2}(?!\d)"
)
IIN_PATTERN = re.compile(r"(?<!\d)\d{12}(?!\d)")


class CloudLLMError(RuntimeError):
    """Raised when a cloud LLM call cannot be completed."""


def sanitize_for_cloud_llm(text: str | None, stats: dict[str, int] | None = None) -> str:
    """Scrub KZ personal data (phone, email, IIN) and API secrets before cloud LLM transmission."""
    if text is None:
        return ""
    if stats is not None:
        stats["inspected_fields"] = stats.get("inspected_fields", 0) + 1

    cleaned = str(text)
    redactions = 0

    for pat in SECRET_PATTERNS:
        cleaned, n = pat.subn("[REDACTED_SECRET]", cleaned)
        redactions += n

    cleaned, n = EMAIL_PATTERN.subn("[REDACTED_EMAIL]", cleaned)
    redactions += n

    cleaned, n = PHONE_PATTERN.subn("[REDACTED_PHONE]", cleaned)
    redactions += n

    cleaned, n = IIN_PATTERN.subn("[REDACTED_IIN]", cleaned)
    redactions += n

    if stats is not None:
        stats["redactions_applied"] = stats.get("redactions_applied", 0) + redactions
    return cleaned


def nearest_rank_p85(values: list[float]) -> float | None:
    """Compute nearest-rank 85th percentile matching scripts/export_flow_metrics.py."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(0.85 * len(ordered)) - 1]


def parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def get_git_credential_token() -> str | None:
    """Retrieve GitHub token in memory from git credential helper without logging or saving it."""
    try:
        proc = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        for line in proc.stdout.splitlines():
            if line.startswith("password="):
                val = line.split("=", 1)[1].strip()
                if val:
                    return val
    except Exception:
        return None
    return None


def github_api_get(path: str, token: str | None) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "fitclub-pm-ai-assistant",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"{GITHUB_API}{path}", headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def fetch_week13_snapshot(
    repo: str,
    token: str | None,
    snapshot_path: Path,
    stats: dict[str, int],
) -> dict[str, Any]:
    """Fetch live issues, milestones, commits, and active status events from GitHub REST API."""
    issues_raw = github_api_get(f"/repos/{repo}/issues?state=all&per_page=100", token)
    milestones_raw = github_api_get(f"/repos/{repo}/milestones?state=all", token)
    commits_raw = github_api_get(f"/repos/{repo}/commits?per_page=25", token)

    items: list[dict[str, Any]] = []
    for issue in issues_raw:
        if "pull_request" in issue:
            continue
        labels = [lbl["name"] for lbl in issue.get("labels", [])]
        needs_events = any(
            lbl in {"status:in-progress", "status:waiting-customer", "blocked"} for lbl in labels
        )
        events_slim: list[dict[str, Any]] = []
        if needs_events:
            events_full = github_api_get(
                f"/repos/{repo}/issues/{issue['number']}/events?per_page=100", token
            )
            for ev in events_full:
                ev_type = ev.get("event")
                if ev_type in {"labeled", "unlabeled", "closed", "reopened"}:
                    events_slim.append(
                        {
                            "event": ev_type,
                            "created_at": ev.get("created_at"),
                            "label": {"name": (ev.get("label") or {}).get("name")}
                            if ev.get("label")
                            else None,
                        }
                    )

        ms = issue.get("milestone")
        items.append(
            {
                "issue": {
                    "number": issue["number"],
                    "title": sanitize_for_cloud_llm(issue.get("title", ""), stats),
                    "state": issue.get("state"),
                    "created_at": issue.get("created_at"),
                    "updated_at": issue.get("updated_at"),
                    "closed_at": issue.get("closed_at"),
                    "html_url": issue.get("html_url"),
                    "labels": [{"name": name} for name in labels],
                    "milestone": {
                        "number": ms["number"],
                        "title": sanitize_for_cloud_llm(ms.get("title", ""), stats),
                        "state": ms.get("state"),
                        "due_on": ms.get("due_on"),
                    }
                    if ms
                    else None,
                },
                "events": events_slim,
            }
        )

    milestones_slim = [
        {
            "number": m["number"],
            "title": sanitize_for_cloud_llm(m.get("title", ""), stats),
            "state": m.get("state"),
            "open_issues": m.get("open_issues", 0),
            "closed_issues": m.get("closed_issues", 0),
            "due_on": m.get("due_on"),
        }
        for m in milestones_raw
    ]

    commits_slim = []
    for c in commits_raw[:15]:
        msg_first_line = (c.get("commit", {}).get("message") or "").splitlines()[0]
        commits_slim.append(
            {
                "sha": (c.get("sha") or "")[:8],
                "date": c.get("commit", {}).get("author", {}).get("date"),
                "message": sanitize_for_cloud_llm(msg_first_line, stats),
            }
        )

    snapshot = {
        "repository": repo,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "items": items,
        "milestones": milestones_slim,
        "recent_commits": commits_slim,
    }
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    return snapshot


def _max_concurrent_in_progress(items: list[dict[str, Any]]) -> int:
    """Compute peak simultaneous In Progress count from label/close timestamps."""
    deltas: list[tuple[datetime, int]] = []
    for entry in items:
        issue = entry["issue"]
        events = entry.get("events", [])
        in_prog_start: datetime | None = None
        for ev in sorted(events, key=lambda e: e.get("created_at") or ""):
            t = parse_iso_dt(ev.get("created_at"))
            if not t:
                continue
            lbl = (ev.get("label") or {}).get("name")
            if ev.get("event") == "labeled" and lbl == "status:in-progress" and in_prog_start is None:
                in_prog_start = t
            elif (
                ev.get("event") == "unlabeled"
                and lbl == "status:in-progress"
                and in_prog_start is not None
            ):
                deltas.append((in_prog_start, 1))
                deltas.append((t, -1))
                in_prog_start = None
            elif ev.get("event") == "closed" and in_prog_start is not None:
                deltas.append((in_prog_start, 1))
                deltas.append((t, -1))
                in_prog_start = None
        if in_prog_start is not None:
            closed_dt = parse_iso_dt(issue.get("closed_at"))
            if closed_dt:
                deltas.append((in_prog_start, 1))
                deltas.append((closed_dt, -1))

    # Sort so -1 (exit) before +1 (enter) at identical timestamp
    deltas.sort(key=lambda pair: (pair[0], pair[1]))
    current = 0
    peak = 0
    for _, change in deltas:
        current += change
        peak = max(peak, current)
    return peak


def compute_facts(
    period: str,
    raw_data: list[dict[str, Any]] | dict[str, Any],
    *,
    repo: str = DEFAULT_REPO,
    as_of: date | None = None,
    repo_root: Path = ROOT,
    initial_stats: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Deterministically compute all PM metrics, aging radar, and RAG status without LLM math."""
    stats = dict(initial_stats or {"inspected_fields": 0, "redactions_applied": 0})

    if isinstance(raw_data, list):
        items = raw_data
        milestones_meta: list[dict[str, Any]] = []
        recent_commits: list[dict[str, Any]] = []
    else:
        items = raw_data.get("items", [])
        milestones_meta = raw_data.get("milestones", [])
        recent_commits = raw_data.get("recent_commits", [])

    if period == "sprint-1":
        snapshot_date = as_of or date(2026, 10, 29)
        window_label = "Sprint 1 (29.10.2026 — жеделдетілген оқу прогоны)"
        execution_mode = "accelerated_educational_run"
        wip_limit = 3
    elif period == "sprint-2":
        snapshot_date = as_of or date(2026, 10, 29)
        window_label = "Sprint 2 (29.10.2026 — WIP=1 жеделдетілген оқу прогоны)"
        execution_mode = "accelerated_educational_run"
        wip_limit = 1
    else:
        snapshot_date = as_of or date(2026, 11, 26)
        window_label = f"13-апта Live срезі ({snapshot_date.isoformat()})"
        execution_mode = "live_repository_snapshot"
        wip_limit = 1

    snapshot_dt = datetime(
        snapshot_date.year, snapshot_date.month, snapshot_date.day, 23, 59, 59, tzinfo=timezone.utc
    )

    closed_items: list[dict[str, Any]] = []
    open_items: list[dict[str, Any]] = []
    cycle_values: list[float] = []
    stale_in_progress: list[dict[str, Any]] = []
    aging_mvp_p1: list[dict[str, Any]] = []
    blocked_items: list[dict[str, Any]] = []
    open_ops_actions: list[dict[str, Any]] = []
    governance_drift: list[dict[str, Any]] = []

    for entry in items:
        issue = entry["issue"]
        events = entry.get("events", [])
        num = int(issue["number"])
        title = sanitize_for_cloud_llm(issue.get("title", ""), stats)
        state = issue.get("state", "open")
        labels = sorted(lbl["name"] for lbl in issue.get("labels", []))
        created_dt = parse_iso_dt(issue.get("created_at"))
        closed_dt = parse_iso_dt(issue.get("closed_at"))
        url = issue.get("html_url") or f"https://github.com/{repo}/issues/{num}"
        ms_title = (
            sanitize_for_cloud_llm(issue["milestone"].get("title", ""), stats)
            if issue.get("milestone")
            else None
        )

        started_iso: str | None = None
        waiting_iso: str | None = None
        for ev in sorted(events, key=lambda e: e.get("created_at") or ""):
            lbl_name = (ev.get("label") or {}).get("name")
            if ev.get("event") == "labeled" and lbl_name == "status:in-progress":
                started_iso = started_iso or ev.get("created_at")
            if ev.get("event") == "labeled" and lbl_name in {"status:waiting-customer", "blocked"}:
                waiting_iso = waiting_iso or ev.get("created_at")

        cycle_hours: float | None = None
        if started_iso and closed_dt:
            started_dt = parse_iso_dt(started_iso)
            if started_dt:
                cycle_hours = round((closed_dt - started_dt).total_seconds() / 3600, 3)

        age_days = (
            round(max(0.0, (snapshot_dt - created_dt).total_seconds() / 86400), 1)
            if created_dt
            else 0.0
        )

        record = {
            "number": num,
            "title": title,
            "state": state,
            "labels": labels,
            "milestone": ms_title,
            "created_at": issue.get("created_at", "")[:10],
            "closed_at": issue.get("closed_at", "")[:10] if issue.get("closed_at") else None,
            "age_days": age_days,
            "cycle_time_hours": cycle_hours,
            "url": url,
        }

        if state == "closed":
            closed_items.append(record)
            if cycle_hours is not None:
                cycle_values.append(cycle_hours)
        else:
            open_items.append(record)

            if "status:in-progress" in labels:
                ref_dt = parse_iso_dt(started_iso) or created_dt
                in_prog_days = (
                    round(max(0.0, (snapshot_dt - ref_dt).total_seconds() / 86400), 1)
                    if ref_dt
                    else age_days
                )
                if in_prog_days > 3.0:
                    stale_in_progress.append(
                        {
                            "number": num,
                            "title": title,
                            "in_progress_days": in_prog_days,
                            "rule_limit_days": 3.0,
                            "url": url,
                        }
                    )

            if "status:waiting-customer" in labels or "blocked" in labels:
                ref_dt = parse_iso_dt(waiting_iso) or created_dt
                blocked_days = (
                    round(max(0.0, (snapshot_dt - ref_dt).total_seconds() / 86400), 1)
                    if ref_dt
                    else age_days
                )
                blocked_items.append(
                    {
                        "number": num,
                        "title": title,
                        "blocked_days": blocked_days,
                        "labels": labels,
                        "url": url,
                    }
                )

            if "MVP" in labels and "P1" in labels and "user-story" in labels:
                aging_mvp_p1.append(
                    {
                        "number": num,
                        "title": title,
                        "age_days": age_days,
                        "epic": next((x for x in labels if x.startswith("epic:")), "—"),
                        "url": url,
                    }
                )

            if title.upper().startswith("LZ11:") or "risk" in labels or "tech" in labels:
                open_ops_actions.append(
                    {
                        "number": num,
                        "title": title,
                        "age_days": age_days,
                        "url": url,
                    }
                )

            if num in KNOWN_ARTIFACT_MAP and age_days >= 21.0:
                rel_path, note_kk = KNOWN_ARTIFACT_MAP[num]
                if (repo_root / rel_path).exists():
                    governance_drift.append(
                        {
                            "number": num,
                            "title": title,
                            "age_days": age_days,
                            "existing_artifact": rel_path,
                            "note_kk": note_kk,
                            "url": url,
                        }
                    )

    closed_items.sort(key=lambda r: r["number"])
    aging_mvp_p1.sort(key=lambda r: (-r["age_days"], r["number"]))
    open_ops_actions.sort(key=lambda r: (-r["age_days"], r["number"]))
    governance_drift.sort(key=lambda r: (-r["age_days"], r["number"]))
    stale_in_progress.sort(key=lambda r: (-r["in_progress_days"], r["number"]))

    avg_cycle = round(sum(cycle_values) / len(cycle_values), 3) if cycle_values else None
    p85_cycle = nearest_rank_p85(cycle_values)
    max_concurrent_wip = _max_concurrent_in_progress(items)
    max_open_age_days = max((r["age_days"] for r in open_items), default=0.0)

    # I2 межесі: docs/plan/release-plan.md бойынша 2026-11-25
    i2_milestone_due = date(2026, 11, 25)
    i2_overdue_days = max(0, (snapshot_date - i2_milestone_due).days)

    rag_reasons: list[str] = []
    recommended_actions: list[str] = []

    if period in {"sprint-1", "sprint-2"}:
        if len(open_items) == 0 and len(closed_items) > 0:
            if max_concurrent_wip > wip_limit:
                rag_status = "AMBER"
                rag_label_kk = "САРЫ"
                rag_reasons.append(
                    f"Спринт көлемі толық жабылды ({len(closed_items)}/{len(closed_items)}), бірақ бір мезеттегі WIP шыңы ({max_concurrent_wip}) белгіленген лимиттен ({wip_limit}) асты."
                )
                recommended_actions.append(
                    "Айдос developer WIP лимитін 3-тен 1-ге төмендетіп, карточканы тек нақты жұмыс басталған сәтте In Progress күйіне ауыстырады."
                )
            else:
                rag_status = "GREEN"
                rag_label_kk = "ЖАСЫЛ"
                rag_reasons.append(
                    f"Спринт мақсаты 100% орындалды ({len(closed_items)}/{len(closed_items)}), WIP={max_concurrent_wip} лимиттен ({wip_limit}) аспады, ашық блоктар саны — 0."
                )
                recommended_actions.append(
                    "WIP=1 тәртібін келесі инкрементте (I2: кесте және қатысу) нақты апталық ырғақта қайта тексеру."
                )
        else:
            rag_status = "AMBER"
            rag_label_kk = "САРЫ"
            rag_reasons.append(f"Ашық қалған тапсырмалар саны: {len(open_items)}.")
    else:
        if i2_overdue_days > 0 and len(aging_mvp_p1) > 3:
            rag_status = "RED"
            rag_label_kk = "ҚЫЗЫЛ"
            rag_reasons.append(
                f"I2 межесінің жоспарлы күні ({i2_milestone_due.isoformat()}) {i2_overdue_days} күн бұрын өтті, бірақ {len(aging_mvp_p1)} MVP P1 тарихы әлі ашық (ең ескісі — {aging_mvp_p1[0]['age_days']} күн)."
            )
        elif stale_in_progress or open_ops_actions or governance_drift:
            rag_status = "AMBER"
            rag_label_kk = "САРЫ"
        else:
            rag_status = "GREEN"
            rag_label_kk = "ЖАСЫЛ"

        if open_ops_actions:
            ops_nums = ", ".join(f"#{o['number']}" for o in open_ops_actions)
            rag_reasons.append(
                f"ЛЗ11 postmortem қорытындысы бойынша ашылған {len(open_ops_actions)} инженерлік әрекет ({ops_nums}) {open_ops_actions[0]['age_days']} күн бойы жабылмаған."
            )
            recommended_actions.append(
                f"Айдос пен Әділбек {ops_nums} (startup кезіндегі ДҚ дайындығын тексеру және релиз чек-листін толықтыру) тапсырмаларын I3 алдында жабуы тиіс."
            )
        if governance_drift:
            nums = ", ".join(f"#{g['number']}" for g in governance_drift)
            rag_reasons.append(
                f"Трекер гигиенасы ауытқуы: {len(governance_drift)} тапсырманың ({nums}) артефактісі docs/ ішінде бар, бірақ GitHub Issues-те әлі open күйінде тұр."
            )
            recommended_actions.append(
                f"Ануар {nums} карточкаларына main веткасындағы дайын құжат сілтемелерін тіркеп, DoD бойынша ресми түрде жабады."
            )
        if aging_mvp_p1:
            recommended_actions.append(
                f"Демеушімен (оқытушымен) ЛЗ5 мазмұнды өзгерту ережесі бойынша ашық {len(aging_mvp_p1)} MVP P1 тарихының қайсысы 16.12.2026 (M3) демонстрациясына кіретінін және қайсысы кейінгі релизге жылжитынын бекіту."
            )

    facts: dict[str, Any] = {
        "repository": repo,
        "period": period,
        "window_label": window_label,
        "snapshot_date": snapshot_date.isoformat(),
        "execution_mode": execution_mode,
        "rag_status": rag_status,
        "rag_label_kk": rag_label_kk,
        "rag_reasons": rag_reasons,
        "metrics": {
            "total_issues_in_scope": len(items),
            "closed_count": len(closed_items),
            "open_count": len(open_items),
            "cycle_time_avg_hours": avg_cycle,
            "cycle_time_p85_hours": p85_cycle,
            "wip_limit": wip_limit,
            "max_concurrent_wip": max_concurrent_wip,
            "max_open_age_days": max_open_age_days,
            "i2_milestone_due": i2_milestone_due.isoformat(),
            "i2_overdue_days": i2_overdue_days if period == "week-13" else 0,
        },
        "closed_issues": [
            {
                "number": r["number"],
                "title": r["title"],
                "closed_at": r["closed_at"],
                "cycle_time_hours": r["cycle_time_hours"],
                "url": r["url"],
            }
            for r in closed_items
        ],
        "stale_in_progress": stale_in_progress,
        "blocked_items": blocked_items,
        "aging_mvp_p1": aging_mvp_p1,
        "open_ops_actions": open_ops_actions,
        "governance_drift": governance_drift,
        "milestones": milestones_meta,
        "recent_commits": recent_commits[:8],
        "recommended_actions": recommended_actions,
        "privacy_gate": {
            "enabled": True,
            "law_reference": "ҚР «Дербес деректер және оларды қорғау туралы» Заңы (Z1300000094)",
            "inspected_fields": stats.get("inspected_fields", 0),
            "redactions_applied": stats.get("redactions_applied", 0),
        },
    }
    return facts


def build_facts_digest_kk(facts: dict[str, Any]) -> str:
    """Format deterministic facts into a compact Kazakh plain-text digest for small LLMs."""
    m = facts.get("metrics", {})
    mode_note = (
        "accelerated_educational_run (29.10.2026 жеделдетілген оқу прогоны — апталық өнімділік деп түсіндірілмейді)"
        if facts.get("execution_mode") == "accelerated_educational_run"
        else "live_repository_snapshot (нақты GitHub репозиторийінің кесіндісі)"
    )

    lines = [
        f"- Кезең: {facts.get('window_label')} (кесінді күні: {facts.get('snapshot_date')})",
        f"- Орындалу режимі: {mode_note}",
        f"- Бағдаршам күйі: {facts.get('rag_label_kk')} ({facts.get('rag_status')})",
        "- Бағдаршам себептері:",
    ]
    for r in facts.get("rag_reasons") or []:
        lines.append(f"  * {r}")
    if not facts.get("rag_reasons"):
        lines.append("  * дерек жоқ")

    avg_ct = f"{m.get('cycle_time_avg_hours')} сағат" if m.get("cycle_time_avg_hours") is not None else "дерек жоқ"
    p85_ct = f"{m.get('cycle_time_p85_hours')} сағат" if m.get("cycle_time_p85_hours") is not None else "дерек жоқ"
    lines.extend([
        f"- Сандар: барлығы {m.get('total_issues_in_scope')}, жабылған {m.get('closed_count')}, ашық {m.get('open_count')}",
        f"- Cycle Time: орташа = {avg_ct}, p85 = {p85_ct}",
        f"- WIP: нақты шыңы = {m.get('max_concurrent_wip')}, лимит = {m.get('wip_limit')}",
        f"- I2 межесі ({m.get('i2_milestone_due')}): кешігу = {m.get('i2_overdue_days')} күн, ең ескі ашық жасы = {m.get('max_open_age_days')} күн",
        "- Жабылған тапсырмалар:",
    ])
    for item in facts.get("closed_issues") or []:
        ct_str = f"{item['cycle_time_hours']} сағ" if item.get("cycle_time_hours") is not None else "cycle time дерек жоқ"
        lines.append(f"  * #{item['number']} {item['title']} (жабылды: {item.get('closed_at')}, {ct_str})")
    if not facts.get("closed_issues"):
        lines.append("  * дерек жоқ")

    def _add_list(title: str, rows: list[dict[str, Any]], fmt) -> None:
        lines.append(f"- {title}:")
        if not rows:
            lines.append("  * дерек жоқ")
            return
        for row in rows:
            lines.append(f"  * {fmt(row)}")

    _add_list(
        "In Progress > 3 күн ескіргендер (stale_in_progress)",
        facts.get("stale_in_progress") or [],
        lambda r: f"#{r['number']} {r['title']} ({r['in_progress_days']} күн)",
    )
    _add_list(
        "Блокталған тапсырмалар (blocked_items)",
        facts.get("blocked_items") or [],
        lambda r: f"#{r['number']} {r['title']} ({r['blocked_days']} күн)",
    )
    _add_list(
        "Ашық MVP P1 тарихтары (aging_mvp_p1)",
        facts.get("aging_mvp_p1") or [],
        lambda r: f"#{r['number']} {r['title']} [{r.get('epic', '—')}] — жасы {r['age_days']} күн",
    )
    _add_list(
        "Ашық ЛЗ11 операциялық әрекеттері (open_ops_actions)",
        facts.get("open_ops_actions") or [],
        lambda r: f"#{r['number']} {r['title']} — жасы {r['age_days']} күн",
    )
    _add_list(
        "Трекер гигиенасы ауытқуы (governance_drift — құжаты бар, Issue жабылмаған)",
        facts.get("governance_drift") or [],
        lambda r: f"#{r['number']} {r['title']} (жасы {r['age_days']} күн, құжат: {r['existing_artifact']})",
    )
    lines.append("- Ұсынылатын шешімдер мен келесі қадамдар:")
    for act in facts.get("recommended_actions") or []:
        lines.append(f"  * {act}")
    if not facts.get("recommended_actions"):
        lines.append("  * дерек жоқ")

    pg = facts.get("privacy_gate", {})
    lines.append(
        f"- Дербес деректер сүзгісі: тексерілген өрістер = {pg.get('inspected_fields', 0)}, "
        f"жасырылған өрістер = {pg.get('redactions_applied', 0)}"
    )
    return sanitize_for_cloud_llm("\n".join(lines))


def build_disclosure_footer(facts: dict[str, Any], provider: str, model: str, prompt_version: str) -> str:
    redactions = facts.get("privacy_gate", {}).get("redactions_applied", 0)
    return (
        f"> AI ашықтығы туралы ескертпе: Бұл статус-есеп жобасы Python скрипті есептеген "
        f"детерминистік GitHub фактілері негізінде тілдік модель ({provider} / {model}, "
        f"шаблон: {prompt_version}) арқылы құрастырылды. Дербес деректер сүзгіден өткізілді "
        f"(`redactions_applied = {redactions}`). Құжат демеушіге жіберілмес бұрын "
        f"Әділбек (QA) және Айдос (PM) тарапынан тексеріледі."
    )


def build_prompt(
    facts: dict[str, Any],
    prompt_version: str = "v2",
    provider: str = "cloud-api",
    model: str = "unspecified",
    prompts_dir: Path | None = None,
) -> str:
    """Render Prompt v1 or Prompt v2 with sanitized deterministic facts."""
    if prompt_version not in {"v1", "v2"}:
        raise ValueError(f"Unsupported prompt_version: {prompt_version}")
    p_dir = prompts_dir or (ROOT / "docs" / "pm-ai" / "prompts")
    template_path = p_dir / f"prompt_{prompt_version}.txt"
    template = template_path.read_text(encoding="utf-8")

    facts_json_raw = json.dumps(facts, ensure_ascii=False, indent=2)
    facts_json_clean = sanitize_for_cloud_llm(facts_json_raw)
    facts_digest_kk = build_facts_digest_kk(facts)

    redactions = facts.get("privacy_gate", {}).get("redactions_applied", 0)
    return template.format(
        facts_json=facts_json_clean,
        facts_digest_kk=facts_digest_kk,
        rag_status=facts.get("rag_status", "UNKNOWN"),
        rag_label_kk=facts.get("rag_label_kk", "БЕЛГІСІЗ"),
        provider=provider,
        model=model,
        prompt_version=prompt_version,
        redactions_applied=redactions,
    )


def is_ollama_reachable(base_url: str | None = None) -> bool:
    """Return True when a local/remote Ollama server answers on /api/tags."""
    target = (base_url or os.environ.get("OLLAMA_HOST") or DEFAULT_OLLAMA_URL).rstrip("/")
    req = urllib.request.Request(f"{target}/api/tags", headers={"User-Agent": "fitclub-pm-ai"})
    try:
        with urllib.request.urlopen(req, timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


def is_llama_cpp_reachable(base_url: str | None = None) -> bool:
    """Return True when a local llama-server answers /health with HTTP 200."""
    target = (base_url or os.environ.get("LLAMA_CPP_HOST") or DEFAULT_LLAMA_CPP_URL).rstrip("/")
    req = urllib.request.Request(f"{target}/health", headers={"User-Agent": "fitclub-pm-ai"})
    try:
        with urllib.request.urlopen(req, timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


def resolve_provider(requested: str = "auto") -> tuple[str, str, str]:
    """Return (provider_name, api_key_or_base_url, default_model) or raise CloudLLMError."""
    ollama_url = (os.environ.get("OLLAMA_HOST") or DEFAULT_OLLAMA_URL).rstrip("/")
    ollama_model = os.environ.get("OLLAMA_MODEL") or DEFAULT_OLLAMA_MODEL
    llama_url = (os.environ.get("LLAMA_CPP_HOST") or DEFAULT_LLAMA_CPP_URL).rstrip("/")
    llama_model = os.environ.get("LLAMA_CPP_MODEL") or DEFAULT_LLAMA_CPP_MODEL

    defaults = {
        "gemini": ("GEMINI_API_KEY", "gemini-2.5-flash"),
        "groq": ("GROQ_API" + "_KEY", "llama-3.3-70b-versatile"),  # gitleaks:allow
        "openrouter": ("OPENROUTER_API_KEY", "meta-llama/llama-3.3-70b-instruct:free"),
        "github-models": ("GITHUB_MODELS_TOKEN", "openai/gpt-4o-mini"),
    }
    if requested == "ollama":
        if not is_ollama_reachable(ollama_url):
            raise CloudLLMError(
                f"Жергілікті Ollama сервері ({ollama_url}) қолжетімсіз. "
                "`ollama serve` және `ollama pull qwen2.5:3b` іске қосыңыз."
            )
        return "ollama", ollama_url, ollama_model

    if requested == "llama-cpp":
        if not is_llama_cpp_reachable(llama_url):
            raise CloudLLMError(
                f"Жергілікті llama-server ({llama_url}) қолжетімсіз. "
                "llama-server.exe қызметін іске қосыңыз."
            )
        return "llama-cpp", llama_url, llama_model

    if requested != "auto":
        if requested not in defaults:
            raise CloudLLMError(f"Белгісіз провайдер: {requested}")
        env_var, default_model = defaults[requested]
        key = os.environ.get(env_var) or (
            os.environ.get("GITHUB_TOKEN") if requested == "github-models" else None
        )
        if not key:
            raise CloudLLMError(
                f"{requested} үшін {env_var} орталық айнымалысы табылмады."
            )
        return requested, key, default_model

    if is_ollama_reachable(ollama_url):
        return "ollama", ollama_url, ollama_model
    if is_llama_cpp_reachable(llama_url):
        return "llama-cpp", llama_url, llama_model

    for prov in ("gemini", "groq", "openrouter", "github-models"):
        env_var, default_model = defaults[prov]
        key = os.environ.get(env_var) or (
            os.environ.get("GITHUB_TOKEN") if prov == "github-models" else None
        )
        if key:
            return prov, key, default_model

    raise CloudLLMError(
        "Ешбір жергілікті LLM сервері де, бұлтты LLM API кілті де табылмады "
        "(Ollama :11434, llama-server :11435, GEMINI_API_KEY, GROQ_API_KEY, OPENROUTER_API_KEY, GITHUB_MODELS_TOKEN)."
    )


def call_cloud_llm(
    prompt: str,
    *,
    provider: str = "auto",
    model: str | None = None,
    api_key: str | None = None,
    temperature: float = 0.1,
    system_prompt: str | None = None,
) -> dict[str, Any]:
    """Call local Ollama/llama.cpp or cloud LLM provider using stdlib urllib."""
    if provider == "ollama":
        resolved_provider = "ollama"
        resolved_key = (api_key or os.environ.get("OLLAMA_HOST") or DEFAULT_OLLAMA_URL).rstrip("/")
        default_model = os.environ.get("OLLAMA_MODEL") or DEFAULT_OLLAMA_MODEL
    elif provider == "llama-cpp":
        resolved_provider = "llama-cpp"
        resolved_key = (api_key or os.environ.get("LLAMA_CPP_HOST") or DEFAULT_LLAMA_CPP_URL).rstrip("/")
        default_model = os.environ.get("LLAMA_CPP_MODEL") or DEFAULT_LLAMA_CPP_MODEL
    elif api_key is None or provider == "auto":
        resolved_provider, resolved_key, default_model = resolve_provider(provider)
    else:
        resolved_provider = provider
        resolved_key = api_key
        default_model = {
            "gemini": "gemini-2.5-flash",
            "groq": "llama-3.3-70b-versatile",
            "openrouter": "meta-llama/llama-3.3-70b-instruct:free",
            "github-models": "openai/gpt-4o-mini",
        }.get(provider, "gpt-4o-mini")

    chosen_model = model or default_model
    t0 = time.perf_counter()

    if resolved_provider == "ollama":
        url = f"{resolved_key.rstrip('/')}/api/generate"
        payload = {
            "model": chosen_model,
            "prompt": f"{system_prompt}\n\n{prompt}" if system_prompt else prompt,
            "stream": False,
            "options": {"temperature": temperature, "seed": 42, "repeat_penalty": 1.15, "num_predict": 1400},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "fitclub-pm-ai"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=240) as resp:
                raw_bytes = resp.read()
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
            raise CloudLLMError(f"Ollama HTTP {exc.code}: {err_body}") from exc
        except urllib.error.URLError as exc:
            raise CloudLLMError(f"Ollama серверіне қосылу қатесі: {exc.reason}") from exc

        elapsed = round(time.perf_counter() - t0, 3)
        data = json.loads(raw_bytes.decode("utf-8"))
        text = (data.get("response") or "").strip()
        if not text:
            raise CloudLLMError("Ollama бос жауап қайтарды.")
        p_tok = data.get("prompt_eval_count")
        c_tok = data.get("eval_count")
        tot_tok = (p_tok or 0) + (c_tok or 0) if (p_tok is not None or c_tok is not None) else None
        return {
            "provider": "ollama",
            "model": data.get("model") or chosen_model,
            "generation_seconds": elapsed,
            "text": text,
            "token_usage": {
                "prompt_tokens": p_tok,
                "completion_tokens": c_tok,
                "total_tokens": tot_tok,
            },
        }

    if resolved_provider == "gemini":
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{chosen_model}:generateContent?key={resolved_key}"
        )
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": 1600},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "fitclub-pm-ai"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                raw_bytes = resp.read()
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
            raise CloudLLMError(f"Gemini API HTTP {exc.code}: {err_body}") from exc

        elapsed = round(time.perf_counter() - t0, 3)
        data = json.loads(raw_bytes.decode("utf-8"))
        candidates = data.get("candidates") or []
        if not candidates:
            raise CloudLLMError("Gemini API бос жауап қайтарды (candidates жоқ).")
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts).strip()
        usage_meta = data.get("usageMetadata") or {}
        usage = {
            "prompt_tokens": usage_meta.get("promptTokenCount"),
            "completion_tokens": usage_meta.get("candidatesTokenCount"),
            "total_tokens": usage_meta.get("totalTokenCount"),
        }
        return {
            "provider": resolved_provider,
            "model": chosen_model,
            "generation_seconds": elapsed,
            "text": text,
            "token_usage": usage,
        }

    endpoints = {
        "groq": "https://api.groq.com/openai/v1/chat/completions",
        "openrouter": "https://openrouter.ai/api/v1/chat/completions",
        "github-models": "https://models.github.ai/inference/chat/completions",
        "llama-cpp": f"{resolved_key.rstrip('/')}/v1/chat/completions",
    }
    url = endpoints[resolved_provider]
    messages: list[dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    payload: dict[str, Any] = {
        "model": chosen_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": 1200 if resolved_provider == "llama-cpp" else 1600,
    }
    if resolved_provider == "llama-cpp":
        payload["seed"] = 42
        payload["repeat_penalty"] = 1.15
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/vnd.github+json"
        if resolved_provider == "github-models"
        else "application/json",
        "User-Agent": "fitclub-pm-ai",
    }
    if resolved_provider != "llama-cpp":
        headers["Authorization"] = f"Bearer {resolved_key}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    timeout_s = 240 if resolved_provider == "llama-cpp" else 45
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw_bytes = resp.read()
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")[:300]
        raise CloudLLMError(f"{resolved_provider} HTTP {exc.code}: {err_body}") from exc
    except urllib.error.URLError as exc:
        raise CloudLLMError(f"{resolved_provider} қосылу қатесі: {exc.reason}") from exc

    elapsed = round(time.perf_counter() - t0, 3)
    raw_text = raw_bytes.decode("utf-8", errors="replace")
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise CloudLLMError(
            f"{resolved_provider} эндпоинті JSON орнына мәтін қайтарды ({raw_text[:60]!r}). "
            "GEMINI_API_KEY, GROQ_API_KEY немесе OPENROUTER_API_KEY орнатыңыз, не GitHub Actions ішінде models:read рұқсатымен іске қосыңыз."
        ) from exc

    choices = data.get("choices") or []
    if not choices:
        raise CloudLLMError(f"{resolved_provider} жауабында choices жоқ.")
    content = (choices[0].get("message") or {}).get("content", "").strip()
    usage_raw = data.get("usage") or {}
    usage = {
        "prompt_tokens": usage_raw.get("prompt_tokens"),
        "completion_tokens": usage_raw.get("completion_tokens"),
        "total_tokens": usage_raw.get("total_tokens"),
    }
    return {
        "provider": resolved_provider,
        "model": chosen_model if resolved_provider == "llama-cpp" else (data.get("model") or chosen_model),
        "generation_seconds": elapsed,
        "text": content,
        "token_usage": usage,
    }


def load_period_raw(
    period: str,
    *,
    repo: str,
    live: bool,
    use_git_credential: bool,
    repo_root: Path = ROOT,
) -> tuple[list[dict[str, Any]] | dict[str, Any], dict[str, int]]:
    stats = {"inspected_fields": 0, "redactions_applied": 0}
    if period in {"sprint-1", "sprint-2"} and not live:
        hist_path = repo_root / "artifacts" / period / "raw-issues-events.json"
        if not hist_path.exists():
            raise FileNotFoundError(f"Тарихи дерек табылмады: {hist_path}")
        return json.loads(hist_path.read_text(encoding="utf-8")), stats

    snapshot_path = repo_root / "artifacts" / "pm-assistant" / "week-13-snapshot.json"
    if snapshot_path.exists() and not live:
        return json.loads(snapshot_path.read_text(encoding="utf-8")), stats

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token and use_git_credential:
        token = get_git_credential_token()
    snapshot = fetch_week13_snapshot(repo, token, snapshot_path, stats)
    return snapshot, stats


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="FitClub ЛЗ13 — Детерминистік GitHub фактілер жинағышы және PM AI-ассистенті"
    )
    parser.add_argument("--repo", default=DEFAULT_REPO, help="GitHub owner/repo")
    parser.add_argument(
        "--period",
        choices=["sprint-1", "sprint-2", "week-13"],
        default="week-13",
        help="Есептік кезең",
    )
    parser.add_argument("--as-of", type=date.fromisoformat, default=None, help="YYYY-MM-DD срез күні")
    parser.add_argument("--live", action="store_true", help="GitHub API-ден жаңа срез жүктеу")
    parser.add_argument(
        "--use-git-credential",
        action="store_true",
        help="GH_TOKEN жоқ кезде локалды git credential жадын қолдану",
    )
    parser.add_argument(
        "--facts-only",
        action="store_true",
        help="Тек детерминистік facts.json есептеу (LLM шақырмай)",
    )
    parser.add_argument(
        "--allow-missing-llm",
        action="store_true",
        help="LLM кілті жоқ не қолжетімсіз болса қате шығармай тек facts.json сақтау (CI fallback)",
    )
    parser.add_argument(
        "--provider",
        choices=["auto", "ollama", "llama-cpp", "gemini", "groq", "openrouter", "github-models"],
        default="auto",
        help="LLM провайдері (жергілікті Ollama/llama-cpp немесе бұлтты API)",
    )
    parser.add_argument("--model", default=None, help="Модель атауын қолмен беру")
    parser.add_argument(
        "--prompt-version",
        choices=["v1", "v2"],
        default="v2",
        help="Промпт шаблонының нұсқасы",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "artifacts" / "pm-assistant",
        help="Фактілер мен run метадеректері сақталатын бума",
    )
    parser.add_argument(
        "--reports-dir",
        type=Path,
        default=ROOT / "docs" / "pm-ai" / "reports",
        help="Генерацияланған Markdown есептер сақталатын бума",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    raw_data, init_stats = load_period_raw(
        args.period,
        repo=args.repo,
        live=args.live,
        use_git_credential=args.use_git_credential,
    )
    facts = compute_facts(
        args.period,
        raw_data,
        repo=args.repo,
        as_of=args.as_of,
        initial_stats=init_stats,
    )

    args.out_dir.mkdir(parents=True, exist_ok=True)
    facts_path = args.out_dir / f"{args.period}-facts.json"
    facts_path.write_text(json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8")

    summary_out = {
        "period": args.period,
        "rag_status": facts["rag_status"],
        "rag_label_kk": facts["rag_label_kk"],
        "closed_count": facts["metrics"]["closed_count"],
        "open_count": facts["metrics"]["open_count"],
        "facts_path": str(facts_path.relative_to(ROOT)) if facts_path.is_relative_to(ROOT) else str(facts_path),
    }

    if args.facts_only:
        print(json.dumps(summary_out, ensure_ascii=False))
        return 0

    try:
        prov_name, api_key, default_model = resolve_provider(args.provider)
        chosen_model = args.model or default_model
        prompt = build_prompt(
            facts,
            prompt_version=args.prompt_version,
            provider=prov_name,
            model=chosen_model,
        )
        llm_result = call_cloud_llm(
            prompt,
            provider=prov_name,
            model=chosen_model,
            api_key=api_key,
            system_prompt=SYSTEM_PROMPT_KK if args.prompt_version == "v2" else None,
        )
        if args.prompt_version == "v2" and "AI ашықтығы туралы ескертпе" not in llm_result["text"]:
            footer = build_disclosure_footer(facts, llm_result["provider"], llm_result["model"], args.prompt_version)
            llm_result["text"] = llm_result["text"].rstrip() + "\n\n" + footer
    except CloudLLMError as exc:
        if args.allow_missing_llm:
            summary_out["llm_status"] = "skipped"
            summary_out["reason"] = str(exc)
            print(json.dumps(summary_out, ensure_ascii=False))
            return 0
        print(f"Бұлтты LLM қатесі: {exc}", file=sys.stderr)
        return 2

    run_record = {
        "period": args.period,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "prompt_version": args.prompt_version,
        "provider": llm_result["provider"],
        "model": llm_result["model"],
        "generation_seconds": llm_result["generation_seconds"],
        "token_usage": llm_result["token_usage"],
        "privacy_gate": facts["privacy_gate"],
        "report_markdown": llm_result["text"],
    }
    run_path = args.out_dir / f"{args.period}-run-{args.prompt_version}.json"
    run_path.write_text(json.dumps(run_record, ensure_ascii=False, indent=2), encoding="utf-8")

    args.reports_dir.mkdir(parents=True, exist_ok=True)
    report_path = args.reports_dir / f"{args.period}-{args.prompt_version}.md"
    report_path.write_text(llm_result["text"].rstrip() + "\n", encoding="utf-8")

    summary_out.update(
        {
            "llm_status": "completed",
            "provider": llm_result["provider"],
            "model": llm_result["model"],
            "prompt_version": args.prompt_version,
            "generation_seconds": llm_result["generation_seconds"],
            "report_path": str(report_path.relative_to(ROOT))
            if report_path.is_relative_to(ROOT)
            else str(report_path),
        }
    )
    print(json.dumps(summary_out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
