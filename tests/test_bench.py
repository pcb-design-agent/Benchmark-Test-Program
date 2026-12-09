import unittest
from pathlib import Path

from agent_bench.agents.stub import MINIMAL_SCHEMATIC
from agent_bench.branches import led_branch_problems
from agent_bench.catalog import all_tasks, get_task
from agent_bench.circuit import parse_farads, parse_ohms
from agent_bench.function import functional_problems
from agent_bench.kicad import Graph, _transform, load_kicad_netlist, load_schematic
from agent_bench.runner import _result, score_schematic


class ParseTests(unittest.TestCase):
    def test_resistance_and_capacitance(self):
        self.assertAlmostEqual(parse_ohms("1k"), 1000)
        self.assertAlmostEqual(parse_ohms("1kΩ"), 1000)
        self.assertAlmostEqual(parse_ohms("1M"), 1_000_000)
        self.assertAlmostEqual(parse_ohms("1k +3300ppm"), 1000)
        self.assertAlmostEqual(parse_ohms("2.5"), 2.5)
        self.assertAlmostEqual(parse_farads("1.5nF"), 1.5e-9)
        self.assertAlmostEqual(parse_farads("0.01uF"), 1e-8)
        self.assertAlmostEqual(parse_farads("4000µF"), 4e-3)
        self.assertAlmostEqual(parse_farads("1uF"), 1e-6)
        self.assertAlmostEqual(parse_farads("C_22U_25V_0805"), 2.2e-5)
        self.assertAlmostEqual(parse_farads("C_100N_50V_X8L_0402"), 1e-7)
        self.assertAlmostEqual(parse_farads("C_1N2_50V_0402"), 1.2e-9)
        self.assertAlmostEqual(parse_ohms("R_4K7_0603"), 4700)


