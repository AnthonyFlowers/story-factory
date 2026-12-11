from __future__ import annotations

from .. import harnesses, orchestrator


def run(args):
    orchestrator.from_words(args.words, args.harness)
    return 0


def register(subparsers):
    p = subparsers.add_parser(
        "run", help="run a job end to end with an agent CLI: an idea, or one of the actions below",
        description="WORDS is a story idea, or: bug TEXT | spike TEXT | epic IDEA_OR_KEY | refine KEY | next | "
                    "approve ID | rework ID NOTE | resume ID | children EPIC_ID")
    p.add_argument("words", nargs="+", metavar="WORDS")
    p.add_argument("--harness", choices=harnesses.names(),
                   help="agent CLI for every role in this run (default: the job's, else agents.harness)")
    p.set_defaults(func=run)
