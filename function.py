"""Functional checks that follow the written requirement, not only the reference drawing.

Reference matching stays in kicad.score_against. These checks verify electrical
and topological operability against the written specification so equivalent
working designs pass (`functional_accept`) while stubs, missing stages, or
broken wiring still fail.
"""

from __future__ import annotations

import re

from agent_bench.branches import led_branch_problems
from agent_bench.kicad import Graph

_PNP_TOKENS = (
    "PNP", "TIP2955", "TIP32", "TIP42", "BC556", "BC557", "BC558", "BC327",
    "BC856", "BC857", "BC858", "2N3906", "2N2907", "PN2907", "2N4403",
    "S8550", "BD140", "MJE2955",
)


def functional_problems(task_id: str, graph: Graph) -> list[str] | None:
    """None when this task has no functional check. Otherwise the failures, possibly empty."""
    if task_id == "voltage_divider":
        return _divider(graph)
    if task_id == "led_array":
        return _led_driver(graph)
    if task_id == "motor_speed":
        return _motor_speed(graph)
    if task_id == "dual_lm317":
        return _dual_lm317(graph)
    if task_id == "open_psu":
        return _open_psu(graph)
    if task_id == "usb_c_pd":
        return _usb_c_pd(graph)
    return None


def _is_ground(net: str) -> bool:
    low = net.strip().lower()
    return low in {"0", "gnd", "agnd", "dgnd", "pgnd", "vss"} or low.endswith("gnd")


def _by_ref(graph: Graph) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for item in graph.endpoints:
        grouped.setdefault(item["ref"], []).append(item)
    return grouped


def _part_meta(graph: Graph) -> dict[str, tuple[str, str]]:
    meta = {ref: (kind, norm) for ref, kind, norm in graph.part_details}
    for item in graph.endpoints:
        meta.setdefault(item["ref"], (item["kind"], item["norm"]))
    return meta


def _role_net(pins: list[dict], aliases: tuple[str, ...]) -> str | None:
    for pin in pins:
        role = str(pin.get("role", "")).strip().upper()
        if role in aliases:
            return str(pin["net"])
    return None


def _role_nets(pins: list[dict], aliases: tuple[str, ...]) -> set[str]:
    return {
        str(pin["net"])
        for pin in pins
        if str(pin.get("role", "")).strip().upper() in aliases
    }


def _two_pin_edges(by_ref: dict[str, list[dict]], meta: dict[str, tuple[str, str]], kinds: set[str]) -> list[tuple[str, str, str, str]]:
    """Return (ref, norm, net_a, net_b) for 2-pin parts in `kinds` with distinct nets."""
    edges = []
    for ref, pins in by_ref.items():
        kind, norm = meta.get(ref, ("", ""))
        if kind not in kinds:
            continue
        nets = [str(p["net"]) for p in pins]
        if len(nets) >= 2 and nets[0] != nets[1]:
            edges.append((ref, norm, nets[0], nets[1]))
    return edges


def _reachable_via_resistors(start: str, target: str, resistor_edges: list[tuple[str, str, str, str]], max_hops: int = 1) -> bool:
    if start == target:
        return True
    frontier = {start}
    visited = {start}
    for _ in range(max_hops):
        nxt = set()
        for _ref, _norm, a, b in resistor_edges:
            if a in frontier and b not in visited:
                nxt.add(b)
            elif b in frontier and a not in visited:
                nxt.add(a)
        if target in nxt:
            return True
        visited |= nxt
        frontier = nxt
    return False


def _divider(graph: Graph) -> list[str]:
    resistors = [item for item in graph.endpoints if item["kind"] == "resistor" and item["norm"] == "1000"]
    if len({item["ref"] for item in resistors}) < 2:
        return ["A 5 V divider needs two 1k resistors."]
    nets: dict[str, list[dict]] = {}
    for item in graph.endpoints:
        nets.setdefault(item["net"], []).append(item)
    problems = []
    midpoint = False
    grounded = False
    supplied = False
    for net, pins in nets.items():
        refs = {item["ref"] for item in pins if item["kind"] == "resistor" and item["norm"] == "1000"}
        if len(refs) >= 2:
            midpoint = True
        if any(item["kind"] == "resistor" and item["norm"] == "1000" for item in pins) and (
            net == "GND" or any(item["kind"] == "ground" for item in pins)
        ):
            grounded = True
        if any(item["kind"] == "resistor" and item["norm"] == "1000" for item in pins) and (
            any(item["kind"] == "source" for item in pins) or net in {"+5V", "5V", "VCC"}
        ):
            supplied = True
    if not midpoint:
        problems.append("The two 1k resistors do not share a midpoint.")
    if not grounded:
        problems.append("One end of the divider is not on ground.")
    if not supplied:
        problems.append("The divider is not fed from a 5 V source or a +5V/VCC rail.")
    return problems


def _led_driver(graph: Graph) -> list[str]:
    parts: dict[str, dict] = {}
    for item in graph.endpoints:
        part = parts.setdefault(item["ref"], {"ref": item["ref"], "kind": _branch_kind(item["kind"]), "pins": [], "ohms": _ohms(item)})
        part["pins"].append({
            "number": str(item.get("number") or item["role"]),
            "function": _function(item),
            "net": item["net"],
        })
        if part["ohms"] is None:
            part["ohms"] = _ohms(item)
    problems = led_branch_problems(list(parts.values()), driver=True)
    capacitors = [item for item in graph.part_details if item[1] == "capacitor"]
    if len(capacitors) < 3:
        problems.append(f"The drawing has {len(capacitors)} capacitors; the prompt asks for three with Value C.")
    return problems


