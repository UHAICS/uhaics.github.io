"""CLI: python -m aggregator run [--config config.toml] [--out docs/data] [--no-llm]"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from ._compat import tomllib
from pathlib import Path

from .pipeline import run

ROOT = Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="aggregator")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="fetch, classify and write the site data")
    r.add_argument("--config", default=str(ROOT / "config.toml"))
    r.add_argument("--out", default=str(ROOT / "docs" / "data"))
    r.add_argument("--no-llm", action="store_true", help="rule-based classification only")
    r.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = tomllib.loads(Path(args.config).read_text())
    status = run(config, ROOT, Path(args.out), use_llm=not args.no_llm)
    print(json.dumps(status, indent=1))
    unhealthy = [n for n, s in status["sources"].items() if not s.get("ok") or s.get("warning")]
    if unhealthy:
        print(f"UNHEALTHY SOURCES: {', '.join(unhealthy)}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
