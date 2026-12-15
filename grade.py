"""Independent checks for a reviewed scheduler.py. Run with python3 -I -B."""
import copy
import json
from pathlib import Path
import random
import sys


def reference(jobs, workers):
    pending = {j["id"]: j for j in jobs}
    result, ends = [], {}
    now = 0
    while pending:
        free = workers - sum(t > now for t in ends.values())
        ready = [j for j in pending.values()
                 if all(d in ends and ends[d] <= now for d in j.get("deps", []))]
        ready.sort(key=lambda j: (-j.get("priority", 0), j["id"]))
        for job in ready[:free]:
            name = job["id"]
            ends[name] = now + job["duration"]
            result.append((name, now, ends[name]))
            del pending[name]
        now = min(t for t in ends.values() if t > now)
    return result


def cases():
    a = {"id": "a", "duration": 2}
    b = dict(a, id="b")
    yield [], 1, []
    yield [dict(a, duration=10**12)], 1, [("a", 0, 10**12)]
    simultaneous = [a, b, dict(a, id="c", deps=["a", "a"], priority=3),
                    dict(b, id="d", deps=["b"], priority=5), dict(a, id="e", priority=-1)]
    yield simultaneous, 2, reference(simultaneous, 2)
    for w in [True, 0, -1, 2.0, "1", None]:
        yield [a], w, None
    for jobs in (None, {}, (), [None], [a, a], [{}], [{"id": "x"}], [{"duration": 1}],
                 [dict(a, deps=["b"]), dict(b, deps=["a"])],
                 [a, b, dict(a, id="z", deps=["z"])]):
        yield jobs, 2, None
    for field, values in {"id": ["", None, 1], "duration": [True, -1, 0, "1", 1.0],
                          "priority": [False, 1.5, None], "deps": [None, "a", ["a"],
                          ["missing"], [1], [[]], ("a",)]}.items():
        for value in values:
            yield [dict(a, **{field: value})], 1, None
    rng = random.Random(1214)
    for _ in range(200):
        jobs = []
        for i in range(rng.randint(1, 30)):
            deps = [j["id"] for j in jobs if rng.random() < 0.13]
            jobs.append(dict(id=str(i), duration=rng.randint(1, 6),
                             priority=rng.randint(-2, 2), deps=deps + deps[:1]))
        rng.shuffle(jobs)
        count = rng.randint(1, 6)
        yield jobs, count, reference(jobs, count)
    chain = [dict(id=str(i), duration=1, deps=[str(i-1)] if i else []) for i in range(5000)]
    yield chain, 2, [(str(i), i, i+1) for i in range(len(chain))]


def check(schedule):
    failed = []
    for n, (jobs, count, expected) in enumerate(cases(), 1):
        original = copy.deepcopy(jobs)
        try:
            value = schedule(jobs, count)
        except ValueError:
            ok = expected is None
        except Exception as exc:
            failed.append((n, type(exc).__name__))
            continue
        else:
            ok = expected is not None and value == expected
        if not ok or original != jobs:
            failed.append((n, "wrong result, mutation or validation"))
    return {"passed": n - len(failed), "total": n, "failed": failed}


if __name__ == "__main__":
    sys.path.insert(0, str(Path(sys.argv[1]).resolve(strict=True)))
    from scheduler import schedule
    report = check(schedule)
    print(json.dumps(report))
    sys.exit(bool(report["failed"]))
