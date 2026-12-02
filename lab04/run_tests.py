"""Run every case in tests/complaints.md with and without the skill (Step 5).

Usage:  python run_tests.py            # runs both modes, writes evidence/runs.jsonl
        python run_tests.py --batch 4  # pause between batches (free-tier rate limits)

tests/complaints.md format: one case per '## <id>: <label>' heading, complaint text below.
Then fill evidence/before_after.md by hand (OK? + note); the raw replies are in runs.jsonl.
"""
import json
import sys
import time
from pathlib import Path

import workflow

BATCH = int(sys.argv[sys.argv.index("--batch") + 1]) if "--batch" in sys.argv else 4


def load_cases(path=None):
    return workflow.Complaints.load_cases(path)


def main():
    Path("evidence").mkdir(exist_ok=True)
    out = Path("evidence/runs.jsonl").open("w", encoding="utf-8")
    for i, c in enumerate(load_cases(), 1):
        for use_skill in (False, True):
            workflow.USE_SKILL = use_skill
            try:
                r = workflow.run(c["complaint"])
            except Exception as e:                    # e.g. HTTP 429: wait, or switch LLM_MODEL
                r = {"error": str(e)}
            out.write(json.dumps({"case": c["case"], "skill": use_skill, **r}) + "\n")
            out.flush()
            print(f"{c['case'][:40]:40} skill={use_skill} -> {r.get('category')}/{r.get('verdict', r.get('error'))}")
        if i % BATCH == 0:
            time.sleep(60)


if __name__ == "__main__":
    main()
