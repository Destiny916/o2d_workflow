"""Run one supervised turn in the DSH session store shared with Web."""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROUTES = {
    "ds": ("deepseek-official", "deepseek-flash", "max"),
    "sol": ("cctq", "gpt-6.2-sol", "xhigh"),
    "astra": ("cctq", "gpt-6.3-astra", "high"),
}
STATE = Path.home() / ".local/state/o2d"


def dsh_home():
    """Resolve the same DSH home used by dshHomePath() in profile bundles."""
    return Path(os.environ.get("DSH_HOME", Path.home() / ".dsh")).expanduser().resolve()


def session_store():
    """Use DSH's shared durable Session root so Web and CLI can find runs."""
    return dsh_home() / "sessions"


def patch_for(route):
    provider, model, effort = ROUTES[route]
    rows = [
        {"id": "credentials", "disabled": False},
        {"id": "session-title-llm", "disabled": True},
        {"id": "session-persistence-jsonl", "config": {
            "root": str(session_store())}},
        {"id": "agent-default-model", "config": {
            "provider": provider, "model": model, "reasoningEffort": effort}},
    ]
    if provider == "cctq":
        gateway = {
            "api": "openai-responses", "baseURL": "https://www.cctq.ai/v1",
            "apiKeyEnv": "CCTQ_API_KEY", "displayName": provider,
            "models": [{"id": model, "name": model, "reasoningEfforts": {effort: effort}}],
        }
        rows.append({"id": "llm-pi-ai", "config": {"providers": {provider: gateway}}})
    return rows


def command():
    root = Path(os.environ.get("DSH_ROOT", Path(__file__).resolve().parents[1]))
    cli = root / "apps/cli/lib/bin.js"
    if not cli.is_file():
        raise FileNotFoundError(f"Build DSH first or set DSH_ROOT: {cli}")
    nvm = Path.home() / ".nvm/versions/node/v24.22.3/bin/node"
    node = os.environ.get("O2D_NODE") or (str(nvm) if nvm.exists() else shutil.which("node"))
    if not node:
        raise FileNotFoundError("Set O2D_NODE to the Node executable")
    return [node, str(cli.resolve()), "headless"]


def summarize(events, code, timeout, resume):
    if not events or events[0]["type"] != "session":
        raise RuntimeError("No session event")
    sid = events[0]["sessionId"]
    if not sid or (resume and resume != sid):
        raise RuntimeError("Unexpected session")
    last = events[-1]
    final = last if last["type"] == "final" else {}
    reason = (final.get("reason") or {}).get("kind")
    steps = [e.get("usage") or {} for e in events if e.get("phase") == "step_end"]
    totals = {}
    for key in ("inputTokens", "outputTokens", "cacheReadTokens", "totalTokens"):
        if steps and all(key in u for u in steps):
            totals[key] = sum(u[key] for u in steps)
    return dict(session=sid, exitCode=code, timedOut=timeout, reason=reason,
                completed=not timeout and code == 0 and reason == "completed"
                and final.get("sessionId") == sid,
                tools=[e["tool"] for e in events if e["type"] == "tool_call"],
                toolErrors=sum(e.get("status") == "error" for e in events
                               if e["type"] == "tool_result"),
                steps=len(steps), usage=totals, answer=final.get("text", ""))


def verify_route(store, route, cwd, sid):
    """Check the saved request settings, including any changes during a session."""
    if not sid or not all(c.isalnum() or c in "-_" for c in sid):
        return False
    for path in store.glob(f"*/{sid}/session.v4.jsonl*"):
        if path.name not in ("session.v4.jsonl.zstd", "session.v4.jsonl"):
            continue
        if path.suffix == ".zstd":
            text = subprocess.run(["zstd", "-dcq", str(path)], check=True,
                                  capture_output=True, text=True).stdout
            lines = iter(text.rstrip("\n").split("\n"))
        else:
            handle = path.open()
            lines = iter(handle)
        try:
            meta = json.loads(next(lines, "{}"))
            if meta.get("cwd") != str(cwd) or meta.get("id") != sid:
                continue
            seen = False
            for line in lines:
                record = json.loads(line)
                if record.get("type") == "request/header":
                    config = record["data"]["header"]["config"]
                    keys = ("provider", "model", "reasoningEffort")
                    if tuple(config.get(k) for k in keys) != ROUTES[route]:
                        return False
                    seen = True
            return seen
        finally:
            if path.suffix != ".zstd":
                handle.close()
    return False


def run(route, cwd, task, resume=None, timeout=600):
    if not task.strip() or timeout <= 0:
        raise ValueError("Provide a task and a positive timeout")
    cwd = Path(cwd).resolve(strict=True)
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix=route + "-", dir=STATE))
    print(f"Run directory: {out}", file=sys.stderr, flush=True)
    patch = out / "route.yml"
    patch.write_text(json.dumps(patch_for(route), indent=2))
    args = command() + ["--patch", str(patch), "--permission-mode", "workspace-write",
                        "--approval-policy", "never", "--json"]
    if resume:
        args.extend(["--session-id", resume])
    env = {k: os.environ[k] for k in ("HOME", "PATH", "LANG", "USER", "DSH_HOME",
                                      "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY") if k in os.environ}
    env["DSH_HOME"] = str(dsh_home())
    env["PATH"] = str(Path(args[0]).parent) + os.pathsep + env["PATH"]
    start = time.monotonic()
    expired = False
    with (out / "stderr.log").open("xb") as errors:
        proc = subprocess.Popen(args + ["-"], cwd=cwd, env=env, start_new_session=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors)
        try:
            raw, _ = proc.communicate(task.encode(), timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raw, _ = proc.communicate()
            if isinstance(exc, KeyboardInterrupt):
                raise
            expired = True
    elapsed = round(time.monotonic() - start, 2)
    events = []
    with (out / "events.jsonl").open("x") as log:
        for line in raw.splitlines():
            event = json.loads(line)
            if event["type"] != "thinking":
                events.append(event)
                print(json.dumps(event, ensure_ascii=False), file=log)
    result = summarize(events, proc.returncode, expired, resume)
    verified = (events[0].get("cwd") == str(cwd)
                and verify_route(session_store(), route, cwd, result["session"]))
    result["completed"] &= verified
    result.update(route=route, seconds=elapsed, directory=str(out), verified=verified)
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("route", choices=ROUTES)
    parser.add_argument("--cwd", type=Path, required=True)
    parser.add_argument("--resume")
    parser.add_argument("--timeout", type=int, default=600)
    a = parser.parse_args()
    result = run(a.route, a.cwd, sys.stdin.read(), a.resume, a.timeout)
    print(json.dumps(result, ensure_ascii=False))
    sys.exit(0 if result["completed"] else 1)
