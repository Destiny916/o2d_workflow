"""Offline regression cases for the supervisor and its independent checks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import grade
import worker


def turn_records(turn, *routes):
    records = [{"type": "turn/start", "data": {"turn": turn}}]
    for route in routes:
        config = dict(zip(("provider", "model", "reasoningEffort"), route))
        records.append({"type": "request/header", "data": {"header": {"config": config}}})
    records.extend({"type": kind, "data": {"turn": turn}}
                   for kind in ("assistant/message", "turn/end"))
    return "".join(json.dumps(record) + "\n" for record in records)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.events = [
            {"type": "session", "sessionId": "s"},
            {"type": "status", "phase": "step_end", "usage": {"inputTokens": 3}},
            {"type": "final", "sessionId": "s", "reason": {"kind": "completed"}},
        ]

    def test_success(self):
        result = worker.summarize(self.events, 0, False, "s")
        self.assertTrue(result["completed"])
        self.assertEqual(result["usage"], {"inputTokens": 3})

    def test_incomplete_usage(self):
        self.events.insert(1, {"type": "status", "phase": "step_end"})
        self.assertEqual(worker.summarize(self.events, 0, False, None)["usage"], {})

    def test_missing_terminal_or_nonzero_exit_or_timeout(self):
        for events, code, expired in [(self.events[:-1], 0, False),
                                      (self.events, 1, False), (self.events, 0, True)]:
            self.assertFalse(worker.summarize(events, code, expired, None)["completed"])

    def test_wrong_session(self):
        with self.assertRaises(RuntimeError):
            worker.summarize(self.events, 0, False, "other")
        self.events[-1]["sessionId"] = "other"
        self.assertFalse(worker.summarize(self.events, 0, False, None)["completed"])

    def test_route_change(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "project/s/session.v4.jsonl"
            path.parent.mkdir(parents=True)
            ds = worker.ROUTES["ds"]
            other = ("fixture", "other", "high")
            path.write_text(json.dumps({"id": "s", "cwd": d}) + "\n"
                            + turn_records(1, other) + turn_records(2, ds)
                            + turn_records(3) + turn_records(4, other, ds))
            self.assertFalse(worker.verify_route(root, "ds", root, "s", 1))
            self.assertTrue(worker.verify_route(root, "ds", root, "s", 2))
            self.assertTrue(worker.verify_route(root, "ds", root, "s", 3))
            self.assertFalse(worker.verify_route(root, "ds", root, "s", 4))
            self.assertFalse(worker.verify_route(root, "ds", root, "s", 5))

    def test_only_deepseek_max_with_ptc_and_teams(self):
        self.assertEqual(worker.ROUTES, {"ds": ("deepseek-official", "deepseek-flash", "max")})
        rows = {r["id"]: r for r in worker.patch_for("ds")}
        self.assertEqual(rows["agent-default-model"]["config"]["reasoningEffort"], "max")
        self.assertTrue(rows["tool-registry-native"]["disabled"])
        self.assertFalse(rows["tool-registry-ptc"]["disabled"])
        self.assertIs(rows["agent-team"]["config"]["defaultEnabled"], True)
        self.assertNotIn("llm-pi-ai", rows)

    def test_dsh_rejects_escalation_before_execution(self):
        for script, args in [("worker.py", ["astra", "--cwd", "."]),
                             ("compare.py", ["--route", "astra"])]:
            with self.subTest(script=script):
                result = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name(script)), *args],
                                        input="", capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 2)
                self.assertIn("invalid choice", result.stderr)

    def test_threads_and_revision(self):
        with tempfile.TemporaryDirectory() as d, patch.object(worker, "run") as run, \
                patch.object(worker, "THREAD_MAP", Path(d) / "mapping"), \
                patch.dict(os.environ, CODEX_THREAD_ID="a"):
            cwd = Path(d)
            run.return_value = {"session": "session-a", "completed": True}
            worker.dispatch("ds", cwd, "start")
            run.assert_called_once_with("ds", cwd, "start", None, 600)
            worker.dispatch("ds", cwd, "fix one failure")
            run.assert_called_with("ds", cwd, "fix one failure", "session-a", 600)
            with self.assertRaises(ValueError):
                worker.dispatch("ds", cwd, "wrong", "session-b")
            os.environ["CODEX_THREAD_ID"] = "b"
            with self.assertRaises(ValueError):
                worker.dispatch("ds", cwd, "wrong", "session-a")
            self.assertEqual(run.call_count, 2)
            run.return_value = {"session": "session-b", "completed": True}
            worker.dispatch("ds", cwd, "start again")
            run.assert_called_with("ds", cwd, "start again", None, 600)
            self.assertEqual(worker.load_thread_session("a", cwd), "session-a")
            self.assertEqual(worker.load_thread_session("b", cwd), "session-b")

    def test_previous_binding_supports_deepseek_revision(self):
        with tempfile.TemporaryDirectory() as d, patch.object(worker, "run") as run, \
                patch.object(worker, "THREAD_MAP", Path(d) / "mapping"), \
                patch.dict(os.environ, CODEX_THREAD_ID="a"):
            cwd = Path(d)
            path = worker.thread_mapping("a")
            path.parent.mkdir(mode=0o700, parents=True)
            path.write_text(json.dumps({
                "cwd": str(cwd), "dshHome": str(worker.dsh_home()), "session": "session-a",
                "eligible": True,
            }))
            worker.dispatch("ds", cwd, "fix one failure")
            run.assert_called_once_with("ds", cwd, "fix one failure", "session-a", 600)

    def test_different_directory_or_home_blocks_dispatch(self):
        with tempfile.TemporaryDirectory() as d, patch.object(worker, "run") as run, \
                patch.object(worker, "THREAD_MAP", Path(d) / "mapping"), \
                patch.dict(os.environ, CODEX_THREAD_ID="a"):
            cwd = Path(d)
            worker.save_thread_session("a", cwd, "session-a")
            with self.assertRaises(ValueError):
                worker.dispatch("ds", cwd.parent, "wrong directory")
            os.environ["DSH_HOME"] = str(cwd / "other-home")
            with self.assertRaises(ValueError):
                worker.dispatch("ds", cwd, "wrong home")
            run.assert_not_called()

    def test_manual_invocation(self):
        with patch.dict(os.environ, CODEX_THREAD_ID=""), patch.object(worker, "run") as run:
            worker.dispatch("ds", Path.cwd(), "manual")
            run.assert_called_once_with("ds", Path.cwd(), "manual", None, 600)
            worker.dispatch("ds", Path.cwd(), "manual", "s")
            run.assert_called_with("ds", Path.cwd(), "manual", "s", 600)

    def test_dsh_session_store(self):
        self.assertEqual(worker.session_store(), worker.dsh_home() / "sessions")
        rows = {row["id"]: row for row in worker.patch_for("ds")}
        self.assertEqual(
            rows["session-persistence-jsonl"]["config"]["root"],
            str(worker.session_store()),
        )

    def test_zstd_dsh_session_verification(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            directory = root / "project" / "s"
            directory.mkdir(parents=True)
            content = json.dumps({"id": "s", "cwd": d}) + "\n" + turn_records(1, worker.ROUTES["ds"])
            compressed = directory / "session.v4.jsonl.zstd"
            with compressed.open("wb") as output:
                subprocess.run(["zstd", "-q", "-c"], input=content, text=True,
                               stdout=output, check=True)
            self.assertTrue(worker.verify_route(root, "ds", root, "s", 1))

    def test_grader_rejects_empty_solution(self):
        result = grade.check(lambda jobs, workers: [])
        self.assertEqual(result["passed"], 1)
        self.assertEqual(result["total"], 238)
