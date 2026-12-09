"""评测任务。每题的参考答案是 benchmark 里的那份 KiCad 原理图。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "benchmark" / "pcb file" / "pcb file"
PORTFOLIO = BENCH / "PCB-Design-Internship-Circuit-Portfolio-main" / "PCB-Design-Internship-Circuit-Portfolio-main"

DELIVERABLE = """
请画出 KiCad 原理图，保存到命令行 --out 给出的文件。
评分直接读取这份原理图，和 benchmark 里的参考原理图对照：元件种类、取值，以及它们连成的网络。
电源和地用 KiCad 电源符号。取值写在符号的 Value 里。
""".strip()


def _portfolio(folder: str) -> Path:
    return PORTFOLIO / folder / f"{folder}.kicad_sch"


@dataclass
class Task:
    id: str
    title: str
    level: str
    tier: str
    source: str
    prompt: str
    reference: Path
    timeout_s: int | None = None
    notes: str = ""

    def rendered_prompt(self) -> str:
        return self.prompt.strip() + "\n\n" + DELIVERABLE


TASKS: list[Task] = [
    Task(
        id="voltage_divider",
        title="电阻分压",
        level="easy",
        tier="功能",
        source="benchmark/PCB-Design-Internship-Circuit-Portfolio/Voltage Divider",
        notes="参考图是一只 5V 电压源和两只 1kΩ。功能验收也接受用 +5V 与 GND 表示外部 5V，参考图匹配分仍对照那只电压源。",
        reference=_portfolio("Voltage Divider"),
        prompt="""
画一张两只电阻的直流分压原理图。这是一个由外部 5V 供电的电路。
图里可以放一只 5V 电压源，也可以用 +5V 和 GND 电源符号表示外部供电。两种都按分压关系验收。
参考图匹配分仍会对照参考图里的那只 5V 电压源，用来看差别，不作为唯一的通过条件。
两只电阻都是 1kΩ，串联在供电和地之间，中点是输出。供电的一端接地。
""".strip(),
    ),
    Task(
        id="low_pass_filter",
        title="RC 低通",
        level="easy",
        tier="功能",
        source="benchmark/PCB-Design-Internship-Circuit-Portfolio/Low Pass Filter",
        notes="参考图是螺丝端子、1kΩ 和 1µF。电容另一端接地。",
        reference=_portfolio("Low Pass Filter"),
        prompt="""
画一张无源一阶 RC 低通原理图。输入用一只两脚螺丝端子，1 脚接到 1kΩ。
电阻另一端是输出，并从这里接一只 1µF 到地。
""".strip(),
    ),
    Task(
        id="simple_led",
        title="按键点亮 LED",
        level="easy",
        tier="功能",
        source="benchmark/PCB-Design-Internship-Circuit-Portfolio/Simple LED Circuit",
        notes="参考图是层次原理图：电池、轻触按键、未标阻值的电阻和 LED。评分读的是根图纸。",
        reference=_portfolio("Simple LED Circuit"),
        prompt="""
画一张按键点亮 LED 的原理图，可以用层次图纸。电池用 Battery_Cell。
电池正极接轻触按键 SW_PUSH，按键再接电阻，电阻再接 LED 阳极。
LED 阴极和电池负极都在 GND 上。电阻没有规定欧姆数，Value 写 R。
""".strip(),
    ),
    Task(
        id="buzzer_alarm",
        title="三极管蜂鸣器",
        level="easy",
        tier="功能",
        source="benchmark/PCB-Design-Internship-Circuit-Portfolio/Buzzer Alarm",
        notes="参考图用 VCC/GND 符号。集电极在 GND，蜂鸣器在 VCC 和发射极之间。",
        reference=_portfolio("Buzzer Alarm"),
        prompt="""
画一张按键蜂鸣器原理图，电源用 VCC 和 GND 符号，三极管是 BC547。
轻触按键 SW_PUSH 从 VCC 接到 1kΩ，1kΩ 另一端接基极。10kΩ 从基极接到 GND。集电极接 GND。
蜂鸣器接在 VCC 和发射极之间：标 “-” 的一端接 VCC，标 “+” 的一端接发射极。
""".strip(),
    ),
    Task(
        id="led_blink_555",
        title="555 闪灯",
        level="medium",
        tier="功能",
        source="benchmark/PCB-Design-Internship-Circuit-Portfolio/LED Blink Using IC555",
        notes="参考图是 NA555P、两只 1MΩ、1.5nF、0.01µF、470Ω 和 LED。",
        reference=_portfolio("LED Blink Using IC555"),
        prompt="""
