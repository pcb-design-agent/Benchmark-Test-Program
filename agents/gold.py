"""参考答案 agent：把 benchmark 里的 KiCad 原理图交出去。"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from agent_bench.catalog import get_task


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    payload = json.loads(Path(args.task).read_text(encoding="utf-8"))
    try:
        task = get_task(str(payload["id"]))
    except KeyError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    destination = Path(args.out)
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(task.reference, destination)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
