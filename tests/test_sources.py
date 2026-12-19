from __future__ import annotations

import json

from scholar.sources import model, providers
from scholar.sources.net import Fetcher
from scholar.study import check_synthesis

from .conftest import FIXTURES, RETRACTED_DOI, new_question


def research_ready(client) -> dict:
    q = new_question(client)
    client.post(f"/api/questions/{q['id']}/frame")
    client.post(f"/api/questions/{q['id']}/frame/apply", json={"title": "Do naps beat coffee for afternoon focus?",
                                                              "predictions": ["Better, worse or the same?"]})
    client.put(f"/api/questions/{q['id']}/predictions", json={"predictions": [{"prompt": "Better, worse or the same?",
                                                                                 "guess": "Better", "confidence": 70}]})
    client.post(f"/api/questions/{q['id']}/predictions/lock")
    return q


# -- providers -------------------------------------------------------------------------------------

def test_openalex_mapping_and_abstract():
    data = json.loads((FIXTURES / "openalex_search.json").read_text(encoding="utf-8"))
    c = providers.openalex_work(data["results"][0])
    assert c.key == "doi:10.1016/0031-9384(94)90266-6" and c.venue == "Physiology & Behavior" and c.venue_type == "journal"
    assert c.cited_by == 77 and c.funders == ["U.S. Department of Veterans Affairs"] and not c.retracted
    assert providers.openalex_abstract({"world": [1], "hello": [0]}) == "hello world"


def test_europepmc_types_give_tiers():
    data = json.loads((FIXTURES / "europepmc_search.json").read_text(encoding="utf-8"))
    cands = [providers.europepmc_record(r) for r in data["resultList"]["result"]]
    assert model.tier_of(cands[1]) == "synthesis"  # Meta-Analysis / Systematic Review
    assert model.tier_of(cands[0]) == "guideline"
    assert all("<" not in c.abstract for c in cands)


def test_arxiv_is_always_a_preprint():
    cands = providers.arxiv_feed((FIXTURES / "arxiv_search.xml").read_text(encoding="utf-8"))
    assert cands and all(model.tier_of(c) == "preprint" for c in cands)
    assert any(f["code"] == "preprint" for f in model.flags(cands[0], "preprint", 2026))


def test_s2_types_and_preprints():
    data = json.loads((FIXTURES / "s2_search.json").read_text(encoding="utf-8"))
    a, b = (providers.s2_paper(p) for p in data["data"])
    assert a.tldr and a.influential == 4
    assert model.tier_of(b) == "synthesis" and b.venue_type == "preprint-server"


def test_crossref_updates_report_retraction(web):
    ups = providers.crossref_updates(web.fetcher, RETRACTED_DOI)
    assert {"retraction", "correction"} <= {u["type"] for u in ups}


def test_dedupe_merges_same_doi_and_title():
    a = model.Candidate(key="doi:10.1/x", title="Naps and focus", doi="10.1/x", year=2020, cited_by=5, providers=["openalex"], relevance=1)
    b = model.Candidate(key="epmc:MED:1", title="Naps and focus.", doi="10.1/X", year=2020, abstract="Longer abstract.",
                        pub_types=["Randomized Controlled Trial"], providers=["europepmc"], relevance=0.5)
    c = model.Candidate(key="s2:z", title="Naps   and FOCUS", year=2020, cited_by=9, providers=["semanticscholar"], relevance=0.5)
    out = model.dedupe([a, b, c])
    assert len(out) == 1
    m = out[0]
    assert m.abstract == "Longer abstract." and m.cited_by == 9 and m.relevance == 2.0
    assert set(m.providers) == {"openalex", "europepmc", "semanticscholar"} and model.tier_of(m) == "trial"


def test_cochrane_reviews_are_syntheses():
    c = model.Candidate(key="k", title="Interventions for sleepiness at work", venue="Cochrane Database of Systematic Reviews",
                        pub_types=["review"])
    assert model.tier_of(c) == "synthesis"


def test_flags():
    c = model.Candidate(key="k", title="t", year=1990, funders=["Acme Pharmaceuticals Inc", "NIH"],
                        updates=[{"type": "expression_of_concern"}])
    codes = {f["code"] for f in model.flags(c, "trial", 2026)}
    assert {"industry", "concern", "old"} <= codes