用 NA555P 画一张无稳态闪灯原理图。电源从一只两脚螺丝端子进入。
555 的 GND 脚接地，RESET 和 VCC 接端子的正端。
一只 1MΩ 从正端接到 DISCH，另一只 1MΩ 从 DISCH 接到 THRES。TRIG 与 THRES 相连。
1.5nF 从 THRES 接到地。0.01µF 从 CONT 接到地。
OUT 经 470Ω 接到 LED 阳极，LED 阴极接地。
""".strip(),
    ),
    Task(
        id="bridge_rectifier",
        title="桥式整流",
        level="medium",
        tier="功能",
        source="benchmark/PCB-Design-Internship-Circuit-Portfolio/Bridge Rectifier",
        notes="参考图用两只 12V 源、四只 1N4007、4000µF 和 1kΩ。",
        reference=_portfolio("Bridge Rectifier"),
        prompt="""
画一张桥式整流原理图。用两只 12V 电压源表示交流，分别接到桥的两个交流角。
四只二极管都是 1N4007：两个阴极并成直流正，两个阳极并成直流负。
4000µF 和 1kΩ 都跨在直流正负两端。
""".strip(),
    ),
    Task(
        id="voltage_regulator",
        title="5V 线性电源",
        level="medium",
        tier="功能",
        source="benchmark/PCB-Design-Internship-Circuit-Portfolio/Voltage Regulator",
        notes="参考图里四只整流二极管的 Value 是 D，不是具体型号。",
        reference=_portfolio("Voltage Regulator"),
        prompt="""
画一张 +5V 线性电源原理图。输入和输出各用一只两脚螺丝端子。
四只整流二极管的 Value 写 D，接成桥，直流负端接地。2200µF 跨在整流输出上。
L7805 的输入接整流正，地脚接地，输出是 5V。10µF 从 5V 接到地。
330Ω 和 LED 串联在 5V 与地之间，阴极接地。输出端子提供 5V 和地。
""".strip(),
    ),
    Task(
        id="led_array",
        title="三路 LED 驱动",
        level="medium",
        tier="功能",
        source="benchmark/PCB-Design-Internship-Circuit-Portfolio/LED Circuit",
        notes="功能验收：发射极接地，集电极接各串末端阴极，470Ω 与三只 LED 串联。10kΩ 另一端和三只电容的接法题目不规定，不参与功能验收。参考图匹配分仍单独记录。",
        reference=_portfolio("LED Circuit"),
        prompt="""
画一张三路 LED 驱动原理图，电源用 Battery_Cell。电池负极是地，三只 BC547 的发射极都接到这颗地。
每一路有一只 BC547、一只 10kΩ、一只 470Ω 和三只串联 LED。
10kΩ 的一端接该路基极。另一端是这一路的输入，不要求接到特定网络。
470Ω 与三只 LED 串联。LED 阳极朝向电阻，阴极朝向下一只 LED，最后一只的阴极接到这一路的集电极。
三只电容的 Value 写 C。题目没有规定电容接到哪里，连接方式不参与功能验收，只要三只都在图上。
电池电压和电容数值题目没有给出。没有这些数就不要编造仿真条件，把仿真记为条件不足。
""".strip(),
    ),
    Task(
        id="metronome",
        title="555 节拍器",
        level="medium",
        tier="功能",
        source="benchmark/PCB-Design-Internship-Circuit-Portfolio/METRONOME",
        notes="参考图里的定时电阻、电容和电位器大多没有标数值。555 的 Value 是 555。",
        reference=_portfolio("METRONOME"),
        prompt="""
