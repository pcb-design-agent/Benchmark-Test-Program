"""读取 KiCad 原理图，整理成可以对照的元件和网络。

支持当前的 .kicad_sch，也支持 benchmark 里 openPSU、LM317 那种旧版 .sch。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from agent_bench.circuit import parse_farads, parse_ohms, parse_volts


class KicadError(ValueError):
    """文件不是一份能读取的 KiCad 原理图。"""


_GENERIC = {"", "R", "C", "D", "Q", "U", "L", "LED", "SW", "J", "F", "P", "GND"}


@dataclass
class Graph:
    """一份原理图里参与评分的元件，以及每个网络上有哪些元件。"""

    parts: list[tuple[str, str]]
    nets: list[tuple[tuple[str, ...], tuple[str, ...]]]
    pin_total: int = 0
    pin_connected: int = 0
    part_details: list[tuple[str, str, str]] = field(default_factory=list)
    # ref, kind, norm, role, net name. net name is the power symbol when the net has one.
    endpoints: list[dict] = field(default_factory=list)

    @property
    def connection_ratio(self) -> float:
        if self.pin_total == 0:
            return 0.0
        return self.pin_connected / self.pin_total


def load_schematic(path: Path) -> Graph:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    stripped = text.lstrip("\ufeff").lstrip()
    if stripped.startswith("EESchema") or stripped.startswith("$Comp"):
        return _load_legacy(Path(path), text, set())
    if not stripped.startswith("(kicad_sch"):
        raise KicadError("文件不是 KiCad 原理图")
    return _load_modern(Path(path), text, set())


def sibling_netlist(path: Path) -> Path | None:
    """A KiCad XML netlist exported beside the schematic, if one was saved."""
    folder = Path(path).parent
    stem = Path(path).stem
    for candidate in (folder / f"{stem}.net.xml", folder / f"{stem}.xml", folder / "netlist.xml"):
        if candidate.is_file() and candidate.suffix.lower() == ".xml":
            return candidate
    return None


def load_for_score(path: Path) -> Graph:
    """Prefer a KiCad-exported netlist. Pin function comes from the file, not from geometry.

    Without that export, read the schematic. The reader uses the same placement
    transform as KiCad, so C/E and A/K follow pin number and pin function.
    """
    netlist = sibling_netlist(path)
    if netlist is not None:
        return load_kicad_netlist(netlist)
    return load_schematic(path)


def load_kicad_netlist(path: Path) -> Graph:
    """Build the scoring graph from a kicad-cli XML netlist.

    Endpoints are the reference, the pin number and the pin function KiCad wrote.
    """
    root = ET.parse(path).getroot()
    parts: list[dict] = []
    by_ref: dict[str, dict] = {}
    for comp in root.findall("./components/comp"):
        ref = comp.get("ref") or ""
        value = (comp.findtext("value") or "").strip()
        source = comp.find("libsource")
        lib = source.get("lib") if source is not None else ""
        part = source.get("part") if source is not None else ""
        lib_id = f"{lib}:{part}" if lib else part
        kind = _kind(lib_id, value, ref)
        if kind in {"flag", "mechanical", "ground", "power"}:
            continue
        item = {"ref": ref, "kind": kind, "norm": _norm(kind, value, lib_id)}
        parts.append(item)
        by_ref[ref] = item
    functions: dict[tuple[str, str], str] = {}
    for libpart in root.findall("./libparts/libpart"):
        lib = libpart.get("lib") or ""
        part = libpart.get("part") or ""
        for pin in libpart.findall("./pins/pin"):
            functions[(f"{lib}:{part}", pin.get("num") or "")] = pin.get("name") or ""
    grouped: dict[str, list[tuple[dict, str]]] = defaultdict(list)
    power_names: dict[str, str] = {}
    for net in root.findall("./nets/net"):
        code = net.get("code") or net.get("name") or str(len(grouped) + 1)
        label = _exported_power_name(net.get("name") or "")
        if label:
            power_names[code] = label
        for node in net.findall("node"):
            ref = node.get("ref") or ""
            item = by_ref.get(ref)
            if item is None:
                continue
            number = node.get("pin") or ""
            raw = node.get("pinfunction") or ""
            if not raw:
                source = next((comp.find("libsource") for comp in root.findall("./components/comp") if comp.get("ref") == ref), None)
                lib = source.get("lib") if source is not None else ""
                part_name = source.get("part") if source is not None else ""
                raw = functions.get((f"{lib}:{part_name}", number), "")
            role = _role(item["kind"], raw.split("_")[0], number, {})
            grouped[code].append((item, role, number))
    nets = []
    endpoints = []
    connected = 0
    pin_total = sum(len(nodes) for nodes in grouped.values())
    for code, nodes in grouped.items():
        names = (power_names[code],) if code in power_names else ()
        if len(nodes) + len(names) < 2:
            continue
        connected += len(nodes)
        signature = tuple(sorted((item["kind"], item["norm"], role) for item, role, _number in nodes))
        nets.append((signature, names))
        net_name = names[0] if names else f"n{code}"
        for item, role, number in nodes:
            endpoints.append({
                "ref": item["ref"], "kind": item["kind"], "norm": item["norm"],
                "role": role, "number": number, "net": net_name,
            })
    return Graph(
        [(item["kind"], item["norm"]) for item in parts],
        nets,
        pin_total,
        connected,
        [(item["ref"], item["kind"], item["norm"]) for item in parts],
        endpoints,
    )


def _exported_power_name(name: str) -> str:
    upper = name.strip().upper()
    if upper in {"GND", "AGND", "DGND", "VSS"} or upper.endswith("GND"):
        return "GND"
    if upper in {"VCC", "VDD", "+5V", "5V", "+3V3", "3V3", "+12V", "-12V"}:
        return upper
    return ""


def score_against(reference: Graph, submission: Graph) -> list[tuple[str, float, float, str]]:
    """返回 (名称, 满分, 得分, 说明)。满分合计 100。"""
    ref_parts = Counter(reference.parts)
    sub_parts = Counter(submission.parts)
    matched = sum(min(sub_parts[key], count) for key, count in ref_parts.items())
    ref_n = sum(ref_parts.values())
    sub_n = sum(sub_parts.values())
    recall = matched / ref_n if ref_n else 1.0
    precision = matched / sub_n if sub_n else 0.0

    missing = []
    for key, count in sorted(ref_parts.items()):
        lack = count - sub_parts[key]
        if lack > 0:
            missing.append(f"{key[0]} {key[1]} ×{lack}")
    part_detail = f"参考图 {ref_n} 个元件，对上 {matched} 个"
    if missing:
        part_detail += "。还缺 " + "、".join(missing[:8])

    ref_nets = Counter(reference.nets)
    sub_nets = Counter(submission.nets)
    net_hit = sum(min(sub_nets[key], count) for key, count in ref_nets.items())
    net_n = sum(ref_nets.values())
    net_recall = net_hit / net_n if net_n else 1.0
    return [
        ("元件覆盖", 45.0, 45.0 * recall, part_detail),
        ("没有多余元件", 10.0, 10.0 * precision, f"提交 {sub_n} 个元件，其中 {matched} 个能在参考图里找到"),
        ("网络一致", 45.0, 45.0 * net_recall, f"参考图 {net_n} 个网络，对上 {net_hit} 个"),
    ]


def _parse_sexpr(text: str) -> list:
    tokens = _tokenize(text)
    index = 0

    def read():
        nonlocal index
        if index >= len(tokens):
            raise KicadError("原理图意外结束")
        token = tokens[index]
        index += 1
        if token == "(":
            node = []
            while index < len(tokens) and tokens[index] != ")":
                node.append(read())
            if index >= len(tokens):
                raise KicadError("原理图括号没有闭合")
            index += 1
            return node
        if token == ")":
            raise KicadError("原理图括号不匹配")
        return token

    tree = read()
    if not isinstance(tree, list) or not tree or tree[0] != "kicad_sch":
        raise KicadError("文件不是 KiCad 原理图")
    return tree


def _tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if char == ";":
            while index < length and text[index] != "\n":
                index += 1
            continue
        if char in "()":
            tokens.append(char)
            index += 1
            continue
        if char == '"':
            index += 1
            chars: list[str] = []
            while index < length and text[index] != '"':
                if text[index] == "\\" and index + 1 < length:
                    chars.append(text[index + 1])
                    index += 2
                    continue
                chars.append(text[index])
                index += 1
            index += 1
            tokens.append("".join(chars))
            continue
        start = index
        while index < length and not text[index].isspace() and text[index] not in "()":
            index += 1
        tokens.append(text[start:index])
    return tokens


def _child(node: list, name: str) -> list | None:
    for item in node:
        if isinstance(item, list) and item and item[0] == name:
            return item
    return None


def _children(node: list, name: str) -> list[list]:
    return [item for item in node if isinstance(item, list) and item and item[0] == name]


def _prop(node: list, key: str) -> str | None:
    for item in node:
        if isinstance(item, list) and len(item) >= 3 and item[0] == "property" and item[1] == key:
            return str(item[2])
    return None


def _at(node: list) -> tuple[float, float, float] | None:
    found = _child(node, "at")
    if found is None or len(found) < 3:
        return None
    rotation = float(found[3]) if len(found) > 3 else 0.0
    return float(found[1]), float(found[2]), rotation


def _mirror(node: list) -> str:
    found = _child(node, "mirror")
    if found is None or len(found) < 2:
        return ""
    return str(found[1])


def _number(node: list, name: str, default: int) -> int:
    found = _child(node, name)
    if found is None or len(found) < 2:
        return default
    try:
        return int(float(found[1]))
    except ValueError:
        return default


class _Builder:
    def __init__(self) -> None:
        self.parent: dict[tuple, tuple] = {}
        self.parts: list[dict] = []
        self.pins: list[tuple[int, str, tuple]] = []
        self.wires: list[tuple[tuple, tuple]] = []
        self.power_at: list[tuple[tuple, str]] = []
        self.local_labels: list[tuple[str, str, tuple]] = []
        self.global_labels: list[tuple[str, tuple]] = []
        self.hier_labels: list[tuple[str, str, tuple]] = []

    def point(self, sheet: str, x: float, y: float) -> tuple:
        return (sheet, round(x * 10000), round(y * 10000))

    def find(self, point: tuple) -> tuple:
        self.parent.setdefault(point, point)
        while self.parent[point] != point:
            self.parent[point] = self.parent[self.parent[point]]
            point = self.parent[point]
        return point

    def unite(self, left: tuple, right: tuple) -> None:
        self.parent[self.find(right)] = self.find(left)

    def add_wire(self, sheet: str, x1: float, y1: float, x2: float, y2: float) -> None:
        start, end = self.point(sheet, x1, y1), self.point(sheet, x2, y2)
        self.unite(start, end)
        self.wires.append((start, end))

    def project(self, sheet: str) -> None:
        points = [point for point in self.parent if point[0] == sheet]
        segments = [(a, b) for a, b in self.wires if a[0] == sheet]
        for point in points:
            for start, end in segments:
                if point in {start, end}:
                    continue
                if _on_segment(point, start, end, 80):
                    self.unite(point, start)

    def graph(self) -> Graph:
        grouped: dict[str, list[tuple]] = defaultdict(list)
        for sheet, name, point in self.local_labels:
            grouped[f"{sheet}:{name}"].append(point)
        for points in grouped.values():
            for point in points[1:]:
                self.unite(points[0], point)
        global_groups: dict[str, list[tuple]] = defaultdict(list)
        for name, point in self.global_labels:
            global_groups[name].append(point)
        for points in global_groups.values():
            for point in points[1:]:
                self.unite(points[0], point)
        power_groups: dict[str, list[tuple]] = defaultdict(list)
        for point, name in self.power_at:
            power_groups[name].append(point)
        for points in power_groups.values():
            for point in points[1:]:
                self.unite(points[0], point)

        members: dict[tuple, list[tuple[int, str]]] = defaultdict(list)
        powers: dict[tuple, set[str]] = defaultdict(set)
        for part_index, role, point, _number in self.pins:
            members[self.find(point)].append((part_index, role, _number))
        for point, name in self.power_at:
            powers[self.find(point)].add(name)

        nets = []
        endpoints = []
        connected = 0
        total = len(self.pins)
        for root, pins in members.items():
            names = tuple(sorted(powers.get(root, ())))
            if len(pins) + len(names) < 2:
                continue
            connected += len(pins)
            signature = tuple(sorted(
                (self.parts[index]["kind"], self.parts[index]["norm"], role) for index, role, _number in pins
            ))
            nets.append((signature, names))
            net_name = names[0] if names else f"n{len(nets)}"
            for index, role, number in pins:
                part = self.parts[index]
                endpoints.append({
                    "ref": part["ref"],
                    "kind": part["kind"],
                    "norm": part["norm"],
                    "role": role,
                    "number": number,
                    "net": net_name,
                })
        return Graph(
            [(part["kind"], part["norm"]) for part in self.parts],
            nets,
            total,
            connected,
            [(part["ref"], part["kind"], part["norm"]) for part in self.parts],
            endpoints,
        )


def _on_segment(point: tuple, start: tuple, end: tuple, tolerance: int) -> bool:
    _sheet, px, py = point
    _s1, ax, ay = start
    _s2, bx, by = end
    abx, aby = bx - ax, by - ay
    apx, apy = px - ax, py - ay
    length = abx * abx + aby * aby
    if length == 0:
        return apx * apx + apy * apy <= tolerance * tolerance
    ratio = (apx * abx + apy * aby) / length
    if ratio < 0 or ratio > 1:
        return False
    cx, cy = ax + ratio * abx, ay + ratio * aby
    dx, dy = px - cx, py - cy
    return dx * dx + dy * dy <= tolerance * tolerance


def _load_modern(path: Path, text: str, seen: set[Path]) -> Graph:
    resolved = path.resolve()
    if resolved in seen:
        raise KicadError(f"原理图互相引用: {path.name}")
    seen.add(resolved)
    builder = _Builder()
    _read_modern_sheet(path, _parse_sexpr(text), builder, path.stem, seen)
    for sheet_id in {point[0] for point in builder.parent}:
        builder.project(sheet_id)
    return builder.graph()


def _read_modern_sheet(path: Path, tree: list, builder: _Builder, sheet: str, seen: set[Path]) -> None:
    libraries = {}
    lib_root = _child(tree, "lib_symbols")
    if lib_root is not None:
        for symbol in _children(lib_root, "symbol"):
            if len(symbol) > 1 and isinstance(symbol[1], str):
                libraries[symbol[1]] = symbol
    for node in tree[1:]:
        if not isinstance(node, list) or not node:
            continue
        kind = node[0]
        if kind == "symbol" and _child(node, "lib_id") is not None:
            _place_symbol(node, libraries, builder, sheet)
        elif kind == "wire":
            points = _child(node, "pts")
            if points is None:
                continue
            coords = _children(points, "xy")
            if len(coords) == 2:
                builder.add_wire(sheet, float(coords[0][1]), float(coords[0][2]), float(coords[1][1]), float(coords[1][2]))
        elif kind in {"label", "global_label", "hierarchical_label"} and len(node) > 1:
            located = _at(node)
            if located is None:
                continue
            point = builder.point(sheet, located[0], located[1])
            name = str(node[1])
            if kind == "label":
                builder.local_labels.append((sheet, name, point))
            elif kind == "global_label":
                builder.global_labels.append((name, point))
            else:
                builder.hier_labels.append((sheet, name, point))
        elif kind == "sheet":
            filename = _prop(node, "Sheetfile")
            if not filename:
                continue
            pins = []
            for pin in _children(node, "pin"):
                located = _at(pin)
                if located is None or len(pin) < 2:
                    continue
                point = builder.point(sheet, located[0], located[1])
                pins.append((str(pin[1]), point))
            child = (path.parent / filename).resolve()
            if child.exists() and child not in seen:
                seen.add(child)
                child_sheet = f"{sheet}/{child.stem}"
                child_tree = _parse_sexpr(child.read_text(encoding="utf-8", errors="replace"))
                _read_modern_sheet(child, child_tree, builder, child_sheet, seen)
                for name, point in pins:
                    for label_sheet, label_name, label_point in builder.hier_labels:
                        if label_sheet == child_sheet and label_name == name:
                            builder.unite(point, label_point)


def _place_symbol(node: list, libraries: dict, builder: _Builder, sheet: str) -> None:
    lib_id = str(_child(node, "lib_id")[1])
    located = _at(node)
    if located is None:
        return
    sx, sy, rotation = located
    reference = _prop(node, "Reference") or ""
    value = _prop(node, "Value") or ""
    if reference.startswith("#FLG") or "PWR_FLAG" in lib_id.upper():
        return
    kind = _kind(lib_id, value, reference)
    if kind in {"flag", "mechanical"}:
        return
    library = libraries.get(lib_id)
    pins = _library_pins(library, _number(node, "unit", 1), _number(node, "body_style", 1)) if library else []
    mirror = _mirror(node)
    if kind in {"ground", "power"}:
        local = pins[0] if pins else {"x": 0.0, "y": 0.0}
        world = _transform(local["x"], local["y"], sx, sy, rotation, mirror)
        builder.power_at.append((builder.point(sheet, world[0], world[1]), _power_name(lib_id, value)))
        return
    sim = _sim_pins(_prop(node, "Sim.Pins") or "")
    # 同一个参考名的多个单元合成一个元件，例如四运放。
    existing = next((index for index, part in enumerate(builder.parts) if part["ref"] == reference and part["sheet"] == sheet), None)
    if existing is None:
        existing = len(builder.parts)
        builder.parts.append({
            "ref": reference,
            "sheet": sheet,
            "kind": kind,
            "norm": _norm(kind, value, lib_id),
        })
    for pin in pins:
        world = _transform(pin["x"], pin["y"], sx, sy, rotation, mirror)
        role = _role(kind, pin["name"], pin["number"], sim)
        builder.pins.append((existing, role, builder.point(sheet, world[0], world[1]), pin["number"]))


def _library_pins(symbol: list | None, unit: int, body: int) -> list[dict]:
    if symbol is None:
        return []
    found: list[dict] = []

    def walk(node: list, active: bool) -> None:
        name = node[1] if len(node) > 1 and isinstance(node[1], str) else ""
        here = active or bool(re.search(rf"_{unit}_({body}|0)$", name))
        for child in node[1:]:
            if not isinstance(child, list) or not child:
                continue
            if child[0] == "pin" and here:
                parsed = _pin(child)
                if parsed is not None:
                    found.append(parsed)
            elif child[0] == "symbol":
                walk(child, here)

    walk(symbol, False)
    if found:
        return found
    # 没有按单元拆开的符号，收集全部引脚。
    walk(symbol, True)
    return found


def _pin(node: list) -> dict | None:
    located = _at(node)
    number = _child(node, "number")
    if located is None or number is None or len(number) < 2:
        return None
    name = _child(node, "name")
    return {
        "x": located[0],
        "y": located[1],
        "number": str(number[1]),
        "name": str(name[1]) if name is not None and len(name) > 1 else "",
    }


def _transform(x: float, y: float, sx: float, sy: float, rotation: float, mirror: str) -> tuple[float, float]:
    """Put a library pin on the sheet the way KiCad places it.

    Symbol libraries are Y-up. KiCad negates Y, rotates clockwise, then mirrors.
    (mirror x) flips across the X axis. Checked against kicad-cli on BC547 at
    0/90/180/270 degrees and with mirror x or y: collector, base and emitter
    land on the labels KiCad ties to those pin functions.
    """
    y = -y
    turn = int(round(rotation)) % 360
    if turn == 90:
        x, y = y, -x
    elif turn == 180:
        x, y = -x, -y
    elif turn == 270:
        x, y = -y, x
    if mirror == "x":
        y = -y
    elif mirror == "y":
        x = -x
    return sx + x, sy + y


def _sim_pins(text: str) -> dict[str, str]:
    return {number: name for number, name in re.findall(r"(\d+)\s*=\s*([+\-A-Za-z]+)", text)}


def _kind(lib_id: str, value: str, reference: str) -> str:
    lib = lib_id.lower()
    token = f"{lib} {value}".upper()
    if "PWR_FLAG" in token or reference.startswith("#FLG"):
        return "flag"
    # Exclude pure mechanical / test-point / fiducial symbols from electrical component scoring
    ref_upper = reference.upper()
    val_upper = value.strip().upper()
    if (
        "MOUNTINGHOLE" in token
        or "FIDUCIAL" in token
        or "TESTPOINT" in token
        or val_upper in {"HOLE", "MOUNTINGHOLE"}
        or val_upper.startswith("TP_")
        or re.fullmatch(r"H\d+", ref_upper)
        or re.fullmatch(r"TP\d+", ref_upper)
    ):
        return "mechanical"
    if lib.startswith("power:") or reference.startswith("#PWR"):
        name = _power_name(lib_id, value).upper()
        if name in {"GND", "EARTH", "VSS", "AGND", "DGND"} or "GND" in name:
            return "ground"
        return "power"
    if "variable" in lib or "potentiometer" in lib or ref_upper.startswith("RV"):
        return "pot"
    if "LM317" in token or "LM117" in token:
        return "lm317"
    timer_name = re.sub(r"\s+", "", value).upper()
    if (
        "timer:" in lib
        or lib.endswith(":555")
        or timer_name in {"555", "NE555", "NA555P", "LM555", "TLC555", "ICM7555", "ICM7555XP", "ICM7555X"}
        or "7555" in timer_name
        or reference.upper().replace(" ", "") in {"IC555", "U555"}
    ):
        return "timer"
    if lib == "device:r" or lib.startswith("device:r_") or lib.startswith("resistor:"):
        return "resistor"
    if lib == "device:c" or lib.startswith("device:c_") or lib.startswith("capacitor:"):
        return "capacitor"
    if "device:led" in lib or lib.startswith("led:") or ":led" in lib:
        return "led"
    if lib == "device:d" or lib.startswith("device:d_") or lib.startswith("diode:"):
        return "diode"
    if "buzzer" in lib:
        return "buzzer"
    if "speaker" in lib:
        return "speaker"
    if "motor" in lib and "driver" not in lib:
        return "motor"
    if lib.startswith("switch:") or ":sw_" in lib or ref_upper.startswith("SW"):
        return "switch"
    if "fuse" in lib:
        return "fuse"
    if "device:l" == lib or lib.startswith("device:l_") or "inductor" in lib:
        return "inductor"
    if "connector" in lib or "conn_" in lib or "barrel" in lib:
        return "connector"
    if "battery" in lib or "vdc" in lib or "vsin" in lib or "vsource" in lib or lib.endswith(":v"):
        return "source"
    if "PNP" in token or any(p in token for p in ("TIP2955", "BC556", "BC557", "BC558", "BC856", "BC857", "2N3906", "2N2907")):
        return "pnp"
    if "NPN" in token or "transistor_bjt" in lib or lib.endswith(":q"):
        return "npn"
    if "LM317" in token or "LM117" in token:
        return "lm317"
    if re.search(r"(?:^|[^0-9])(78|79)\d{2}(?:$|[^0-9])", token) or "regulator" in lib:
        return "regulator"
    if "555" in token or "timer:" in lib:
        return "timer"
    if "L293" in token or "driver_motor" in lib:
        return "l293"
    if "ZENER" in token:
        return "zener"
    if lib in {"r", "resistor"}:
        return "resistor"
    if lib in {"c", "c_el", "c_cer", "cp"} or lib.startswith("c_"):
        return "capacitor"
    if lib in {"d", "diode"}:
        return "diode"
    if lib in {"led"}:
        return "led"
    if lib in {"gnd"}:
        return "ground"
    if lib.startswith("conn") or "barrel" in lib:
        return "connector"
    if reference.startswith("R"):
        return "resistor"
    if reference.startswith("C"):
        return "capacitor"
    if reference.startswith("L"):
        return "inductor"
    if reference.startswith("D"):
        return "diode"
    if reference.startswith("Q"):
        return "npn"
    if reference.startswith("J") or reference.startswith("P"):
        return "connector"
    if reference.startswith("U") or reference.startswith("IC"):
        return "ic"
    return "ic"


def _power_name(lib_id: str, value: str) -> str:
    raw = value.strip() or lib_id.split(":")[-1]
    upper = raw.upper()
    if upper in {"EARTH", "GND", "AGND", "DGND"} or upper.endswith("GND"):
        return "GND"
    return upper


def _norm(kind: str, value: str, lib_id: str) -> str:
    if kind in {"resistor", "pot"}:
        ohms = parse_ohms(value)
        if ohms is not None:
            return f"{ohms:.6g}"
    if kind == "capacitor":
        farads = parse_farads(value)
        if farads is not None:
            return f"{farads:.6g}"
    if kind == "source":
        volts = parse_volts(value)
        if volts is None and re.fullmatch(r"\d+(?:\.\d+)?", value.strip()):
            volts = float(value.strip())
        if volts is not None:
            return f"{volts:.6g}"
    if kind == "connector":
        return "CONN"
    token = re.sub(r"\s+", "", value.strip())
    if token.upper() in _GENERIC:
        token = lib_id.split(":")[-1]
    return token.upper()


def _role(kind: str, name: str, number: str, sim: dict[str, str]) -> str:
    # 电压源的正负在这些参考图里经常画反，两端接到哪两个网络才是要对照的内容。
    if kind == "source":
        return "*"
    if number in sim:
        token = sim[number].upper()
        return {"+": "+", "-": "-", "P": "+", "N": "-"}.get(token, token)
    cleaned = name.strip()
    if cleaned and cleaned not in {"~", number}:
        token = cleaned.upper()
        if kind in {"diode", "led", "zener"} and token in {"A", "ANODE"}:
            return "A"
        if kind in {"diode", "led", "zener"} and token in {"K", "C", "CATHODE"}:
            return "K"
        if token in {"+", "PLUS"}:
            return "+"
        if token in {"-", "MINUS"}:
            return "-"
        if token in {"B", "BASE"}:
            return "B"
        if token in {"E", "EMITTER"}:
            return "E"
        if token in {"C", "COLLECTOR"}:
            return "C"
        if re.fullmatch(r"PIN_?\d+", token):
            return number
        return token
    if kind in {"resistor", "pot", "inductor", "fuse", "switch", "buzzer", "speaker", "motor", "capacitor"}:
        return "*"
    return number


def _load_legacy(path: Path, text: str, seen: set[Path]) -> Graph:
    resolved = path.resolve()
    if resolved in seen:
        return Graph([], [])
    seen.add(resolved)
    builder = _Builder()
    _read_legacy(path, text, builder, seen)
    for sheet_id in {point[0] for point in list(builder.parent)}:
        builder.project(sheet_id)
    return builder.graph()


def _read_legacy(path: Path, text: str, builder: _Builder, seen: set[Path]) -> None:
    pins = _legacy_library(path.parent)
    sheet = path.stem
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        if line == "$Comp":
            block = []
            index += 1
            while index < len(lines) and lines[index].strip() != "$EndComp":
                block.append(lines[index])
                index += 1
            _place_legacy(block, pins, builder, sheet)
        elif line.startswith("Wire Wire Line"):
            index += 1
            if index < len(lines):
                numbers = [float(item) for item in lines[index].split()]
                if len(numbers) >= 4:
                    builder.add_wire(sheet, numbers[0], numbers[1], numbers[2], numbers[3])
        elif line.startswith("Text Label") or line.startswith("Text GLabel") or line.startswith("Text HLabel"):
            numbers = [float(item) for item in re.findall(r"-?\d+(?:\.\d+)?", line)]
            index += 1
            if index < len(lines) and len(numbers) >= 2:
                point = builder.point(sheet, numbers[0], numbers[1])
                name = lines[index].strip()
                if line.startswith("Text Label"):
                    builder.local_labels.append((sheet, name, point))
                else:
                    builder.global_labels.append((name, point))
        elif line == "$Sheet":
            filename = ""
            index += 1
            while index < len(lines) and lines[index].strip() != "$EndSheet":
                if lines[index].strip().startswith("F1 "):
                    found = re.search(r'"([^"]+)"', lines[index])
                    if found:
                        filename = found.group(1)
                index += 1
            child = (path.parent / filename).resolve()
            if filename and child.exists() and child not in seen:
                seen.add(child)
                _read_legacy(child, child.read_text(encoding="utf-8", errors="replace"), builder, seen)
        index += 1


def _place_legacy(block: list[str], library: dict[str, list[dict]], builder: _Builder, sheet: str) -> None:
    lib_name = ""
    reference = ""
    value = ""
    origin = (0.0, 0.0)
    matrix = (1.0, 0.0, 0.0, 1.0)
    for line in block:
        stripped = line.strip()
        if stripped.startswith("L "):
            parts = stripped.split()
            if len(parts) >= 3:
                lib_name, reference = parts[1], parts[2]
        elif stripped.startswith("F 0 "):
            found = re.search(r'"([^"]*)"', stripped)
            if found and found.group(1):
                reference = found.group(1)
        elif stripped.startswith("F 1 "):
            found = re.search(r'"([^"]*)"', stripped)
            if found:
                value = found.group(1)
        elif stripped.startswith("P "):
            numbers = [float(item) for item in stripped.split()[1:3]]
            if len(numbers) == 2:
                origin = (numbers[0], numbers[1])
        else:
            try:
                numbers = [float(item) for item in stripped.split()]
            except ValueError:
                continue
            if len(numbers) == 3:
                origin = (numbers[1], numbers[2])
            elif len(numbers) == 4:
                matrix = (numbers[0], numbers[1], numbers[2], numbers[3])
    if reference.startswith("#FLG"):
        return
    kind = _kind(lib_name, value, reference)
    if kind in {"flag", "mechanical"}:
        return
    if kind in {"ground", "power"}:
        point = builder.point(sheet, origin[0], origin[1])
        builder.power_at.append((point, _power_name(lib_name, value or lib_name)))
        return
    part_index = len(builder.parts)
    builder.parts.append({"ref": reference, "sheet": sheet, "kind": kind, "norm": _norm(kind, value, lib_name)})
    for pin in library.get(lib_name, []):
        world_x = origin[0] + pin["x"] * matrix[0] + pin["y"] * matrix[1]
        world_y = origin[1] + pin["x"] * matrix[2] + pin["y"] * matrix[3]
        role = _role(kind, pin["name"], pin["number"], {})
        builder.pins.append((part_index, role, builder.point(sheet, world_x, world_y), pin["number"]))


def _legacy_library(directory: Path) -> dict[str, list[dict]]:
    symbols: dict[str, list[dict]] = {}
    for lib in directory.glob("*.lib"):
        lines = lib.read_text(encoding="utf-8", errors="replace").splitlines()
        index = 0
        while index < len(lines):
            if lines[index].startswith("DEF "):
                name = lines[index].split()[1]
                pins: list[dict] = []
                index += 1
                while index < len(lines) and not lines[index].startswith("ENDDEF"):
                    if lines[index].startswith("X "):
                        parts = lines[index].split()
                        if len(parts) >= 5:
                            pins.append({
                                "name": parts[1],
                                "number": parts[2],
                                "x": float(parts[3]),
                                "y": float(parts[4]),
                            })
                    index += 1
                symbols[name] = pins
            index += 1
    return symbols
