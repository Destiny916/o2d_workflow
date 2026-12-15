"""Offline regression cases for the supervisor and its independent checks."""
import json
from pathlib import Path
import tempfile
import unittest

import grade
import worker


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
            config = worker.patch_for("ds")[3]["config"]
            header = {"type": "request/header", "data": {"header": {"config": config}}}
            path.write_text(json.dumps({"id": "s", "cwd": d}) + "\n" + json.dumps(header) + "\n")
            self.assertTrue(worker.verify_route(root, "ds", root, "s"))
            config["reasoningEffort"] = "low"
            with path.open("a") as stream:
                print(json.dumps(header), file=stream)
            self.assertFalse(worker.verify_route(root, "ds", root, "s"))

    def test_routes(self):
        for name, level in [("ds", "max"), ("sol", "xhigh"), ("astra", "high")]:
            rows = {r["id"]: r for r in worker.patch_for(name)}
            self.assertEqual(rows["agent-default-model"]["config"]["reasoningEffort"], level)
            if name != "ds":
                provider = rows["llm-pi-ai"]["config"]["providers"]["cctq"]
                self.assertEqual(provider["models"][0]["reasoningEfforts"], {level: level})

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
            config = worker.patch_for("ds")[3]["config"]
            header = {"type": "request/header", "data": {"header": {"config": config}}}
            content = json.dumps({"id": "s", "cwd": d}) + "\n" + json.dumps(header) + "\n"
            compressed = directory / "session.v4.jsonl.zstd"
            with compressed.open("wb") as output:
                subprocess.run(["zstd", "-q", "-c"], input=content, text=True,
                               stdout=output, check=True)
            self.assertTrue(worker.verify_route(root, "ds", root, "s"))

    def test_grader_rejects_empty_solution(self):
        result = grade.check(lambda jobs, workers: [])
        self.assertEqual(result["passed"], 1)
        self.assertEqual(result["total"], 238)
