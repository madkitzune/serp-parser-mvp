"""End-to-end daily run: SERP -> SQLite -> fetch + LLM labels for new URLs -> Google Sheets."""

from __future__ import annotations

import csv
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from . import brands as brand_lib
from .config import Settings
from .db import Database
from .extract import PageData, clean_emails, contact_page_priority, extract, same_host
from .fetch import build_fetcher
from .llm import Classifier, LabelResult, build_classifier
from .llm.prompt import PROMPT_VERSION, build_snippet_message, build_user_message, system_prompt
from .redirects import RedirectResolver, pick_links_to_resolve
from .rules import rule_label
from .serp import build_provider

log = logging.getLogger(__name__)


@dataclass
class RunStats:
    run_id: str
    run_date: str
    keywords: int = 0
    serp_requests: int = 0
    results: int = 0
    new_urls: int = 0
    labeled: int = 0
    errors: int = 0
    llm_input_tokens: int = 0
    llm_output_tokens: int = 0
    failed_keywords: list[str] = field(default_factory=list)

    def counters(self) -> dict[str, int]:
        return {k: getattr(self, k) for k in ("keywords", "serp_requests", "results", "new_urls", "labeled",
                                              "errors", "llm_input_tokens", "llm_output_tokens")}


def load_keywords(path) -> list[tuple[str, str]]:
    with open(path, encoding="utf-8") as fh:
        return [(row["keyword"].strip(), (row.get("cluster") or "").strip())
                for row in csv.DictReader(fh) if row.get("keyword", "").strip()]


def today(tz: str) -> str:
    return datetime.now(ZoneInfo(tz)).date().isoformat()