def test_cache_never_keys_on_api_key(tmp_path):
    import httpx
    calls = []
    f = Fetcher(tmp_path, httpx.Client(transport=httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200, json={"ok": 1}))))
    f.get("https://api.openalex.org/works", {"search": "x", "api_key": "SECRET1"})
    f.get("https://api.openalex.org/works", {"search": "x", "api_key": "SECRET1"})
    assert len(calls) == 1  # second from cache
    assert not any("SECRET1" in p.name for p in tmp_path.iterdir())


# -- citation checking ------------------------------------------------------------------------------

def test_check_synthesis_drops_unknown_sources():
    from .conftest import sample_synthesis
    syn, dropped = check_synthesis(sample_synthesis().model_dump(), {"S1", "S2", "S3"}, "S1")
    assert "S99" not in syn["summary"] and "[S1, S2]" in syn["summary"]
    assert [f["claim"] for f in syn["findings"]] == ["Naps and caffeine both improve night-time performance."]
    assert syn["disagreements"] == []  # one side lost its only source
    assert [r["source"] for r in syn["reading_list"]] == ["S2"] and syn["reading_list"][0]["role"] == "start_here"
    assert dropped >= 4


# -- the research job -----------------------------------------------------------------------------

def test_research_requires_predictions_first(client):
    q = new_question(client)
    r = client.post(f"/api/questions/{q['id']}/research", json={})
    assert r.status_code == 409
    r = client.post(f"/api/questions/{q['id']}/research", json={"skip_prediction": True})
    assert r.json()["job"]["state"] == "done", r.text
    assert client.get(f"/api/questions/{q['id']}").json()["question"]["predicted_at"]


def test_research_end_to_end(client, web, fake_claude):
    q = research_ready(client)
    job = client.post(f"/api/questions/{q['id']}/research", json={}).json()["job"]
    assert job["state"] == "done", job
    d = client.get(f"/api/questions/{q['id']}").json()
    rep, syn, sources = d["question"]["research"], d["question"]["synthesis"], d["sources"]

    # searched OpenAlex and Europe PMC (biomedical), skipped arXiv (field) and Semantic Scholar (no key)
    assert rep["providers"]["openalex"]["status"] == "ok" and rep["providers"]["europepmc"]["status"] == "ok"
    assert rep["providers"]["semanticscholar"]["status"] == "skipped" and rep["providers"]["arxiv"]["status"] == "skipped"
    assert not any(r.url.host in ("api.semanticscholar.org", "export.arxiv.org") for r in web.requests)
    assert rep["overview"]["title"] == "Nap"

    # retracted works never reach Claude or the list, and are reported
    reasons = {(e["doi"] or "").lower(): e["reason"] for e in rep["excluded"]}
    assert reasons.get(RETRACTED_DOI) == "retracted"
    assert len(rep["excluded"]) >= 2
    assert all(RETRACTED_DOI not in (s["doi"] or "") for s in sources)
    labels = [s["label"] for s in sources]
    assert labels[0] == "S1" and len(labels) == rep["shortlisted"] <= 22

    # Claude saw only those sources; invented ids were removed
    synth_call = next(c for c in fake_claude.calls if c["feature"] == "synthesise")
    assert "<sources>" in synth_call["user"] and "[S1]" in synth_call["user"]
    assert RETRACTED_DOI not in synth_call["user"].lower()
    assert "S99" not in syn["summary"] and syn["dropped_citations"] >= 4
    assert all(set(f["sources"]) <= set(labels) for f in syn["findings"])
    s1 = next(s for s in sources if s["label"] == "S1")
    assert s1["appraisal"]["who"] == "12 healthy adults"

    # no personal details in any request
    for r in web.requests:
        assert "@" not in str(r.url) and "Scholar/" in r.headers.get("user-agent", "")

    lib = client.get("/api/sources").json()["sources"]
    assert len(lib) == len(sources) and lib[0]["used_by"] == 1
    one = client.get(f"/api/sources/{s1['id']}").json()
    assert one["questions"][0]["id"] == q["id"]


def test_research_with_keys_uses_semantic_scholar(client, web):
    client.put("/api/settings", json={"s2_key": "abc123", "openalex_key": "oa-key"})
    s = client.get("/api/settings").json()["settings"]
    assert "s2_key" not in s and s["has_s2_key"] and s["has_openalex_key"]  # keys never go back to the UI
    q = research_ready(client)
    client.post(f"/api/questions/{q['id']}/research", json={})
    s2 = [r for r in web.requests if r.url.host == "api.semanticscholar.org"]
    assert s2 and s2[0].headers["x-api-key"] == "abc123"
    oa = [r for r in web.requests if r.url.host == "api.openalex.org"]
    assert "api_key=oa-key" in str(oa[0].url)


