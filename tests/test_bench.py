import unittest
from pathlib import Path

from agent_bench.agents.stub import MINIMAL_SCHEMATIC
from agent_bench.catalog import all_tasks, get_task
from agent_bench.circuit import parse_farads, parse_ohms
from agent_bench.kicad import load_schematic
from agent_bench.runner import score_schematic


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


if __name__ == "__main__":
    unittest.main()
