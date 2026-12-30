#!/usr/bin/env python3
"""Week 1: pull merged PRs from a pilot repo, extract references, write a labeling CSV.

Usage:
  export GITHUB_TOKEN=...   # fine-grained token, public repo read-only is enough
  python week1.py fetch rust-bitcoin/rust-bitcoin --n 100
  python week1.py fetch bitcoindevkit/bdk_wallet --n 100
  python week1.py refs  rust-bitcoin/rust-bitcoin
  python week1.py refs  bitcoindevkit/bdk_wallet

Raw API responses are cached under data/<owner>__<repo>/<pr>.json, so re-running
never re-fetches a PR you already have.
"""
import argparse, csv, json, os, re, statistics, sys, time
from collections import Counter
from pathlib import Path

import requests

API = "https://api.github.com"
S = requests.Session()
S.headers["Accept"] = "application/vnd.github+json"
if os.environ.get("GITHUB_TOKEN"):
    S.headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"


def get(url, params=None):
    """GET with simple rate-limit handling. Returns parsed JSON."""
    while True:
        r = S.get(url, params=params, timeout=30)
        if r.status_code in (403, 429) and r.headers.get("X-RateLimit-Remaining") == "0":
            wait = max(int(r.headers.get("X-RateLimit-Reset", 0)) - time.time(), 5)
            print(f"rate limited, sleeping {wait:.0f}s", file=sys.stderr)
            time.sleep(wait + 1)
            continue
        r.raise_for_status()
        return r.json()


def get_all(url, per_page=100, max_pages=10):
    out = []
    for page in range(1, max_pages + 1):
        chunk = get(url, {"per_page": per_page, "page": page})
        out += chunk
        if len(chunk) < per_page:
            break
    return out


KNOWN_BOTS = {"coveralls", "codecov", "codecov-commenter", "github-actions",
              "dependabot", "renovate", "netlify", "vercel"}


def is_human(user):
    if not user:
        return False
    login = user["login"].lower()
    return user.get("type") != "Bot" and not login.endswith("[bot]") and login not in KNOWN_BOTS


def human_comment_count(pr):
    n = sum(1 for c in pr["issue_comments"] + pr["review_comments"] if is_human(c.get("user")))
    return n + sum(1 for r in pr["reviews"] if is_human(r.get("user")) and r.get("body"))


def fetch(repo, n, max_candidates, min_comments):
    d = Path("data") / repo.replace("/", "__")
    d.mkdir(parents=True, exist_ok=True)
    kept = len([p for p in d.glob("*.json")])
    page = 1
    seen = 0
    while kept < n and seen < max_candidates:
        listing = get(f"{API}/repos/{repo}/pulls",
                      {"state": "closed", "sort": "updated", "direction": "desc",
                       "per_page": 50, "page": page})
        if not listing:
            break
        page += 1
        for p in listing:
            if kept >= n or seen >= max_candidates:
                break
            if not p.get("merged_at") or not is_human(p["user"]):
                continue
            seen += 1
            f = d / f"{p['number']}.json"
            if f.exists():
                continue
            num = p["number"]
            pr = {
                "meta": p,
                "files": get_all(f"{API}/repos/{repo}/pulls/{num}/files"),
                "review_comments": get_all(f"{API}/repos/{repo}/pulls/{num}/comments"),
                "reviews": get_all(f"{API}/repos/{repo}/pulls/{num}/reviews"),
                "issue_comments": get_all(f"{API}/repos/{repo}/issues/{num}/comments"),
            }
            if human_comment_count(pr) < min_comments:
                continue  # no discussion means no reference set; skip
            f.write_text(json.dumps(pr))
            kept += 1
            print(f"saved #{num} ({kept}/{n})")


# ---- reference extraction -------------------------------------------------

RE_URL = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+)/(?:pull|issues)/(\d+)")
RE_HASH = re.compile(r"(?<![\w/&])#(\d{1,6})\b")
RE_BIP = re.compile(r"(?<![\w/.-])BIP[-\s]?(\d{1,4})\b(?!\.\w)", re.I)
RE_DELVING = re.compile(r"https://delvingbitcoin\.org/t/[^\s)>\]]+")
RE_MAIL = re.compile(r"https://(?:groups\.google\.com/g/bitcoindev|gnusha\.org|lists\.linuxfoundation\.org)/[^\s)>\]]+")
RE_CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s*$", re.I)


