"""故意交一张只有一只电阻的原理图，用来看评测会不会放水。"""

from __future__ import annotations

import argparse
from pathlib import Path

MINIMAL_SCHEMATIC = """\
(kicad_sch
  (version 20231120)
  (generator agent_bench_stub)
  (lib_symbols
    (symbol "Device:R"
      (symbol "R_1_1"
        (pin passive line
          (at 0 3.81 270)
          (length 1.27)
          (name "~"
            (effects (font (size 1.27 1.27)))
          )
          (number "1"
            (effects (font (size 1.27 1.27)))
          )
        )
        (pin passive line
          (at 0 -3.81 90)
          (length 1.27)
          (name "~"
            (effects (font (size 1.27 1.27)))
          )
          (number "2"
            (effects (font (size 1.27 1.27)))
          )
        )
      )
    )
  )
  (symbol
    (lib_id "Device:R")
    (at 100 100 0)
    (unit 1)
    (property "Reference" "R1"
      (at 100 98 0)
      (effects (font (size 1.27 1.27)))
    )
    (property "Value" "10k"
      (at 100 102 0)
      (effects (font (size 1.27 1.27)))
    )
  )
)
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    Path(args.out).write_text(MINIMAL_SCHEMATIC, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