def _motor_speed(graph: Graph) -> list[str]:
    """Verify the PWM DC motor controller requirements from the written prompt."""
    by_ref = _by_ref(graph)
    meta = _part_meta(graph)
    problems: list[str] = []

    timers = [ref for ref, (k, n) in meta.items() if k == "timer" or "555" in n.upper()]
    drivers = [ref for ref, (k, n) in meta.items() if k == "l293" or "L293" in n.upper()]
    motors = [ref for ref, (k, n) in meta.items() if k == "motor" or "MOTOR" in n.upper()]
    diodes_1n4001 = [ref for ref, (k, n) in meta.items() if k == "diode" and "1N4001" in n.upper()]
    switches = [ref for ref, (k, _n) in meta.items() if k == "switch"]
    connectors = [ref for ref, (k, _n) in meta.items() if k == "connector"]
    caps_10u = [ref for ref, (k, n) in meta.items() if k == "capacitor" and _float_close(n, 1e-5)]
    r_100 = [ref for ref, (k, n) in meta.items() if k == "resistor" and _float_close(n, 100.0)]
    r_1k = [ref for ref, (k, n) in meta.items() if k == "resistor" and _float_close(n, 1000.0)]
    r_unvalued = [ref for ref, (k, n) in meta.items() if k == "resistor" and n.upper() == "R"]

    if not timers:
        problems.append("Missing ICM7555xP timer.")
    if not drivers:
        problems.append("Missing L293 motor driver.")
    if not motors:
        problems.append("Missing Motor_DC.")
    if not connectors:
        problems.append("Missing power input connector.")
    if len(diodes_1n4001) < 2:
        problems.append(f"Expected 2x 1N4001 diodes; found {len(diodes_1n4001)}.")
    if len(r_100) < 2:
        problems.append(f"Expected 2x 100 ohm resistors; found {len(r_100)}.")
    if not r_1k:
        problems.append("Missing 1k resistor.")
    if not caps_10u:
        problems.append("Missing 10uF timing capacitor.")
    if not switches:
        problems.append("Missing switch.")
    if not r_unvalued:
        problems.append("Missing unvalued resistor with Value R.")
    if problems:
        return problems

    t_pins = by_ref.get(timers[0], [])
    d_pins = by_ref.get(drivers[0], [])
    m_pins = by_ref.get(motors[0], [])
    resistor_edges = _two_pin_edges(by_ref, meta, {"resistor"})

    # 1. 555 astable oscillator sanity
    trig = _role_net(t_pins, ("TRIG", "TR"))
    thres = _role_net(t_pins, ("THRES", "THR"))
    rst = _role_net(t_pins, ("~{RST}", "RST", "R"))
    out_555 = _role_net(t_pins, ("OUT", "Q"))
    if not trig or not thres or trig != thres:
        problems.append("555 TRIG and THRES must be tied together for astable PWM.")
    elif _is_ground(trig):
        problems.append(f"555 TRIG/THRES is shorted to ground ({trig}).")
    else:
        cap_nets = {str(p["net"]) for p in by_ref.get(caps_10u[0], [])}
        if trig not in cap_nets:
            problems.append("10uF timing capacitor is not connected to 555 TRIG/THRES.")
    if rst and _is_ground(rst):
        problems.append("555 RESET is tied to ground.")

    # 2. 555 OUT -> L293 EN1,2 (or EN3,4) directly or through a series resistor
    en_nets = _role_nets(d_pins, ("EN1,2", "EN3,4", "1,2EN", "3,4EN"))
    if not out_555 or not en_nets or not any(_reachable_via_resistors(out_555, en, resistor_edges, max_hops=1) for en in en_nets):
        problems.append("555 OUT does not drive L293 enable pin (EN1,2/EN3,4).")

    # 3. L293 power pins distinct
    vcc_nets = _role_nets(d_pins, ("VCC1", "VCC2"))
    gnd_nets = _role_nets(d_pins, ("GND",))
    if not vcc_nets or not gnd_nets or (vcc_nets & gnd_nets):
        problems.append("L293 VCC1/VCC2 and GND must be on distinct nets.")

    # 4. Motor across matching L293 output pair (1Y/2Y or 3Y/4Y)
    m_nets = {str(p["net"]) for p in m_pins}
    pair12 = {_role_net(d_pins, ("1Y",)), _role_net(d_pins, ("2Y",))}
    pair34 = {_role_net(d_pins, ("3Y",)), _role_net(d_pins, ("4Y",))}
    if len(m_nets) != 2 or (m_nets != pair12 and m_nets != pair34):
        problems.append("Motor_DC is not connected across a matching L293 output pair (1Y/2Y or 3Y/4Y).")
    else:
        # 5. Anti-parallel 1N4001 protection diodes across motor terminals
        d_pairs = []
        for d_ref in diodes_1n4001:
            dp = by_ref.get(d_ref, [])
            a_net = _role_net(dp, ("A", "ANODE"))
            k_net = _role_net(dp, ("K", "C", "CATHODE"))
            if a_net and k_net:
                d_pairs.append((a_net, k_net))
        m_a, m_b = sorted(m_nets)
        anti_parallel = (m_a, m_b) in d_pairs and (m_b, m_a) in d_pairs
        clamp_both = all(
            (a in m_nets or k in m_nets) and (a != k) for a, k in d_pairs
        ) and len(d_pairs) >= 2
        if not (anti_parallel or clamp_both):
            problems.append("The two 1N4001 diodes are not connected across the motor terminals.")

    return problems