class Pipeline:
    def __init__(self, settings: Settings, db: Database):
        self.s = settings
        self.db = db
        self._lock = threading.Lock()

    # -- step 1: SERP ----------------------------------------------------------
    def collect_serp(self, stats: RunStats, keywords: list[tuple[str, str]]) -> None:
        provider = build_provider(self.s)
        if hasattr(provider, "run_date"):  # mock provider varies its SERP by date
            provider.run_date = stats.run_date
        self.db.upsert_keywords(keywords)
        for keyword, _cluster in keywords:
            try:
                results, raw = provider.search(keyword)
                stats.serp_requests += 1 + (1 if "page_2" in raw else 0)
                if not results:
                    raise RuntimeError("provider returned 0 organic results")
                self.db.replace_serp_snapshot(keyword, stats.run_date, stats.run_id, provider.name, raw,
                                              [r.as_dict() for r in results])
                stats.results += len(results)
                log.info("SERP %-38s %2d results", keyword, len(results))
            except Exception as exc:  # noqa: BLE001 - one keyword failing must not stop the run
                stats.errors += 1
                stats.failed_keywords.append(keyword)
                self.db.log_error(stats.run_id, "serp", keyword, f"{type(exc).__name__}: {exc}")
                log.error("SERP %s failed: %s", keyword, exc)

    # -- step 2: labels --------------------------------------------------------
    def label_new_urls(self, stats: RunStats, limit: int | None = None) -> None:
        todo = self.db.urls_needing_label(stats.run_date, PROMPT_VERSION, self.s.relabel_after_days)
        if limit is not None:
            todo = todo[:limit]
        stats.new_urls = len(todo)
        if not todo:
            log.info("No new URLs to label (all cached)")
            return
        log.info("Labeling %d URLs with %s", len(todo), self.s.llm_provider)

        snippets = {r["url"]: (r["title"] or "", r["snippet"] or "") for r in self.db.query(
            "SELECT url, title, snippet FROM serp_results WHERE run_date = ? GROUP BY url", (stats.run_date,))}
        classifier = build_classifier(self.s)
        fetcher = build_fetcher(self.s)
        resolver = RedirectResolver(self.s) if self.s.follow_affiliate_redirects and self.s.serp_provider != "mock" else None
        try:
            with ThreadPoolExecutor(max_workers=max(1, self.s.fetch_concurrency)) as pool:
                futures = {pool.submit(self._label_one, row["url"], row["domain"], snippets.get(row["url"], ("", "")),
                                       classifier, fetcher, resolver, stats): row["url"] for row in todo}
                retry: list[dict] = []
                for fut in as_completed(futures):
                    url = futures[fut]
                    try:
                        if fut.result() == "retry":
                            retry.append(next(r for r in todo if r["url"] == url))
                        else:
                            stats.labeled += 1
                    except Exception as exc:  # noqa: BLE001
                        stats.errors += 1
                        self.db.log_error(stats.run_id, "llm", url, f"{type(exc).__name__}: {exc}")
                        log.error("Label %s failed: %s", url, exc)

            # Second chance for pages that failed to download: one at a time, after a pause.
            # Many blocks are rate limits (ours or Jina's) that a slower retry gets through.
            if retry:
                log.info("Retrying %d pages that failed to download", len(retry))
            for row in retry:
                url = row["url"]
                time.sleep(0 if self.s.serp_provider == "mock" else 3)
                try:
                    self._label_one(url, row["domain"], snippets.get(url, ("", "")), classifier, fetcher, resolver,
                                    stats, final_attempt=True)
                    stats.labeled += 1
                except Exception as exc:  # noqa: BLE001
                    stats.errors += 1
                    self.db.log_error(stats.run_id, "llm", url, f"{type(exc).__name__}: {exc}")
                    log.error("Label %s failed: %s", url, exc)
            inherited = self.db.inherit_domain_contacts()
            if inherited:
                log.info("Filled contacts for %d pages from other pages of the same site", inherited)
        finally:
            fetcher.close()
            if resolver:
                resolver.close()

    def _label_one(self, url: str, domain: str, serp: tuple[str, str], classifier: Classifier,
                   fetcher, resolver: RedirectResolver | None, stats: RunStats,
                   final_attempt: bool = False) -> str | None:
        base = {"url": url, "llm_provider": classifier.provider, "llm_model": classifier.model,
                "prompt_version": PROMPT_VERSION, "brands": [], "contact_email": None,
                "contact_url": None, "contact_source": "none"}

        ruled = rule_label(url)
        if ruled:
            with self._lock:
                self.db.upsert_label({**base, **ruled, "label_source": "rule", "llm_provider": None, "llm_model": None})
            return

        page = fetcher.fetch(url)
        if not page.ok and not final_attempt:
            return "retry"
        with self._lock:
            self.db.upsert_page({"url": url, "domain": domain, "final_url": page.final_url,
                                 "fetch_status": page.status, "fetch_method": page.method,
                                 "http_status": page.http_status, "title": None, "error": page.error})
        sys_prompt = system_prompt("Russian")

        if not page.ok:
            # We never saw the page: classify from the SERP snippet only, flag it, retry next run.
            with self._lock:
                self.db.log_error(stats.run_id, "fetch", url, page.error or "fetch failed")
            res = self._classify(classifier, sys_prompt, build_snippet_message(url, *serp))
            self._count(stats, res)
            with self._lock:
                self.db.upsert_label({**base, "relevant": int(res.relevant), "site_type": res.site_type,
                                      "confidence": min(res.confidence, 0.5),
                                      "reason": f"Страница не загрузилась ({(page.error or '')[:80]}). "
                                                f"Оценка по сниппету: {res.reason}",
                                      "label_source": "snippet"})
            return None

        data = extract(page.final_url or url, page.html)
        with self._lock:
            self.db.conn.execute("UPDATE pages SET title = ? WHERE url = ?", (data.title[:300], url))
            self.db.conn.commit()

        emails, contact_source = data.emails, "page"
        contact_links = sorted(data.contact_links, key=contact_page_priority)
        if not emails and contact_links:
            emails = self._emails_from_contact_page(fetcher, contact_links[0].href, url)
            contact_source = "contact_page"
        contact_urls = [l.href for l in contact_links[:5]]

        res = self._classify(classifier, sys_prompt,
                             build_user_message(data, *serp, emails, contact_urls, self.s.llm_max_chars))
        self._count(stats, res)
        if res.page_blocked:
            # The downloader got a bot wall that looked like a page. Record it as a failed fetch.
            with self._lock:
                self.db.conn.execute("UPDATE pages SET fetch_status = 'fetch_failed', error = ? WHERE url = ?",
                                     (f"{page.method}: content is a bot check / error page", url))
                self.db.conn.commit()
                self.db.log_error(stats.run_id, "fetch", url, f"{page.method}: bot check / error page")
                self.db.upsert_label({**base, "relevant": int(res.relevant), "site_type": res.site_type,
                                      "confidence": min(res.confidence, 0.5),
                                      "reason": f"Страница закрыта защитой от ботов. Оценка по сниппету: {res.reason}",
                                      "label_source": "snippet"})
            return None

        verified_brands = self._verify_brands(res, data)
        resolved: list[dict] = []
        if resolver and res.relevant and data.affiliate_links:
            for link in pick_links_to_resolve(data.affiliate_links, self.s.max_affiliate_links_per_page):
                resolved.append(resolver.resolve(link))
            verified_brands |= {r["brand"] for r in resolved if r.get("brand")}

        email = res.contact_email.lower() if res.contact_email.lower() in emails else (emails[0] if emails else None)
        contact_url = res.contact_url if res.contact_url in contact_urls else (contact_urls[0] if contact_urls else None)
        with self._lock:
            self.db.upsert_label({
                **base,
                "relevant": int(res.relevant), "site_type": res.site_type, "confidence": res.confidence,
                "reason": res.reason, "brands": sorted(verified_brands),
                "contact_email": email, "contact_url": contact_url,
                "contact_source": contact_source if email else ("url_only" if contact_url else "none"),
                "label_source": "llm",
            })
            if resolved:
                self.db.replace_affiliate_links(url, resolved)
        return None

    def _classify(self, classifier: Classifier, system: str, user: str) -> LabelResult:
        """One retry when the model returns an unusable label (empty reason / zero confidence)."""
        res = classifier.classify(system, user)
        if not res.reason or res.confidence <= 0:
            log.warning("Empty label from %s, asking again", classifier.provider)
            res2 = classifier.classify(system, user)
            res2.input_tokens += res.input_tokens
            res2.output_tokens += res.output_tokens
            if not res2.reason:
                raise RuntimeError("model returned an empty label twice")
            res = res2
        return res

    def _emails_from_contact_page(self, fetcher, contact_url: str, page_url: str) -> list[str]:
        if not same_host(contact_url, page_url):
            return []
        page = fetcher.fetch(contact_url)
        if not page.ok:
            return []
        return clean_emails(extract(contact_url, page.html).emails)

    @staticmethod
    def _verify_brands(res: LabelResult, data: PageData) -> set[str]:
        """Anti-hallucination: keep only brands that literally occur in the page we downloaded."""
        haystack = " ".join([data.text_lower, *(t.lower() for t in data.tables),
                             *(f"{l.anchor} {l.href}".lower() for l in data.affiliate_links)])
        return brand_lib.dedupe({brand_lib.canonical_name(b) for b in res.brands if brand_lib.occurs_in(b, haystack)})

    def _count(self, stats: RunStats, res: LabelResult) -> None:
        with self._lock:
            stats.llm_input_tokens += res.input_tokens
            stats.llm_output_tokens += res.output_tokens

    # -- orchestration -----------------------------------------------------------
    def run(self, run_date: str | None = None, export: bool = True, label: bool = True,
            keywords_filter: list[str] | None = None, label_limit: int | None = None,
            collect: bool = True) -> RunStats:
        run_date = run_date or today(self.s.timezone)
        stats = RunStats(run_id=f"{run_date}-{uuid.uuid4().hex[:8]}", run_date=run_date)
        keywords = load_keywords(self.s.keywords_file)
        if keywords_filter:
            wanted = {k.lower() for k in keywords_filter}
            keywords = [k for k in keywords if k[0].lower() in wanted]
        stats.keywords = len(keywords)
        if self.s.serp_provider != "mock" and self.s.llm_provider != "mock":
            purged = self.db.purge_mock_data()
            if purged:
                log.info("Removed data of %d demo runs before the first real run", purged)
        self.db.start_run(stats.run_id, run_date, self.s.serp_provider, self.s.llm_provider)
        log.info("Run %s: %d keywords, SERP=%s, LLM=%s", stats.run_id, len(keywords), self.s.serp_provider,
                 self.s.llm_provider)
        status = "failed"
        try:
            if collect:
                self.collect_serp(stats, keywords)
            else:  # relabel-only: reuse the latest stored SERP, no paid SERP requests
                latest = self.db.query("SELECT MAX(run_date) AS d FROM serp_results")[0]["d"]
                stats.run_date = latest or run_date
                stats.results = self.db.query("SELECT COUNT(*) FROM serp_results WHERE run_date = ?",
                                              (stats.run_date,))[0][0]
            if label:
                self.label_new_urls(stats, limit=label_limit)
            if export:
                if self.s.sheets_enabled:
                    from .sheets import export_to_sheets
                    try:
                        url = export_to_sheets(self.s, self.db)
                        log.info("Exported to Google Sheets: %s", url)
                    except Exception as exc:  # noqa: BLE001 - data is safe in SQLite; export can be re-run
                        stats.errors += 1
                        self.db.log_error(stats.run_id, "export", self.s.google_sheet_id, f"{type(exc).__name__}: {exc}")
                        log.error("Sheets export failed: %s", exc)
                else:
                    log.warning("Google Sheets is not configured (GOOGLE_SHEET_ID / GOOGLE_SERVICE_ACCOUNT_FILE): "
                                "export skipped, data is in %s", self.s.db_path)
            status = "ok" if stats.errors == 0 else ("failed" if stats.results == 0 else "partial")
        finally:
            self.db.finish_run(stats.run_id, status, **stats.counters())
        return stats
