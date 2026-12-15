"""Offline regression cases for the supervisor and its independent checks."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import grade
import worker


def turn_records(turn, *routes):
    records = [{"type": "turn/start", "data": {"turn": turn}}]
    for route in routes:
        config = worker.patch_for(route)[3]["config"]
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
            path.write_text(json.dumps({"id": "s", "cwd": d}) + "\n"
                            + turn_records(1, "ds") + turn_records(2, "astra")
                            + turn_records(3) + turn_records(4, "ds", "astra"))
            self.assertTrue(worker.verify_route(root, "ds", root, "s", 1))
            self.assertFalse(worker.verify_route(root, "ds", root, "s", 2))
            self.assertTrue(worker.verify_route(root, "astra", root, "s", 2))
            self.assertTrue(worker.verify_route(root, "astra", root, "s", 3))
            self.assertFalse(worker.verify_route(root, "astra", root, "s", 4))
            self.assertFalse(worker.verify_route(root, "astra", root, "s", 5))

    def test_routes(self):
        for name, level in [("ds", "max"), ("astra", "high")]:
            rows = {r["id"]: r for r in worker.patch_for(name)}
            self.assertEqual(rows["agent-default-model"]["config"]["reasoningEffort"], level)
            self.assertTrue(rows["tool-registry-native"]["disabled"])
            self.assertFalse(rows["tool-registry-ptc"]["disabled"])
            self.assertIs(rows["agent-team"]["config"]["defaultEnabled"], True)
            if name != "ds":
                provider = rows["llm-pi-ai"]["config"]["providers"]["cctq"]
                self.assertEqual(provider["models"][0]["reasoningEfforts"], {level: level})

    def test_threads_and_takeover(self):
        with tempfile.TemporaryDirectory() as d, patch.object(worker, "run") as run, \
                patch.object(worker, "THREAD_MAP", Path(d) / "mapping"), \
                patch.dict(os.environ, CODEX_THREAD_ID="a"):
            cwd = Path(d)
            run.return_value = {"session": "session-a", "completed": True}
            worker.dispatch("ds", cwd, "start")
            run.assert_called_once_with("ds", cwd, "start", None, 600)
            with self.assertRaises(ValueError):
                worker.dispatch("astra", cwd, "take over", review="  ")
            self.assertEqual(run.call_count, 1)
            worker.dispatch("astra", cwd, "take over", review="fix the bug")
            args = run.call_args.args
            self.assertEqual(args[:2], ("astra", cwd))
            self.assertIn("take over", args[2])
            self.assertIn("fix the bug", args[2])
            self.assertEqual(args[3:], ("session-a", 600))
            with self.assertRaises(ValueError):
                worker.dispatch("astra", cwd, "again", review="fix another bug")
            self.assertEqual(run.call_count, 2)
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

    def test_first_dispatch_cannot_skip_deepseek(self):
        with tempfile.TemporaryDirectory() as d, patch.object(worker, "run") as run, \
                patch.object(worker, "THREAD_MAP", Path(d) / "mapping"), \
                patch.dict(os.environ, CODEX_THREAD_ID="fresh"):
            with self.assertRaisesRegex(ValueError, "completed DeepSeek"):
                worker.dispatch("astra", Path(d), "first task", review="anticipated issue")
            run.assert_not_called()
            self.assertFalse(worker.thread_mapping("fresh").exists())

    def test_old_mapping_has_no_astra_eligibility(self):
        with tempfile.TemporaryDirectory() as d, patch.object(worker, "run") as run, \
                patch.object(worker, "THREAD_MAP", Path(d) / "mapping"), \
                patch.dict(os.environ, CODEX_THREAD_ID="a"):
            cwd = Path(d)
            path = worker.thread_mapping("a")
            path.parent.mkdir(mode=0o700, parents=True)
            path.write_text(json.dumps({
                "cwd": str(cwd), "dshHome": str(worker.dsh_home()), "session": "session-a",
            }))
            with self.assertRaises(ValueError):
                worker.dispatch("astra", cwd, "take over", review="fix the bug")
            run.assert_not_called()

    def test_new_ds_call_clears_old_eligibility(self):
        with tempfile.TemporaryDirectory() as d, patch.object(worker, "run") as run, \
                patch.object(worker, "THREAD_MAP", Path(d) / "mapping"), \
                patch.dict(os.environ, CODEX_THREAD_ID="a"):
            cwd = Path(d)
            worker.save_thread_session("a", cwd, "session-a", True)
            states = []

            def fake_run(route, directory, task, resume, timeout):
                states.append(worker.load_thread_binding("a", cwd)["eligible"])
                return {"session": resume, "completed": False}

            run.side_effect = fake_run
            worker.dispatch("ds", cwd, "revise")
            self.assertEqual(states, [False])
            with self.assertRaises(ValueError):
                worker.dispatch("astra", cwd, "take over", review="fix the bug")
            self.assertEqual(run.call_count, 1)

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
            with self.assertRaises(ValueError):
                worker.dispatch("astra", Path.cwd(), "manual", review="fix the bug")
            with self.assertRaises(ValueError):
                worker.dispatch("astra", Path.cwd(), "manual", "s")
            worker.dispatch("astra", Path.cwd(), "manual", "s", review="fix the bug")
            args = run.call_args.args
            self.assertIn("manual", args[2])
            self.assertIn("fix the bug", args[2])
            self.assertEqual(args[3:], ("s", 600))

    def test_sol_route_is_not_active(self):
        self.assertNotIn("sol", worker.ROUTES)

    def test_dsh_session_store(self):
        self.assertEqual(worker.session_store(), worker.dsh_home() / "sessions")
        rows = {row["id"]: row for row in worker.patch_for("ds")}
        self.assertEqual(
            rows["session-persistence-jsonl"]["config"]["root"],
            str(worker.session_store()),
        )

    def test_zstd_dsh_session_verification(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            directory = root / "project" / "s"
            directory.mkdir(parents=True)
            content = json.dumps({"id": "s", "cwd": d}) + "\n" + turn_records(1, "ds")
            compressed = directory / "session.v4.jsonl.zstd"
            with compressed.open("wb") as output:
                subprocess.run(["zstd", "-q", "-c"], input=content, text=True,
                               stdout=output, check=True)
            self.assertTrue(worker.verify_route(root, "ds", root, "s", 1))

    def test_grader_rejects_empty_solution(self):
        result = grade.check(lambda jobs, workers: [])
        self.assertEqual(result["passed"], 1)
        self.assertEqual(result["total"], 238)