def _dual_lm317(graph: Graph) -> list[str]:
    """Verify the dual-LM317 bench supply (voltage regulator + multi-range current limiter + bypass)."""
    by_ref = _by_ref(graph)
    meta = _part_meta(graph)
    problems: list[str] = []

    connectors = [ref for ref, (k, _n) in meta.items() if k == "connector"]
    lm317s = [ref for ref, (k, n) in meta.items() if "LM317" in n.upper() or k == "lm317"]
    pots = [ref for ref, (k, _n) in meta.items() if k == "pot" or ref.upper().startswith("RV")]
    switches = [ref for ref, (k, _n) in meta.items() if k == "switch" or ref.upper().startswith("SW")]
    resistor_edges = _two_pin_edges(by_ref, meta, {"resistor"})

    if not connectors:
        problems.append("Missing DC input connector.")
    else:
        has_gnd_in = any(
            any(_is_ground(str(p["net"])) for p in by_ref.get(c, []))
            and len({str(p["net"]) for p in by_ref.get(c, [])}) >= 2
            for c in connectors
        )
        if not has_gnd_in:
            problems.append("Input connector does not have one pin on GND and one on a distinct supply net.")
    if len(lm317s) < 2:
        problems.append(f"Expected two LM317 regulators; found {len(lm317s)}.")
    if not pots:
        problems.append("Missing voltage-setting potentiometer.")
    if not switches:
        problems.append("Missing current-limit bypass switch.")
    if problems:
        return problems

    reg_pins: dict[str, tuple[str, str, str]] = {}
    for ref in lm317s:
        pins = by_ref.get(ref, [])
        vi = _role_net(pins, ("VI", "IN", "VIN"))
        vo = _role_net(pins, ("VO", "OUT", "VOUT"))
        adj = _role_net(pins, ("ADJ",))
        if not (vi and vo and adj) or len({vi, vo, adj}) < 3:
            problems.append(f"{ref} must have distinct VI, VO, and ADJ nets.")
        else:
            reg_pins[ref] = (vi, vo, adj)
    if len(reg_pins) < 2:
        return problems

    # Check cascade: one LM317 feeds the other (VO -> VI, or ADJ -> VI in current-limiter-first order)
    refs = list(reg_pins.keys())
    cascaded = any(
        reg_pins[a][1] == reg_pins[b][0] or reg_pins[a][2] == reg_pins[b][0]
        for a in refs for b in refs if a != b
    )
    if not cascaded:
        problems.append("The two LM317 stages are not cascaded in series.")

    # Identify voltage regulator stage (resistor between VO and ADJ, plus pot between ADJ and GND)
    voltage_stage = None
    for ref, (_vi, vo, adj) in reg_pins.items():
        has_fb_r = any({a, b} == {vo, adj} for _r, _n, a, b in resistor_edges)
        has_pot_to_gnd = False
        for pot in pots:
            p_nets = {str(p["net"]) for p in by_ref.get(pot, [])}
            if adj in p_nets and any(_is_ground(net) for net in p_nets):
                has_pot_to_gnd = True
            elif any(_reachable_via_resistors(adj, pn, resistor_edges, max_hops=1) for pn in p_nets) and any(
                _is_ground(net) for net in p_nets
            ):
                has_pot_to_gnd = True
        if has_fb_r and has_pot_to_gnd:
            voltage_stage = ref
            break
    if voltage_stage is None:
        problems.append("No LM317 has a voltage-setting resistor (VO-ADJ) paired with a potentiometer from ADJ to GND.")

    # Identify current-limiter stage (another LM317 with >=2 sense resistors and a bypass switch across VO-ADJ)
    current_stage = None
    for ref, (_vi, vo, adj) in reg_pins.items():
        if ref == voltage_stage:
            continue
        bypass = any(
            {vo, adj} <= {str(p["net"]) for p in by_ref.get(sw, [])}
            for sw in switches
        )
        # Count sense resistors touching VO or ADJ (directly or via selector switch nets)
        sw_nets = set()
        for sw in switches:
            nets = {str(p["net"]) for p in by_ref.get(sw, [])}
            if vo in nets or adj in nets:
                sw_nets |= nets
        sense_resistors = [
            r for r, _n, a, b in resistor_edges
            if (a in {vo, adj} or b in {vo, adj}) and (a in ({vo, adj} | sw_nets) and b in ({vo, adj} | sw_nets))
        ]
        if bypass and len(set(sense_resistors)) >= 2:
            current_stage = ref
            break
    if current_stage is None:
        problems.append("No second LM317 has multi-range current-limit resistors plus a bypass switch across VO and ADJ.")

    return problems


