"""SQLite storage. SQLite is the source of truth; Google Sheets is a read-only export of it."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id        TEXT PRIMARY KEY,
    run_date      TEXT NOT NULL,
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    status        TEXT NOT NULL DEFAULT 'running',  -- running | ok | partial | failed
    serp_provider TEXT,
    llm_provider  TEXT,
    keywords      INTEGER DEFAULT 0,
    results       INTEGER DEFAULT 0,
    new_urls      INTEGER DEFAULT 0,
    labeled       INTEGER DEFAULT 0,
    errors        INTEGER DEFAULT 0,
    llm_input_tokens  INTEGER DEFAULT 0,
    llm_output_tokens INTEGER DEFAULT 0,
    serp_requests     INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS keywords (
    keyword TEXT PRIMARY KEY,
    cluster TEXT
);

-- One row per (keyword, day, position). A re-run on the same day replaces that day's rows,
-- a run on a new day adds a new snapshot: this table *is* the position history.
CREATE TABLE IF NOT EXISTS serp_results (
    keyword    TEXT NOT NULL,
    run_date   TEXT NOT NULL,
    position   INTEGER NOT NULL,
    url        TEXT NOT NULL,
    domain     TEXT NOT NULL,
    title      TEXT,
    snippet    TEXT,
    run_id     TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    PRIMARY KEY (keyword, run_date, position)
);
CREATE INDEX IF NOT EXISTS idx_serp_url ON serp_results(url);
CREATE INDEX IF NOT EXISTS idx_serp_domain ON serp_results(domain, run_date);

CREATE TABLE IF NOT EXISTS serp_raw (
    keyword   TEXT NOT NULL,
    run_date  TEXT NOT NULL,
    provider  TEXT NOT NULL,
    payload   TEXT NOT NULL,
    run_id    TEXT NOT NULL,
    PRIMARY KEY (keyword, run_date)
);

CREATE TABLE IF NOT EXISTS pages (
    url           TEXT PRIMARY KEY,
    domain        TEXT NOT NULL,
    final_url     TEXT,
    fetch_status  TEXT NOT NULL,  -- ok | fetch_failed
    fetch_method  TEXT,           -- httpx | jina | playwright
    http_status   INTEGER,
    title         TEXT,
    error         TEXT,
    fetched_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS labels (
    url            TEXT PRIMARY KEY,
    relevant       INTEGER,       -- 1 / 0 / NULL (unknown: page could not be fetched)
    site_type      TEXT,
    confidence     REAL,
    reason         TEXT,
    brands         TEXT,          -- JSON list of brand names verified in page text
    contact_email  TEXT,
    contact_url    TEXT,
    contact_source TEXT,          -- page | contact_page | url_only | same_site | none
    label_source   TEXT,          -- llm | rule | fetch_failed
    llm_provider   TEXT,
    llm_model      TEXT,
    prompt_version TEXT,
    labeled_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS affiliate_links (
    url          TEXT NOT NULL,   -- page the link was found on
    href         TEXT NOT NULL,
    anchor       TEXT,
    final_url    TEXT,
    final_domain TEXT,
    brand        TEXT,
    hops         INTEGER,
    status       TEXT,            -- resolved | failed | skipped
    checked_at   TEXT NOT NULL,
    PRIMARY KEY (url, href)
);

CREATE TABLE IF NOT EXISTS errors (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id   TEXT,
    stage    TEXT NOT NULL,       -- serp | fetch | llm | redirect | export
    target   TEXT,
    message  TEXT NOT NULL,
    at       TEXT NOT NULL
);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self.conn
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        return list(self.conn.execute(sql, tuple(params)))

    # --- runs ---------------------------------------------------------------
    def start_run(self, run_id: str, run_date: str, serp_provider: str, llm_provider: str) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO runs(run_id, run_date, started_at, serp_provider, llm_provider) VALUES (?,?,?,?,?)",
                (run_id, run_date, utcnow(), serp_provider, llm_provider),
            )

    def finish_run(self, run_id: str, status: str, **counters: int) -> None:
        cols = ", ".join(f"{k} = ?" for k in counters)
        sql = f"UPDATE runs SET status = ?, finished_at = ?{', ' + cols if cols else ''} WHERE run_id = ?"
        with self.tx() as c:
            c.execute(sql, (status, utcnow(), *counters.values(), run_id))

    def inherit_domain_contacts(self) -> int:
        """Pages we could not download get the contact found on another page of the same site."""
        with self.tx() as c:
            cur = c.execute(
                """
                UPDATE labels AS l SET
                    contact_email = src.contact_email, contact_url = src.contact_url, contact_source = 'same_site'
                FROM (
                    SELECT p.domain, MAX(l2.contact_email) AS contact_email, MAX(l2.contact_url) AS contact_url
                    FROM labels l2 JOIN pages p ON p.url = l2.url
                    WHERE l2.label_source = 'llm' AND (l2.contact_email IS NOT NULL OR l2.contact_url IS NOT NULL)
                    GROUP BY p.domain
                ) AS src, pages AS pg
                WHERE pg.url = l.url AND pg.domain = src.domain
                  AND l.label_source = 'snippet' AND l.contact_email IS NULL AND l.contact_url IS NULL
                """
            )
            return cur.rowcount

    def purge_mock_data(self) -> int:
        """Drop everything produced by demo (mock) runs, so real data never mixes with fixtures."""
        mock_runs = [r["run_id"] for r in self.query(
            "SELECT run_id FROM runs WHERE serp_provider = 'mock' OR llm_provider = 'mock'")]
        if not mock_runs:
            return 0
        marks = ",".join("?" * len(mock_runs))
        with self.tx() as c:
            c.execute(f"DELETE FROM serp_results WHERE run_id IN ({marks})", mock_runs)
            c.execute(f"DELETE FROM serp_raw WHERE run_id IN ({marks})", mock_runs)
            c.execute(f"DELETE FROM errors WHERE run_id IN ({marks})", mock_runs)
            c.execute(f"DELETE FROM runs WHERE run_id IN ({marks})", mock_runs)
            c.execute("DELETE FROM labels WHERE llm_provider = 'mock' OR url NOT IN (SELECT url FROM serp_results)")
            c.execute("DELETE FROM pages WHERE url NOT IN (SELECT url FROM serp_results)")
            c.execute("DELETE FROM affiliate_links WHERE url NOT IN (SELECT url FROM serp_results)")
        return len(mock_runs)

    def log_error(self, run_id: str | None, stage: str, target: str | None, message: str) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO errors(run_id, stage, target, message, at) VALUES (?,?,?,?,?)",
                (run_id, stage, target, message[:2000], utcnow()),
            )

    # --- keywords & SERP ----------------------------------------------------
    def upsert_keywords(self, rows: Iterable[tuple[str, str]]) -> None:
        with self.tx() as c:
            c.executemany(
                "INSERT INTO keywords(keyword, cluster) VALUES (?, ?) "
                "ON CONFLICT(keyword) DO UPDATE SET cluster = excluded.cluster",
                list(rows),
            )

    def replace_serp_snapshot(
        self, keyword: str, run_date: str, run_id: str, provider: str, raw: dict, results: list[dict]
    ) -> None:
        """Atomically replace one keyword's SERP for one day (idempotent re-runs, no duplicates)."""
        now = utcnow()
        with self.tx() as c:
            c.execute("DELETE FROM serp_results WHERE keyword = ? AND run_date = ?", (keyword, run_date))
            c.executemany(
                "INSERT INTO serp_results(keyword, run_date, position, url, domain, title, snippet, run_id, collected_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                [
                    (keyword, run_date, r["position"], r["url"], r["domain"], r.get("title"), r.get("snippet"), run_id, now)
                    for r in results
                ],
            )
            c.execute(
                "INSERT INTO serp_raw(keyword, run_date, provider, payload, run_id) VALUES (?,?,?,?,?) "
                "ON CONFLICT(keyword, run_date) DO UPDATE SET provider=excluded.provider, "
                "payload=excluded.payload, run_id=excluded.run_id",
                (keyword, run_date, provider, json.dumps(raw, ensure_ascii=False), run_id),
            )

    def urls_for_date(self, run_date: str) -> list[sqlite3.Row]:
        return self.query(
            "SELECT url, MIN(domain) AS domain FROM serp_results WHERE run_date = ? GROUP BY url ORDER BY url",
            (run_date,),
        )

    # --- pages & labels -----------------------------------------------------
    def urls_needing_label(self, run_date: str, prompt_version: str, relabel_after_days: int) -> list[sqlite3.Row]:
        """URLs from today's SERP that have no fresh label.

        Re-labels when: never labeled, the prompt changed, the previous fetch failed,
        or the label is older than `relabel_after_days`.
        """
        return self.query(
            """
            SELECT s.url, MIN(s.domain) AS domain
            FROM serp_results s
            LEFT JOIN labels l ON l.url = s.url
            WHERE s.run_date = ?
              AND (
                    l.url IS NULL
                 OR l.prompt_version IS NOT ?
                 OR l.label_source IN ('fetch_failed', 'snippet')
                 OR julianday('now') - julianday(l.labeled_at) > ?
              )
            GROUP BY s.url
            ORDER BY s.url
            """,
            (run_date, prompt_version, relabel_after_days),
        )

    def upsert_page(self, row: dict) -> None:
        with self.tx() as c:
            c.execute(
                """
                INSERT INTO pages(url, domain, final_url, fetch_status, fetch_method, http_status, title, error, fetched_at)
                VALUES (:url, :domain, :final_url, :fetch_status, :fetch_method, :http_status, :title, :error, :fetched_at)
                ON CONFLICT(url) DO UPDATE SET
                    domain=excluded.domain, final_url=excluded.final_url, fetch_status=excluded.fetch_status,
                    fetch_method=excluded.fetch_method, http_status=excluded.http_status, title=excluded.title,
                    error=excluded.error, fetched_at=excluded.fetched_at
                """,
                {"fetched_at": utcnow(), **row},
            )

    def upsert_label(self, row: dict) -> None:
        data = {"labeled_at": utcnow(), **row}
        data["brands"] = json.dumps(data.get("brands") or [], ensure_ascii=False)
        with self.tx() as c:
            c.execute(
                """
                INSERT INTO labels(url, relevant, site_type, confidence, reason, brands, contact_email, contact_url,
                                   contact_source, label_source, llm_provider, llm_model, prompt_version, labeled_at)
                VALUES (:url, :relevant, :site_type, :confidence, :reason, :brands, :contact_email, :contact_url,
                        :contact_source, :label_source, :llm_provider, :llm_model, :prompt_version, :labeled_at)
                ON CONFLICT(url) DO UPDATE SET
                    relevant=excluded.relevant, site_type=excluded.site_type, confidence=excluded.confidence,
                    reason=excluded.reason, brands=excluded.brands, contact_email=excluded.contact_email,
                    contact_url=excluded.contact_url, contact_source=excluded.contact_source,
                    label_source=excluded.label_source, llm_provider=excluded.llm_provider,
                    llm_model=excluded.llm_model, prompt_version=excluded.prompt_version,
                    labeled_at=excluded.labeled_at
                """,
                data,
            )

    def replace_affiliate_links(self, url: str, rows: list[dict]) -> None:
        now = utcnow()
        with self.tx() as c:
            c.execute("DELETE FROM affiliate_links WHERE url = ?", (url,))
            c.executemany(
                "INSERT OR REPLACE INTO affiliate_links(url, href, anchor, final_url, final_domain, brand, hops, status, checked_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                [
                    (url, r["href"], r.get("anchor"), r.get("final_url"), r.get("final_domain"), r.get("brand"),
                     r.get("hops"), r.get("status"), now)
                    for r in rows
                ],
            )
