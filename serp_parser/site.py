"""Static web dashboard: one self-contained index.html built from SQLite, published to GitHub Pages.

Reviewers open it in a browser by link; nothing has to be installed or downloaded.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .cli import estimate_cost
from .config import PROJECT_ROOT
from .db import Database

TEMPLATE = PROJECT_ROOT / "serp_parser" / "site_template.html"


def _sheet_url() -> str:
    url = os.getenv("PUBLIC_SHEET_URL", "").strip()
    sheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
    if not url and sheet_id:
        url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit"
    return url


def collect(db: Database) -> dict:
    serp = [dict(r) for r in db.query(
        "SELECT run_date AS d, keyword AS k, position AS p, url AS u, domain AS dm, title AS t "
        "FROM serp_results ORDER BY run_date, keyword, position")]
    labels = {}
    for r in db.query("SELECT l.*, p.fetch_status, p.fetch_method FROM labels l LEFT JOIN pages p ON p.url = l.url"):
        d = dict(r)
        d["brands"] = json.loads(d["brands"]) if d["brands"] else []
        labels[d.pop("url")] = d
    aff: dict[str, list] = {}
    for r in db.query("SELECT url, anchor, brand, final_domain, hops, status FROM affiliate_links"):
        d = dict(r)
        aff.setdefault(d.pop("url"), []).append(d)
    keywords = [dict(r) for r in db.query("SELECT keyword, cluster FROM keywords ORDER BY rowid")]
    runs = []
    for r in db.query("SELECT * FROM runs ORDER BY started_at DESC LIMIT 60"):
        d = dict(r)
        d["cost"] = round(estimate_cost(d["serp_provider"] or "", d["llm_provider"] or "", d["serp_requests"] or 0,
                                        d["llm_input_tokens"] or 0, d["llm_output_tokens"] or 0), 4)
        runs.append(d)
    last_run_ids = [runs[0]["run_id"]] if runs else []
    errors = [dict(r) for r in db.query(
        "SELECT stage, target, message, at FROM errors WHERE run_id IN (%s) ORDER BY id DESC LIMIT 100"
        % ",".join("?" * len(last_run_ids)), last_run_ids)] if last_run_ids else []
    demo = not runs or runs[0]["serp_provider"] == "mock" or runs[0]["llm_provider"] == "mock"
    return {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "demo": demo,
        "sheet_url": _sheet_url(),
        "repo_url": os.getenv("REPO_URL", "https://github.com/madkitzune/serp-parser-mvp"),
        "keywords": keywords, "serp": serp, "labels": labels, "aff": aff, "runs": runs, "errors": errors,
    }


def build_site(db: Database, out_dir: Path) -> Path:
    data = json.dumps(collect(db), ensure_ascii=False, separators=(",", ":"))
    data = data.replace("</", "<\\/")  # keep page text from closing the <script> tag
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*__DATA__*/null", data)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(html, encoding="utf-8")
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    return out_dir / "index.html"
