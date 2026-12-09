"""命令行入口。在 CS 498 目录运行 python -m agent_bench。"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from agent_bench.catalog import all_tasks, get_task
from agent_bench.runner import PASS_AT, format_report, grade_files, run_agent, score_schematic, select_tasks, summarize


def main(argv: list[str] | None = None) -> int:
    _utf8()
    parser = argparse.ArgumentParser(prog="agent_bench", description="用 benchmark 里的 KiCad 原理图测试 AI agent")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="列出任务")

    show = sub.add_parser("show", help="查看一道题的说明")
    show.add_argument("task_id")

    run = sub.add_parser("run", help="调用 agent 并打分")
    run.add_argument("--agent", required=True, help='agent 命令，例如 "python -m agent_bench.agents.gold"')
    run.add_argument("--task", action="append", dest="tasks", help="只跑这些任务 id，可重复")
    run.add_argument("--level", choices=["easy", "medium", "hard"])
    run.add_argument("--timeout", type=float, help="单题秒数。不传则不限时")
    run.add_argument("--budget", choices=["fixed", "extended"], default="fixed",
                     help="fixed 是正式对比用的预算；extended 把 Hard 的时限、轮数和工具次数加倍，只作诊断")
    run.add_argument("--out", type=Path, help="结果目录，默认 agent_bench/results/<时间>")
    run.add_argument("--verbose", action="store_true")

    grade = sub.add_parser("grade", help="给已经画好的 KiCad 原理图打分")
    grade.add_argument("--dir", type=Path, help="目录里每个 <任务 id>.kicad_sch 或 <任务 id>.sch")
    grade.add_argument("--file", action="append", help="任务id=原理图路径，可重复")
    grade.add_argument("--verbose", action="store_true")

    check = sub.add_parser("selftest", help="用参考答案和反例检查评分器")
    check.add_argument("--skip-subprocess", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "list":
        return _list()
    if args.command == "show":
        return _show(args.task_id)
    if args.command == "run":
        return _run(args)
    if args.command == "grade":
        return _grade(args)
    if args.command == "selftest":
        return _selftest(not args.skip_subprocess)
    return 2


def _list() -> int:
    print(f"{'id':<20} {'难度':<8} {'类型':<4} 标题")
    for task in all_tasks():
        print(f"{task.id:<20} {task.level:<8} {task.tier:<4} {task.title}")
    print(f"\n共 {len(all_tasks())} 题。及格线 {PASS_AT:.0f}。")
    return 0


def _show(task_id: str) -> int:
    try:
        task = get_task(task_id)
    except KeyError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"{task.title}  [{task.level} / {task.tier}]")
    print(f"来源: {task.source}")
    if task.notes:
        print(f"说明: {task.notes}")
    print()
    print(task.rendered_prompt())
    return 0


def _run(args) -> int:
    try:
        tasks = select_tasks(args.tasks, args.level)
    except KeyError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    out = args.out or Path(__file__).resolve().parent / "results" / datetime.now().strftime("%Y%m%dT%H%M%S")
    results = run_agent(args.agent, tasks, out / "work", args.timeout, args.budget)
    _write(out, args.agent, results, args.budget)
    print(format_report(results, args.verbose))
    print(f"\n结果目录: {out}")
    return 0 if all(result.final_passed for result in results) else 1


def _grade(args) -> int:
    files: dict[str, Path] = {}
    if args.dir:
        for pattern in ("*.kicad_sch", "*.sch"):
            for path in sorted(args.dir.glob(pattern)):
                files[_task_id(path)] = path
    for item in args.file or []:
        if "=" not in item:
            print("--file 的格式是 任务id=原理图.kicad_sch", file=sys.stderr)
            return 2
        task_id, raw = item.split("=", 1)
        files[task_id] = Path(raw)
    if not files:
        print("请用 --dir 或 --file 指定原理图。", file=sys.stderr)
        return 2
    try:
        results = grade_files(files)
    except KeyError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(format_report(results, args.verbose))
    return 0 if all(result.final_passed for result in results) else 1


def _selftest(run_subprocess: bool) -> int:
    failures: list[str] = []
    divider = get_task("voltage_divider")
    for task in all_tasks():
        if not task.reference.is_file():
            failures.append(f"{task.id} 找不到参考原理图 {task.reference}")
            continue
        result = score_schematic(task, task.reference)
        if result.error:
            failures.append(f"{task.id} 读参考图失败: {result.error}")
            continue
        if abs(result.max_points - 100) > 0.1:
            failures.append(f"{task.id} 满分是 {result.max_points}，应当是 100")
        elif result.earned < 99.9:
            missed = [f"{item.name} {item.earned:.1f}/{item.max_points:.0f} {item.detail}" for item in result.items if item.earned + 0.05 < item.max_points]
            failures.append(f"{task.id} 对照自身得分 {result.earned:.1f}: " + "；".join(missed))
    from agent_bench.kicad import load_schematic

    graph = load_schematic(divider.reference)
    if abs(graph.connection_ratio - 1) > 1e-6:
        failures.append(f"分压参考图有引脚没连上: {graph.pin_connected}/{graph.pin_total}")
    parts = sorted(graph.part_details)
    expected = [("R1", "resistor", "1000"), ("R2", "resistor", "1000"), ("V1", "source", "5")]
    if parts != expected:
        failures.append(f"分压参考图元件是 {parts}")
    weak = score_schematic(divider, _stub_file())
    if weak.earned >= 40:
        failures.append(f"只有一只电阻的原理图得分 {weak.earned:.1f}，应当明显不及格")
    if run_subprocess:
        from agent_bench.runner import ROOT

        out = ROOT / "agent_bench" / "results" / "selftest"
        try:
            results = run_agent("python -m agent_bench.agents.gold", [divider], out, timeout=30)
        except Exception as exc:
            failures.append(f"子进程协议失败: {exc}")
        else:
            if not results or results[0].earned < 99.9:
                detail = results[0].error if results else "没有结果"
                failures.append(f"gold agent 子进程未通过 voltage_divider: {detail}")
    if failures:
        print("自测未通过:")
        for item in failures:
            print(f"- {item}")
        return 1
    print(f"自测通过：{len(all_tasks())} 张参考原理图对照自身都是 100，残缺原理图会被拒绝。")
    return 0


def _task_id(path: Path) -> str:
    name = path.name
    for suffix in (".kicad_sch", ".sch"):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return path.stem


def _stub_file() -> Path:
    from agent_bench.agents.stub import MINIMAL_SCHEMATIC
    from agent_bench.runner import ROOT

    path = ROOT / "agent_bench" / "results" / "selftest" / "stub.kicad_sch"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(MINIMAL_SCHEMATIC, encoding="utf-8")
    return path


def _write(out: Path, agent: str, results, budget: str = "fixed") -> None:
    out.mkdir(parents=True, exist_ok=True)
    summary = summarize(results)
    selftest = []
    for task in all_tasks():
        if not task.reference.is_file():
            continue
        checked = score_schematic(task, task.reference)
        problems = checked.functional_problems
        selftest.append({
            "id": task.id,
            "raw_score": round(checked.earned, 2),
            "raw_passed": checked.passed,
            "functional_passed": None if problems is None else not problems,
            "error": checked.error,
        })
    report = {
        "agent": agent,
        "budget": budget,
        "summary": summary,
        "raw_passed": summary["raw_passed"],
        "review_adjustments": summary["adjusted"],
        "final_passed": summary["final_passed"],
        "tool_versions": _tool_versions(),
        "selftest": selftest,
        "tasks": [result.to_dict() for result in results],
    }
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "report.txt").write_text(format_report(results, verbose=True), encoding="utf-8")


def _tool_versions() -> dict:
    versions = {}
    for name in ("kicad-cli", "ngspice"):
        path = shutil.which(name)
        versions[name] = {"path": path or "", "version": _program_version(path) if path else ""}
    return versions


def _program_version(path: str) -> str:
    try:
        completed = subprocess.run(
            [path, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    text = (completed.stdout or completed.stderr or "").strip()
    return text.splitlines()[0] if text else ""


def _utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
