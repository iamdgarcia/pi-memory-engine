#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""pi-memory-engine: file-based long-term memory for 24/7 coding agents.

Three long-term stores, one generated brief:

  semantic/    facts and preferences. What the agent knows. Curated, dated,
               every entry carries provenance.
  episodic/    dated records of what happened, with evidence pointers.
               What worked, what failed, where the proof lives.
  procedural/  rules and how-tos. How the agent does things. Every rule
               carries the evidence that justified it.

  context      the working-memory brief: generated on demand from the three
               stores within a token budget, for pasting into a system prompt.

Design constraints, learned running a 24/7 agent factory:

  * files, not a database: the agent must be able to read its memory with
    plain tools, and a human must be able to audit it in a git diff;
  * nothing is promoted automatically: distill only proposes (drafts),
    a human or a PI gate verifies (promote/verify), because an agent that
    rewrites its own rules without a gate drifts;
  * every entry carries evidence or is marked anecdotal: claims without
    pointers are how agent memory rots;
  * stdlib only, one file: vendored into harness repos, no install step.

Usage:
  python memory.py init
  python memory.py capture --kind event --text "..." --evidence path --tags a,b
  python memory.py recall "spawn timeout"
  python memory.py distill [--days 7]
  python memory.py promote <draft-id> --to semantic|procedural
  python memory.py verify <draft-id>
  python memory.py audit
  python memory.py context [--budget 400]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT_DEFAULT = "memory"
META = re.compile(
    r"^<!--\s*id:\s*(?P<id>\S+)\s*\|\s*ts:\s*(?P<ts>\S+)"
    r"(?:\s*\|\s*kind:\s*(?P<kind>\S+))?"
    r"(?:\s*\|\s*evidence:\s*(?P<evidence>[^|]*?))?"
    r"(?:\s*\|\s*tags:\s*(?P<tags>[^|]*?))?"
    r"(?:\s*\|\s*status:\s*(?P<status>\S+))?"
    r"(?:\s*\|\s*confirmed:\s*(?P<confirmed>\S+))?"
    r"(?:\s*\|\s*srcid:\s*(?P<srcid>\S+))?"
    r"\s*-->$",
    re.M,
)

NOW = lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
TODAY = lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d")  # noqa: E731


def meta_line(**kw) -> str:
    parts = []
    order = ["id", "ts", "kind", "evidence", "tags", "status", "confirmed", "srcid"]
    for k in order:
        if kw.get(k):
            parts.append(f"{k}: {kw[k]}")
    return "<!-- " + " | ".join(parts) + " -->"