画一张 555 节拍器原理图。电源用 Battery_Cell。定时器的 Value 写 555。
图中还要有一只电位器、一只扬声器、两只电阻和三只电容。
这些电阻、电容和电位器没有规定数值，Value 分别写 R、C 和 R_Variable。
TRIG 与 THRES 连在一起，并经过其中一只电容。扬声器要接到电路里。
""".strip(),
    ),
    Task(
        id="motor_speed",
        title="PWM 电机调速",
        level="medium",
        tier="功能",
        source="benchmark/PCB-Design-Internship-Circuit-Portfolio/Motor Speed Controller",
        notes="参考图是 ICM7555、L293、直流电机、两只 1N4001、两只 100Ω、1kΩ、10µF 和一只开关。",
        reference=_portfolio("Motor Speed Controller"),
        prompt="""
画一张 PWM 直流电机调速原理图。电源用一只两脚螺丝端子。
定时器 Value 写 ICM7555xP，驱动器是 L293，电机是 Motor_DC。
电机两端反并两只 1N4001。另外放入两只 100Ω、一只 1kΩ、一只 10µF，以及一只开关。
还有一只电阻没有规定数值，Value 写 R。555 的输出要接到 L293 的使能端，电机接到 L293 的两路输出。
""".strip(),
    ),
    Task(
        id="dual_lm317",
        title="LM317 可调限流电源",
        level="hard",
        tier="功能",
        source="benchmark/DualLM317BenchSupply",
        notes="参考图是旧版 .sch，子图 current_limit_r.sch 会一并读入。",
        reference=BENCH / "DualLM317BenchSupply-master" / "DualLM317BenchSupply-master" / "DualLM317BenchSupply" / "DualLM317BenchSupply.sch",
        prompt="""
画一张双 LM317 台面电源原理图。一个直流输入端子，负极接地。
一只 LM317 调电压：输出和调整端之间有设定电阻，电位器从调整端接到地。
另一只 LM317 做电流限制，限流电阻按 I = 1.25 / R 分成多档，并有一只开关跨在输出和调整端上，用来旁路限流。
""".strip(),
    ),
    Task(
        id="open_psu",
        title="0–30V 线性电源",
        level="hard",
        tier="功能",
        source="benchmark/openPSU",
        notes="参考图是旧版 .sch，符号来自同目录的 openPSU-cache.lib。",
        reference=BENCH / "openPSU-master" / "openPSU-master" / "hardware" / "design" / "openPSU.sch",
        prompt="""
画一张 0–30V、0–3A 线性实验电源的 KiCad 原理图。
板上要能接到变压器、电压电位器和电流电位器。
电路包含整流二极管、保险丝、基准源 MAX874、TL081、NPN 和 PNP 功率管、稳压二极管、指示灯和地。
""".strip(),
    ),
    Task(
        id="usb_c_pd",
        title="USB-C 12V 电源",
        level="hard",
        tier="功能",
        source="benchmark/usb-c-power-adapter",
        notes="参考图是层次原理图。评分从根图纸 usb-c-power-adapter.kicad_sch 读入子图。",
        reference=BENCH / "usb-c-power-adapter-main" / "usb-c-power-adapter-main" / "usb-c-power-adapter.kicad_sch",
        prompt="""
画一张 USB-C 供电转多路直流的电源原理图，可以用层次图纸。
包含 PD 受电控制器 STUSB4500、降压芯片 SIC477 和它的电感，以及 5V、3.3V 电源。
至少要有 USB-C 输入、直流输出，以及一只 I2C 或 Qwiic 编程口。
""".strip(),
    ),
    Task(
        id="eurorack_vco",
        title="Eurorack VCO",
        level="hard",
        tier="功能",
        source="benchmark/Eurorack-VCO-Module",
        notes="这份参考原理图放了 AS3340、两只 TL074 和 AS3360，没有画出导线。",
        reference=BENCH / "Eurorack-VCO-Module-main" / "Eurorack_VCO_Module.kicad_sch",
        prompt="""
画一张 Eurorack 模拟 VCO 原理图。放入 AS3340、两只 TL074 和 AS3360。
""".strip(),
    ),
]


def all_tasks() -> list[Task]:
    return list(TASKS)


def get_task(task_id: str) -> Task:
    for task in TASKS:
        if task.id == task_id:
            return task
    known = "、".join(task.id for task in TASKS)
    raise KeyError(f"没有任务 {task_id}。可选：{known}")
