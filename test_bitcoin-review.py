"""Run with: pytest -v   (from the folder containing bitcoin_review.py)"""
import csv
import json
from pathlib import Path

import pytest

import bitcoin_review as week1

REPO = "test/repo"


def user(login, bot=False):
    return {"login": login, "type": "Bot" if bot else "User"}


# ---------- extract(): what counts as a reference ----------

def kinds(text):
    return {(key, kind) for key, kind, _ in week1.extract(text, REPO)}


def test_extract_hash_and_url():
    got = kinds("see #12 and https://github.com/other/repo/pull/7")
    assert (f"{REPO}#12", "github") in got
    assert ("other/repo#7", "github") in got


# To be looked into
def test_extract_url_not_double_counted():
    # the #7 inside the URL must not also be read as a same-repo #7
    got = kinds("https://github.com/other/repo/pull/7")
    assert got == {("other/repo#7", "github")}


def test_extract_bip_variants():
    got = kinds("BIP-340, bip 32 and BIP341")
    assert {("BIP-0340", "bip"), ("BIP-0032", "bip"), ("BIP-0341", "bip")} <= got


def test_extract_external_discussion_links():
    got = kinds("https://delvingbitcoin.org/t/foo/1 and https://groups.google.com/g/bitcoindev/c/abc")
    assert {k for _, k in got} == {"delving", "mailing_list"}


def test_closes_keyword_is_tagged():
    assert (f"{REPO}#5", "closes") in kinds("Fixes #5")
    assert (f"{REPO}#5", "github") in kinds("Related to #5")


# ---------- refs(): filtering rules ----------

@pytest.fixture
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


def write_pr(num, body, comments):
    d = Path("data") / REPO.replace("/", "__")
    d.mkdir(parents=True, exist_ok=True)
    pr = {
        "meta": {"number": num, "user": user("alice"), "body": body},
        "files": [], "reviews": [], "review_comments": [], "issue_comments": comments,
    }
    (d / f"{num}.json").write_text(json.dumps(pr))


def run_refs():
    week1.refs(REPO)
    with open("labels_test__repo.csv") as fh:
        return list(csv.DictReader(fh))


def test_refs_filtering(workdir):
    write_pr(500, "Follow-up to #400. See BIP-340.", [
        {"user": user("bob"), "body": "Tried in #321, see also #400 and BIP-340."},   # 400/340 are in body -> dropped
        {"user": user("carol"), "body": "Fixes #310. Also #501 and #500."},          # closes, future, self -> dropped
        {"user": user("ci", bot=True), "body": "bump #99"},                          # bot -> dropped
    ])
    rows = run_refs()
    assert [r["reference"] for r in rows] == [f"{REPO}#321"]
    assert rows[0]["cited_by"] == "reviewer"


def test_refs_marks_author_vs_reviewer(workdir):
    write_pr(600, "", [
        {"user": user("alice"), "body": "Prior attempt: #100"},
        {"user": user("bob"), "body": "Prior attempt: #100"},
    ])
    rows = run_refs()
    assert len(rows) == 1 and rows[0]["cited_by"] == "reviewer"


# ---------- fetch(): behaviour against a faked GitHub API ----------

def test_fetch_filters_and_caches(workdir, monkeypatch):
    listing = [
        {"number": 10, "merged_at": "2026-01-01", "user": user("a")},   # keep
        {"number": 11, "merged_at": None, "user": user("a")},           # not merged
        {"number": 12, "merged_at": "2026-01-01", "user": user("a")},   # merged, no discussion
        {"number": 13, "merged_at": "2026-01-01", "user": user("dependabot[bot]", bot=True)},
    ]
    talky = [{"user": user("b"), "body": "x"}] * 3
    calls = {"get_all": 0}

    def fake_get(url, params=None):
        return listing if params and params.get("page") == 1 else []

    def fake_get_all(url, **kw):
        calls["get_all"] += 1
        num = int(url.split("/")[-2])
        if url.endswith("/issues/%d/comments" % num):
            return talky if num == 10 else []
        return []

    monkeypatch.setattr(week1, "get", fake_get)
    monkeypatch.setattr(week1, "get_all", fake_get_all)

    week1.fetch(REPO, n=5, max_candidates=10, min_comments=3)
    saved = sorted(p.name for p in (Path("data") / "test__repo").glob("*.json"))
    assert saved == ["10.json"]

    # a second run must hit the cache for #10 (only #12 is re-checked, 4 calls)
    before = calls["get_all"]
    week1.fetch(REPO, n=5, max_candidates=10, min_comments=3)
    assert calls["get_all"] - before == 4
