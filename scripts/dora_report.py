#!/usr/bin/env python3
"""GitHub API бойынша өндірістік релиз фактілерін өлшеу."""
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "Scr1ptK1ng/fitclub-project"


def get(path):
    request = urllib.request.Request(f"https://api.github.com/repos/{REPO}/{path}", headers={"Accept": "application/vnd.github+json", "User-Agent": "FitClub-DORA"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def main():
    deployments = get("deployments?per_page=100")
    releases = get("releases?per_page=100")
    runs = get("actions/runs?per_page=100")["workflow_runs"]
    output = {
        "measured_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": f"https://api.github.com/repos/{REPO}",
        "deployment_count": len(deployments),
        "release_count": len(releases),
        "workflow_runs_sample": len(runs),
        "successful_workflow_runs_sample": sum(run["conclusion"] == "success" for run in runs),
        "deployment_frequency_per_week": None,
        "lead_time_hours": None,
        "change_failure_rate": None,
        "time_to_restore_hours": None,
        "note": "Өндірістік deployment жоқ болса, төрт DORA көрсеткіші есептелмейді. CI run өндірістік релиз емес.",
    }
    if deployments:
        output["note"] = "Deployment мәртебелерін және инцидент журналын қолмен растау қажет."
    path = ROOT / "docs/ci/dora-results.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: output[key] for key in ("deployment_count", "release_count", "workflow_runs_sample", "successful_workflow_runs_sample")}))


if __name__ == "__main__":
    main()