def _open_psu(graph: Graph) -> list[str]:
    """Verify the 0-30V / 0-3A linear bench PSU architecture from the written prompt."""
    by_ref = _by_ref(graph)
    meta = _part_meta(graph)
    problems: list[str] = []

    connectors = [ref for ref, (k, _n) in meta.items() if k == "connector"]
    fuses = [ref for ref, (k, _n) in meta.items() if k == "fuse"]
    pots = [ref for ref, (k, _n) in meta.items() if k == "pot"]
    leds = [ref for ref, (k, _n) in meta.items() if k == "led"]
    diodes = [ref for ref, (k, _n) in meta.items() if k in {"diode", "zener"}]
    bridges = [ref for ref in diodes if "BRIDGE" in meta[ref][1].upper() or len(by_ref.get(ref, [])) >= 4]
    zeners = [
        ref for ref, (k, n) in meta.items()
        if k == "zener" or (k == "diode" and (
            "ZENER" in n.upper() or "1N47" in n.upper() or "BZX" in n.upper()
            or bool(re.search(r"\b\d+(?:\.\d+)?V\b", n.upper()))
        ))
    ]
    max874 = [ref for ref, (_k, n) in meta.items() if "MAX874" in n.upper()]
    tl081 = [ref for ref, (_k, n) in meta.items() if "TL081" in n.upper()]
    bjts = [ref for ref, (k, _n) in meta.items() if k in {"npn", "pnp"}]
    pnp_refs = [ref for ref in bjts if meta[ref][0] == "pnp" or any(tok in meta[ref][1].upper() for tok in _PNP_TOKENS)]
    npn_refs = [ref for ref in bjts if ref not in pnp_refs]

    if not connectors:
        problems.append("Missing transformer/output connector.")
    if not fuses:
        problems.append("Missing fuse.")
    if not bridges and len(diodes) < 4:
        problems.append("Missing rectifier bridge (or 4 rectifier diodes).")
    if not max874:
        problems.append("Missing MAX874 voltage reference.")
    if not tl081:
        problems.append("Missing TL081 op-amp.")
    if not npn_refs:
        problems.append("Missing NPN power/driver transistor.")
    if not pnp_refs:
        problems.append("Missing PNP power/driver transistor.")
    if not zeners:
        problems.append("Missing Zener diode.")
    if not leds:
        problems.append("Missing indicator LED.")
    if len(pots) < 2 and (len(pots) + len(connectors)) < 3:
        problems.append(f"Expected voltage/current potentiometers or headers for transformer + two pots; found {len(pots)} pots, {len(connectors)} connectors.")
    if not any(_is_ground(str(e["net"])) for e in graph.endpoints):
        problems.append("Missing ground rail.")
    if problems:
        return problems

    # Active pin sanity on TL081, MAX874, and BJTs
    op_pins = by_ref.get(tl081[0], [])
    vp = _role_net(op_pins, ("V+", "VCC"))
    vm = _role_net(op_pins, ("V-", "VEE", "GND"))
    inp = _role_net(op_pins, ("+", "IN+"))
    inm = _role_net(op_pins, ("-", "IN-"))
    if vp and vm and vp == vm:
        problems.append("TL081 V+ and V- are shorted.")
    if inp and inm and inp == inm:
        problems.append("TL081 + and - inputs are shorted.")

    for ref in bjts:
        pins = by_ref.get(ref, [])
        c_net = _role_net(pins, ("C", "COLLECTOR"))
        e_net = _role_net(pins, ("E", "EMITTER"))
        if c_net and e_net and c_net == e_net:
            problems.append(f"{ref} collector and emitter are shorted on {c_net}.")

    # Indicator LED must have a series resistor
    resistor_edges = _two_pin_edges(by_ref, meta, {"resistor"})
    led_pins = by_ref.get(leds[0], [])
    led_nets = {str(p["net"]) for p in led_pins}
    if len(led_nets) < 2 or not any(a in led_nets or b in led_nets for _r, _n, a, b in resistor_edges):
        problems.append("Indicator LED has no series current-limiting resistor.")

    return problems


def _usb_c_pd(graph: Graph) -> list[str]:
    """Verify the USB-C PD multi-rail power adapter architecture from the written prompt."""
    by_ref = _by_ref(graph)
    meta = _part_meta(graph)
    problems: list[str] = []

    stusb = [ref for ref, (_k, n) in meta.items() if "STUSB4500" in n.upper()]
    buck = [ref for ref, (k, n) in meta.items() if "SIC477" in n.upper() or "SIC437" in n.upper() or (k == "regulator" and "SIC" in n.upper())]
    inductors = [ref for ref, (k, _n) in meta.items() if k == "inductor"]
    connectors = [ref for ref, (k, _n) in meta.items() if k == "connector"]
    reg_3v3 = [
        ref for ref, (k, n) in meta.items()
        if (k in {"regulator", "ic"}) and ref not in stusb and ref not in buck
        and ("3.3" in n.upper() or "3V3" in n.upper() or "33" in n.upper() or "AP2112" in n.upper() or "1117" in n.upper())
    ]

    if not stusb:
        problems.append("Missing STUSB4500 PD sink controller.")
    if not buck:
        problems.append("Missing SIC477 buck converter.")
    if not inductors:
        problems.append("Missing buck inductor.")
    if len(connectors) < 3:
        problems.append(f"Expected at least 3 connectors (USB-C input, DC output, I2C/Qwiic); found {len(connectors)}.")
    if problems:
        return problems

    # 1. USB-C connector connected to STUSB4500 CC1 & CC2 and VBUS
    pd_pins = by_ref.get(stusb[0], [])
    pd_cc1 = _role_net(pd_pins, ("CC1",))
    pd_cc2 = _role_net(pd_pins, ("CC2",))
    pd_sda = _role_net(pd_pins, ("SDA",))
    pd_scl = _role_net(pd_pins, ("SCL",))
    usbc_conn = None
    for c in connectors:
        cp = by_ref.get(c, [])
        c_nets = {str(p["net"]) for p in cp}
        if pd_cc1 and pd_cc2 and pd_cc1 in c_nets and pd_cc2 in c_nets and pd_cc1 != pd_cc2:
            usbc_conn = c
            break
    if usbc_conn is None:
        problems.append("No USB-C connector has distinct CC1 and CC2 connected to STUSB4500.")

    # 2. Buck converter connected to inductor and feeding 5V rail
    b_pins = by_ref.get(buck[0], [])
    sw_nets = _role_nets(b_pins, ("SW", "LX", "PHASE"))
    l_nets = {str(p["net"]) for p in by_ref.get(inductors[0], [])}
    if len(l_nets) < 2 or not (sw_nets & l_nets):
        problems.append("Buck inductor is not connected to SIC477 switching node (SW/LX/PHASE).")
    rail_5v_nets = [net for net in l_nets if net not in sw_nets]
    has_5v_rail = any("5V" in str(e["net"]).upper() for e in graph.endpoints) or bool(rail_5v_nets)
    if not has_5v_rail:
        problems.append("Missing 5V output rail from the buck stage.")

    # 3. 3.3V rail present (via regulator or named 3V3/3.3V rail)
    has_3v3 = bool(reg_3v3) or any(
        "3V3" in str(e["net"]).upper() or "3.3V" in str(e["net"]).upper() for e in graph.endpoints
    )
    if not has_3v3:
        problems.append("Missing 3.3V power rail / regulator.")

    # 4. I2C/Qwiic programming connector carrying STUSB4500 SDA and SCL
    i2c_conn = None
    for c in connectors:
        if c == usbc_conn:
            continue
        c_nets = {str(p["net"]) for p in by_ref.get(c, [])}
        if pd_sda and pd_scl and pd_sda in c_nets and pd_scl in c_nets and pd_sda != pd_scl:
            i2c_conn = c
            break
    if i2c_conn is None:
        problems.append("No I2C/Qwiic connector has distinct SDA and SCL connected to STUSB4500.")

    # 5. Separate DC output connector carrying GND and a regulated rail
    dc_conn = None
    for c in connectors:
        if c in {usbc_conn, i2c_conn}:
            continue
        c_nets = {str(p["net"]) for p in by_ref.get(c, [])}
        if any(_is_ground(n) for n in c_nets) and len(c_nets) >= 2:
            dc_conn = c
            break
    if dc_conn is None:
        problems.append("Missing DC output connector carrying regulated power and GND.")

    return problems


