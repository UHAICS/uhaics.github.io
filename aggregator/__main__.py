"""CLI: python -m aggregator run [--config config.toml] [--out docs/data] [--no-llm]
     python -m aggregator digest [--send]   (this week's digest from docs/data/events.json)"""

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
    g = sub.add_parser("digest", help="print this week's digest, or send it with --send")
    g.add_argument("--data", default=str(ROOT / "docs" / "data" / "events.json"))
    g.add_argument("--send", action="store_true", help="send to the channels configured in the environment")
    g.add_argument("--format", choices=["text", "html", "slack", "teams"], default="text")
    args = p.parse_args(argv)
    if args.cmd == "digest":
        return _digest(args)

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


def _digest(args) -> int:
    from datetime import datetime

    from . import digest
    from .model import TZ, Event

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    data = json.loads(Path(args.data).read_text())
    d = digest.build([Event.from_dict(e) for e in data["events"]], datetime.now(TZ), data.get("site_url", ""))
    if not args.send:
        render = {"text": digest.to_text, "html": digest.to_html,
                  "slack": lambda d: json.dumps(digest.to_slack(d), indent=1),
                  "teams": lambda d: json.dumps(digest.to_teams(d), indent=1)}[args.format]
        print(render(d))
        return 0
    if not d.count:
        print("no events this week; nothing sent")
        return 0
    sent = digest.send(d)
    print(f"sent {d.count} events to: {', '.join(sent) or 'nothing (no DIGEST_* channel configured)'}")
    return 0 if sent else 1


if __name__ == "__main__":
    sys.exit(main())