def test_research_reports_provider_failure(client, web):
    web.fail = {"api.openalex.org": 429, "www.ebi.ac.uk": 503}
    q = research_ready(client)
    job = client.post(f"/api/questions/{q['id']}/research", json={}).json()["job"]
    assert job["state"] == "failed" and "No sources found" in job["error"] and "rate limited" in job["error"]


def test_store_migrates_old_database(tmp_path):
    import sqlite3

    from scholar.store import Store
    db = tmp_path / "old.sqlite3"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE questions (id INTEGER PRIMARY KEY, topic_id INTEGER, parent_id INTEGER, text TEXT, title TEXT,"
                " stage TEXT, why TEXT, known TEXT, goal TEXT, frame TEXT, sub_questions TEXT, predictions TEXT,"
                " overall_guess TEXT, overall_confidence INTEGER, predicted_at TEXT, answer TEXT, answered_at TEXT,"
                " created_at TEXT, updated_at TEXT)")
    con.commit()
    con.close()
    s = Store(db)
    cols = {r["name"] for r in s.all("PRAGMA table_info(questions)")}
    assert {"research", "synthesis"} <= cols
    s.close()


# -- web pages (Tavily) ------------------------------------------------------------------------------

def test_tavily_mapping_https_only():
    data = json.loads((FIXTURES / "tavily_search.json").read_text(encoding="utf-8"))
    out = [c for c in (providers.tavily_result(r) for r in data["results"]) if c]
    assert all(c.url.startswith("https://") for c in out) and len(out) == 4
    c = out[0]
    assert c.venue_type == "web" and c.venue == "example-learning.org" and c.year == 2024
    assert model.tier_of(c) == "web" and any(f["code"] == "web" for f in model.flags(c, "web", 2026))
    assert out[1].key == "web:https://learning.example.ac.uk/tips"  # fragment dropped


def test_post_cache_never_keys_on_api_key(tmp_path):
    import httpx
    calls = []
    f = Fetcher(tmp_path, httpx.Client(transport=httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200, json={"results": []}))))
    providers.tavily_search(f, "naps", "tvly-SECRET1")
    providers.tavily_search(f, "naps", "tvly-SECRET1")
    assert len(calls) == 1 and calls[0].headers["authorization"] == "Bearer tvly-SECRET1"
    assert b"SECRET1" not in calls[0].content
    assert not any("SECRET1" in p.name or "SECRET1" in p.read_text(encoding="utf-8") for p in tmp_path.iterdir())


def test_web_sources_need_key_and_switch(client, web):
    client.put("/api/settings", json={"tavily_key": "tvly-abc123"})  # key but switched off
    s = client.get("/api/settings").json()["settings"]
    assert "tavily_key" not in s and s["has_tavily_key"] and s["web_sources"] is False
    q = research_ready(client)
    client.post(f"/api/questions/{q['id']}/research", json={})
    assert not any(r.url.host == "api.tavily.com" for r in web.requests)
    rep = client.get(f"/api/questions/{q['id']}").json()["question"]["research"]
    assert rep["providers"]["web"]["status"] == "skipped"


def test_web_sources_are_capped_and_flagged(client, web, fake_claude):
    client.put("/api/settings", json={"tavily_key": "tvly-abc123", "web_sources": True})
    q = research_ready(client)
    job = client.post(f"/api/questions/{q['id']}/research", json={}).json()["job"]
    assert job["state"] == "done", job
    tav = [r for r in web.requests if r.url.host == "api.tavily.com"]
    assert 1 <= len(tav) <= 2 and tav[0].headers["authorization"] == "Bearer tvly-abc123"
    body = json.loads(tav[0].content)
    assert "tvly-abc123" not in tav[0].content.decode() and "reddit.com" in body["exclude_domains"]
    sources = client.get(f"/api/questions/{q['id']}").json()["sources"]
    webs = [s for s in sources if s["tier"] == "web"]
    assert 1 <= len(webs) <= 3 and len(sources) > len(webs)
    assert all(any(f["code"] == "web" for f in s["flags"]) for s in webs)
    assert all(s["url"].startswith("https://") for s in webs)
    synth = next(c for c in fake_claude.calls if c["feature"] == "synthesise")
    assert "web" in synth["system"].lower() and "not research" in synth["system"]
