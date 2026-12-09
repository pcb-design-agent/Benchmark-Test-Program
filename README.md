# PCB Agent Bench

独立的 KiCad 原理图评测。题目来自 `benchmark/` 里的参考设计。agent 交一张 `.kicad_sch`，评分读取这张图，和参考原理图对照元件与网络。不启动 KiCad，也不导入 `cs498_project_pcb`。

14 道题：

| 难度 | 题目 |
| --- | --- |
| easy | 分压、RC 低通、按键 LED、蜂鸣器 |
| medium | 555 闪灯、桥式整流、7805 电源、三路 LED、节拍器、电机调速 |
| hard | LM317 限流电源、openPSU、USB-C PD、Eurorack VCO |

及格线是 70 分。对照同一张原理图时得分是 100。LM317 和 openPSU 的参考文件是旧版 `.sch`，评测会连同目录里的元件库一起读。USB-C 和按键 LED 的参考图是层次原理图，从根图纸读入子图。Eurorack 那份参考图只放了 AS3340、两只 TL074 和 AS3360，没有画出导线。

分数是三部分：元件是否都出现了（45）、有没有多画元件（10）、网络是否一致（45）。电阻、电容、电压按数值比较，`1K` 和 `1000` 视为相同。电压源只看两端分别接到哪，不追究正负画反。

## 运行

在 `CS 498` 目录：

```text
python -m agent_bench list
python -m agent_bench show voltage_divider
python -m agent_bench selftest
python -m agent_bench run --agent "python -m agent_bench.agents.gold"
python -m agent_bench grade --file voltage_divider=design.kicad_sch
```

`run` 会在 `agent_bench/results/<时间>/` 写下报告，以及每题的 `task.json` 和 `design.kicad_sch`。`--level easy` 可以只跑一档，`--task` 可以重复指定题目。

`agents/gold.py` 交 benchmark 里的参考原理图，`agents/stub.py` 交一只 10kΩ 电阻。两者用来检查评测本身。

`agents/codex.py` 调用本机已登录的 Codex，在一个空的临时目录里写原理图。命令要在 `CS 498` 目录执行，不要在 `agent_bench` 目录里执行。Codex 一轮通常超过题目自带的 120–180 秒，所以要另外给超时：

```text
python -m agent_bench run --agent "python -m agent_bench.agents.codex" --task voltage_divider --timeout 900 --out agent_bench/results/codex-baseline
```

模型默认用 Codex 账号里的当前模型。要固定模型时，先设置环境变量 `AGENT_BENCH_CODEX_MODEL`。

## Agent 协议

评测程序执行：

```text
<agent> --task <任务.json> --out <design.kicad_sch>
```

任务文件含有 `id`、`title`、`level`、`tier` 和 `prompt`。agent 退出码为 0，并把 KiCad 原理图写到 `--out`。文件内容如果是旧版 `EESchema` 文本，即使扩展名是 `.kicad_sch` 也会按旧格式读。超时、非零退出、写不出文件或文件不是原理图，记 0 分。

把自己的 agent 接进来时，包一层命令即可：读 `--task`，调用模型或现有的 PCB 助手，再把 `.kicad_sch` 写到 `--out`。本目录不调用课程项目里的工具循环。
