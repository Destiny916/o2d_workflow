"""Exercise a real DeepSeek implementation and revision in a fresh directory."""
import json
from pathlib import Path
import tempfile

from worker import STATE, run

INITIAL = ("只在当前目录编写 ranges.py 的 merge(pairs)，接受无序整数半开区间，"
           "合并重叠和相邻区间，返回排序的元组列表，忽略空区间。编写 test_ranges.py "
           "并执行 python3 -m unittest。禁止联网、git、子代理和目录外操作。简短报告。")
REVISION = ("继续原任务。增加逆序区间起点大于终点时抛 ValueError，保持其他语义不变。"
            "补充测试并运行。")


def main():
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    cwd = Path(tempfile.mkdtemp(dir=STATE, prefix="phase1-"))
    print(cwd, flush=True)
    session = None
    previous = None
    for prompt in (INITIAL, REVISION):
        result = run("ds", cwd, prompt, resume=session)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if not result["completed"]:
            raise SystemExit("DSH did not complete a verified turn")
        files = [cwd / name for name in ("ranges.py", "test_ranges.py")]
        if any(f.is_symlink() or not f.is_file() for f in files):
            raise SystemExit("Expected two regular Python files")
        current = [f.read_bytes() for f in files]
        if not all(current) or (previous and any(a == b for a, b in zip(previous, current))):
            raise SystemExit("Both implementation and tests must change")
        previous = current
        session = result["session"]


if __name__ == "__main__":
    main()
