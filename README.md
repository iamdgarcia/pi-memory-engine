# pi-memory-engine

[![CI](https://github.com/iamdgarcia/pi-memory-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/iamdgarcia/pi-memory-engine/actions/workflows/ci.yml)

**What you get:** long-term memory for 24/7 coding agents, organized the way
cognitive science splits it — semantic (what I know), episodic (what
happened), procedural (how I do it) — plus a generated **working-memory
brief** you paste into any agent's prompt. One stdlib Python file, memory
stored as git-friendly markdown, every claim carrying an evidence pointer.

**What you do:** run `init` once in your harness repo, `capture` as things
happen, `context` at every session start, `distill` weekly, and let a human
(or a PI gate) `promote` what deserves to become a rule.

## Why

Agents that run 24/7 rot in two ways: they forget (session context is wiped),
or worse, they *mis-remember* (rules accumulated without evidence, so the
agent keeps "learning" its own mistakes). File-based memory fixes the first
problem and makes the second one auditable: memory is a git history, and
nothing reaches the rule book without provenance.

This engine is the codified version of a memory architecture that has run a
real 24/7 agent factory for months: curated state in one file, dated lab
notes in another, rules in a third — with one hard rule everywhere: **an
agent never promotes a rule about itself without a gate.** Distill proposes;
a human or a PI verifies; promote writes with provenance.

## Example (offline)

```bash
python examples/demo.py
```

runs one full cycle against a scratch root in your temp folder: init, three
lesson captures with evidence and tags, a recall query, distill proposing
draft rules, the audit rot report, and the final working-memory brief.
Stdlib only, no network, no install.

What the output teaches: memory is plain markdown you can open and audit (the
demo prints its scratch path and keeps the files), and the engine never
promotes on its own. distill proposes three drafts, the audit confirms the
rule book still holds only the init example, and the demo stops there,
because promote stays with a human or a PI gate.

## The four stores

| store | file(s) | answers | written by |
|-------|---------|---------|------------|
| semantic | `memory/semantic/MEMORY.md` | "what I know" | `promote --to semantic` only |
| episodic | `memory/episodic/YYYY-MM-DD.md` | "what happened" | `capture` |
| procedural | `memory/procedural/rules/*.md` | "how I do it" | `promote --to procedural` only |
| working | (stdout) | "what matters right now" | `context` (read-only) |

Every entry carries a metadata line: id, timestamp, kind, evidence pointer,
tags, status. Evidence is a path or a command that exists. `audit` reports
procedural rules missing an evidence pointer, flags episodic entries without
evidence as anecdotal, and lists semantic facts unconfirmed for 30 days as
stale.

## Quickstart

```bash
python memory.py init
python memory.py capture --kind lesson \
  --text "git fetch hangs on this box: always wrap in subprocess timeout" \
  --evidence "DIARY.md#2026-10-17" --tags git,timeout
python memory.py recall "git hangs"
python memory.py context --budget 400
```

The weekly loop for a 24/7 harness:

```bash
# cron / engine step 1 — the agent's own memory maintenance:
python memory.py distill --days 7     # propose drafts from the week's episodes
python memory.py audit                # rot report (unverified rules, stale facts)

# a human, or a PI-gated worker, then:
python memory.py promote <draft-id> --to procedural
```

## Using it inside a pi coding agent

`SKILL.md` in this repo is a ready-to-install skill: it wires the ritual
(context at session start, capture during, distill at close, promote behind
a gate) into the agent's behavior. Copy it into your skills directory, point
it at the vendored `memory.py`, done.

Vendoring (recommended for harness repos):

```bash
cp memory.py /your/harness/scripts/memory.py
```

No dependencies, no install, Python ≥ 3.10.

## Design rules (the interesting part)

1. **Files, not a database.** The agent reads its memory with plain tools; a
   human audits it in a git diff; nothing needs a server to survive a reboot.
2. **Distill proposes, gates dispose.** Automatic self-rewrite of rules is
   how agents drift. The engine physically cannot promote without an
   explicit `promote` call, and every promotion stamps provenance.
3. **Evidence or anecdote.** `capture --evidence` takes a path; `audit`
   reports rules without evidence, drafts older than a week, and semantic
   facts unconfirmed for 30 days. Memory rot is a report, not a vibe.
4. **The brief is read-only.** `context` generates the working-memory view
   from the three stores within a token budget; it never writes back. What
   the agent holds in mind is derived, never edited in place.

## License

MIT. See [LICENSE](LICENSE).
