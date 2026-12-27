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


# -- regression suite for O-0017: M-4 (pipe in evidence/tags), M-5 (truncate by words), L-2 (verify by META) --

def test_capture_rejects_pipe_in_evidence_and_tags(tmp_path):
    from memory import parse_entries
    s = make_store(tmp_path)
    rejected = 0
    for kw in ({"evidence": "log.txt#L1|L2"}, {"tags": "a|b"}):
        try:
            s.capture("event", "spawn ok", **kw)
        except SystemExit:
            rejected += 1
    assert rejected == 2, (
        "capture must reject '|' in --evidence/--tags with SystemExit: "
        "a pipe breaks the meta line, so the entry is written but never parsed back")
    epi = tmp_path / "memory" / "episodic"
    files = list(epi.glob("*.md")) if epi.is_dir() else []
    written = [e for f in files for e in parse_entries(f.read_text(encoding="utf-8"))]
    assert not written, f"rejected captures must not leave parseable entries ({len(written)} found)"
    for f in files:
        assert "<!--" not in f.read_text(encoding="utf-8"), "no partial meta line may be written"


def test_context_truncates_by_words_not_lines(tmp_path):
    s = make_store(tmp_path)
    s.init()
    long_text = " ".join(f"word{i:02d}" for i in range(60))  # ~60 words per entry
    for i in range(6):
        s.capture("fact", f"fact {i}: {long_text}", evidence="bench.md")
    for d in s.distill(days=1):
        s.promote(d["id"], "semantic")
    brief = s.context(budget=400)
    max_words = int(400 / 1.3)  # 307
    assert len(brief.split()) <= max_words, (
        f"context brief has {len(brief.split())} words, budget is {max_words}: "
        "truncation counts lines against a words budget")
    assert "[... truncated to budget]" in brief


def test_context_small_store_untruncated_within_budget(tmp_path):
    s = make_store(tmp_path)
    s.init()
    s.capture("fact", "naming convention is thing-qualifier kebab-case", evidence="AGENTS.md")
    d = s.distill(days=1)[0]
    s.promote(d["id"], "semantic")
    brief = s.context(budget=400)
    assert len(brief.split()) <= int(400 / 1.3)
    assert "truncated" not in brief
    assert "kebab" in brief


def test_verify_matches_by_meta_id_not_body_substring(tmp_path):
    from memory import meta_line
    s = make_store(tmp_path)
    s.init()
    drafts = tmp_path / "memory" / "drafts"
    drafts.mkdir(parents=True, exist_ok=True)
    ts = "2026-12-28T00:00:00Z"
    # first in sorted order: its BODY cites the other draft's id
    (drafts / "aaa111.md").write_text(
        "# draft aaa111 (proposes: procedural)\n\n"
        + meta_line(id="aaa111", ts=ts, kind="lesson", status="draft")
        + "\n\nthis draft supersedes id: bbb222 (see the other file)\n\n",
        encoding="utf-8")
    (drafts / "bbb222.md").write_text(
        "# draft bbb222 (proposes: procedural)\n\n"
        + meta_line(id="bbb222", ts=ts, kind="lesson", status="draft")
        + "\n\nwrap git fetch in a subprocess timeout\n\n",
        encoding="utf-8")
    s.verify("bbb222")
    first = (drafts / "aaa111.md").read_text(encoding="utf-8")
    second = (drafts / "bbb222.md").read_text(encoding="utf-8")
    assert "status: verified" in second, "verify must flip the draft whose META id matches"
    assert "status: draft" in first, (
        "verify matched by body substring: the draft whose BODY cites the id got verified instead")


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


# -- regression suite for O-0019: promote must not drag the draft's trailing
#    "source: <path>" line into the promoted body (provenance already carries it) --


