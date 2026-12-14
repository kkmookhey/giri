"""Synthetic evidence only. The CLI never prints file names, data or exception messages."""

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
        prog="scrub", description="Giri M4 · synthetic benchmark only", allow_abbrev=False
    )
    sub = parser.add_subparsers(required=True, dest="command")
    run = sub.add_parser("run", help="process synthetic documents, spreadsheets and images")
    run.add_argument("--milestone", choices=("m2", "m3", "m4"), default="m4")
    run.add_argument("--engagement", required=True)
    run.add_argument("--config", type=Path, required=True)
    run.add_argument("--in", dest="source", type=Path, required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--key-file", type=Path, required=True)
    demo = sub.add_parser("demo", help="compare two intentionally failing strategies")
    demo.add_argument("--seed", type=int, default=DEVELOPMENT)
    gen = sub.add_parser("generate", help="write a new seeded synthetic pack")
    gen.add_argument("--pack", type=Path, required=True)
    gen.add_argument("--seed", type=int, required=True)
    ev = sub.add_parser("eval", help="evaluate M4, M3, M2, M1 or the M0 negative control")
    ev.add_argument("--milestone", choices=("m0", "m1", "m2", "m3", "m4"), default="m0")
    ev.add_argument("--pack", type=Path, required=True)
    ev.add_argument("--report", type=Path, required=True)
    try:
        args = parser.parse_args(argv)
        if args.command == "run":
            from .pipeline import run_command

            return run_command(args)
        if args.command == "demo":
            from testpack.demo import demonstrate

            demonstrate(args.seed)
            return 0
        if args.command == "generate":
            generate(args.pack, args.seed)
            print(f"Generated synthetic pack | seed {args.seed}")
            return 0
        pack = load(args.pack)
        if args.milestone in {"m2", "m3", "m4"}:
            from testpack.harness.structured import evaluate_batch

            report = evaluate_batch(pack, args.milestone)
        elif args.milestone == "m1":
            from testpack.harness.text import evaluate_text

            report = evaluate_text(pack)
        else:
            report = evaluate(pack, PassThrough)
            report["candidate"] = "pass-through"
            report["versions"] = {
                "scrubber": "0.0.1",
                "python": platform.python_version(),
                "pack": 1,
            }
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
