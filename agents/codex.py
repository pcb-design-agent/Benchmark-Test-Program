"""用本机 Codex CLI 做一道题，并把原理图交到 --out。

Codex 的工作目录是一个空的临时文件夹，里面只有题目。参考原理图不在这个目录里。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_INSTRUCTION = """\
请只根据当前目录里的 TASK.md 完成本题。
把 KiCad 原理图写到当前目录的 design.kicad_sch。
不要读取、搜索或修改当前目录以外的任何文件。
写完后确认 design.kicad_sch 已经存在。
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    payload = json.loads(Path(args.task).read_text(encoding="utf-8"))
    destination = Path(args.out)
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        exe = find_codex()
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    sandbox = Path(tempfile.mkdtemp(prefix="agent_bench_codex_"))
    (sandbox / "TASK.md").write_text(_task_text(payload), encoding="utf-8")
    log_path = destination.with_name("codex.log")
    command = _command(exe, sandbox)
    with log_path.open("w", encoding="utf-8", errors="replace") as log:
        log.write("$ " + subprocess.list2cmdline(command) + "\n\n")
        log.flush()
        completed = subprocess.run(
            command,
            cwd=sandbox,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    schematic = _find_schematic(sandbox)
    if schematic is None:
        extracted = _extract_schematic(log_path.read_text(encoding="utf-8", errors="replace"))
        if extracted:
            schematic = sandbox / "design.kicad_sch"
            schematic.write_text(extracted + "\n", encoding="utf-8")
    _note(destination, exe, sandbox, completed.returncode, schematic, log_path)
    if schematic is None or not schematic.is_file():
        tail = log_path.read_text(encoding="utf-8", errors="replace").strip()[-500:]
        print(tail or "Codex 没有写出原理图", file=sys.stderr)
        return 1
    shutil.copyfile(schematic, destination)
    print(f"copied {schematic}")
    return 0


def find_codex() -> Path:
    """定位 Codex 可执行文件。桌面版不会把它放进 PATH。"""
    candidates = []
    if os.environ.get("CODEX_CLI_PATH"):
        candidates.append(Path(os.environ["CODEX_CLI_PATH"]))
    found = shutil.which("codex")
    if found:
        candidates.append(Path(found))
    config = Path.home() / ".codex" / "config.toml"
    if config.is_file():
        text = config.read_text(encoding="utf-8", errors="replace")
        candidates.extend(Path(item) for item in re.findall(r"CODEX_CLI_PATH\s*=\s*'([^']+)'", text))
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(
        "找不到 codex.exe。确认 Codex 桌面版已安装并登录，或设置 CODEX_CLI_PATH。"
    )


def _command(exe: Path, sandbox: Path) -> list[str]:
    command = [
        str(exe),
        "exec",
        "--skip-git-repo-check",
        "--color",
        "never",
        "-C",
        str(sandbox),
        "-s",
        "workspace-write",
        "-c",
        'approval_policy="never"',
    ]
    model = os.environ.get("AGENT_BENCH_CODEX_MODEL", "").strip()
    if model:
        command.extend(["-m", model])
    command.append(_INSTRUCTION.strip())
    return command


def _task_text(payload: dict) -> str:
    prompt = str(payload.get("prompt", "")).strip()
    return (
        f"{prompt}\n\n"
        "提交要求：\n"
        "只在当前目录里工作，不要打开其他文件夹，也不要寻找参考原理图。\n"
        "把结果写入当前目录的 design.kicad_sch。这就是要提交的那一份原理图。\n"
        "文件使用 KiCad 原理图的 s-expression。电源和地用 KiCad 电源符号，取值写在 Value 里。\n"
    )


def _find_schematic(sandbox: Path) -> Path | None:
    preferred = sandbox / "design.kicad_sch"
    if preferred.is_file() and preferred.stat().st_size > 0:
        return preferred
    matches = [
        path
        for path in sandbox.rglob("*")
        if path.is_file() and path.suffix.lower() in {".kicad_sch", ".sch"} and path.stat().st_size > 0
    ]
    return max(matches, key=lambda path: path.stat().st_mtime) if matches else None


def _extract_schematic(text: str) -> str | None:
    start = text.find("(kicad_sch")
    if start < 0:
        return None
    depth = 0
    for index, char in enumerate(text[start:], start):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def _note(destination: Path, exe: Path, sandbox: Path, returncode: int, schematic: Path | None, log_path: Path) -> None:
    model = ""
    if log_path.is_file():
        matched = re.search(r"^model:\s*(\S+)", log_path.read_text(encoding="utf-8", errors="replace"), re.MULTILINE)
        if matched:
            model = matched.group(1)
    destination.with_name("agent_note.txt").write_text(
        "\n".join(
            [
                f"codex: {exe}",
                f"model: {model or os.environ.get('AGENT_BENCH_CODEX_MODEL', '').strip() or 'account default'}",
                f"sandbox: {sandbox}",
                f"exit: {returncode}",
                f"schematic: {schematic or ''}",
                f"log: {log_path}",
                "",
            ]
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    raise SystemExit(main())
