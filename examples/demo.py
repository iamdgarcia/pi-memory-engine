#!/usr/bin/env python
"""pi-memory-engine offline demo: one full memory cycle in a scratch folder.

Runs the real CLI (python memory.py --root <temp scratch> ...) through the
whole loop a 24/7 agent would live:

    init -> capture (3 lessons with evidence) -> recall -> distill -> audit -> context

The demo never calls promote: distill only proposes drafts, and promotion
stays with a human or a PI gate. That gate is the point of this engine, so
the demo ends by showing exactly what is pending instead of promoting.

No network, no dependencies, stdlib only. The scratch folder under your
temp directory is kept so you can open the markdown files; delete it when
you are done (the path is printed at the end).
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MEMORY = REPO / "memory.py"

# three lessons a coding agent might learn; every one carries an evidence
# pointer, because claims without evidence are how agent memory rots
LESSONS = [
    {
        "text": "Long shell commands must always run under a subprocess timeout, or one hung process blocks the whole session.",
        "evidence": "ops/runlog-2026-12-01.md",
        "tags": "shell,timeout",
    },
    {
        "text": "Retry loops need a hard cap: an uncapped retry burned through a daily API budget in minutes.",
        "evidence": "ops/runlog-2026-12-02.md",
        "tags": "retries,budget",
    },
    {
        "text": "First run after a dependency upgrade is cold: warm the cache before measuring anything.",
        "evidence": "ops/runlog-2026-12-03.md",
        "tags": "cache,benchmarking",
    },
]

QUERY = "shell timeout"  # matches exactly one of the three lessons
BUDGET = 400


def main() -> None:
    scratch = Path(tempfile.mkdtemp(prefix="pi-memory-demo-"))

    def run(*args: str) -> str:
        cmd = [sys.executable, str(MEMORY), "--root", str(scratch), *args]
        print(f"\n$ python memory.py --root <temp scratch> {' '.join(args)}")
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", cwd=REPO)
        if r.returncode != 0:
            sys.stdout.write(r.stdout)
            sys.stderr.write(r.stderr)
            raise SystemExit(f"memory.py {' '.join(args)} failed: exit {r.returncode}")
        print(r.stdout.rstrip())
        return r.stdout

    print("Scratch root:", scratch)
    print("(every command below runs against this scratch, never against your repo)\n")

    print("=" * 20, "1. init: create the three stores plus drafts", "=" * 20)
    out = run("init")
    assert all(f"{d}" in out for d in ("semantic", "episodic", "procedural", "drafts"))

    print("\n" + "=" * 20, "2. capture: three lessons, each with evidence", "=" * 20)
    ids = []
    for lesson in LESSONS:
        out = run("capture", "--kind", "lesson",
                  "--text", lesson["text"],
                  "--evidence", lesson["evidence"],
                  "--tags", lesson["tags"])
        got = json.loads(out)
        assert got["id"], "capture returned no id"
        assert Path(got["file"]).is_file(), "capture did not write the episodic file"
        ids.append(got["id"])
    assert len(set(ids)) == 3, f"expected 3 distinct entries, got {set(ids)}"

    print("\n" + "=" * 20, "3. recall: query scores the matching lesson", "=" * 20)
    out = run("recall", QUERY)
    hits = [ln for ln in out.splitlines() if ln.startswith("[episodic]")]
    assert len(hits) == 1, f"expected exactly 1 hit for {QUERY!r}, got {len(hits)}"
    assert "timeout" in out, "the recalled entry is not the timeout lesson"

    print("\n" + "=" * 20, "4. distill: proposes one draft per lesson", "=" * 20)
    out = run("distill", "--days", "7")
    drafts = json.loads(out)
    assert len(drafts) == 3, f"expected 3 drafts, got {len(drafts)}"
    assert all(d["target"] == "procedural" for d in drafts), "lessons should propose rules"
    for d in drafts:
        p = Path(d["path"])
        assert p.is_file(), f"draft {d['id']} not found on disk"
        assert p.is_relative_to(scratch), "draft escaped the scratch root"
        assert "status: draft" in p.read_text(encoding="utf-8"), "draft is not pending"

    print("\n" + "=" * 20, "5. audit: the rot report sees the pending state", "=" * 20)
    out = run("audit")
    report = json.loads(out)
    # procedural == 1 is the init example rule: none of our lessons is in the
    # rule book, because nothing is promoted without the human/PI gate
    assert report["counts"] == {"semantic": 0, "episodic": 3, "procedural": 1}, \
        f"unexpected store counts: {report['counts']}"
    assert report["missing_evidence"] == [], "every lesson should carry evidence"
    print("\n>> audit reads: 3 lessons recorded, 3 drafts pending, rule book untouched.")

    print("\n" + "=" * 20, "6. context: the working-memory brief", "=" * 20)
    out = run("context", "--budget", str(BUDGET))
    assert out.startswith("# Working memory"), "brief has the wrong shape"
    assert "subprocess timeout" in out, "brief is missing the captured lesson"
    assert len(out.split()) <= int(BUDGET / 1.3), "brief blew the token budget"
    print(f"\n>> brief honors the budget: {len(out.split())} words <= {BUDGET} tokens.")

    print("\n" + "=" * 60)
    print("GATE CHECK: this demo never called promote.")
    print("distill proposed 3 drafts; the audit confirms the rule book")
    print("holds only the init example. promote stays with a human or a")
    print("PI gate. That gate is the feature, not a missing step.")
    print(f"Scratch kept for inspection (plain markdown): {scratch}")
    print("Delete it whenever you like.")


if __name__ == "__main__":
    main()