def test_promote_to_semantic_body_has_no_source_line(tmp_path):
    import re
    from memory import parse_entries
    s = make_store(tmp_path)
    fact = "the factory quota is 50 github calls a day"
    s.capture("fact", fact, evidence="bus/counter.json")
    draft = s.distill(days=1)[0]
    s.promote(draft["id"], "semantic")
    semantic = (tmp_path / "memory" / "semantic" / "MEMORY.md").read_text(encoding="utf-8")
    entries = parse_entries(semantic)
    assert len(entries) == 1, \
        f"semantic store must hold exactly the promoted entry, got {len(entries)}"
    # the provenance comment is part of the parsed body by design; the DRAGGED
    # line is a bare line starting with "source:" and that must be gone
    assert not re.search(r"^source: ", entries[0]["body"], re.M), (
        f"promoted body drags the draft's source: line:\n{entries[0]['body']!r}")
    assert fact in entries[0]["body"]
    assert re.search(r"<!-- source: \S*episodic\S* \| verified: \d{4}-\d{2}-\d{2} -->", semantic), (
        f"provenance comment with episodic path + verified missing:\n{semantic!r}")


def test_promote_to_procedural_body_has_no_source_line(tmp_path):
    import re
    from memory import parse_entries
    s = make_store(tmp_path)
    s.capture("lesson", "always wrap git fetch in a subprocess timeout", evidence="DIARY.md")
    draft = s.distill(days=1)[0]
    s.promote(draft["id"], "procedural")
    rules = list((tmp_path / "memory" / "procedural" / "rules").glob("*.md"))
    assert len(rules) == 1
    text = rules[0].read_text(encoding="utf-8")
    entry = parse_entries(text)[0]
    assert not re.search(r"^source: ", entry["body"], re.M), (
        f"promoted rule body drags the draft's source: line:\n{entry['body']!r}")
    assert "subprocess timeout" in entry["body"]
    assert re.search(r"\(source: \S* \| verified: \d{4}-\d{2}-\d{2}\)", text), (
        f"provenance trailer (source: ... | verified: ...) missing:\n{text!r}")


def test_distill_draft_keeps_source_pointer_and_promote_returns_real_provenance(tmp_path):
    import re
    s = make_store(tmp_path)
    s.capture("fact", "counter lives in bus/counter.json", evidence="bus/counter.json")
    draft = s.distill(days=1)[0]
    draft_text = Path(draft["path"]).read_text(encoding="utf-8")
    # the draft keeps its trailing source: line: it is the pointer a human follows
    assert re.search(r"^source: \S*episodic\S*$", draft_text, re.M), (
        f"distill draft lost its source pointer:\n{draft_text!r}")
    prov = s.promote(draft["id"], "semantic")
    assert re.search(r"source: \S*episodic\S* \| verified: \d{4}-\d{2}-\d{2}", prov), (
        f"promote provenance must carry the real episodic path, got: {prov!r}")
    assert "unknown" not in prov


# -- regression for O-0032: audit must expose the pending state (drafts of any
#    age waiting on the promote/verify gate), not only drafts already stale --

def test_audit_lists_pending_drafts_by_id_across_the_gate(tmp_path):
    import re
    from datetime import datetime, timedelta, timezone
    s = make_store(tmp_path)
    s.capture("fact", "the factory quota is 50 github calls a day", evidence="bus/counter.json")
    s.capture("lesson", "wrap git fetch in a subprocess timeout", evidence="DIARY.md")
    drafts = s.distill(days=1)
    assert len(drafts) == 2
    # (a) fresh drafts are pending with their META ids; none is stale yet
    findings = s.audit()
    assert sorted(findings["pending_drafts"]) == sorted(d["id"] for d in drafts), (
        f"fresh drafts invisible to audit: {findings['pending_drafts']!r}")
    assert findings["stale_drafts"] == []
    # (b) backdate one draft's META ts by rewriting the file (the same replace
    # pattern promote uses): still pending AND now stale
    old = drafts[0]
    path = tmp_path / "memory" / "drafts" / f"{old['id']}.md"
    text = path.read_text(encoding="utf-8")
    fresh_ts = re.search(r"ts: (\S+)", text).group(1)
    old_ts = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    path.write_text(text.replace(fresh_ts, old_ts), encoding="utf-8")
    findings = s.audit()
    assert sorted(findings["pending_drafts"]) == sorted(d["id"] for d in drafts), (
        f"backdated draft dropped from pending: {findings['pending_drafts']!r}")
    assert findings["stale_drafts"] == [f"{old['id']}.md"], (
        f"backdated draft not flagged stale: {findings['stale_drafts']!r}")
    # (c) promote consumes the draft: it leaves pending, the other one stays
    s.promote(old["id"], "semantic")
    findings = s.audit()
    assert findings["pending_drafts"] == [drafts[1]["id"]], (
        f"promoted draft still listed as pending: {findings['pending_drafts']!r}")
    assert findings["stale_drafts"] == []


