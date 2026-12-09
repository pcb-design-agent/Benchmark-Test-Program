# PCB Schematic Benchmark — Overall Comparison Report

This report compares three evaluation subjects across the 14-task KiCad schematic benchmark (`agent_bench`):

1. **Gold Reference (`gold`)** — The benchmark's own ground-truth reference schematics (`tasks/<id>/reference.*`), serving as the reference upper bound and evaluator sanity check.
2. **Codex Baseline (`codex`)** — General-purpose coding agent baseline running directly against KiCad files without domain-specific PCB verification tools.
3. **PCB Agent (`agent`)** — Our domain-specialized PCB design agent (`cs498_project_pcb`) equipped with KiCad symbol lookup, structured schematic synthesis, deterministic ERC + RAG physical-operability verification, and built-in behavioral `ngspice` simulation.

All three subjects are evaluated under **two complementary modes**, stored in the six result directories inside `agent_bench/results/`:

| Directory | Subject | Evaluation Mode | Description |
|---|---|---|---|
| `gold-reference/` | Gold | Reference Matching | Strict component & net isomorphism score (`score_against`, pass >= 70) |
| `gold-functional/` | Gold | Functional & Engineering | Functional topology/operability checks + 0–100 Hard engineering rubric |
| `codex-reference/` | Codex Baseline | Reference Matching | Strict component & net isomorphism score (`score_against`, pass >= 70) |
| `codex-functional/` | Codex Baseline | Functional & Engineering | Functional topology/operability checks + 0–100 Hard engineering rubric |
| `agent-reference/` | PCB Agent | Reference Matching | Strict component & net isomorphism score (`score_against`, pass >= 70) |
| `agent-functional/` | PCB Agent | Functional & Engineering | Functional topology/operability checks + 0–100 Hard engineering rubric |

---

## 1. Executive Summary

| Metric | Gold (`gold`) | Codex Baseline (`codex`) | PCB Agent (`agent`) | Agent vs. Codex |
|---|---:|---:|---:|---:|
| **Reference Pass Rate (>= 70)** | **14 / 14 (100.0%)** | 6 / 14 (42.9%) | **9 / 14 (64.3%)** | **+3 tasks (+21.4 pp)** |
| **Reference Mean Score** | **100.00 / 100** | 59.12 / 100 | **67.42 / 100** | **+8.30 pts** |
| **Functional Final Pass Rate** | **14 / 14 (100.0%)** | 12 / 14 (85.7%) | **14 / 14 (100.0%)** | **+2 tasks (+14.3 pp)** |
| **Composite Engineering Mean** | **100.00 / 100** | 75.62 / 100 | **85.88 / 100** | **+10.26 pts** |
| **Open-Ended Hard Functional Avg (3 tasks)** | 75.00 / 100* | 90.67 / 100 | **100.00 / 100** | **+9.33 pts** |

> *Note on Gold's Open-Ended Hard Functional Avg (75.00/100):* Gold passes 14/14 in `final_passed` via 100% reference match. Its lower standalone rubric score on two legacy `.sch` tasks reflects real prompt-vs-reference discrepancies in the benchmark dataset itself (detailed in Section 4).

### Key Takeaways
- **100% Functional Completion:** PCB Agent achieves **14/14 (100%)** final pass rate versus **12/14 (85.7%)** for Codex Baseline. Codex fails `buzzer_alarm` (wrong network connectivity) and `bridge_rectifier` (shorted/miswired bridge topology, 34.4/100), whereas PCB Agent scores **73.0** and **100.0** respectively.
- **Stronger Strict Reference Alignment:** Even under strict exact-isomorphism scoring (zero functional overrides), PCB Agent beats Codex by **+8.30 points** overall (**67.42** vs. **59.12**) and passes **9/14** tasks directly versus Codex's **6/14**.
- **Perfect 100/100 Engineering Rubric Across All Three Open-Ended Hard Tasks:** PCB Agent reaches **100.0/100** on `dual_lm317`, `open_psu`, and `usb_c_pd`, including **live `ngspice` closed-loop verification** on both `dual_lm317` and `open_psu` (where the agent caught and self-repaired reversed rectifier diodes `D3`/`D4` and verified regulated 9.99 V output at 3.33 V setpoint with 3× gain).

---

## 2. Breakdown by Difficulty Level

