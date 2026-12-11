from __future__ import annotations

import json
import os

from .. import claims, jobs


def escalate(job_id: str, why: str) -> None:
    jp = jobs.job_dir(job_id)
    text = "NEEDS-HUMAN\nFLAGS: none\n\n## Why\n%s\n\n## For the human\n1. %s\n" % (why, why)
    jobs.atomic_write(os.path.join(jp, "decision.md"), text)
    reason = "escalated: " + " ".join(why.split())[:120]
    jobs.update_job(job_id, stage="needs-human", decision="NEEDS-HUMAN",
                    sets=["gate_reasons=" + json.dumps([reason])])
    claims.release(job_id)


def run(args):
    escalate(args.id, args.why)
    print("needs-human")
    return 0


def register(subparsers):
    p = subparsers.add_parser("escalate", help="write a NEEDS-HUMAN decision.md and set the job stage")
    p.add_argument("id")
    p.add_argument("--why", required=True)
    p.set_defaults(func=run)
