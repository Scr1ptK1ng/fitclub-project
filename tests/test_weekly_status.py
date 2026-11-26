from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import weekly_status  # noqa: E402
from fitclub import create_app  # noqa: E402
from fitclub.models import User, db  # noqa: E402


class _FakeHttpResponse:
    def __init__(self, body: str | dict):
        payload = body if isinstance(body, str) else json.dumps(body)
        self._buf = io.BytesIO(payload.encode("utf-8"))

    def read(self) -> bytes:
        return self._buf.read()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class WeeklyStatusTestCase(unittest.TestCase):
    def test_sanitize_for_cloud_llm_redacts_pii_and_tokens(self):
        stats = {"inspected_fields": 0, "redactions_applied": 0}
        raw = (
            "Клиент Аружан +7 701 555 01 02, 87015550103, "
            "email: member@fitclub.kz, ЖСН 990101300123, "
            "кілт AIzaSyDummyKeyValue1234567890 және ghp_1234567890abcdef1234567890"
        )
        cleaned = weekly_status.sanitize_for_cloud_llm(raw, stats)
        self.assertNotIn("+7 701 555 01 02", cleaned)
        self.assertNotIn("87015550103", cleaned)
        self.assertNotIn("member@fitclub.kz", cleaned)
        self.assertNotIn("990101300123", cleaned)
        self.assertNotIn("AIzaSyDummyKeyValue1234567890", cleaned)
        self.assertNotIn("ghp_1234567890abcdef1234567890", cleaned)
        self.assertIn("[REDACTED_PHONE]", cleaned)
        self.assertIn("[REDACTED_EMAIL]", cleaned)
        self.assertIn("[REDACTED_IIN]", cleaned)
        self.assertIn("[REDACTED_SECRET]", cleaned)
        self.assertEqual(stats["inspected_fields"], 1)
        self.assertEqual(stats["redactions_applied"], 6)

    def test_compute_facts_for_sprint1_and_sprint2(self):
        raw_s1 = json.loads(
            (ROOT / "artifacts" / "sprint-1" / "raw-issues-events.json").read_text(encoding="utf-8")
        )
        facts_s1 = weekly_status.compute_facts("sprint-1", raw_s1, repo_root=ROOT)
        self.assertEqual(facts_s1["rag_status"], "AMBER")
        self.assertEqual(facts_s1["rag_label_kk"], "САРЫ")
        self.assertEqual(facts_s1["metrics"]["closed_count"], 5)
        self.assertEqual(facts_s1["metrics"]["cycle_time_avg_hours"], 0.033)
        self.assertEqual(facts_s1["metrics"]["cycle_time_p85_hours"], 0.072)
        self.assertEqual(facts_s1["metrics"]["max_concurrent_wip"], 5)
        self.assertEqual(facts_s1["execution_mode"], "accelerated_educational_run")

        raw_s2 = json.loads(
            (ROOT / "artifacts" / "sprint-2" / "raw-issues-events.json").read_text(encoding="utf-8")
        )
        facts_s2 = weekly_status.compute_facts("sprint-2", raw_s2, repo_root=ROOT)
        self.assertEqual(facts_s2["rag_status"], "GREEN")
        self.assertEqual(facts_s2["rag_label_kk"], "ЖАСЫЛ")
        self.assertEqual(facts_s2["metrics"]["closed_count"], 3)
        self.assertEqual(facts_s2["metrics"]["cycle_time_avg_hours"], 0.017)
        self.assertEqual(facts_s2["metrics"]["cycle_time_p85_hours"], 0.018)
        self.assertEqual(facts_s2["metrics"]["max_concurrent_wip"], 1)

    def test_compute_facts_detects_stale_blocked_and_governance_drift(self):
        synthetic = {
            "items": [
                {
                    "issue": {
                        "number": 13,
                        "title": "ADR-001: жеткізу моделін таңдау",
                        "state": "open",
                        "created_at": "2026-09-17T10:00:00Z",
                        "closed_at": None,
                        "labels": [{"name": "status:in-progress"}],
                        "milestone": None,
                    },
                    "events": [
                        {
                            "event": "labeled",
                            "created_at": "2026-11-18T10:00:00Z",
                            "label": {"name": "status:in-progress"},
                        }
                    ],
                },
                {
                    "issue": {
                        "number": 99,
                        "title": "[US-99] Блокталған сұрақ",
                        "state": "open",
                        "created_at": "2026-11-10T10:00:00Z",
                        "closed_at": None,
                        "labels": [{"name": "status:waiting-customer"}],
                        "milestone": None,
                    },
                    "events": [
                        {
                            "event": "labeled",
                            "created_at": "2026-11-15T10:00:00Z",
                            "label": {"name": "status:waiting-customer"},
                        }
                    ],
                },
            ],
            "milestones": [],
            "recent_commits": [],
        }
        facts = weekly_status.compute_facts(
            "week-13", synthetic, as_of=date(2026, 11, 26), repo_root=ROOT
        )
        self.assertEqual(facts["rag_status"], "AMBER")
        self.assertEqual(len(facts["stale_in_progress"]), 1)
        self.assertGreater(facts["stale_in_progress"][0]["in_progress_days"], 3.0)
        self.assertEqual(len(facts["blocked_items"]), 1)
        self.assertEqual(len(facts["governance_drift"]), 1)
        self.assertEqual(facts["governance_drift"][0]["existing_artifact"], "docs/adr/0001-model-postavki.md")

    def test_build_prompt_v1_and_v2_guardrails(self):
        facts = weekly_status.compute_facts("week-13", {"items": []}, as_of=date(2026, 11, 26))
        p1 = weekly_status.build_prompt(facts, prompt_version="v1")
        p2 = weekly_status.build_prompt(facts, prompt_version="v2", provider="gemini", model="gemini-2.5-flash")
        self.assertIn('"period": "week-13"', p1)
        self.assertIn("дерек жоқ", p2)
        self.assertIn("AI ашықтығы туралы ескертпе", p2)
        self.assertIn("gemini / gemini-2.5-flash", p2)

    def test_call_cloud_llm_gemini_and_openai_shapes(self):
        gemini_payload = {
            "candidates": [{"content": {"parts": [{"text": "## 1. Бағдаршам күйі\nҚЫЗЫЛ"}]}}],
            "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 45, "totalTokenCount": 165},
        }
        with mock.patch("urllib.request.urlopen", return_value=_FakeHttpResponse(gemini_payload)):
            res = weekly_status.call_cloud_llm("test", provider="gemini", api_key="fake-key")
        self.assertEqual(res["provider"], "gemini")
        self.assertIn("ҚЫЗЫЛ", res["text"])
        self.assertEqual(res["token_usage"]["total_tokens"], 165)

        groq_payload = {
            "model": "llama-3.3-70b-versatile",
            "choices": [{"message": {"content": "ЖАСЫЛ есеп"}}],
            "usage": {"prompt_tokens": 90, "completion_tokens": 30, "total_tokens": 120},
        }
        with mock.patch("urllib.request.urlopen", return_value=_FakeHttpResponse(groq_payload)):
            res2 = weekly_status.call_cloud_llm("test", provider="groq", api_key="fake-key")
        self.assertEqual(res2["provider"], "groq")
        self.assertEqual(res2["text"], "ЖАСЫЛ есеп")
        self.assertEqual(res2["token_usage"]["total_tokens"], 120)

        with mock.patch("urllib.request.urlopen", return_value=_FakeHttpResponse("OK\r\n")):
            with self.assertRaises(weekly_status.CloudLLMError):
                weekly_status.call_cloud_llm("test", provider="github-models", api_key="fake-key")

        ollama_payload = {
            "model": "qwen2.5:3b",
            "response": "## 1. Бағдаршам күйі және негізгі себеп\n- Мәртебе: ҚЫЗЫЛ (RED)",
            "prompt_eval_count": 310,
            "eval_count": 95,
        }
        with mock.patch("urllib.request.urlopen", return_value=_FakeHttpResponse(ollama_payload)):
            res3 = weekly_status.call_cloud_llm("test", provider="ollama", model="qwen2.5:3b")
        self.assertEqual(res3["provider"], "ollama")
        self.assertEqual(res3["model"], "qwen2.5:3b")
        self.assertIn("ҚЫЗЫЛ", res3["text"])
        self.assertEqual(res3["token_usage"]["total_tokens"], 405)

        with mock.patch("weekly_status.is_ollama_reachable", return_value=True):
            prov, target, mod = weekly_status.resolve_provider("ollama")
            self.assertEqual((prov, target, mod), ("ollama", "http://localhost:11434", "qwen2.5:3b"))

        llama_payload = {
            "model": "qwen2.5:1.5b",
            "choices": [{"message": {"content": "## 1. Бағдаршам күйі\nҚЫЗЫЛ"}}],
            "usage": {"prompt_tokens": 410, "completion_tokens": 110, "total_tokens": 520},
        }
        with mock.patch("urllib.request.urlopen", return_value=_FakeHttpResponse(llama_payload)):
            res4 = weekly_status.call_cloud_llm("test", provider="llama-cpp", model="qwen2.5:1.5b")
        self.assertEqual(res4["provider"], "llama-cpp")
        self.assertEqual(res4["model"], "qwen2.5:1.5b")
        self.assertEqual(res4["token_usage"]["total_tokens"], 520)

        with mock.patch("weekly_status.is_llama_cpp_reachable", return_value=True):
            prov_l, target_l, mod_l = weekly_status.resolve_provider("llama-cpp")
            self.assertEqual((prov_l, target_l, mod_l), ("llama-cpp", "http://127.0.0.1:11435", "qwen2.5:1.5b"))