| Difficulty (Task Count) | Metric | Gold | Codex Baseline | PCB Agent | Agent vs. Codex |
|---|---|---:|---:|---:|---:|
| **Easy (4 tasks)** | Reference Mean | 100.00 | 79.75 | **89.50** | **+9.75** |
| | Reference Passed | 4 / 4 | 2 / 4 | **4 / 4** | **+2** |
| | Functional Final Passed | 4 / 4 | 3 / 4 | **4 / 4** | **+1** |
| **Medium (6 tasks)** | Reference Mean | 100.00 | 62.82 | **75.59** | **+12.77** |
| | Reference Passed | 6 / 6 | 3 / 6 | **4 / 6** | **+1** |
| | Functional Final Passed | 6 / 6 | 5 / 6 | **6 / 6** | **+1** |
| **Hard (4 tasks)** | Reference Mean | 100.00 | 32.94 | **33.08** | **+0.14** |
| | Reference Passed | 4 / 4 | 1 / 4 | **1 / 4** | 0 |
| | Functional Final Passed | 4 / 4 | 4 / 4 | **4 / 4** | 0 |
| | Open-Ended Functional Avg (3 tasks) | 75.00 | 90.67 | **100.00** | **+9.33** |

---

## 3. Complete Per-Task Results (All 14 Tasks)

Legend: **Ref** = strict reference-matching score (`0–100`, pass >= 70); **Func** = quantitative engineering rubric (`0–100`) on open-ended Hard tasks, or `Pass (FA)` when accepted via deterministic functional verifier; **SPICE** = live `ngspice` simulation status recorded by PCB Agent.

| # | Task ID | Level | Gold Ref | Codex Ref | Codex Final | Agent Ref | Agent Func Rubric | Agent Final | Agent SPICE | Agent Time |
|---:|---|---|---:|---:|---|---:|---:|---|---|---:|
| 1 | `voltage_divider` | Easy | 100.0 | 55.0 | Pass (FA) | **85.0** | — | **Pass** | `pass` | 18.3 s |
| 2 | `low_pass_filter` | Easy | 100.0 | 100.0 | Pass | **100.0** | — | **Pass** | `pass` | 22.0 s |
| 3 | `simple_led` | Easy | 100.0 | 100.0 | Pass | **100.0** | — | **Pass** | `not_run` | 17.4 s |
| 4 | `buzzer_alarm` | Easy | 100.0 | 64.0 | **Fail** | **73.0** | — | **Pass** | `not_run` | 17.6 s |
| 5 | `led_blink_555` | Medium | 100.0 | 87.1 | Pass | **87.1** | — | **Pass** | `not_run` | 20.4 s |
| 6 | `bridge_rectifier` | Medium | 100.0 | 34.4 | **Fail** | **100.0** | — | **Pass** | `pass` | 31.5 s |
| 7 | `voltage_regulator` | Medium | 100.0 | 70.0 | Pass | **77.5** | — | **Pass** | `not_run` | 26.2 s |
| 8 | `led_array` | Medium | 100.0 | 55.0 | Pass (FA) | **55.0** | — | **Pass (FA)** | `not_run` | 25.5 s |
| 9 | `metronome` | Medium | 100.0 | 80.0 | Pass | **80.0** | — | **Pass** | `not_run` | 22.8 s |
| 10 | `motor_speed` | Medium | 100.0 | 50.4 | Pass (FA) | **53.9** | — | **Pass (FA)** | `not_run` | 34.0 s |
| 11 | `dual_lm317` | Hard | 100.0 | 7.3 | Pass (FA, 82.0) | **11.4** | **100.0** | **Pass (FA)** | `pass` | 51.2 s |
| 12 | `open_psu` | Hard | 100.0 | 15.5 | Pass (FA, 90.0) | **12.3** | **100.0** | **Pass (FA)** | `pass` | 329.0 s |
| 13 | `usb_c_pd` | Hard | 100.0 | 18.1 | Pass (FA, 100.0) | **17.9** | **100.0** | **Pass (FA)** | `not_run` | 132.4 s |
| 14 | `eurorack_vco` | Hard | 100.0 | 90.8 | Pass | **90.8** | — | **Pass** | `not_run` | 150.8 s |
| | **Overall Mean** | **14 tasks** | **100.00** | **59.12** | **12 / 14 (75.62 eff)** | **67.42** | **100.00 avg (3)** | **14 / 14 (85.88 eff)** | **5 simulated** | **63.5 s avg** |

---

## 4. Why Reference Mean (67.42) and Functional Composite Mean (85.88) Diverge

Understanding the gap between `*-reference` and `*-functional` is essential when interpreting PCB design benchmarks:

1. **Exact Net Isomorphism Is All-or-Nothing (45 / 100 points):**
   In `score_against()`, each net is scored by exact multiset equality of `(kind, normalized_value, pin_role)` tuples. On an open-ended circuit, choosing one equally valid resistor value (e.g., `240 Ω` instead of `150 Ω` on an LM317 feedback loop) or adding a decoupling capacitor yields **0.0 / 45** on net matching. Both Codex and PCB Agent score **0.0 / 45** on net matching across `dual_lm317`, `open_psu`, and `usb_c_pd`, capping their maximum possible reference score at 55 even before component recall is counted.
