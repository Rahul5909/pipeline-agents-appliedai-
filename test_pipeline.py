"""Test suite. Run with:  python -m pytest -q"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from sop_pipeline.agents import CallLog, ComplianceReviewer, DrafterAgent, SafetyReviewer, extract_json
from sop_pipeline.cli import main as cli_main
from sop_pipeline.config import chapter_by_id, chapters_spec, mock_content
from sop_pipeline.pipeline import review_chapter, run_pipeline
from sop_pipeline.providers import MockProvider, get_provider
from sop_pipeline.providers.base import LLMProvider, ProviderError
from sop_pipeline.schema import validate_draft
from sop_pipeline.sources import Registry


@pytest.fixture(scope="module")
def registry():
    return Registry()


def _mock_draft(cid: str, attempt: int = 1) -> dict:
    return json.loads(MockProvider().complete("", "", {"role": "drafter", "chapter_id": cid, "attempt": attempt, "org": "X"}))


# ---------- registry ----------

def test_every_required_source_exists(registry):
    for ch in chapters_spec()["chapters"]:
        for sid in ch["required_sources"]:
            assert sid in registry, f"{ch['id']} needs {sid}"


def test_sources_have_identity_date_provision_url(registry):
    for src in registry.all():
        assert src.issuer and src.title and src.date and src.provision
        assert src.url.startswith("https://")


def test_retrieve_puts_required_sources_first(registry):
    ch = chapter_by_id("ch05")
    got = [s.id for s in registry.retrieve(ch)]
    assert got[: len(ch["required_sources"])] == ch["required_sources"]


# ---------- mock provider ----------

def test_mock_is_deterministic():
    a = _mock_draft("ch04", 0)
    b = _mock_draft("ch04", 0)
    assert a == b


def test_mock_first_draft_omits_element_then_fixes_it():
    first = {s["element"] for s in _mock_draft("ch04", 0)["sections"]}
    second = {s["element"] for s in _mock_draft("ch04", 1)["sections"]}
    assert "notify_crisis_lead" not in first
    assert "notify_crisis_lead" in second


def test_all_mock_chapters_match_schema():
    for ch in chapters_spec()["chapters"]:
        assert validate_draft(_mock_draft(ch["id"])) == []


# ---------- reviewers ----------

def test_full_mock_chapters_pass_review(registry):
    for ch in chapters_spec()["chapters"]:
        issues, score = review_chapter(_mock_draft(ch["id"]), ch, registry)
        assert score["passed"], (ch["id"], [i.message for i in issues])


def test_unknown_citation_is_blocking(registry):
    ch = chapter_by_id("ch06")
    draft = _mock_draft("ch06")
    draft["sections"][0]["citations"].append("MADE-UP-LAW-99")
    issues, score = review_chapter(draft, ch, registry)
    assert any(i.code == "unknown_citation" and i.blocking for i in issues)
    assert not score["passed"]


def test_uncited_legal_claim_is_flagged(registry):
    ch = chapter_by_id("ch06")
    draft = _mock_draft("ch06")
    draft["sections"][1]["citations"] = []  # Section 115 paragraph with no citation
    issues = ComplianceReviewer(registry).review(draft, ch)
    assert any(i.code == "uncited_legal_claim" for i in issues)


def test_harmful_method_detail_blocks():
    ch = chapter_by_id("ch04")
    draft = _mock_draft("ch04")
    draft["sections"][0]["text"] += " The person was found near a noose."
    issues = SafetyReviewer().review(draft, ch)
    assert any(i.code == "harmful_content" and i.blocking for i in issues)


def test_stigmatising_language_is_flagged_but_negated_secrecy_is_not():
    ch = chapter_by_id("ch07")
    draft = _mock_draft("ch07")
    # The mock text says staff "must not promise absolute secrecy" - that is correct guidance.
    assert not any(i.code == "secrecy_promise" for i in SafetyReviewer().review(draft, ch))
    draft["sections"][0]["text"] += " A student committed suicide last year."
    draft["sections"][1]["text"] += " Staff should promise complete confidentiality."
    codes = {i.code for i in SafetyReviewer().review(draft, ch)}
    assert {"stigmatising_language", "secrecy_promise"} <= codes


def test_emergency_chapter_requires_helplines():
    ch = chapter_by_id("ch04")
    draft = _mock_draft("ch04")
    for s in draft["sections"]:
        s["text"] = s["text"].replace("112", "the emergency number").replace("14416", "").replace("Tele-MANAS", "a helpline")
    codes = {i.code for i in SafetyReviewer().review(draft, ch)}
    assert {"missing_emergency_number", "missing_helpline"} <= codes


def test_schema_rejects_bad_draft():
    bad = {"chapter_id": "ch1", "title": "x", "sections": [{"element": "A", "heading": "", "text": "short"}]}
    errs = validate_draft(bad)
    assert errs and any("missing required field 'steps'" in e for e in errs)


# ---------- agents ----------

def test_extract_json_handles_fences_and_prose():
    assert extract_json('Sure!\n```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('noise {"b": [1, 2]} trailing') == {"b": [1, 2]}


class FlakyProvider(LLMProvider):
    """Returns prose first, valid JSON second: exercises the parse-retry path."""

    name = "flaky"

    def __init__(self):
        super().__init__(model="flaky")
        self.calls = 0

    def complete(self, system, user, meta):
        self.calls += 1
        if self.calls == 1:
            return "Here is your chapter, I hope it helps!"
        return MockProvider().complete(system, user, {**meta, "attempt": 1})


def test_drafter_retries_on_invalid_json(registry):
    ch = chapter_by_id("ch02")
    prov = FlakyProvider()
    log = CallLog()
    draft = DrafterAgent(prov, log).draft(ch, "brief", registry.retrieve(ch), "Org")
    assert draft["chapter_id"] == "ch02"
    assert prov.calls == 2
    assert [e["ok"] for e in log.entries] == [False, True]
    assert "Reply again with ONLY the JSON object" not in str(log.entries)  # prompts are hashed, not logged


# ---------- pipeline & CLI ----------

def test_pipeline_end_to_end(tmp_path):
    result = run_pipeline(MockProvider(), out_dir=tmp_path, verbose=False)
    rep = result.report
    assert rep["all_passed"] and rep["document_score"] >= 80
    revised = {c["chapter_id"] for c in rep["chapters"] if c["revisions"] > 0}
    assert revised == {"ch04", "ch07"}
    for name in ("sop.md", "sop.json", "run_report.json", "run_report.md", "llm_calls.jsonl"):
        assert (tmp_path / name).exists()
    md = (tmp_path / "sop.md").read_text(encoding="utf-8")
    assert "call 112" in md and "14416" in md and "## References" in md
    # every cited id is listed in references
    doc = json.loads((tmp_path / "sop.json").read_text(encoding="utf-8"))
    cited = {c for ch in doc["chapters"] for s in ch["sections"] for c in s["citations"]}
    assert cited == {r["id"] for r in doc["references"]}


def test_pipeline_output_is_deterministic(tmp_path):
    a = run_pipeline(MockProvider(), out_dir=tmp_path / "a", verbose=False)
    b = run_pipeline(MockProvider(), out_dir=tmp_path / "b", verbose=False)
    assert (tmp_path / "a" / "sop.md").read_text() == (tmp_path / "b" / "sop.md").read_text()
    assert a.document == b.document


def test_chapter_subset(tmp_path):
    res = run_pipeline(MockProvider(), chapter_ids=["ch04", "ch05"], out_dir=None, verbose=False)
    assert [c["chapter_id"] for c in res.document["chapters"]] == ["ch04", "ch05"]


def test_failing_chapter_reports_failure_when_no_revisions(tmp_path):
    res = run_pipeline(MockProvider(), chapter_ids=["ch04"], max_revisions=0, out_dir=None, verbose=False)
    assert res.report["chapters"][0]["status"] == "failed"
    assert not res.report["all_passed"]


def test_cli_run_and_validate(tmp_path, capsys):
    assert cli_main(["run", "--out", str(tmp_path), "--quiet"]) == 0
    assert cli_main(["validate", str(tmp_path / "sop.json")]) == 0
    assert cli_main(["sources", "--check"]) == 0
    assert "PASS ch10" in capsys.readouterr().out


def test_missing_api_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="OPENAI_API_KEY"):
        get_provider("openai")


def test_openai_compatible_provider_against_local_fake_server(monkeypatch):
    """Spin up a tiny local HTTP server that speaks the chat-completions shape."""
    reply = json.dumps({"summary": "ok 112 14416"})

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert body["messages"][0]["role"] == "system"
            out = json.dumps({"choices": [{"message": {"content": reply}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("OPENAI_API_KEY", "test")
        monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
        monkeypatch.delenv("HTTP_PROXY", raising=False)
        monkeypatch.delenv("HTTPS_PROXY", raising=False)
        monkeypatch.delenv("http_proxy", raising=False)
        monkeypatch.delenv("https_proxy", raising=False)
        monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
        prov = get_provider("openai", model="fake")
        assert prov.complete("sys", "user", {}) == reply
    finally:
        server.shutdown()


def test_mock_content_has_no_unknown_citations(registry):
    for cid, fx in mock_content()["chapters"].items():
        for s in fx["sections"]:
            for c in s["citations"]:
                assert c in registry, (cid, c)
