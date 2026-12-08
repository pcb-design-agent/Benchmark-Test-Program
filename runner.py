"""启动外部 agent，或直接给一张 KiCad 原理图打分。"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from agent_bench.catalog import Task, all_tasks, get_task
from agent_bench.kicad import KicadError, load_schematic, score_against

PASS_AT = 70.0
ROOT = Path(__file__).resolve().parents[1]


@dataclass
class ScoreItem:
    name: str
    max_points: float
    earned: float
    detail: str


@dataclass
class TaskResult:
    task_id: str
    title: str
    level: str
    tier: str
    source: str
    earned: float
    max_points: float
    passed: bool
    error: str | None = None
    items: list[ScoreItem] = field(default_factory=list)
    elapsed_s: float = 0.0

    def to_dict(self) -> dict:
        return {
            "id": self.task_id,
            "title": self.title,
            "level": self.level,
            "tier": self.tier,
            "source": self.source,
            "score": round(self.earned, 2),
            "max": self.max_points,
            "passed": self.passed,
            "error": self.error,
            "elapsed_s": round(self.elapsed_s, 3),
            "items": [
                {
                    "name": item.name,
                    "earned": round(item.earned, 2),
                    "max": item.max_points,
                    "detail": item.detail,
                }
                for item in self.items
            ],
        }


def score_schematic(task: Task, path: Path, elapsed_s: float = 0.0) -> TaskResult:
    try:
        reference = load_schematic(task.reference)
        submission = load_schematic(path)
    except (OSError, KicadError) as exc:
        return _result(task, 0.0, 100.0, str(exc), [], elapsed_s)
    items = [
        ScoreItem(name, maximum, earned, detail)
        for name, maximum, earned, detail in score_against(reference, submission)
    ]
    earned = sum(item.earned for item in items)
    maximum = sum(item.max_points for item in items)
    return _result(task, earned, maximum, None, items, elapsed_s)


def _result(task: Task, earned: float, maximum: float, error: str | None, items: list[ScoreItem], elapsed_s: float) -> TaskResult:
    return TaskResult(
        task.id,
        task.title,
        task.level,
        task.tier,
        task.source,
        earned,
        maximum,
        error is None and earned + 1e-6 >= PASS_AT,
        error,
        items,
        elapsed_s,
    )


def select_tasks(ids: list[str] | None, level: str | None) -> list[Task]:
    chosen = all_tasks() if not ids else [get_task(task_id) for task_id in ids]
    if level:
        chosen = [task for task in chosen if task.level == level]
    if not chosen:
        raise KeyError("没有符合条件的任务")
    return chosen


def run_agent(command: str, tasks: list[Task], work_dir: Path, timeout: float | None = None) -> list[TaskResult]:
    work_dir.mkdir(parents=True, exist_ok=True)
    results: list[TaskResult] = []
    for task in tasks:
        task_dir = work_dir / task.id
        task_dir.mkdir(parents=True, exist_ok=True)
        task_file = task_dir / "task.json"
        out_file = task_dir / "design.kicad_sch"
        task_file.write_text(
            json.dumps(
                {
                    "id": task.id,
                    "title": task.title,
                    "level": task.level,
                    "tier": task.tier,
                    "prompt": task.rendered_prompt(),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        if out_file.exists():
            out_file.unlink()
        started = time.perf_counter()
        try:
            completed = subprocess.run(
                _argv(command) + ["--task", str(task_file), "--out", str(out_file)],
                cwd=ROOT,
                env=_env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout or task.timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired:
            results.append(_failed(task, f"超过 {int(timeout or task.timeout_s)} 秒", time.perf_counter() - started))
            continue
        elapsed = time.perf_counter() - started
        if completed.returncode != 0:
            tail = (completed.stderr or completed.stdout or "").strip()[-500:]
            message = f"agent 退出码 {completed.returncode}" + (f": {tail}" if tail else "")
            results.append(_failed(task, message, elapsed))
            continue
        if not out_file.exists():
            results.append(_failed(task, "agent 没有写出原理图", elapsed))
            continue
        results.append(score_schematic(task, out_file, elapsed))
    return results


def _failed(task: Task, message: str, elapsed_s: float) -> TaskResult:
    return _result(task, 0.0, 100.0, message, [], elapsed_s)


def grade_files(files: dict[str, Path]) -> list[TaskResult]:
    results = []
    for task_id, path in files.items():
        task = get_task(task_id)
        results.append(score_schematic(task, path))
    return results


def summarize(results: list[TaskResult]) -> dict:
    by_level: dict[str, list[float]] = {}
    for result in results:
        by_level.setdefault(result.level, []).append(result.earned)
    return {
        "count": len(results),
        "passed": sum(1 for result in results if result.passed),
        "mean": round(sum(result.earned for result in results) / len(results), 2) if results else 0,
        "by_level": {level: round(sum(scores) / len(scores), 2) for level, scores in by_level.items()},
        "pass_at": PASS_AT,
    }


def format_report(results: list[TaskResult], verbose: bool = False) -> str:
    lines = []
    for result in results:
        mark = "通过" if result.passed else "未过"
        lines.append(
            f"{result.task_id:<20} {result.level:<8} {result.tier:<4} {result.earned:6.1f}/{result.max_points:.0f}  {mark}"
        )
        if result.error:
            lines.append(f"  {result.error}")
        if verbose or (not result.passed and not result.error):
            for item in result.items:
                if verbose or item.earned + 0.05 < item.max_points:
                    lines.append(f"  - {item.name}: {item.earned:.1f}/{item.max_points:.0f}  {item.detail}")
    summary = summarize(results)
    lines.append("")
    levels = "  ".join(f"{level} {score:.1f}" for level, score in summary["by_level"].items())
    lines.append(f"平均 {summary['mean']:.1f}    通过 {summary['passed']}/{summary['count']}    及格线 {PASS_AT:.0f}")
    if levels:
        lines.append(levels)
    return "\n".join(lines)


def _argv(command: str) -> list[str]:
    argv = shlex.split(command, posix=(os.name != "nt"))
    if not argv:
        raise ValueError("没有给出 agent 命令")
    if argv[0].lower() in {"python", "python3", "py"}:
        argv[0] = sys.executable
    return argv


def _env() -> dict[str, str]:
    env = os.environ.copy()
    previous = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + previous if previous else "")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env
