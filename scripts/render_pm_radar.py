#!/usr/bin/env python3
"""Render standalone FitClub ЛЗ13 PM Radar HTML page reusing Flask Jinja2 templates & CSS."""

from __future__ import annotations

import sys
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape


ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from fitclub.pm_radar import load_pm_radar_context  # noqa: E402


def render_standalone_html(repo_root: Path = ROOT) -> Path:
    templates_dir = repo_root / "src" / "fitclub" / "templates"
    css_path = repo_root / "src" / "fitclub" / "static" / "style.css"
    out_path = repo_root / "docs" / "pm-ai" / "pm-radar.html"

    css_text = css_path.read_text(encoding="utf-8")
    env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    body_template = env.get_template("_pm_radar_body.html")
    context = load_pm_radar_context(repo_root)
    body_html = body_template.render(standalone=True, **context)

    html = f"""<!doctype html>
<html lang="kk">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>FitClub · ЛЗ13 AI PM Радар (Автономды есеп)</title>
  <style>
{css_text}
    .standalone-shell {{ max-width: 1320px; margin: 0 auto; padding: 28px 22px 48px; }}
    .standalone-nav {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 18px; flex-wrap: wrap; gap: 12px; }}
    .standalone-nav .brand-note {{ font-size: 12px; color: #475569; font-weight: 600; }}
  </style>
</head>
<body>
  <div class="standalone-shell">
    <header class="standalone-nav">
      <div class="brand"><span class="brand-mark">FC</span><span>FitClub<small>ЛЗ13 · PM AI-Көмекшісі</small></span></div>
      <span class="brand-note">Дереккөз: artifacts/pm-assistant/*-facts.json · 100% қазақша артефакт</span>
    </header>
    <main>
{body_html}
    </main>
  </div>
</body>
</html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return out_path


if __name__ == "__main__":
    output = render_standalone_html()
    print(f"Rendered: {output}")
