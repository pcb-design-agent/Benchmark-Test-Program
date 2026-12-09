"""电路 JSON 与网表。不依赖 KiCad，也不依赖课程项目里的 app 包。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field


class CircuitParseError(ValueError):
    """提交的电路不是可评分的 JSON。"""


_ALIASES = {
    "r": "resistor",
    "res": "resistor",
    "resistor": "resistor",
    "c": "capacitor",
    "cap": "capacitor",
    "capacitor": "capacitor",
    "l": "inductor",
    "inductor": "inductor",
    "d": "diode",
    "diode": "diode",
    "led": "led",
    "q": "npn",
    "npn": "npn",
    "npn_transistor": "npn",
    "bjt": "npn",
    "pnp": "pnp",
    "pnp_transistor": "pnp",
    "switch": "switch",
    "sw": "switch",
    "push_button": "switch",
    "button": "switch",
    "buzzer": "buzzer",
    "speaker": "speaker",
    "motor": "motor",
    "fuse": "fuse",
    "connector": "connector",
    "conn": "connector",
    "header": "connector",
    "jack": "connector",
    "potentiometer": "pot",
    "pot": "pot",
    "variable_resistor": "pot",
    "voltage_source": "source",
    "vsource": "source",
    "battery": "source",
    "source": "source",
    "ground": "ground",
    "gnd": "ground",
    "power": "power",
    "ic": "ic",
    "timer": "timer",
    "opamp": "opamp",
    "regulator": "regulator",
    "voltage_regulator": "regulator",
    "zener": "zener",
    "tvs": "tvs",
    "lm317": "lm317",
}

_PIN_ALIASES: dict[str, dict[str, str]] = {
    "diode": {"1": "A", "A": "A", "ANODE": "A", "2": "K", "K": "K", "CATHODE": "K"},
    "led": {"1": "A", "A": "A", "ANODE": "A", "2": "K", "K": "K", "CATHODE": "K"},
    "zener": {"1": "A", "A": "A", "ANODE": "A", "2": "K", "K": "K", "CATHODE": "K"},
    "npn": {
        "1": "C", "C": "C", "COLLECTOR": "C",
        "2": "B", "B": "B", "BASE": "B",
        "3": "E", "E": "E", "EMITTER": "E",
    },
    "pnp": {
        "1": "C", "C": "C", "COLLECTOR": "C",
        "2": "B", "B": "B", "BASE": "B",
        "3": "E", "E": "E", "EMITTER": "E",
    },
    "regulator": {
        "1": "IN", "IN": "IN", "VIN": "IN", "INPUT": "IN",
        "2": "GND", "GND": "GND", "GROUND": "GND",
        "3": "OUT", "OUT": "OUT", "VOUT": "OUT", "OUTPUT": "OUT",
    },
    "lm317": {
        "1": "ADJ", "ADJ": "ADJ",
        "2": "OUT", "OUT": "OUT", "VOUT": "OUT", "OUTPUT": "OUT",
        "3": "IN", "IN": "IN", "VIN": "IN", "INPUT": "IN",
    },
    "source": {"1": "+", "+": "+", "P": "+", "POS": "+", "2": "-", "-": "-", "N": "-", "NEG": "-"},
    "pot": {"1": "1", "2": "2", "3": "W", "W": "W", "WIPER": "W"},
    "timer": {
        "1": "1", "GND": "1",
        "2": "2", "TRIG": "2", "TRIGGER": "2",
        "3": "3", "OUT": "3", "OUTPUT": "3",
        "4": "4", "RESET": "4", "RST": "4",
        "5": "5", "CTRL": "5", "CV": "5",
        "6": "6", "THR": "6", "THRESH": "6", "THRESHOLD": "6",
        "7": "7", "DIS": "7", "DISCH": "7", "DISCHARGE": "7",
        "8": "8", "VCC": "8",
    },
    "l293": {
        "1": "1", "EN1": "1", "ENABLE1": "1",
        "2": "2", "IN1": "2",
        "3": "3", "OUT1": "3",
        "4": "4", "GND": "4",
        "6": "6", "OUT2": "6",
        "7": "7", "IN2": "7",
        "8": "8", "VS": "8",
        "16": "16", "VSS": "16", "VCC": "16",
    },
}

_TWO_PIN = {
    "resistor", "capacitor", "inductor", "diode", "led", "zener", "switch",
    "buzzer", "speaker", "motor", "fuse", "tvs", "source",
}


def kind_of(type_name: str, value: str) -> str:
    """把代理自由填写的类型名收成评分用的种类。型号优先于类型名。"""
    t = _ALIASES.get(type_name.strip().lower(), type_name.strip().lower())
    vu = (value or "").upper()
    if re.search(r"LM317|LM117", vu):
        return "lm317"
    if re.search(r"78[0-9]{2}", vu):
        return "regulator"
    if "555" in vu:
        return "timer"
    if "L293" in vu:
        return "l293"
    if "STUSB4500" in vu:
        return "pd_controller"
    if re.search(r"SIC47", vu):
        return "buck"
    if re.search(r"AS3340|CEM3340", vu):
        return "vco_ic"
    if re.search(r"AS3360", vu):
        return "vca"
    if re.search(r"LM394|SSM2210", vu):
        return "matched_pair"
    if "MAX874" in vu:
        return "reference"
    if re.search(r"TL0(71|72|74|81|82|84)", vu):
        return "opamp"
    if t == "diode" and "ZENER" in vu:
        return "zener"
    return t


def canon_pin(kind: str, pin: str) -> str:
    token = pin.strip().upper()
    table = _PIN_ALIASES.get(kind)
    if table is None:
        return token
    return table.get(token, token)


def parse_ohms(text: str) -> float | None:
    """从元件值里读电阻。1k、1kΩ、100、2.5、1Meg、R_4K7_0603 都可以。"""
    cleaned = text.replace("Ω", "").replace("ω", "").replace("Ω", "")
    # Euro-notation such as 4K7, 1R2, 10M0, or BOM tokens like R_4K7_0603
    euro = re.search(r"(?:^|[\s_/-])(\d+)([rRkKmM])(\d+)(?:$|[\s_/-])", cleaned)
    if euro:
        number = float(f"{euro.group(1)}.{euro.group(3)}")
        unit = euro.group(2)
        if unit == "M":
            return number * 1_000_000
        if unit in {"k", "K"}:
            return number * 1000
        return number
    bom = re.search(r"(?:^|[\s_/-])(\d+(?:\.\d+)?)\s*(meg|kohm|kOhm|k|K|ohm|Ohm|R|r|M)?(?:$|[\s_/-])", cleaned)
    match = bom or re.search(
        r"(\d+(?:\.\d+)?)\s*(meg|kohm|kOhm|k|K|ohm|Ohm|R|r|M)?",
        cleaned,
    )
    if match is None:
        return None
    number = float(match.group(1))
    suffix = match.group(2) or ""
    low = suffix.lower()
    if low == "meg":
        return number * 1_000_000
    if suffix == "M":
        return number * 1_000_000
    if low in {"k", "kohm"}:
        return number * 1000
    return number


def parse_farads(text: str) -> float | None:
    cleaned = text.replace("µ", "u").replace("μ", "u")
    scale = {"p": 1e-12, "pf": 1e-12, "n": 1e-9, "nf": 1e-9, "u": 1e-6, "uf": 1e-6, "m": 1e-3, "mf": 1e-3, "f": 1.0}
    # Euro / BOM tokens such as C_1N2_50V_0402, 4U7, 2P2
    euro = re.search(r"(?:^|[\s_/-])(\d+)([pnuPNU])(\d+)(?:$|[\s_/-])", cleaned)
    if euro:
        number = float(f"{euro.group(1)}.{euro.group(3)}")
        return number * scale[euro.group(2).lower()]
    # BOM / standard tokens such as C_22U_25V_0805, C_100N_50V_X8L_0402, 1.5nF, 4000uF
    match = re.search(r"(?:^|[\s_/-])(\d+(?:\.\d+)?)\s*(pf|nf|uf|mf|f|p|n|u)(?:$|[\s_/-])", cleaned, re.I)
    if match is None:
        match = re.search(r"(\d+(?:\.\d+)?)\s*(pf|nf|uf|mf|f|p|n|u)\b", cleaned, re.I)
    if match is None:
        return None
    number = float(match.group(1))
    suffix = match.group(2).lower()
    return number * scale[suffix]


def parse_volts(text: str) -> float | None:
    match = re.search(r"(\d+(?:\.\d+)?)\s*V\b", text, re.I)
    if match is None:
        return None
    return float(match.group(1))


def near(actual: float | None, expected: float, tolerance: float) -> bool:
    if actual is None:
        return False
    if expected == 0:
        return abs(actual) <= tolerance
    return abs(actual - expected) / abs(expected) <= tolerance


@dataclass
class Component:
    ref: str
    type_name: str
    value: str
    kind: str
    ohms: float | None = None
    farads: float | None = None
    volts: float | None = None


@dataclass
class Netlist:
    components: list[Component]
    by_ref: dict[str, Component]
    pin_net: dict[str, int]
    nets: dict[int, set[str]]
    outputs: dict[str, str]
    warnings: list[str] = field(default_factory=list)

    def of(self, kind: str) -> list[Component]:
        return [item for item in self.components if item.kind == kind]

    def pin(self, ref: str, name: str) -> str:
        kind = self.by_ref[ref].kind if ref in self.by_ref else ""
        return f"{ref}.{canon_pin(kind, name)}"

    def net_id(self, pin: str) -> int | None:
        return self.pin_net.get(pin)

    def same(self, left: str, right: str) -> bool:
        a, b = self.pin_net.get(left), self.pin_net.get(right)
        return a is not None and a == b

    def ground_ids(self) -> set[int]:
        found: set[int] = set()
        for item in self.components:
            if item.kind == "ground":
                ident = self.pin_net.get(f"{item.ref}.1")
                if ident is not None:
                    found.add(ident)
            elif item.kind == "power" and re.search(r"^(GND|AGND|DGND|VSS)$", item.value.strip(), re.I):
                ident = self.pin_net.get(f"{item.ref}.1")
                if ident is not None:
                    found.add(ident)
        return found

    def on_ground(self, pin: str) -> bool:
        ident = self.pin_net.get(pin)
        return ident is not None and ident in self.ground_ids()

    def is_wired(self, ref: str) -> bool:
        prefix = ref + "."
        return any(
            pin.startswith(prefix) and len(self.nets[ident]) > 1
            for pin, ident in self.pin_net.items()
        )

    def output_pin(self, name: str) -> str | None:
        for key, pin in self.outputs.items():
            if key.upper() == name.upper():
                return pin
        return None


def two_pins(comp: Component) -> tuple[str, str] | None:
    if comp.kind in {"diode", "led", "zener", "tvs"}:
        return f"{comp.ref}.A", f"{comp.ref}.K"
    if comp.kind == "source":
        return f"{comp.ref}.+", f"{comp.ref}.-"
    if comp.kind in _TWO_PIN or comp.kind in {"resistor", "capacitor", "inductor", "switch", "buzzer", "speaker", "motor", "fuse"}:
        return f"{comp.ref}.1", f"{comp.ref}.2"
    return None


def bridges(nl: Netlist, comp: Component, net_a: int | None, net_b: int | None) -> bool:
    pins = two_pins(comp)
    if pins is None or net_a is None or net_b is None or net_a == net_b:
        return False
    left, right = nl.net_id(pins[0]), nl.net_id(pins[1])
    if left is None or right is None:
        return False
    return {left, right} == {net_a, net_b}


def path_exists(nl: Netlist, start: int, goal: int, parts: list[Component]) -> bool:
    """只沿着给出的两端元件，看两个网络是否连通。"""
    edges: list[tuple[int, int]] = []
    for comp in parts:
        pins = two_pins(comp)
        if pins is None:
            continue
        left, right = nl.net_id(pins[0]), nl.net_id(pins[1])
        if left is None or right is None or left == right:
            continue
        edges.append((left, right))
    seen = {start}
    stack = [start]
    while stack:
        current = stack.pop()
        if current == goal:
            return True
        for left, right in edges:
            other = right if left == current else left if right == current else None
            if other is not None and other not in seen:
                seen.add(other)
                stack.append(other)
    return False


def load_circuit(payload: object) -> Netlist:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise CircuitParseError(f"电路不是合法 JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise CircuitParseError("电路必须是 JSON 对象")
    raw_components = payload.get("components")
    raw_connections = payload.get("connections", [])
    raw_outputs = payload.get("outputs") or {}
    if not isinstance(raw_components, list):
        raise CircuitParseError("components 必须是数组")
    if not isinstance(raw_connections, list):
        raise CircuitParseError("connections 必须是数组")

    components: list[Component] = []
    by_ref: dict[str, Component] = {}
    for item in raw_components:
        if not isinstance(item, dict):
            raise CircuitParseError(f"元件必须是对象: {item!r}")
        ref = str(item.get("ref", "")).strip()
        type_name = str(item.get("type", "")).strip()
        value = str(item.get("value", "")).strip()
        if not ref or not type_name:
            raise CircuitParseError(f"元件缺少 ref 或 type: {item!r}")
        if ref in by_ref:
            raise CircuitParseError(f"参考名重复: {ref}")
        kind = kind_of(type_name, value)
        comp = Component(
            ref=ref,
            type_name=type_name,
            value=value,
            kind=kind,
            ohms=parse_ohms(value) if kind in {"resistor", "pot"} else None,
            farads=parse_farads(value) if kind == "capacitor" else None,
            volts=parse_volts(value) if kind in {"source", "power"} else None,
        )
        components.append(comp)
        by_ref[ref] = comp

    outputs: dict[str, str] = {}
    if isinstance(raw_outputs, dict):
        pairs = raw_outputs.items()
    elif isinstance(raw_outputs, list):
        pairs = []
        for item in raw_outputs:
            if not isinstance(item, dict) or "name" not in item or "pin" not in item:
                raise CircuitParseError(f"输出必须包含 name 和 pin: {item!r}")
            pairs.append((item["name"], item["pin"]))
    else:
        raise CircuitParseError("outputs 必须是对象或数组")
    for name, pin in pairs:
        outputs[str(name)] = _canon_endpoint(str(pin), by_ref)

    parent: dict[str, str] = {}

    def find(pin: str) -> str:
        parent.setdefault(pin, pin)
        while parent[pin] != pin:
            parent[pin] = parent[parent[pin]]
            pin = parent[pin]
        return pin

    def unite(left: str, right: str) -> None:
        parent[find(right)] = find(left)

    warnings: list[str] = []
    for item in raw_connections:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            warnings.append(f"忽略无法识别的连接 {item!r}")
            continue
        try:
            left = _canon_endpoint(str(item[0]), by_ref)
            right = _canon_endpoint(str(item[1]), by_ref)
        except CircuitParseError as exc:
            warnings.append(str(exc))
            continue
        unite(left, right)

    groups: dict[str, set[str]] = {}
    for pin in list(parent):
        groups.setdefault(find(pin), set()).add(pin)
    pin_net: dict[str, int] = {}
    nets: dict[int, set[str]] = {}
    for index, pins in enumerate(groups.values()):
        nets[index] = set(pins)
        for pin in pins:
            pin_net[pin] = index
    return Netlist(components, by_ref, pin_net, nets, outputs, warnings)


def _canon_endpoint(raw: str, by_ref: dict[str, Component]) -> str:
    if "." not in raw:
        raise CircuitParseError(f"引脚要写成 参考名.引脚: {raw}")
    ref, pin = raw.split(".", 1)
    ref, pin = ref.strip(), pin.strip()
    comp = by_ref.get(ref)
    if comp is None:
        raise CircuitParseError(f"连接使用了不存在的元件 {ref}")
    return f"{ref}.{canon_pin(comp.kind, pin)}"
