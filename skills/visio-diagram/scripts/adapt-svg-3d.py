from __future__ import annotations

import argparse
import json
from pathlib import Path

from visio_core.common import load_json
from visio_core.svg import adapt_native_3d_svg, read_final_native_3d_state


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--svg", required=True)
    parser.add_argument("--state", required=True)
    parser.add_argument("--audit", required=True)
    args = parser.parse_args()
    state_path = Path(args.state)
    state = read_final_native_3d_state(load_json(state_path))
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    result = adapt_native_3d_svg(
        Path(args.svg),
        state,
        Path(args.audit),
    )
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "pass" else 2


if __name__ == "__main__":
    raise SystemExit(main())
