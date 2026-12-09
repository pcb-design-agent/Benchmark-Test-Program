"""Current-path checks for LED strings.

A series resistor is in the branch, not merely on the same net as every LED.
470 ohm plus three series LEDs passes. A missing resistor, a wire around the
resistor, and a reversed LED each name the part and the pin.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class _Led:
    ref: str
    anode_net: str
    cathode_net: str
    anode_pin: str
    cathode_pin: str


@dataclass
class _Resistor:
    ref: str
    pins: list[tuple[str, str]]  # number, net
    ohms: float | None


@dataclass
class _Transistor:
    ref: str
    collector_net: str | None
    collector_pin: str
    emitter_net: str | None
    emitter_pin: str
    base_net: str | None
    base_pin: str


def led_branch_problems(parts: list[dict], *, driver: bool = False) -> list[str]:
    """Return one sentence per failed LED branch. Empty means the branches pass."""
    leds = [_led(part) for part in parts if part.get("kind") == "LED"]
    leds = [item for item in leds if item is not None]
    if not leds:
        return ["The schematic has no LED."]
    resistors = [_resistor(part) for part in parts if part.get("kind") == "R"]
    resistors = [item for item in resistors if item is not None]
    transistors = [_transistor(part) for part in parts if part.get("kind") == "Q"]
    transistors = [item for item in transistors if item is not None]
    problems = _polarity(leds)
    chains = _chains(leds)
    seen = {led.ref for chain in chains for led in chain}
    for led in leds:
        if led.ref not in seen:
            problems.append(f"{led.ref} pin {led.anode_pin} (A) is not in a series string")
    for index, chain in enumerate(chains, start=1):
        problems.extend(_resistor_on_chain(index, chain, resistors, parts))
    if driver and transistors:
        problems.extend(_driver_pins(chains, transistors, resistors, parts))
    return problems


def _led(part: dict) -> _Led | None:
    anode = _pin(part, "A")
    cathode = _pin(part, "K")
    if anode is None or cathode is None or not anode[1] or not cathode[1]:
        return None
    return _Led(part["ref"], anode[1], cathode[1], anode[0], cathode[0])


def _resistor(part: dict) -> _Resistor | None:
    pins = [(str(pin.get("number", "")), str(pin.get("net", ""))) for pin in part.get("pins") or [] if pin.get("net")]
    if len(pins) < 2:
        return None
    ohms = part.get("ohms")
    return _Resistor(part["ref"], pins[:2], float(ohms) if isinstance(ohms, (int, float)) else None)


def _transistor(part: dict) -> _Transistor | None:
    collector = _pin(part, "C")
    emitter = _pin(part, "E")
    base = _pin(part, "B")
    if collector is None and emitter is None and base is None:
        return None
    return _Transistor(
        part["ref"],
        collector[1] if collector else None,
        collector[0] if collector else "",
        emitter[1] if emitter else None,
        emitter[0] if emitter else "",
        base[1] if base else None,
        base[0] if base else "",
    )


def _pin(part: dict, function: str) -> tuple[str, str] | None:
    for pin in part.get("pins") or []:
        if str(pin.get("function", "")).upper() == function and pin.get("net"):
            return str(pin.get("number", function)), str(pin["net"])
    return None


def _polarity(leds: list[_Led]) -> list[str]:
    problems = []
    for index, left in enumerate(leds):
        for right in leds[index + 1 :]:
            same_anode = left.anode_net == right.anode_net
            same_cathode = left.cathode_net == right.cathode_net
            if same_anode and same_cathode:
                continue
            if same_cathode:
                problems.append(
                    f"{left.ref} pin {left.cathode_pin} (K) and {right.ref} pin {right.cathode_pin} (K) "
                    f"are both on {left.cathode_net}"
                )
            elif same_anode:
                problems.append(
                    f"{left.ref} pin {left.anode_pin} (A) and {right.ref} pin {right.anode_pin} (A) "
                    f"are both on {left.anode_net}"
                )
            elif left.anode_net == right.cathode_net and left.cathode_net == right.anode_net:
                problems.append(
                    f"{left.ref} pin {left.anode_pin} (A) meets {right.ref} pin {right.cathode_pin} (K) "
                    f"on {left.anode_net}, and the other ends are tied the other way"
                )
    return problems


def _chains(leds: list[_Led]) -> list[list[_Led]]:
    following: dict[str, _Led] = {}
    incoming: set[str] = set()
    by_ref = {led.ref: led for led in leds}
    for led in leds:
        nxt = [
            other for other in leds
            if other.ref != led.ref and other.anode_net == led.cathode_net and other.anode_net != other.cathode_net
        ]
        if len(nxt) == 1:
            following[led.ref] = nxt[0]
            incoming.add(nxt[0].ref)
    chains = []
    seen: set[str] = set()
    for start in leds:
        if start.ref in incoming or start.ref in seen:
            continue
        chain = []
        led: _Led | None = start
        while led is not None and led.ref not in seen:
            chain.append(led)
            seen.add(led.ref)
            led = following.get(led.ref)
        if chain:
            chains.append(chain)
    for ref, led in by_ref.items():
        if ref not in seen:
            chains.append([led])
    return chains


def _resistor_on_chain(index: int, chain: list[_Led], resistors: list[_Resistor], parts: list[dict]) -> list[str]:
    chain_nets = {led.anode_net for led in chain} | {led.cathode_net for led in chain}
    ends = {chain[0].anode_net, chain[-1].cathode_net}
    bypass = None
    for resistor in resistors:
        (n1, net1), (n2, net2) = resistor.pins
        touch = [(n1, net1)] if net1 in chain_nets else []
        if net2 in chain_nets:
            touch.append((n2, net2))
        if len(touch) != 1 or touch[0][1] not in ends:
            continue
        number, junction = touch[0]
        other = net2 if net1 == junction else net1
        if _junction_is_resistor_and_leds(junction, chain, parts):
            reversed_pin = _reversed_polarity(chain, junction, other, resistor, parts)
            return [reversed_pin] if reversed_pin else []
        led_pin = _led_pin_on(chain, junction)
        bypass = (
            f"{led_pin} is on {junction} together with {resistor.ref} pin {number}, "
            f"so LED string {index} bypasses {resistor.ref}"
        )
    if bypass:
        return [bypass]
    names = ", ".join(f"{led.ref} pin {led.anode_pin} (A)" for led in chain)
    return [f"{names} have no series resistor"]


def _junction_is_resistor_and_leds(net: str, chain: list[_Led], parts: list[dict]) -> bool:
    refs = {led.ref for led in chain}
    for part in parts:
        for pin in part.get("pins") or []:
            if pin.get("net") != net:
                continue
            if part.get("kind") == "LED" and part.get("ref") in refs:
                continue
            if part.get("kind") == "R":
                continue
            return False
    return True


def _led_pin_on(chain: list[_Led], net: str) -> str:
    for led in chain:
        if led.anode_net == net:
            return f"{led.ref} pin {led.anode_pin} (A)"
        if led.cathode_net == net:
            return f"{led.ref} pin {led.cathode_pin} (K)"
    return chain[0].ref


def _reversed_polarity(chain, junction, other_net, resistor, parts) -> str | None:
    """The anode faces the supply side of the series resistor, the cathode the return."""
    faces_anode = any(led.anode_net == junction for led in chain)
    other_ground = _is_ground(other_net)
    other_supply = not other_ground and _has_foreign(other_net, chain, parts)
    if faces_anode and other_supply:
        return None
    if not faces_anode and other_ground:
        return None
    if not faces_anode and other_supply:
        led = next(led for led in chain if led.cathode_net == junction)
        return (
            f"{led.ref} pin {led.cathode_pin} (K) faces {resistor.ref} on {junction}; "
            f"the anode should face the supply side of {resistor.ref}"
        )
    if faces_anode and other_ground:
        led = next(led for led in chain if led.anode_net == junction)
        return (
            f"{led.ref} pin {led.anode_pin} (A) faces {resistor.ref} toward {other_net}; "
            f"the cathode should face that return"
        )
    return None


def _has_foreign(net: str, chain: list[_Led], parts: list[dict]) -> bool:
    refs = {led.ref for led in chain}
    for part in parts:
        if part.get("kind") in {"LED", "R"} and (part.get("kind") != "LED" or part.get("ref") in refs):
            continue
        if any(pin.get("net") == net for pin in part.get("pins") or []):
            return True
    return False


def _is_ground(net: str) -> bool:
    name = net.lower()
    return name in {"0", "gnd", "vss", "agnd", "dgnd"} or name.endswith("gnd")


def _driver_pins(chains, transistors, resistors, parts) -> list[str]:
    del resistors
    problems = []
    end_nets = {chain[-1].cathode_net for chain in chains}
    used = {transistor.ref for transistor in transistors if transistor.collector_net in end_nets}
    free_chains = [chain for chain in chains if chain[-1].cathode_net not in {item.collector_net for item in transistors}]
    free_transistors = [item for item in transistors if item.ref not in used]
    for transistor, chain in zip(free_transistors, free_chains):
        end = chain[-1]
        number = next((index for index, item in enumerate(chains, start=1) if item is chain), 1)
        problems.append(
            f"{transistor.ref} pin {transistor.collector_pin} (C) should meet the cathode at the end of "
            f"LED string {number} ({end.ref} pin {end.cathode_pin} (K)); it is on {transistor.collector_net}"
        )
    # A base-input 10k resistor may have its input pin marked no_connect when the prompt
    # leaves the input net unspecified, so check all 10k resistors in `parts` with >=1 pin on base.
    base_resistors = [
        part for part in parts
        if part.get("kind") == "R"
        and isinstance(part.get("ohms"), (int, float))
        and abs(float(part["ohms"]) - 10000) < 1
    ]
    for transistor in transistors:
        if transistor.emitter_net and not _is_ground(transistor.emitter_net):
            problems.append(
                f"{transistor.ref} pin {transistor.emitter_pin} (E) should be on ground; it is on {transistor.emitter_net}"
            )
        if transistor.base_net is None:
            continue
        on_base = [
            part for part in base_resistors
            if any(pin.get("net") == transistor.base_net for pin in (part.get("pins") or []))
        ]
        if not on_base:
            problems.append(f"{transistor.ref} pin {transistor.base_pin} (B) has no 10k resistor")
    return problems