def parse_entries(text: str) -> list[dict]:
    """All meta-comment entries in a markdown file, with their bodies."""
    out = []
    matches = list(META.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[m.end():end].strip()
        out.append({"meta": m.groupdict(), "body": body, "span": (m.start(), end)})
    return out


class Store:
    def __init__(self, root: str = ROOT_DEFAULT):
        self.root = Path(root)
        self.semantic = self.root / "semantic" / "MEMORY.md"
        self.episodic_dir = self.root / "episodic"
        self.rules_dir = self.root / "procedural" / "rules"
        self.drafts_dir = self.root / "drafts"

    def init(self) -> list[str]:
        made = []
        for p in (self.semantic, self.episodic_dir, self.rules_dir, self.drafts_dir):
            if p.is_dir():
                p.mkdir(parents=True, exist_ok=True)
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            if p.suffix == ".md":
                p.write_text(f"# {p.stem.capitalize()} memory\n\n", encoding="utf-8")
            else:
                p.mkdir(parents=True, exist_ok=True)
            made.append(str(p))
        (self.root / "procedural" / "rules" / "000-example-rule.md").write_text(
            "# example-rule\n\n"
            "<!-- id: ex1 | ts: %s | evidence: DELETE-ME-or-fill | status: verified -->\n\n"
            "Steps for the thing you do repeatedly. Delete this file.\n" % NOW(),
            encoding="utf-8")
        made.append(str(self.rules_dir / "000-example-rule.md"))
        return made

    # -- capture -----------------------------------------------------------

    def capture(self, kind: str, text: str, evidence: str = "", tags: str = "") -> dict:
        if kind not in ("fact", "event", "lesson"):
            raise SystemExit("kind must be fact|event|lesson")
        # a '|' would break the meta line format: the entry gets written but
        # parse_entries never sees it again. Reject before anything is written
        # (never sanitize: rewriting the pointer would falsify the evidence).
        if "|" in evidence or "|" in tags:
            raise SystemExit("'|' is not allowed in --evidence/--tags: it would break the meta line and the entry would be silently unparsable")
        entry_id = uuid.uuid4().hex[:6]
        day = TODAY()
        path = self.episodic_dir / f"{day}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text(f"# Episodic — {day}\n\n", encoding="utf-8")
        with path.open("a", encoding="utf-8") as f:
            f.write(f"\n{meta_line(id=entry_id, ts=NOW(), kind=kind, evidence=evidence, tags=tags)}\n")
            f.write(f"- {text.strip()}\n")
        return {"id": entry_id, "file": str(path)}

    # -- recall ------------------------------------------------------------

    def _iter_entries(self) -> list[dict]:
        entries = []
        if self.semantic.is_file():
            for e in parse_entries(self.semantic.read_text(encoding="utf-8", errors="replace")):
                entries.append({**e, "store": "semantic", "path": str(self.semantic)})
        for p in sorted(self.episodic_dir.glob("*.md")):
            for e in parse_entries(p.read_text(encoding="utf-8", errors="replace")):
                entries.append({**e, "store": "episodic", "path": str(p)})
        for p in sorted(self.rules_dir.glob("*.md")):
            for e in parse_entries(p.read_text(encoding="utf-8", errors="replace")):
                entries.append({**e, "store": "procedural", "path": str(p)})
        return entries

    def recall(self, query: str, top: int = 5) -> list[dict]:
        terms = [t.lower() for t in re.findall(r"\w{3,}", query)]
        scored = []
        for e in self._iter_entries():
            blob = (e["body"] + " " + " ".join(filter(None, e["meta"].values()))).lower()
            score = sum(blob.count(t) for t in terms)
            if score:
                scored.append((score, e))
        scored.sort(key=lambda x: -x[0])
        return [e for _, e in scored[:top]]

    # -- distill / promote / verify -----------------------------------------

    def distill(self, days: int = 7) -> list[dict]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        self.drafts_dir.mkdir(parents=True, exist_ok=True)
        # idempotency: weekly windows overlap, so what already went to the gate is not re-proposed (deleting the draft re-opens the entry)
        seen = set()
        for p in self.drafts_dir.glob("*.md"):
            m = META.search(p.read_text(encoding="utf-8", errors="replace"))
            if m and m.group("srcid"):
                seen.add(m.group("srcid"))
        drafts = []
        by_kind: dict[str, list[dict]] = {"fact": [], "lesson": [], "event": []}
        for e in self._iter_entries():
            if e["store"] != "episodic":
                continue
            try:
                ts = datetime.fromisoformat(e["meta"]["ts"].replace("Z", "+00:00"))
            except (ValueError, TypeError, AttributeError):
                continue
            if ts >= cutoff:
                by_kind.setdefault(e["meta"].get("kind") or "event", []).append(e)
        for kind, target in (("fact", "semantic"), ("lesson", "procedural")):
            for e in by_kind[kind]:
                eid = e["meta"].get("id")
                if eid and eid in seen:
                    continue
                did = uuid.uuid4().hex[:6]
                path = self.drafts_dir / f"{did}.md"
                path.write_text(
                    f"# draft {did} (proposes: {target})\n\n"
                    + meta_line(id=did, ts=NOW(), kind=kind,
                                evidence=e["meta"].get("evidence") or "",
                                status="draft", srcid=eid)
                    + f"\n\n{e['body']}\n\n"
                    + f"source: {e['path']}\n",
                    encoding="utf-8")
                drafts.append({"id": did, "target": target, "path": str(path)})
        return drafts

    def promote(self, draft_id: str, to: str) -> str:
        path = self.drafts_dir / f"{draft_id}.md"
        if not path.is_file():
            raise SystemExit(f"no draft {draft_id}")
        text = path.read_text(encoding="utf-8")
        entries = parse_entries(text)
        meta = entries[0]["meta"] if entries else {}
        body = entries[0]["body"] if entries else text
        # distill appends a trailing "source: <path>" line to every draft body;
        # the provenance written below already carries that path, so drop only
        # that final line (the draft file keeps its copy for the human)
        body = re.sub(r"\n*source:.*$", "", body)
        source = re.search(r"source:\s*(\S+)", text)
        provenance = f"source: {source.group(1) if source else 'unknown'} | verified: {TODAY()}"
        if to == "semantic":
            self.semantic.parent.mkdir(parents=True, exist_ok=True)
            body_text = body.strip()
            if not body_text.startswith("- "):
                body_text = f"- {body_text}"
            with self.semantic.open("a", encoding="utf-8") as f:
                f.write(f"\n{meta_line(id=meta.get('id'), ts=NOW(), confirmed=TODAY(), status='verified')}\n")
                # provenance on its own comment line (no id:), after the body: if it sat
                # between META and body it would become body.splitlines()[0] and context()
                # would render the comment instead of the fact
                f.write(f"{body_text}\n<!-- {provenance} -->\n")
        elif to == "procedural":
            self.rules_dir.mkdir(parents=True, exist_ok=True)
            slug = re.sub(r"[^a-z0-9]+", "-", body.strip().lower()[:40]).strip("-") or draft_id
            rule = self.rules_dir / f"{slug}.md"
            rule.write_text(
                f"# {slug}\n\n"
                + meta_line(id=meta.get("id"), ts=NOW(), evidence=meta.get("evidence") or "", status="verified")
                + f"\n\n{body.strip()}\n\n({provenance})\n",
                encoding="utf-8")
        else:
            raise SystemExit("--to must be semantic|procedural")
        path.write_text(text.replace("status: draft", f"status: promoted-{to}"), encoding="utf-8")
        return provenance

    def verify(self, entry_id: str) -> str:
        for p in sorted(self.drafts_dir.glob("*.md")):
            text = p.read_text(encoding="utf-8")
            # match by the META line, not a substring: a draft whose BODY cites
            # another draft's id must not be verified in its place
            m = META.search(text)
            if m and m.group("id") == entry_id and m.group("status") == "draft":
                p.write_text(text.replace("status: draft", f"status: verified"), encoding="utf-8")
                return f"verified: {p}"
        raise SystemExit(f"no draft with id {entry_id}")

    # -- audit / context -----------------------------------------------------

    def audit(self) -> dict:
        findings = {"missing_evidence": [], "pending_drafts": [], "stale_drafts": [], "stale_semantic": [], "counts": {}}
        entries = self._iter_entries()
        for store in ("semantic", "episodic", "procedural"):
            findings["counts"][store] = sum(1 for e in entries if e["store"] == store)
        now = time.time()
        for e in entries:
            ev = (e["meta"].get("evidence") or "").strip()
            if e["store"] in ("procedural",) and not ev:
                findings["missing_evidence"].append(f"{e['path']}: {e['meta'].get('id')}")
            if e["store"] == "episodic" and not ev:
                # allowed but flagged: anecdote, not evidence
                findings["missing_evidence"].append(f"{e['path']}: {e['meta'].get('id')} (anecdotal)")
            if e["store"] == "semantic":
                conf = e["meta"].get("confirmed") or e["meta"].get("ts")
                try:
                    ts = datetime.fromisoformat(conf.replace("Z", "+00:00")).timestamp()
                    if now - ts > 30 * 86400:
                        findings["stale_semantic"].append(e["meta"].get("id"))
                except (ValueError, AttributeError):
                    findings["stale_semantic"].append(e["meta"].get("id"))
        for p in self.drafts_dir.glob("*.md"):
            text = p.read_text(encoding="utf-8", errors="replace")
            m = META.search(text)
            if m and m.groupdict().get("status") == "draft":
                # every draft waiting on the promote/verify gate, any age: the
                # gate consumes ids, so list the id (filename if no parseable id)
                findings["pending_drafts"].append(m.group("id") if m.group("id") else str(p.name))
                try:
                    ts = datetime.fromisoformat(m.groupdict()["ts"].replace("Z", "+00:00"))
                    if datetime.now(timezone.utc) - ts > timedelta(days=7):
                        findings["stale_drafts"].append(str(p.name))
                except ValueError:
                    pass
        return findings

    def context(self, budget: int = 400) -> str:
        """Working-memory brief: facts + rules + recent events, ~budget tokens."""
        lines = ["# Working memory", "", "## Facts (semantic)"]
        if self.semantic.is_file():
            for e in parse_entries(self.semantic.read_text(encoding="utf-8", errors="replace")):
                lines.append(f"- {e['body'].splitlines()[0] if e['body'] else ''}".rstrip())
        lines += ["", "## How (procedural)"]
        for p in sorted(self.rules_dir.glob("*.md")):
            title = p.stem
            first = next((ln for ln in p.read_text(encoding="utf-8", errors="replace").splitlines()
                          if ln.strip() and not ln.startswith(("<!--", "#"))), "")
            lines.append(f"- {title}: {first[:100]}")
        lines += ["", "## Recent (episodic)"]
        recent = sorted(self.episodic_dir.glob("*.md"))[-3:]
        for p in recent:
            for e in parse_entries(p.read_text(encoding="utf-8", errors="replace"))[-3:]:
                first = e["body"].splitlines()[0] if e["body"] else ""
                lines.append(f"- ({p.stem}) {first[:120]}")
        brief = "\n".join(lines)
        max_words = int(budget / 1.3)
        if len(brief.split()) > max_words:
            # truncate by words keeping whole lines: the old code counted LINES
            # against a words budget, so long lines over-shot the flag's promise
            marker = "[... truncated to budget]"
            room = max_words - len(marker.split())
            kept, total = [], 0
            for ln in brief.splitlines():
                w = len(ln.split())
                if total + w > room:
                    break
                kept.append(ln)
                total += w
            kept.append(marker)
            brief = "\n".join(kept)
        return brief


def main() -> None:
    ap = argparse.ArgumentParser(description="pi-memory-engine")
    ap.add_argument("--root", default=ROOT_DEFAULT)
    ap.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    c = sub.add_parser("capture")
    c.add_argument("--kind", required=True, choices=["fact", "event", "lesson"])
    c.add_argument("--text", required=True)
    c.add_argument("--evidence", default="")
    c.add_argument("--tags", default="")
    r = sub.add_parser("recall")
    r.add_argument("query")
    d = sub.add_parser("distill")
    d.add_argument("--days", type=int, default=7)
    p = sub.add_parser("promote")
    p.add_argument("draft_id")
    p.add_argument("--to", required=True, choices=["semantic", "procedural"])
    v = sub.add_parser("verify")
    v.add_argument("draft_id")
    sub.add_parser("audit")
    x = sub.add_parser("context")
    x.add_argument("--budget", type=int, default=400)
    a = ap.parse_args()

    s = Store(a.root)
    if a.cmd == "init":
        for path in s.init():
            print("created", path)
    elif a.cmd == "capture":
        out = s.capture(a.kind, a.text, a.evidence, a.tags)
        print(json.dumps(out, ensure_ascii=False))
    elif a.cmd == "recall":
        for e in s.recall(a.query):
            print(f"[{e['store']}] {e['path']} ({e['meta'].get('id')})")
            print(f"  {e['body'][:200]}")
    elif a.cmd == "distill":
        out = s.distill(a.days)
        print(json.dumps(out, ensure_ascii=False, indent=1))
    elif a.cmd == "promote":
        print(s.promote(a.draft_id, a.to))
    elif a.cmd == "verify":
        print(s.verify(a.draft_id))
    elif a.cmd == "audit":
        print(json.dumps(s.audit(), ensure_ascii=False, indent=1))
    elif a.cmd == "context":
        print(s.context(a.budget))


if __name__ == "__main__":
    main()