RE_FENCE = re.compile(r"```.*?```", re.S)
RE_HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)


def clean(text):
    """Drop text that is not the commenter's own words: HTML comments (PR templates),
    fenced code blocks, and quoted lines (> ...), which repeat someone else's text."""
    text = RE_HTML_COMMENT.sub(" ", text or "")
    text = RE_FENCE.sub(" ", text)
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith(">"))


def extract(text, repo):
    """Yield (key, kind, context) for every reference in text."""
    text = clean(text)
    spans = []
    for m in RE_URL.finditer(text):
        spans.append((m.start(), m.end(), f"{m.group(1)}/{m.group(2)}#{m.group(3)}", "github"))
    for m in RE_HASH.finditer(text):
        # skip a #123 that is part of a full URL already captured
        if any(s <= m.start() < e for s, e, _, _ in spans):
            continue
        spans.append((m.start(), m.end(), f"{repo}#{m.group(1)}", "github"))
    for m in RE_BIP.finditer(text):
        spans.append((m.start(), m.end(), f"BIP-{int(m.group(1)):04d}", "bip"))
    for m in RE_DELVING.finditer(text):
        spans.append((m.start(), m.end(), m.group(0), "delving"))
    for m in RE_MAIL.finditer(text):
        spans.append((m.start(), m.end(), m.group(0), "mailing_list"))
    for s, e, key, kind in spans:
        before = text[max(0, s - 25):s]
        if kind == "github" and RE_CLOSES.search(before):
            kind = "closes"
        ctx = text[max(0, s - 80):e + 80].replace("\n", " ")
        yield key, kind, ctx


def refs(repo):
    d = Path("data") / repo.replace("/", "__")
    rows, per_pr = [], {}
    for f in sorted(d.glob("*.json"), key=lambda p: int(p.stem)):
        pr = json.loads(f.read_text())
        num, author = pr["meta"]["number"], pr["meta"]["user"]["login"]
        body_keys = {k for k, _, _ in extract(pr["meta"].get("body"), repo)}
        found = {}
        comments = pr["issue_comments"] + pr["review_comments"] + [r for r in pr["reviews"] if r.get("body")]
        for c in comments:
            if not is_human(c.get("user")):
                continue
            role = "author" if c["user"]["login"] == author else "reviewer"
            for key, kind, ctx in extract(c["body"], repo):
                if key == f"{repo}#{num}" or kind == "closes":
                    continue
                if kind == "github" and key.startswith(repo + "#"):
                    if int(key.split("#")[1]) >= num:   # numbers are shared by PRs and issues,
                        continue                        # so a larger number is newer: not prior art
                if key in body_keys:
                    continue                            # already visible at PR-open time (query side)
                found.setdefault(key, (kind, role, ctx))
                if role == "reviewer":                  # prefer the reviewer role when both cite it
                    found[key] = (kind, role, ctx)
        per_pr[num] = found
        for key, (kind, role, ctx) in found.items():
            rows.append([num, key, kind, role, ctx, ""])

    out = Path(f"labels_{repo.replace('/', '__')}.csv")
    with out.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["pr", "reference", "kind", "cited_by", "context", "is_prior_art (y/n)"])
        w.writerows(rows)

    total = len(per_pr)
    if not total:
        print("no PRs cached; run fetch first")
        return
    with_any = sum(1 for v in per_pr.values() if v)
    with_rev = sum(1 for v in per_pr.values() if any(r == "reviewer" for _, r, _ in v.values()))
    kinds = Counter(k for v in per_pr.values() for k, _, _ in v.values())
    counts = [len(v) for v in per_pr.values() if v]
    print(f"\n{repo}: {total} PRs analysed")
    print(f"  with >=1 reference in discussion:        {with_any} ({with_any/total:.0%})")
    print(f"  with >=1 reference cited by a reviewer:  {with_rev} ({with_rev/total:.0%})")
    print(f"  reference kinds: {dict(kinds)}")
    if counts:
        print(f"  median references per PR (non-empty):    {statistics.median(counts)}")
    print(f"  wrote {out} for manual labeling")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("repo")
    f.add_argument("--n", type=int, default=100)
    f.add_argument("--max-candidates", type=int, default=400)
    f.add_argument("--min-comments", type=int, default=3)
    r = sub.add_parser("refs")
    r.add_argument("repo")
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch(a.repo, a.n, a.max_candidates, a.min_comments)
    else:
        refs(a.repo)
        