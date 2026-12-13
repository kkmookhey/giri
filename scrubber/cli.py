"""Only the synthetic M0 benchmark is exposed. There is no raw-evidence command."""

import argparse
import platform
import sys
from pathlib import Path

from testpack import DEVELOPMENT, offline
from testpack.generator import generate
from testpack.harness import evaluate
from testpack.harness.report import summary, write
from testpack.pack import digest, load

from .baseline import PassThrough


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("invalid arguments")


def main(argv=None):
    offline.install()
    parser = Parser(
        prog="scrub", description="Giri M0 · synthetic benchmark only", allow_abbrev=False
    )
    sub = parser.add_subparsers(required=True, dest="command")
    demo = sub.add_parser("demo", help="compare two intentionally failing strategies")
    demo.add_argument("--seed", type=int, default=DEVELOPMENT)
    gen = sub.add_parser("generate", help="write a new seeded synthetic pack")
    gen.add_argument("--pack", type=Path, required=True)
    gen.add_argument("--seed", type=int, required=True)
    ev = sub.add_parser("eval", help="evaluate the pass-through negative control")
    ev.add_argument("--pack", type=Path, required=True)
    ev.add_argument("--report", type=Path, required=True)
    try:
        args = parser.parse_args(argv)
        if args.command == "demo":
            from testpack.demo import demonstrate

            demonstrate(args.seed)
            return 0
        if args.command == "generate":
            generate(args.pack, args.seed)
            print(f"Generated synthetic pack | seed {args.seed}")
            return 0
        pack = load(args.pack)
        report = evaluate(pack, PassThrough)
        report["candidate"] = "pass-through"
        report["versions"] = {"scrubber": "0.0.1", "python": platform.python_version(), "pack": 1}
        report["pack_sha256"] = digest((args.pack / "pack.json").read_bytes())
        write(report, args.report)
        print(summary(report))
        return 0 if report["passed"] else 3
    except FileExistsError:
        print("Error | choose a new output directory", file=sys.stderr)
    except Exception as err:
        print("Error | operation failed | " + type(err).__name__, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
