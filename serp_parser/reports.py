"""Read models shared by the Google Sheets export and the dashboard."""

from __future__ import annotations

import json

from .db import Database

SERP_COLUMNS = ["date", "keyword", "cluster", "position", "url", "domain", "title", "relevant", "site_type",
                "confidence", "brands", "contact_email", "contact_url", "reason"]

SITE_COLUMNS = ["domain", "url", "relevant", "site_type", "confidence", "brands", "affiliate_targets",
                "contact_email", "contact_url", "contact_source", "reason", "keywords_today", "best_position_today",
                "first_seen", "last_seen", "fetch_status", "label_source", "labeled_at"]


def _relevant(v) -> str:
    return "" if v is None else ("yes" if v else "no")


def _brands(raw: str | None) -> str:
    return ", ".join(json.loads(raw)) if raw else ""


def latest_date(db: Database) -> str | None:
    row = db.query("SELECT MAX(run_date) AS d FROM serp_results")
    return row[0]["d"] if row else None


def serp_rows(db: Database, date: str | None = None) -> list[dict]:
    where, params = ("WHERE s.run_date = ?", (date,)) if date else ("", ())
    rows = db.query(
        f"""
        SELECT s.run_date AS date, s.keyword, k.cluster, s.position, s.url, s.domain, s.title,
               l.relevant, l.site_type, l.confidence, l.brands, l.contact_email, l.contact_url, l.reason
        FROM serp_results s
        LEFT JOIN keywords k ON k.keyword = s.keyword
        LEFT JOIN labels l ON l.url = s.url
        {where}
        ORDER BY s.run_date DESC, k.rowid, s.keyword, s.position
        """,
        params,
    )
    out = []
    for r in rows:
        d = dict(r)
        d["relevant"] = _relevant(d["relevant"])
        d["brands"] = _brands(d["brands"])
        d["confidence"] = round(d["confidence"], 2) if d["confidence"] is not None else ""
        out.append({c: ("" if d.get(c) is None else d[c]) for c in SERP_COLUMNS})
    return out


def site_rows(db: Database) -> list[dict]:
    today = latest_date(db)
    rows = db.query(
        """
        WITH seen AS (
            SELECT url, MIN(domain) AS domain, MIN(run_date) AS first_seen, MAX(run_date) AS last_seen
            FROM serp_results GROUP BY url
        ),
        today AS (
            SELECT url, GROUP_CONCAT(keyword || ' #' || position, '; ') AS keywords_today,
                   MIN(position) AS best_position_today
            FROM (SELECT * FROM serp_results WHERE run_date = ? ORDER BY position) GROUP BY url
        ),
        aff AS (
            SELECT url, GROUP_CONCAT(DISTINCT COALESCE(brand, final_domain)) AS affiliate_targets
            FROM affiliate_links WHERE status = 'resolved' GROUP BY url
        )
        SELECT seen.domain, seen.url, l.relevant, l.site_type, l.confidence, l.brands, aff.affiliate_targets,
               l.contact_email, l.contact_url, l.contact_source, l.reason, today.keywords_today,
               today.best_position_today, seen.first_seen, seen.last_seen, p.fetch_status, l.label_source,
               l.labeled_at
        FROM seen
        LEFT JOIN labels l ON l.url = seen.url
        LEFT JOIN today ON today.url = seen.url
        LEFT JOIN aff ON aff.url = seen.url
        LEFT JOIN pages p ON p.url = seen.url
        ORDER BY (l.relevant IS 1) DESC, today.best_position_today IS NULL, today.best_position_today, seen.domain
        """,
        (today,),
    )
    out = []
    for r in rows:
        d = dict(r)
        d["relevant"] = _relevant(d["relevant"])
        d["brands"] = _brands(d["brands"])
        d["confidence"] = round(d["confidence"], 2) if d["confidence"] is not None else ""
        out.append({c: ("" if d.get(c) is None else d[c]) for c in SITE_COLUMNS})
    return out


def position_history(db: Database, last_n_dates: int = 60) -> tuple[list[str], list[dict]]:
    """Pivot: one row per (keyword, url), one column per date with the position (blank = not in top-10)."""
    dates = [r["run_date"] for r in db.query(
        "SELECT DISTINCT run_date FROM serp_results ORDER BY run_date DESC LIMIT ?", (last_n_dates,))][::-1]
    if not dates:
        return ["keyword", "domain", "url"], []
    marks = ",".join("?" * len(dates))
    rows = db.query(
        f"SELECT keyword, url, domain, run_date, position FROM serp_results WHERE run_date IN ({marks})", dates)
    table: dict[tuple[str, str], dict] = {}
    for r in rows:
        key = (r["keyword"], r["url"])
        entry = table.setdefault(key, {"keyword": r["keyword"], "domain": r["domain"], "url": r["url"]})
        entry[r["run_date"]] = r["position"]
    last = dates[-1]
    ordered = sorted(table.values(), key=lambda e: (e["keyword"], e.get(last) or 99, e["domain"]))
    header = ["keyword", "domain", "url", *dates]
    if len(dates) >= 2:
        prev = dates[-2]
        header.append("change")
        for e in ordered:
            a, b = e.get(prev), e.get(last)
            e["change"] = ("new" if b and not a else "out" if a and not b else (a - b) if a and b else "")
    return header, [{c: e.get(c, "") for c in header} for e in ordered]
