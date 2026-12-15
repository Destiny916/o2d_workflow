"""Dispatch the same task in separate directories. Review files before grading."""
import argparse
import json
from pathlib import Path
import tempfile

from worker import ROUTES, STATE, run


def compare(routes):
    task = Path(__file__).with_name("task.md").read_text()
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    batch = Path(tempfile.mkdtemp(dir=STATE, prefix="compare-"))
    print(batch, flush=True)
    success = True
    for route in routes:
        cwd = batch / route
        cwd.mkdir()
        try:
            result = run(route, cwd, task)
            success &= result["completed"]
        except (RuntimeError, ValueError, OSError, KeyError) as error:
            success = False
            result = {"route": route, "error": str(error)}
        (batch / f"{route}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
        print(json.dumps(result, ensure_ascii=False), flush=True)
    return success


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--route", action="append", choices=ROUTES, required=True)
    args = parser.parse_args()
    raise SystemExit(0 if compare(dict.fromkeys(args.route)) else 1)
