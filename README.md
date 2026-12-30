# reviewctx

Prior-art briefings for Bitcoin code reviewers.

Review is a bottleneck in Bitcoin open-source development, and a reviewer opening a pull request often has to reconstruct context by hand: earlier PRs that touched the same code, approaches that were tried and rejected, related issues, BIPs, and mailing list or Delving Bitcoin threads. `reviewctx` retrieves that history and presents it as a short, fully cited briefing.

> **Status: early work in progress.** The data pipeline and evaluation groundwork exist. Briefing generation and the MCP server are planned, not built.

## Principles

- **Read-only.** The tool never posts, comments, or opens PRs anywhere.
- **No generated review opinions.** It surfaces existing material for a human to read. Bitcoin Core's AI policy discourages AI-generated comments in communication with maintainers, and this project is designed around that.
- **Every claim is cited.** Anything without a link to its source is dropped.
- **Honest about gaps.** If no prior art is found, the briefing says so.

## What works today

Pilot repository: [`bitcoindevkit/bdk_wallet`](https://github.com/bitcoindevkit/bdk_wallet)

- `fetch` pulls merged PRs (files, reviews, review comments, issue comments) and caches them locally as JSON.
- `refs` extracts references that reviewers cite in discussion (PRs and issues, BIPs, Delving Bitcoin and mailing list links) and writes a CSV for manual labeling.
- Leakage rules keep the ground truth honest: references already in the PR description, newer items, self-references, "closes" lines, bot comments, quoted text, and code blocks are excluded.

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install requests pytest

export GITHUB_TOKEN=...   # fine-grained token, public repos read-only

python3 bitcoin_review.py fetch bitcoindevkit/bdk_wallet --n 100
python3 bitcoin_review.py refs bitcoindevkit/bdk_wallet
pytest -v
```

Fetched data is cached under `data/` (not committed) and `fetch` resumes where it left off. Re-running `refs` overwrites the CSV, so label a copy.

## How it will be evaluated

The ground truth comes from history: for each merged PR, the earlier items that human reviewers cited in discussion. The tool is given only what existed when the PR opened, and the metrics are recall and precision of the cited items, plus a faithfulness check that every quote matches its source. Full design in [`docs/spec.md`](docs/spec.md).

## Roadmap

1. Data pipeline and reference extraction (done)
2. Manual labeling and noise-rate measurement
3. Retrieval: file history, keyword, and embedding search
4. Briefing generation with citation checking
5. Evals against the historical ground truth
6. Read-only MCP server

## License

TBD