class ScoreTests(unittest.TestCase):
    def test_every_reference_matches_itself(self):
        for task in all_tasks():
            self.assertTrue(task.reference.is_file(), task.id)
            result = score_schematic(task, task.reference)
            self.assertIsNone(result.error, task.id)
            self.assertAlmostEqual(result.max_points, 100, places=2, msg=task.id)
            self.assertGreaterEqual(result.earned, 99.9, task.id)

    def test_voltage_divider_is_fully_connected(self):
        graph = load_schematic(get_task("voltage_divider").reference)
        self.assertEqual(graph.connection_ratio, 1)
        self.assertCountEqual(
            graph.part_details,
            [("R1", "resistor", "1000"), ("R2", "resistor", "1000"), ("V1", "source", "5")],
        )
        joined = [net for net in graph.nets if net[0] == (("resistor", "1000", "*"), ("resistor", "1000", "*"))]
        self.assertEqual(len(joined), 1)

    def test_stub_schematic_fails_divider(self):
        path = Path(__file__).resolve().parents[1] / "results" / "stub.kicad_sch"
        path.write_text(MINIMAL_SCHEMATIC, encoding="utf-8")
        result = score_schematic(get_task("voltage_divider"), path)
        self.assertLess(result.earned, 40)
        self.assertIsNone(result.error)

    def test_invalid_file_scores_zero(self):
        path = Path(__file__).resolve().parents[1] / "results" / "not-a-schematic.txt"
        path.write_text("hello", encoding="utf-8")
        result = score_schematic(get_task("simple_led"), path)
        self.assertEqual(result.earned, 0)
        self.assertIsNotNone(result.error)

    def test_external_rail_passes_divider_function_without_hiding_a_low_reference_score(self):
        graph = Graph([], [], endpoints=[
            {"ref": "R1", "kind": "resistor", "norm": "1000", "role": "*", "number": "1", "net": "+5V"},
            {"ref": "R1", "kind": "resistor", "norm": "1000", "role": "*", "number": "2", "net": "MID"},
            {"ref": "R2", "kind": "resistor", "norm": "1000", "role": "*", "number": "1", "net": "MID"},
            {"ref": "R2", "kind": "resistor", "norm": "1000", "role": "*", "number": "2", "net": "GND"},
        ])
        self.assertEqual(functional_problems("voltage_divider", graph), [])
        adjusted = _result(get_task("voltage_divider"), 55, 100, None, [], 0, "", [])
        self.assertFalse(adjusted.passed)
        self.assertEqual(adjusted.review_adjustment, "functional_accept")
        self.assertTrue(adjusted.final_passed)
        self.assertEqual(adjusted.to_dict()["raw_score"], 55)
        self.assertTrue(adjusted.to_dict()["final_passed"])

    def test_pin_transform_matches_kicad_for_rotation_and_mirror(self):
        origin = (50, 50)
        local = {"C": (2.54, 5.08), "B": (-5.08, 0), "E": (2.54, -5.08)}
        expected = {
            (0, ""): {"C": (52.54, 44.92), "E": (52.54, 55.08), "B": (44.92, 50)},
            (90, ""): {"C": (44.92, 47.46), "E": (55.08, 47.46), "B": (50, 55.08)},
            (180, ""): {"E": (47.46, 44.92), "C": (47.46, 55.08), "B": (55.08, 50)},
            (270, ""): {"E": (44.92, 52.54), "B": (50, 44.92), "C": (55.08, 52.54)},
            (0, "x"): {"B": (44.92, 50), "E": (52.54, 44.92), "C": (52.54, 55.08)},
            (0, "y"): {"C": (47.46, 44.92), "E": (47.46, 55.08), "B": (55.08, 50)},
            (90, "x"): {"C": (44.92, 52.54), "B": (50, 44.92), "E": (55.08, 52.54)},
        }
        for (rotation, mirror), places in expected.items():
            for role, (x, y) in local.items():
                got = _transform(x, y, *origin, rotation, mirror)
                self.assertEqual(tuple(round(value, 2) for value in got), places[role])
        # LED pins are horizontal. At 90 degrees the cathode moves down, not onto the anode.
        cathode = _transform(-3.81, 0, *origin, 90, "")
        anode = _transform(3.81, 0, *origin, 90, "")
        self.assertEqual(tuple(round(value, 2) for value in cathode), (50, 53.81))
        self.assertEqual(tuple(round(value, 2) for value in anode), (50, 46.19))

    def test_series_string_resistor_bypass_and_reversed_led_name_the_pin(self):
        string = [
            _resistor("R4", "VCC", "A1", 470),
            _led("D1", "A1", "L1"),
            _led("D2", "L1", "L2"),
            _led("D3", "L2", "K1"),
            _supply("J1", "VCC"),
        ]
        self.assertEqual(led_branch_problems(string), [])
        missing = [_led("D1", "VCC", "GND"), _supply("J1", "VCC")]
        self.assertIn("D1 pin 2 (A)", led_branch_problems(missing)[0])
        bypass = [
            _resistor("R4", "VIN", "OTHER", 470),
            _led("D1", "VIN", "GND"),
            _supply("J1", "VIN"),
        ]
        text = led_branch_problems(bypass)[0]
        self.assertIn("D1 pin 2 (A)", text)
        self.assertIn("R4", text)
        reversed_led = [
            _resistor("R1", "VCC", "K1", 330),
            _led("D1", "GND", "K1"),
            _supply("BT1", "VCC"),
        ]
        self.assertIn("D1 pin 1 (K)", led_branch_problems(reversed_led)[0])

    def test_agent_led_schematic_matches_the_kicad_netlist_on_c_and_e(self):
        root = Path(__file__).resolve().parents[2]
        schematic = root / "agent_bench" / "results" / "rerun-20261201" / "work" / "led_array" / "design.kicad_sch"
        netlist = root / "tmp" / "led-array-benchmark-netlist.xml"
        if not schematic.is_file() or not netlist.is_file():
            self.skipTest("saved LED schematic or KiCad netlist is not in this workspace")
        drawn = load_schematic(schematic)
        exported = load_kicad_netlist(netlist)
        refs = {f"Q{index}" for index in (1, 2, 3)} | {f"D{index}" for index in range(1, 10)}
        self.assertEqual(_groups(drawn, refs), _groups(exported, refs))
        emitters = [item for item in drawn.endpoints if item["ref"].startswith("Q") and item["role"] == "E"]
        self.assertEqual({item["net"] for item in emitters}, {"GND"})
        problems = functional_problems("led_array", drawn)
        self.assertEqual(problems, [], problems)

    def test_exit_reason_line_is_kept_apart_from_the_summary(self):
        import tempfile

        from agent_bench.runner import _exit_from_note

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            note = folder / "agent_note.txt"
            note.write_text("exit_reason: output_token_limit\n\ndesign_invalid is only history\n", encoding="utf-8")
            self.assertEqual(_exit_from_note(folder, ""), "output_token_limit")
            note.write_text("write_schematic: U2: only single-unit symbols are supported\n", encoding="utf-8")
            self.assertEqual(_exit_from_note(folder, ""), "unsupported_symbol")

    def test_led_array_accepts_unconnected_base_resistor_input(self):
        parts = [
            _resistor("R4", "VCC", "A1", 470),
            _led("D1", "A1", "L1"),
            _led("D2", "L1", "L2"),
            _led("D3", "L2", "C1"),
            {"ref": "Q1", "kind": "Q", "pins": [
                {"number": "1", "function": "C", "net": "C1"},
                {"number": "2", "function": "B", "net": "B1"},
                {"number": "3", "function": "E", "net": "GND"},
            ]},
            {"ref": "R1", "kind": "R", "ohms": 10000.0, "pins": [
                {"number": "1", "function": "*", "net": "B1"},
            ]},
            _supply("BT1", "VCC"),
        ]
        self.assertEqual(led_branch_problems(parts, driver=True), [])
        # Removing R1 must still fail!
        self.assertTrue(led_branch_problems([p for p in parts if p["ref"] != "R1"], driver=True))

    def test_functional_verifiers_reject_stubs_on_medium_and_hard_tasks(self):
        from agent_bench.function import functional_rubric

        empty = Graph([], [], endpoints=[])
        for tid in ("motor_speed", "dual_lm317", "open_psu", "usb_c_pd"):
            probs = functional_problems(tid, empty)
            self.assertIsNotNone(probs, tid)
            self.assertGreater(len(probs), 0, tid)
        for tid in ("dual_lm317", "open_psu", "usb_c_pd"):
            rub = functional_rubric(tid, empty)
            self.assertIsNotNone(rub, tid)
            self.assertLess(rub["score"], 30.0, tid)


def _led(ref, anode, cathode):
    return {"ref": ref, "kind": "LED", "pins": [
        {"number": "2", "function": "A", "net": anode},
        {"number": "1", "function": "K", "net": cathode},
    ]}


def _resistor(ref, left, right, ohms):
    return {"ref": ref, "kind": "R", "ohms": ohms, "pins": [
        {"number": "1", "function": "*", "net": left},
        {"number": "2", "function": "*", "net": right},
    ]}


def _supply(ref, net):
    return {"ref": ref, "kind": "source", "pins": [{"number": "1", "function": "+", "net": net}]}


def _groups(graph, refs):
    grouped = {}
    for item in graph.endpoints:
        if item["ref"] in refs:
            grouped.setdefault(item["net"], set()).add((item["ref"], item["role"]))
    return {frozenset(pins) for pins in grouped.values()}


if __name__ == "__main__":
    unittest.main()
