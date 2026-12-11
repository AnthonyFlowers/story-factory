"""Test double for an agent CLI: `fake_agent.py WRITE_PATH PROMPT` writes the file a role would
write. FAKE_PLAN is JSON {file name: [outcome per call, the last one repeats]}: a review takes
PASS, CHANGES or PASS:pii; decision.md takes READY or NEEDS-HUMAN; NONE writes nothing."""
import json
import os
import re
import sys

write, prompt = sys.argv[1], sys.argv[2]
name = os.path.basename(write)
job_dir = re.findall(r"Job folder: (.+?)\. Repo root:", prompt)[-1]  # the role text quotes the phrase too
log = os.path.join(job_dir, ".fake-calls.log")
task = prompt.rsplit("Repo root:", 1)[1].split(". ", 1)[1]
with open(log, "a") as f:
    f.write("%s\t%s\n" % (name, task))
with open(log) as f:
    nth = sum(1 for line in f if line.split("\t")[0] == name) - 1
plan = json.loads(os.environ.get("FAKE_PLAN") or "{}").get(name) or []
outcome = plan[min(nth, len(plan) - 1)] if plan else None
if outcome == "NONE":
    sys.exit(0)
if name == "story.json":
    with open(os.path.join(job_dir, "job.json")) as f:
        job = json.load(f)
    fixtures = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "stories")
    with open(os.path.join(fixtures, job["type"] + ".json")) as f:
        story = json.load(f)
    story["id"] = job["id"]
    pulled = {os.path.splitext(x)[0] for x in os.listdir(os.path.join(job_dir, "context", "jira"))}
    story["sources"] = [s for s in story["sources"] if s["kind"] != "jira" or s["ref"] in pulled]
    text = json.dumps(story, indent=2)
elif name.startswith("review-"):
    verdict, _, flags = (outcome or "PASS").partition(":")
    text = "VERDICT: %s\nFLAGS: %s\n\n## Findings\n%s\n" % (verdict, flags or "none",
                                                           "1. fix it" if verdict == "CHANGES" else "None.")
elif name == "decision.md":
    text = "%s\nFLAGS: none\n\n## Why\nfake\n\n## For the human\n1. fake question\n" % (outcome or "READY")
else:
    text = outcome or ""
with open(write, "w") as f:
    f.write(text)
print("wrote %s" % write)