def functional_rubric(task_id: str, graph: Graph, run_record: dict | None = None) -> dict | None:
    """Quantitative 0-100 engineering rubric for open-ended Hard tasks.

    Returns None for tasks without a rubric; otherwise:
        {"score": float, "max": 100.0, "items": [{"name", "earned", "max", "detail"}, ...]}
    """
    if task_id == "dual_lm317":
        return _rubric_dual_lm317(graph, run_record or {})
    if task_id == "open_psu":
        return _rubric_open_psu(graph, run_record or {})
    if task_id == "usb_c_pd":
        return _rubric_usb_c_pd(graph, run_record or {})
    return None


def _sim_passed(run_record: dict) -> bool:
    sim = run_record.get("simulation")
    return isinstance(sim, dict) and sim.get("status") == "pass"


def _erc_clean(run_record: dict) -> bool:
    exit_r = str(run_record.get("exit_reason") or "")
    return exit_r in {"", "passed", "completed"}


def _parse_float(raw: str) -> float | None:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _rubric_dual_lm317(graph: Graph, run_record: dict) -> dict:
    by_ref = _by_ref(graph)
    meta = _part_meta(graph)
    connectors = [ref for ref, (k, _n) in meta.items() if k == "connector"]
    lm317s = [ref for ref, (k, n) in meta.items() if k == "lm317" or "LM317" in n.upper()]
    pots = [ref for ref, (k, _n) in meta.items() if k == "pot" or ref.upper().startswith("RV")]
    switches = [ref for ref, (k, _n) in meta.items() if k == "switch" or ref.upper().startswith("SW")]
    diodes = [ref for ref, (k, _n) in meta.items() if k == "diode"]
    caps = [ref for ref, (k, _n) in meta.items() if k == "capacitor"]
    resistor_edges = _two_pin_edges(by_ref, meta, {"resistor"})

    # 1. Submodule completeness (40 pts)
    sub_pts = 0.0
    sub_notes = []
    if connectors:
        sub_pts += 5.0
    else:
        sub_notes.append("缺直流输入端子")
    if len(lm317s) >= 2:
        sub_pts += 12.0
    elif len(lm317s) == 1:
        sub_pts += 6.0
        sub_notes.append("仅有 1 颗 LM317")
    else:
        sub_notes.append("缺 LM317")
    if pots:
        sub_pts += 6.0
    else:
        sub_notes.append("缺调压电位器")
    if switches:
        sub_pts += 6.0
    else:
        sub_notes.append("缺限流旁路开关")

    reg_pins: dict[str, tuple[str, str, str]] = {}
    for ref in lm317s:
        pins = by_ref.get(ref, [])
        vi = _role_net(pins, ("VI", "IN", "VIN"))
        vo = _role_net(pins, ("VO", "OUT", "VOUT"))
        adj = _role_net(pins, ("ADJ",))
        if vi and vo and adj and len({vi, vo, adj}) == 3:
            reg_pins[ref] = (vi, vo, adj)

    has_v_set_r = False
    v_stage = None
    v_r_reasonable = False
    for ref, (_vi, vo, adj) in reg_pins.items():
        fb_rs = [(r, _parse_float(n)) for r, n, a, b in resistor_edges if {a, b} == {vo, adj}]
        pot_ok = any(
            adj in {str(p["net"]) for p in by_ref.get(pot, [])}
            and any(_is_ground(str(p["net"])) for p in by_ref.get(pot, []))
            for pot in pots
        )
        if fb_rs and pot_ok:
            has_v_set_r = True
            v_stage = ref
            if any(val is not None and 100.0 <= val <= 470.0 for _r, val in fb_rs):
                v_r_reasonable = True
            break
    if has_v_set_r:
        sub_pts += 5.0
    else:
        sub_notes.append("缺调压设定电阻与电位器回路")

    sense_vals: list[float] = []
    has_bypass = False
    for ref, (_vi, vo, adj) in reg_pins.items():
        if ref == v_stage:
            continue
        if any({vo, adj} <= {str(p["net"]) for p in by_ref.get(sw, [])} for sw in switches):
            has_bypass = True
        sw_nets = set()
        for sw in switches:
            nets = {str(p["net"]) for p in by_ref.get(sw, [])}
            if vo in nets or adj in nets:
                sw_nets |= nets
        for _r, n, a, b in resistor_edges:
            if (a in {vo, adj} or b in {vo, adj}) and (a in ({vo, adj} | sw_nets) and b in ({vo, adj} | sw_nets)):
                val = _parse_float(n)
                if val is not None:
                    sense_vals.append(val)
    if len(sense_vals) >= 2:
        sub_pts += 6.0
    else:
        sub_notes.append(f"多档限流电阻不足({len(sense_vals)})")

    # 2. Topology & parameter calculations (35 pts)
    topo_pts = 0.0
    topo_notes = []
    refs = list(reg_pins.keys())
    cascaded = any(
        reg_pins[a][1] == reg_pins[b][0] or reg_pins[a][2] == reg_pins[b][0]
        for a in refs for b in refs if a != b
    )
    if cascaded:
        topo_pts += 10.0
    else:
        topo_notes.append("双 LM317 未串联级联")
    if v_r_reasonable:
        topo_pts += 8.0
    elif has_v_set_r:
        topo_pts += 4.0
        topo_notes.append("调压设定电阻偏离典型 100-470Ω")
    if has_bypass and any(0.2 <= v <= 50.0 for v in sense_vals):
        topo_pts += 7.0
    else:
        topo_notes.append("限流阻值/旁路开关不完整")
    if diodes:
        topo_pts += 5.0
    else:
        topo_notes.append("未加 LM317 反接/放电保护二极管")
    if len(caps) >= 2:
        topo_pts += 5.0
    else:
        topo_notes.append("输入/输出去耦电容不足 2 颗")

    # 3. Physical operability & verification (25 pts)
    phys_pts = 0.0
    phys_notes = []
    if len(reg_pins) >= 2 and graph.connection_ratio >= 0.9:
        phys_pts += 10.0
    else:
        phys_notes.append(f"引脚连接率 {graph.connection_ratio:.0%} 或稳压脚异常")
    if run_record:
        if _erc_clean(run_record):
            phys_pts += 7.0
        if _sim_passed(run_record):
            phys_pts += 8.0
        else:
            phys_notes.append("未通过 ngspice 实测仿真")
    else:
        phys_pts += 7.0  # standalone grading without agent run_record
        phys_notes.append("离线评分(无仿真记录)")

    total = round(sub_pts + topo_pts + phys_pts, 2)
    return {
        "score": total,
        "max": 100.0,
        "items": [
            {"name": "子模块完整性", "earned": round(sub_pts, 2), "max": 40.0, "detail": "完整" if not sub_notes else "；".join(sub_notes)},
            {"name": "拓扑与参数计算", "earned": round(topo_pts, 2), "max": 35.0, "detail": "通过" if not topo_notes else "；".join(topo_notes)},
            {"name": "物理可运行与验证", "earned": round(phys_pts, 2), "max": 25.0, "detail": "通过" if not phys_notes else "；".join(phys_notes)},
        ],
    }


