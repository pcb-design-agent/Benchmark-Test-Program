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
from agent_bench.function import functional_problems, functional_rubric
from agent_bench.kicad import KicadError, load_for_score, score_against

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
    exit_reason: str = ""
    functional_problems: list[str] | None = None
    review_adjustment: str = ""
    run_record: dict = field(default_factory=dict)
    functional_score: float | None = None
    functional_items: list[ScoreItem] = field(default_factory=list)

    def to_dict(self) -> dict:
        final_passed = self.final_passed
        return {
            "id": self.task_id,
            "title": self.title,
            "level": self.level,
            "tier": self.tier,
            "source": self.source,
            "raw_score": round(self.earned, 2),
            "score": round(self.earned, 2),
            "functional_score": None if self.functional_score is None else round(self.functional_score, 2),
            "max": self.max_points,
            "raw_passed": self.passed,
            "passed": final_passed,
            "functional_passed": None if self.functional_problems is None else not self.functional_problems,
            "functional_problems": self.functional_problems,
            "functional_items": [
                {
                    "name": item.name,
                    "earned": round(item.earned, 2),
                    "max": item.max_points,
                    "detail": item.detail,
                }
                for item in self.functional_items
            ],
            "review_adjustment": self.review_adjustment,
            "final_passed": final_passed,
            "exit_reason": self.exit_reason,
            "run_record": self.run_record,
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

    @property
    def final_passed(self) -> bool:
        if self.review_adjustment == "functional_accept":
            return True
        return self.passed


def score_schematic(
    task: Task,
    path: Path,
    elapsed_s: float = 0.0,
    exit_reason: str = "",
    run_record: dict | None = None,
) -> TaskResult:
    try:
        reference = load_for_score(task.reference)
        submission = load_for_score(path)
    except (OSError, KicadError) as exc:
        return _result(task, 0.0, 100.0, str(exc), [], elapsed_s, exit_reason or "unreadable")
    items = [
        ScoreItem(name, maximum, earned, detail)
        for name, maximum, earned, detail in score_against(reference, submission)
    ]
    earned = sum(item.earned for item in items)
    maximum = sum(item.max_points for item in items)
    try:
        checked = functional_problems(task.id, submission)
    except Exception as exc:
        checked = [f"Functional check failed to run: {exc}"]
    try:
        rubric = functional_rubric(task.id, submission, run_record)
    except Exception:
        rubric = None
    return _result(task, earned, maximum, None, items, elapsed_s, exit_reason, checked, rubric)


def _result(
    task: Task,
    earned: float,
    maximum: float,
    error: str | None,
    items: list[ScoreItem],
    elapsed_s: float,
    exit_reason: str = "",
    functional: list[str] | None = None,
    rubric: dict | None = None,
) -> TaskResult:
    passed = error is None and earned + 1e-6 >= PASS_AT
    func_score = float(rubric["score"]) if isinstance(rubric, dict) and "score" in rubric else None
    func_items = [
        ScoreItem(it["name"], float(it["max"]), float(it["earned"]), str(it["detail"]))
        for it in (rubric.get("items") or [])
    ] if isinstance(rubric, dict) else []
    rubric_ok = func_score is None or func_score + 1e-6 >= PASS_AT
    adjustment = ""
    if functional is not None and not functional and rubric_ok and error is None and not passed:
        adjustment = "functional_accept"
    if not exit_reason:
        if error and "秒" in error:
            exit_reason = "timeout"
        elif error:
            exit_reason = "agent_error"
        elif adjustment == "functional_accept" or passed:
            exit_reason = "passed"
        else:
            exit_reason = "verification_failed"
    return TaskResult(
        task.id,
        task.title,
        task.level,
        task.tier,
        task.source,
        earned,
        maximum,
        passed,
        error,
        items,
        elapsed_s,
        exit_reason,
        functional,
        adjustment,
        {},
        func_score,
        func_items,
    )


def select_tasks(ids: list[str] | None, level: str | None) -> list[Task]:
    chosen = all_tasks() if not ids else [get_task(task_id) for task_id in ids]
    if level:
        chosen = [task for task in chosen if task.level == level]
    if not chosen:
        raise KeyError("没有符合条件的任务")
    return chosen


# Two diagnostic budgets. A comparison uses the same profile for every agent.
BUDGETS = {
    "fixed": {
        "timeout_scale": 1,
        "env": {
            "PCB_BUDGET_PROFILE": "fixed",
            "PCB_MAX_TOOL_ROUNDS": "24",
            "PCB_MAX_TOOL_CALLS": "80",
            "PCB_MAX_TOKEN_CONTINUATIONS": "2",
        },
    },
    "extended": {
        "timeout_scale": 2,
        "env": {
            "PCB_BUDGET_PROFILE": "extended",
            "PCB_MAX_TOOL_ROUNDS": "48",
            "PCB_MAX_TOOL_CALLS": "160",
            "PCB_MAX_TOKEN_CONTINUATIONS": "4",
        },
    },
}


def _seconds(timeout: float | None, task: Task, profile: dict) -> float | None:
    """None means the harness waits until the agent exits."""
    if timeout is not None:
        return timeout
    if task.timeout_s is None:
        return None
    return task.timeout_s * profile["timeout_scale"]


def run_agent(
    command: str,
    tasks: list[Task],
    work_dir: Path,
    timeout: float | None = None,
    budget: str = "fixed",
) -> list[TaskResult]:
    profile = BUDGETS[budget]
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
        print(f"开始 {task.id}", flush=True)
        started = time.perf_counter()
        try:
            completed = subprocess.run(
                _argv(command) + ["--task", str(task_file), "--out", str(out_file)],
                cwd=ROOT,
                env=_env(profile["env"]),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_seconds(timeout, task, profile),
                check=False,
            )
        except subprocess.TimeoutExpired:
            elapsed = time.perf_counter() - started
            limit = _seconds(timeout, task, profile)
            if out_file.exists():
                record = _run_record(task_dir)
                results.append(_with_record(score_schematic(task, out_file, elapsed, "timeout", record), task_dir))
            else:
                results.append(_failed(task, f"超过 {int(limit)} 秒", elapsed, "timeout"))
        else:
            elapsed = time.perf_counter() - started
            if completed.returncode != 0:
                tail = (completed.stderr or completed.stdout or "").strip()[-500:]
                message = f"agent 退出码 {completed.returncode}" + (f": {tail}" if tail else "")
                results.append(_with_record(_failed(task, message, elapsed, _exit_from_note(task_dir, message)), task_dir))
            elif not out_file.exists():
                results.append(_with_record(_failed(task, "agent 没有写出原理图", elapsed, _exit_from_note(task_dir, "no schematic")), task_dir))
            else:
                record = _run_record(task_dir)
                results.append(_with_record(score_schematic(task, out_file, elapsed, _exit_from_note(task_dir, ""), record), task_dir))
        finished = results[-1]
        print(f"完成 {finished.task_id} {finished.earned:.1f} {finished.exit_reason}", flush=True)
    return results


def _exit_from_note(task_dir: Path, fallback: str) -> str:
    """The agent log names the stop. An outer timeout is recorded only by this harness."""
    note_path = task_dir / "agent_note.txt"
    text = note_path.read_text(encoding="utf-8", errors="replace") if note_path.is_file() else fallback
    for line in text.splitlines():
        if line.startswith("exit_reason:"):
            reason = line.split(":", 1)[1].strip()
            if reason in {"output_token_limit", "unsupported_symbol", "tool_error", "metric_miss"}:
                return reason
            break
    lowered = text.lower()
    if "output_token_limit" in lowered or "token limit" in lowered:
        return "output_token_limit"
    if "single-unit" in lowered or "multi-unit" in lowered or "unsupported symbol" in lowered:
        return "unsupported_symbol"
    if "verification_failed" in lowered or "design_invalid" in lowered:
        return "verification_failed"
    if fallback == "timeout":
        return "timeout"
    return ""


def _with_record(result: TaskResult, task_dir: Path) -> TaskResult:
    result.run_record = _run_record(task_dir)
    return result


def _run_record(task_dir: Path) -> dict:
    """The agent run this score belongs to: model, budget, and token counts."""
    note_path = task_dir / "agent_note.txt"
    if not note_path.is_file():
        return {}
    run_dir = None
    for line in note_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("run_dir:"):
            run_dir = Path(line.split(":", 1)[1].strip())
            break
    if run_dir is None or not run_dir.is_dir():
        return {}
    record: dict = {"run_dir": str(run_dir)}
    result_path = run_dir / "result.json"
    model_path = run_dir / "model.json"
    if result_path.is_file():
        try:
            data = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        for key in ("budget", "usage", "elapsed_s", "tool_time_s", "exit_reason", "simulation", "model_turn_count", "tool_call_count"):
            if key in data:
                record[key] = data[key]
    if model_path.is_file():
        try:
            record["model"] = json.loads(model_path.read_text(encoding="utf-8")).get("model", "")
        except (OSError, ValueError):
            pass
    return record


def _failed(task: Task, message: str, elapsed_s: float, exit_reason: str = "") -> TaskResult:
    return _result(task, 0.0, 100.0, message, [], elapsed_s, exit_reason)


def grade_files(files: dict[str, Path]) -> list[TaskResult]:
    results = []
    for task_id, path in files.items():
        task = get_task(task_id)
        results.append(score_schematic(task, path))
    return results


def summarize(results: list[TaskResult]) -> dict:
    by_level: dict[str, list[float]] = {}
    eff_scores: list[float] = []
    for result in results:
        by_level.setdefault(result.level, []).append(result.earned)
        eff = max(result.earned, result.functional_score) if result.functional_score is not None else result.earned
        eff_scores.append(eff)
    return {
        "count": len(results),
        "raw_passed": sum(1 for result in results if result.passed),
        "passed": sum(1 for result in results if result.passed),
        "final_passed": sum(1 for result in results if result.final_passed),
        "adjusted": sum(1 for result in results if result.review_adjustment),
        "mean": round(sum(result.earned for result in results) / len(results), 2) if results else 0,
        "effective_mean": round(sum(eff_scores) / len(eff_scores), 2) if eff_scores else 0,
        "by_level": {level: round(sum(scores) / len(scores), 2) for level, scores in by_level.items()},
        "pass_at": PASS_AT,
    }


def format_report(results: list[TaskResult], verbose: bool = False) -> str:
    lines = []
    for result in results:
        mark = "通过" if result.final_passed else "未过"
        if result.review_adjustment:
            mark += " 功能验收"
        func_col = f"  功能分 {result.functional_score:5.1f}/100" if result.functional_score is not None else ""
        lines.append(
            f"{result.task_id:<20} {result.level:<8} {result.tier:<4} {result.earned:6.1f}/{result.max_points:.0f}{func_col}  {mark}"
        )
        if result.exit_reason and result.exit_reason not in {"passed", "verification_failed"}:
            lines.append(f"  退出: {result.exit_reason}")
        if result.error:
            lines.append(f"  {result.error}")
        if result.functional_items and (verbose or not result.passed):
            for item in result.functional_items:
                lines.append(f"  * [功能] {item.name}: {item.earned:.1f}/{item.max_points:.0f}  {item.detail}")
        if verbose or (not result.passed and not result.error):
            for item in result.items:
                if verbose or item.earned + 0.05 < item.max_points:
                    lines.append(f"  - {item.name}: {item.earned:.1f}/{item.max_points:.0f}  {item.detail}")
    summary = summarize(results)
    lines.append("")
    levels = "  ".join(f"{level} {score:.1f}" for level, score in summary["by_level"].items())
    lines.append(
        f"参考均分 {summary['mean']:.1f}    综合均分 {summary['effective_mean']:.1f}    "
        f"参考图通过 {summary['raw_passed']}/{summary['count']}    "
        f"最终通过 {summary['final_passed']}/{summary['count']}    及格线 {PASS_AT:.0f}"
    )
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


def _env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    previous = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + previous if previous else "")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    if extra:
        env.update(extra)
    return env