# -- regression for O-0041: distill is idempotent across overlapping windows
#    (the natural weekly re-run must not re-propose entries the gate already got) --

def test_distill_does_not_repropose_already_distilled_entries(tmp_path):
    s = make_store(tmp_path)
    s.capture("fact", "the factory quota is 50 github calls a day", evidence="bus/counter.json")
    s.capture("lesson", "wrap git fetch in a subprocess timeout", evidence="DIARY.md")
    first = s.distill(days=7)
    assert len(first) == 2
    second = s.distill(days=7)
    assert second == [], (
        "second distill re-proposed the same entries under new ids: the gate would get copies")
    drafts_dir = tmp_path / "memory" / "drafts"
    assert sorted(p.name for p in drafts_dir.glob("*.md")) == \
        sorted(f"{d['id']}.md" for d in first), \
        "second distill must not touch the drafts dir"


def test_promoted_draft_still_blocks_reproposal(tmp_path):
    s = make_store(tmp_path)
    s.capture("fact", "the factory quota is 50 github calls a day", evidence="bus/counter.json")
    s.capture("lesson", "wrap git fetch in a subprocess timeout", evidence="DIARY.md")
    drafts = s.distill(days=7)
    assert len(drafts) == 2
    # what already passed the gate does not go back to the gate: the promoted
    # draft keeps its srcid in the drafts dir and keeps blocking its entry
    fact_draft = next(d for d in drafts if d["target"] == "semantic")
    s.promote(fact_draft["id"], "semantic")
    assert s.distill(days=7) == []
    kept = (tmp_path / "memory" / "drafts" / f"{fact_draft['id']}.md").read_text(encoding="utf-8")
    assert "status: promoted-semantic" in kept and "srcid:" in kept


def test_distill_backward_compatible_with_old_drafts_and_idless_entries(tmp_path):
    from memory import meta_line, parse_entries
    # (a) a META in the old format (no srcid) parses the same, with srcid None
    old_line = meta_line(id="old001", ts="2026-12-20T00:00:00Z", kind="fact",
                         evidence="a.md", status="draft")
    e = parse_entries(f"# t\n{old_line}\n- body\n")[0]
    assert e["meta"]["srcid"] is None and e["meta"]["id"] == "old001" and e["meta"]["kind"] == "fact"
    # ... and an old-format draft in the drafts dir does not block re-proposal:
    # pre-fix drafts (no srcid) leave their entries re-distillable once
    s = make_store(tmp_path)
    s.capture("fact", "the counter lives in bus/counter.json", evidence="bus/counter.json")
    drafts_dir = tmp_path / "memory" / "drafts"
    drafts_dir.mkdir(parents=True, exist_ok=True)
    (drafts_dir / "old001.md").write_text(
        f"# draft old001 (proposes: semantic)\n\n{old_line}\n\n- body\n", encoding="utf-8")
    assert len(s.distill(days=7)) == 1, \
        "an old-format draft without srcid must not block its entry"
    # (b) the skip is an exact srcid match, never a blanket rule: an entry whose
    # id matches no draft srcid is never skipped even with srcid-bearing drafts
    # present (a parseable META always carries an id, so the no-id-at-all branch
    # of the guard is defensive only)
    s.capture("fact", "the relay restart lives in tools/github_relay.py", evidence="tools/")
    assert len(s.distill(days=7)) == 1, \
        "an entry whose id matches no draft srcid must not be skipped even with drafts present"
