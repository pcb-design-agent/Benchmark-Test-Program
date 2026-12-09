"""Run the current PCB assistant on one benchmark task.

The bench asks for one .kicad_sch at --out. This wrapper calls the shared
executor in cs498_project_pcb and copies the schematic that write_schematic
actually wrote. It does not score the file and it does not change the agent.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import traceback
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROJECT = ROOT / "cs498_project_pcb"
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from app.agent.runner import AgentError, generate
from app.config import load_config
from app.llm.client import ModelError
from app.schemas.task import DesignTask

_HARNESS_NOTE = """
Draw this as a KiCad schematic with the project tools: create_project, then write_schematic.
Stay inside this run's project workspace. The harness copies the schematic file to the required output path.
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    payload = json.loads(Path(args.task).read_text(encoding="utf-8"))
    prompt = str(payload.get("prompt", "")).strip() + "\n\n" + _HARNESS_NOTE.strip()
    run_id = datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
    destination = Path(args.out)
    destination.parent.mkdir(parents=True, exist_ok=True)
    run_dir = PROJECT / "runs" / run_id
    try:
        result = generate(DesignTask(run_id, prompt), load_config())
    except (AgentError, ModelError) as exc:
        _note(destination, run_dir, f"stopped: {exc}")
        schematic = _find_schematic(run_dir)
        if schematic is None:
            print(str(exc), file=sys.stderr)
            return 1
        shutil.copyfile(schematic, destination)
        print(f"copied schematic after a stopped run: {schematic}", file=sys.stderr)
        return 0
    except Exception:
        _note(destination, run_dir, "crashed")
        traceback.print_exc()
        return 1
    schematic = result.schematic or _find_schematic(result.run_dir)
    _note(destination, result.run_dir, result.status + "\n" + result.summary)
    if schematic is None or not schematic.is_file():
        print(result.summary, file=sys.stderr)
        print("no schematic was written", file=sys.stderr)
        return 1
    shutil.copyfile(schematic, destination)
    print(result.summary)
    return 0


def _note(destination: Path, run_dir: Path, text: str) -> None:
    reason = ""
    result_path = run_dir / "result.json"
    if result_path.is_file():
        try:
            reason = str(json.loads(result_path.read_text(encoding="utf-8")).get("exit_reason") or "")
        except (OSError, ValueError):
            reason = ""
    destination.with_name("agent_note.txt").write_text(
        f"run_dir: {run_dir}\nexit_reason: {reason}\n\n{text}\n",
        encoding="utf-8",
    )


def _find_schematic(run_dir: Path) -> Path | None:
    result_path = run_dir / "result.json"
    if result_path.is_file():
        try:
            data = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        raw = data.get("schematic")
        if isinstance(raw, str) and Path(raw).is_file():
            return Path(raw)
        for project in data.get("projects") or []:
            if isinstance(project, dict) and isinstance(project.get("schematic"), str):
                path = Path(project["schematic"])
                if path.is_file():
                    return path
    projects = run_dir / "projects"
    if not projects.is_dir():
        return None
    matches = sorted(projects.glob("*/*.kicad_sch"))
    return matches[-1] if matches else None


if __name__ == "__main__":
    raise SystemExit(main())