2. **One-to-Many Open-Ended Specifications vs. Fixed BOM Specifications:**
   - `eurorack_vco` (Hard) specifies an explicit BOM and topology in the prompt — both Codex and PCB Agent score **90.8 / 100** on strict reference matching.
   - By contrast, `dual_lm317`, `open_psu`, and `usb_c_pd` provide ~120-character high-level specifications while their reference schematics are full third-party open-source boards with **45, 85, and 109 electrical components** respectively (including panel meters `VOLTMETER`/`AMMETER`, auxiliary `7812` rails, 10× parallel `4.7 Ω` power resistors, and vendor-specific part numbers).
3. **Prompt-vs-Reference Mismatches Found in Gold Audit:**
   Running the functional checker on `gold-functional` highlights two dataset-level inconsistencies in the legacy reference schematics:
   - `open_psu` prompt requests `MAX874` and `TL081`, whereas the reference schematic actually contains `ADR02ARZ` and `MC34071` (so any agent faithfully following the prompt cannot match those reference ICs).
   - `dual_lm317` reference uses legacy `.sch` symbols without standard KiCad 9 `VO`/`ADJ` naming and includes unrequested meter subcircuits.
4. **Functional Verification Evaluates True Electrical Correctness:**
   The 0–100 functional rubric (`agent_bench/function.py`) verifies:
   - **Submodule Completeness (40 pts):** Presence of every required functional block.
   - **Topology & Parameter Math (35 pts):** Cascaded LM317 feedback/current-limit math, `SIC477` buck feedback voltage back-calculation (\(V_{\text{out}} = 0.6(1 + R_{\text{top}}/R_{\text{bot}}) \approx 5.0\,\text{V}\)), I2C pull-up sizing, op-amp loop closure and compensation, and protection diodes.
   - **Physical Operability & Live Verification (25 pts):** Pin connectivity, zero shorts/reversals, clean ERC, and live `ngspice` convergence & measurement verification where core analog stages are modeled (`dual_lm317` and `open_psu`).

---

## 5. Key Technical Improvements Enabling PCB Agent's Results

1. **Deterministic Physical-Operability Checks (`app/verification/operability.py`):**
   Catches failure modes invisible to standard KiCad ERC, including shorted sources/BJTs/MOSFETs/regulators/op-amps, reverse-biased LEDs and polarized capacitors, shorted bridge-rectifier ground loops, swapped buck converter feedback dividers (`SIC477`/`LM317`), missing switching inductors/bootstrap caps, and floating op-amp inputs.
2. **Expanded Behavioral SPICE Library (`app/tools/spice_models.py`):**
   Built-in SPICE models covering passives, potentiometers (midpoint split), fuses, switches, 4-pin bridge rectifiers, LEDs/Zeners/Schottky/silicon diodes, NPN/PNP BJTs (auto-detected from symbol metadata and part numbers), NMOS/PMOS MOSFETs, linear regulators (`LM317`, `78xx`/`79xx`, `1117`), precision voltage references (`MAX874`, `ADR02`, `TL431`), single-unit op-amps (`TL081`/`LM741`), and 555 timers.
3. **KiCad 9 Non-Numeric `Sim.Pins` Fix (`app/tools/pcb_agent_tools.py`):**
   Resolved a KiCad 9 SPICE netlist export failure where generic `Device:Q_NPN`/`Device:Q_PNP` symbols (pin numbers `B`/`C`/`E`) exported as unconnected `NC-Q1-0` nodes under legacy `Spice_Node_Sequence`. Emitting modern `Sim.Device=SPICE` + `Sim.Params=model=<M>` + `Sim.Pins=C=1 B=2 E=3` unlocked live `ngspice` simulation for `open_psu`.
4. **Fair Benchmark Parser Fixes (`agent_bench/kicad.py` & `agent_bench/circuit.py`):**
   Fixed uppercase/lowercase kind-matching bugs (`LM317`, `PNP`, `ZENER`, `L293`), normalized BOM-style capacitor/resistor values (`C_22U_25V_0805` -> `22 µF`, `C_100N_50V_X8L_0402` -> `100 nF`), and excluded pure mechanical/test-point items (`HOLE`, `TP_*`) from electrical scoring — applied uniformly to Gold, Codex, and PCB Agent.
5. **Verification Coverage:**
   - `cs498_project_pcb` unit test suite: **119 / 119 passing**
   - `agent_bench` unit test suite: **12 / 12 passing**