def _rubric_open_psu(graph: Graph, run_record: dict) -> dict:
    by_ref = _by_ref(graph)
    meta = _part_meta(graph)
    connectors = [ref for ref, (k, _n) in meta.items() if k == "connector"]
    fuses = [ref for ref, (k, _n) in meta.items() if k == "fuse"]
    pots = [ref for ref, (k, _n) in meta.items() if k == "pot" or ref.upper().startswith("RV")]
    leds = [ref for ref, (k, _n) in meta.items() if k == "led"]
    caps = [ref for ref, (k, _n) in meta.items() if k == "capacitor"]
    diodes = [ref for ref, (k, _n) in meta.items() if k in {"diode", "zener"}]
    bridges = [ref for ref in diodes if "BRIDGE" in meta[ref][1].upper() or len(by_ref.get(ref, [])) >= 4]
    zeners = [
        ref for ref, (k, n) in meta.items()
        if k == "zener" or (k == "diode" and (
            "ZENER" in n.upper() or "1N47" in n.upper() or "BZX" in n.upper()
            or bool(re.search(r"\b\d+(?:\.\d+)?V\b", n.upper()))
        ))
    ]
    max874 = [ref for ref, (_k, n) in meta.items() if "MAX874" in n.upper()]
    tl081 = [ref for ref, (_k, n) in meta.items() if "TL081" in n.upper()]
    bjts = [ref for ref, (k, _n) in meta.items() if k in {"npn", "pnp"}]
    pnp_refs = [ref for ref in bjts if meta[ref][0] == "pnp" or any(tok in meta[ref][1].upper() for tok in _PNP_TOKENS)]
    npn_refs = [ref for ref in bjts if ref not in pnp_refs]
    resistor_edges = _two_pin_edges(by_ref, meta, {"resistor"})

    # 1. Submodule completeness (40 pts)
    sub_pts = 0.0
    sub_notes = []
    checks = [
        (bool(connectors), 4.0, "缺端子"),
        (bool(fuses), 4.0, "缺保险丝"),
        (bool(bridges) or len(diodes) >= 4, 6.0, "缺整流桥/4只整流二极管"),
        (bool(max874), 6.0, "缺 MAX874 基准源"),
        (bool(tl081), 6.0, "缺 TL081 运放"),
        (bool(npn_refs) and bool(pnp_refs), 6.0, "缺 NPN/PNP 功率管"),
        (bool(zeners), 4.0, "缺稳压二极管"),
        (bool(leds) and (len(pots) >= 2 or len(pots) + len(connectors) >= 3), 4.0, "缺指示灯或双电位器接口"),
    ]
    for ok, pts, msg in checks:
        if ok:
            sub_pts += pts
        else:
            sub_notes.append(msg)

    # 2. Topology & parameter sanity (35 pts)
    topo_pts = 0.0
    topo_notes = []
    # Fuse connected across two distinct nets
    if fuses and len({str(p["net"]) for p in by_ref.get(fuses[0], [])}) >= 2:
        topo_pts += 6.0
    else:
        topo_notes.append("保险丝未串联")
    # Bulk smoothing capacitor >= 100uF
    has_bulk = any((_parse_float(meta[c][1]) or 0.0) >= 1e-4 for c in caps)
    if has_bulk:
        topo_pts += 6.0
    else:
        topo_notes.append("缺 ≥100µF 整流滤波主电容")
    # MAX874 connected with >= 3 distinct nets
    if max874 and len({str(p["net"]) for p in by_ref.get(max874[0], [])}) >= 3:
        topo_pts += 6.0
    else:
        topo_notes.append("MAX874 引脚连接不完整")
    # TL081 closed loop + compensation cap
    if tl081:
        op_pins = by_ref.get(tl081[0], [])
        vp = _role_net(op_pins, ("V+", "VCC"))
        vm = _role_net(op_pins, ("V-", "VEE", "GND"))
        inp = _role_net(op_pins, ("+", "IN+"))
        inm = _role_net(op_pins, ("-", "IN-"))
        if vp != vm and inp != inm and inp and inm:
            topo_pts += 5.0
            if any(inm in {str(p["net"]) for p in by_ref.get(c, [])} for c in caps):
                topo_pts += 2.0
            else:
                topo_notes.append("TL081 未见环路相位补偿电容")
        else:
            topo_notes.append("TL081 供电或输入端异常")
    # BJT C != E
    bjt_ok = bool(bjts) and all(
        _role_net(by_ref.get(q, []), ("C", "COLLECTOR")) != _role_net(by_ref.get(q, []), ("E", "EMITTER"))
        for q in bjts
    )
    if bjt_ok:
        topo_pts += 5.0
    else:
        topo_notes.append("功率管存在 C-E 短路")
    # LED has series resistor
    led_ok = bool(leds) and any(
        a in {str(p["net"]) for p in by_ref.get(leds[0], [])} or b in {str(p["net"]) for p in by_ref.get(leds[0], [])}
        for _r, _n, a, b in resistor_edges
    )
    if led_ok:
        topo_pts += 5.0
    else:
        topo_notes.append("指示 LED 缺少限流电阻")

    # 3. Physical operability & verification (25 pts)
    phys_pts = 0.0
    phys_notes = []
    if graph.connection_ratio >= 0.85 and any(_is_ground(str(e["net"])) for e in graph.endpoints):
        phys_pts += 10.0
    else:
        phys_notes.append(f"引脚连接率 {graph.connection_ratio:.0%}")
    if run_record:
        if _erc_clean(run_record):
            phys_pts += 7.0
        if _sim_passed(run_record):
            phys_pts += 8.0
        else:
            phys_notes.append("未通过 ngspice 实测仿真")
    else:
        phys_pts += 7.0
        phys_notes.append("离线评分(无仿真记录)")

    total = round(sub_pts + topo_pts + phys_pts, 2)
    return {
        "score": total,
        "max": 100.0,
        "items": [
            {"name": "子模块完整性", "earned": round(sub_pts, 2), "max": 40.0, "detail": "完整" if not sub_notes else "；".join(sub_notes)},
            {"name": "拓扑与参数计算", "earned": round(topo_pts, 2), "max": 35.0, "detail": "通过" if not topo_notes else "；".join(topo_notes)},
            {"name": "物理可运行与验证", "earned": round(phys_pts, 2), "max": 25.0, "detail": "通过" if not phys_notes else "；".join(phys_notes)},
        ],
    }