class PmRadarRouteTestCase(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        database = Path(self.tempdir.name) / "test.db"
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-key",
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database.as_posix()}",
            }
        )
        with self.app.app_context():
            db.create_all()
            db.session.add_all(
                [
                    User(login="admin", password_hash=generate_password_hash("admin-pass"), role="admin"),
                    User(login="member", password_hash=generate_password_hash("client-pass"), role="client"),
                ]
            )
            db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
            db.engine.dispose()
        self.tempdir.cleanup()

    def test_pm_radar_rbac_and_kazakh_ui(self):
        anon = self.client.get("/pm-radar")
        self.assertEqual(anon.status_code, 302)
        self.assertTrue(anon.headers["Location"].endswith("/login"))

        self.client.post("/login", data={"login": "member", "password": "client-pass"})
        forbidden = self.client.get("/pm-radar")
        self.assertEqual(forbidden.status_code, 403)

        self.client.post("/login", data={"login": "admin", "password": "admin-pass"})
        ok = self.client.get("/pm-radar")
        self.assertEqual(ok.status_code, 200)
        html = ok.data.decode("utf-8")
        self.assertIn("Ағын радары және автоматты статус-есеп", html)
        self.assertIn('command="--sort"', html)
        self.assertIn('hidden="until-found"', html)
        self.assertIn("Z1300000094", html)


if __name__ == "__main__":
    unittest.main()
