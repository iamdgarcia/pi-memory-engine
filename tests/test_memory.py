"""Tests for the memory engine: capture, recall, distill, promote, audit, context."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from memory import Store


def make_store(tmp_path):
    return Store(root=str(tmp_path / "memory"))


def test_capture_writes_episodic_with_meta(tmp_path):
    s = make_store(tmp_path)
    out = s.capture("event", "spawn via node+cli.js survived multi-line prompt",
                    evidence="events.jsonl", tags="pi,spawn")
    path = tmp_path / "memory" / "episodic"
    files = list(path.glob("*.md"))
    assert len(files) == 1
    text = files[0].read_text(encoding="utf-8")
    assert out["id"] in text and "evidence: events.jsonl" in text and "tags: pi,spawn" in text


def test_recall_ranks_by_terms(tmp_path):
    s = make_store(tmp_path)
    s.capture("event", "the relay died again, restarted on port 8899", evidence="x")
    s.capture("event", "worker used node cli.js spawn and got full prompt", evidence="y")
    hits = s.recall("relay port")
    assert hits and "relay" in hits[0]["body"]


def test_distill_creates_drafts_only_for_fact_and_lesson(tmp_path):
    s = make_store(tmp_path)
    s.capture("event", "plain event, never distilled", evidence="z")
    s.capture("fact", "the user prefers short answers in Spanish", evidence="chat-log")
    s.capture("lesson", "always wrap git fetch in a subprocess timeout", evidence="DIARY")
    drafts = s.distill(days=1)
    assert len(drafts) == 2
    targets = {d["target"] for d in drafts}
    assert targets == {"semantic", "procedural"}


def test_promote_to_semantic_appends_with_provenance(tmp_path):
    s = make_store(tmp_path)
    s.capture("fact", "factory quota is 50 github calls a day", evidence="bus/counter.json")
    draft = s.distill(days=1)[0]
    s.promote(draft["id"], "semantic")
    semantic = (tmp_path / "memory" / "semantic" / "MEMORY.md").read_text(encoding="utf-8")
    assert "50 github calls" in semantic and "source:" in semantic and "verified:" in semantic
    draft_text = (tmp_path / "memory" / "drafts" / f"{draft['id']}.md").read_text(encoding="utf-8")
    assert "promoted-semantic" in draft_text


def test_promote_to_procedural_writes_rule_with_evidence(tmp_path):
    s = make_store(tmp_path)
    s.capture("lesson", "git fetch needs a subprocess timeout on this machine", evidence="DIARY.md")
    draft = s.distill(days=1)[0]
    s.promote(draft["id"], "procedural")
    rules = list((tmp_path / "memory" / "procedural" / "rules").glob("*.md"))
    assert any("timeout" in r.read_text(encoding="utf-8") for r in rules)


def test_audit_flags_rule_without_evidence(tmp_path):
    s = make_store(tmp_path)
    s.init()
    s.capture("lesson", "a rule whose evidence pointer is missing", evidence="")
    draft = s.distill(days=1)[0]
    s.promote(draft["id"], "procedural")
    findings = s.audit()
    assert findings["missing_evidence"], "promoted rule without evidence must be flagged"


def test_context_brief_contains_all_stores_and_respects_budget(tmp_path):
    s = make_store(tmp_path)
    s.init()
    s.capture("fact", "naming convention is thing-qualifier kebab-case", evidence="AGENTS.md")
    s.capture("lesson", "verify both author and committer after amend", evidence="AGENTS.md")
    draft = s.distill(days=1)
    for d in draft:
        s.promote(d["id"], "semantic" if "kebab" in d["path"] or True else "procedural")
    brief = s.context(budget=400)
    assert "Facts" in brief and "How" in brief and "Recent" in brief
    assert "kebab" in brief
    tiny = s.context(budget=10)
    assert "truncated" in tiny


def test_parse_meta_roundtrip():
    from memory import meta_line, parse_entries
    line = meta_line(id="abc123", ts="2026-12-17T00:00:00Z", kind="lesson",
                     evidence="a.md", tags="x,y", status="draft")
    e = parse_entries(f"# t\n{line}\n- body here\n")[0]
    assert e["meta"]["id"] == "abc123" and e["meta"]["kind"] == "lesson"
    assert "body here" in e["body"]


# -- regression suite for H-1 (O-0016): promote --to semantic must stay engine-visible --

def test_promote_to_semantic_entry_stays_parseable(tmp_path):
    from memory import parse_entries
    s = make_store(tmp_path)
    fact = "the factory quota is 50 github calls a day"
    s.capture("fact", fact, evidence="bus/counter.json")
    draft = s.distill(days=1)[0]
    s.promote(draft["id"], "semantic")
    entries = parse_entries(
        (tmp_path / "memory" / "semantic" / "MEMORY.md").read_text(encoding="utf-8"))
    hits = s.recall("quota github")
    findings = s.audit()
    brief = s.context(budget=400)
    assert len(entries) >= 1 and entries[0]["meta"].get("status") == "verified", \
        f"parse_entries(semantic) = {len(entries)}: promoted fact invisible to the parser"
    assert any(e["store"] == "semantic" and fact in e["body"] for e in hits), \
        f"recall missed the promoted semantic fact (hits: {[(e['store'], e['meta'].get('id')) for e in hits]})"
    assert findings["counts"]["semantic"] == 1, \
        f"audit counts.semantic = {findings['counts']['semantic']} (expected 1)"
    assert fact in brief, f"context brief misses the promoted fact:\n{brief}"


def test_promote_to_semantic_no_double_bullet(tmp_path):
    s = make_store(tmp_path)
    s.capture("fact", "always verify author and committer after amend", evidence="AGENTS.md")
    draft = s.distill(days=1)[0]
    s.promote(draft["id"], "semantic")
    semantic = (tmp_path / "memory" / "semantic" / "MEMORY.md").read_text(encoding="utf-8")
    assert "- - " not in semantic, \
        "body already starting with '- ' must not gain a second bullet"


def test_promote_to_procedural_still_parseable_with_provenance(tmp_path):
    from memory import parse_entries
    s = make_store(tmp_path)
    s.capture("lesson", "wrap git fetch in a subprocess timeout", evidence="DIARY.md")
    draft = s.distill(days=1)[0]
    s.promote(draft["id"], "procedural")
    rules = list((tmp_path / "memory" / "procedural" / "rules").glob("*.md"))
    assert len(rules) == 1
    text = rules[0].read_text(encoding="utf-8")
    entries = parse_entries(text)
    assert len(entries) == 1 and entries[0]["meta"].get("status") == "verified", \
        f"parse_entries(rule) = {len(entries)}: procedural lane must stay parseable"
    assert "source:" in text and "verified:" in text, \
        "promoted rule must keep its provenance"