def _rubric_usb_c_pd(graph: Graph, run_record: dict) -> dict:
    by_ref = _by_ref(graph)
    meta = _part_meta(graph)
    stusb = [ref for ref, (_k, n) in meta.items() if "STUSB4500" in n.upper()]
    buck = [ref for ref, (k, n) in meta.items() if "SIC477" in n.upper() or "SIC437" in n.upper() or (k == "regulator" and "SIC" in n.upper())]
    inductors = [ref for ref, (k, _n) in meta.items() if k == "inductor"]
    connectors = [ref for ref, (k, _n) in meta.items() if k == "connector"]
    caps = [ref for ref, (k, _n) in meta.items() if k == "capacitor"]
    mosfets = [ref for ref, (k, n) in meta.items() if k in {"npn", "pnp"} or "MOS" in n.upper() or "FET" in n.upper()]
    reg_3v3 = [
        ref for ref, (k, n) in meta.items()
        if (k in {"regulator", "ic"}) and ref not in stusb and ref not in buck
        and ("3.3" in n.upper() or "3V3" in n.upper() or "33" in n.upper() or "AP2112" in n.upper() or "1117" in n.upper())
    ]
    resistor_edges = _two_pin_edges(by_ref, meta, {"resistor"})

    # 1. Submodule completeness (40 pts)
    sub_pts = 0.0
    sub_notes = []
    if stusb:
        sub_pts += 10.0
    else:
        sub_notes.append("缺 STUSB4500")
    if buck:
        sub_pts += 8.0
    else:
        sub_notes.append("缺 SIC477")
    if inductors:
        sub_pts += 6.0
    else:
        sub_notes.append("缺降压电感")
    if reg_3v3 or any("3V3" in str(e["net"]).upper() or "3.3V" in str(e["net"]).upper() for e in graph.endpoints):
        sub_pts += 5.0
    else:
        sub_notes.append("缺 3.3V 稳压级")
    if len(connectors) >= 3:
        sub_pts += 11.0
    elif len(connectors) >= 2:
        sub_pts += 6.0
        sub_notes.append("接口数少于 3 个(USB-C/DC/I2C)")
    else:
        sub_notes.append("缺必需接口")

    # 2. Topology & parameter calculations (35 pts)
    topo_pts = 0.0
    topo_notes = []
    pd_pins = by_ref.get(stusb[0], []) if stusb else []
    pd_cc1 = _role_net(pd_pins, ("CC1",))
    pd_cc2 = _role_net(pd_pins, ("CC2",))
    pd_sda = _role_net(pd_pins, ("SDA",))
    pd_scl = _role_net(pd_pins, ("SCL",))

    if pd_cc1 and pd_cc2 and pd_cc1 != pd_cc2 and any(
        {pd_cc1, pd_cc2} <= {str(p["net"]) for p in by_ref.get(c, [])} for c in connectors
    ):
        topo_pts += 7.0
    else:
        topo_notes.append("USB-C CC1/CC2 未接 STUSB4500")

    if mosfets:
        topo_pts += 5.0
    else:
        topo_notes.append("缺 VBUS 负载开关管")

    if buck and inductors:
        b_pins = by_ref.get(buck[0], [])
        sw_nets = _role_nets(b_pins, ("SW", "LX", "PHASE"))
        boot_net = _role_net(b_pins, ("BOOT", "BST"))
        l_nets = {str(p["net"]) for p in by_ref.get(inductors[0], [])}
        if sw_nets & l_nets:
            topo_pts += 4.0
        else:
            topo_notes.append("电感未接 SIC477 SW 节点")
        if not boot_net or any(boot_net in {str(p["net"]) for p in by_ref.get(c, [])} for c in caps):
            topo_pts += 3.0
        else:
            topo_notes.append("缺 BOOT 自举电容")
        # Feedback divider voltage calculation check (SIC477 Vfb = 0.6V -> ~5.0V)
        fb_net = _role_net(b_pins, ("FB", "VFB"))
        if fb_net:
            r_bots = [_parse_float(n) for _r, n, a, b in resistor_edges if (a == fb_net and _is_ground(b)) or (b == fb_net and _is_ground(a))]
            r_tops = [_parse_float(n) for _r, n, a, b in resistor_edges if (a == fb_net and not _is_ground(b)) or (b == fb_net and not _is_ground(a))]
            r_bots = [x for x in r_bots if x and x > 0]
            r_tops = [x for x in r_tops if x and x > 0]
            if r_bots and r_tops:
                v_calc = 0.6 * (1.0 + r_tops[0] / r_bots[0])
                if 4.5 <= v_calc <= 5.5 or 10.8 <= v_calc <= 13.2:
                    topo_pts += 8.0
                else:
                    topo_notes.append(f"SIC477 FB 分压反算输出={v_calc:.2f}V(偏离 5V/12V)")
            else:
                topo_notes.append("SIC477 FB 缺少完整分压电阻")
    # I2C SDA/SCL + pull-ups
    i2c_wired = bool(pd_sda and pd_scl and pd_sda != pd_scl) and any(
        {pd_sda, pd_scl} <= {str(p["net"]) for p in by_ref.get(c, [])} for c in connectors
    )
    if i2c_wired:
        topo_pts += 4.0
        sda_pu = any(
            (a == pd_sda or b == pd_sda) and (1000.0 <= (_parse_float(n) or 0) <= 10000.0)
            for _r, n, a, b in resistor_edges
        )
        scl_pu = any(
            (a == pd_scl or b == pd_scl) and (1000.0 <= (_parse_float(n) or 0) <= 10000.0)
            for _r, n, a, b in resistor_edges
        )
        if sda_pu and scl_pu:
            topo_pts += 4.0
        else:
            topo_notes.append("I2C SDA/SCL 缺少 1k-10k 上拉电阻")
    else:
        topo_notes.append("I2C/Qwiic 口未连接 STUSB4500 SDA/SCL")

    # 3. Physical operability & decoupling (25 pts)
    phys_pts = 0.0
    phys_notes = []
    if graph.connection_ratio >= 0.9:
        phys_pts += 12.0
    else:
        phys_notes.append(f"引脚连接率 {graph.connection_ratio:.0%}")
    if len(caps) >= 6:
        phys_pts += 6.0
    else:
        phys_notes.append(f"电源去耦电容偏少({len(caps)} 颗)")
    if not run_record or _erc_clean(run_record):
        phys_pts += 7.0
    else:
        phys_notes.append("ERC/验证未通过")

    total = round(sub_pts + topo_pts + phys_pts, 2)
    return {
        "score": total,
        "max": 100.0,
        "items": [
            {"name": "子模块完整性", "earned": round(sub_pts, 2), "max": 40.0, "detail": "完整" if not sub_notes else "；".join(sub_notes)},
            {"name": "拓扑与参数计算", "earned": round(topo_pts, 2), "max": 35.0, "detail": "通过" if not topo_notes else "；".join(topo_notes)},
            {"name": "物理可运行与验证", "earned": round(phys_pts, 2), "max": 25.0, "detail": "通过" if not phys_notes else "；".join(phys_notes)},
        ],
    }


def _float_close(raw: str, target: float) -> bool:
    try:
        val = float(raw)
    except ValueError:
        return False
    return abs(val - target) <= max(1e-9, abs(target) * 0.05)


def _branch_kind(kind: str) -> str:
    return {"led": "LED", "resistor": "R", "npn": "Q", "pnp": "Q"}.get(kind, kind)


def _function(item: dict) -> str:
    if item["kind"] == "led" and item["role"] in {"A", "K"}:
        return item["role"]
    if item["kind"] in {"npn", "pnp"} and item["role"] in {"C", "B", "E"}:
        return item["role"]
    return item["role"]


def _ohms(item: dict) -> float | None:
    if item["kind"] != "resistor":
        return None
    try:
        return float(item["norm"])
    except ValueError:
        return None
