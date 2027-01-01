"""Google Sheets export. Every run rewrites the three tabs from SQLite, so the sheet can never drift
from the database and re-running the export is always safe."""

from __future__ import annotations

import gspread
from google.oauth2.service_account import Credentials
from tenacity import retry, stop_after_attempt, wait_exponential

from .config import Settings
from .db import Database
from .reports import SERP_COLUMNS, SITE_COLUMNS, position_history, serp_rows, site_rows

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def _matrix(header: list[str], rows: list[dict]) -> list[list]:
    return [header, *[[row.get(c, "") for c in header] for row in rows]]


@retry(stop=stop_after_attempt(4), wait=wait_exponential(multiplier=2, min=2, max=30), reraise=True)
def _write_tab(book: gspread.Spreadsheet, title: str, values: list[list]) -> None:
    try:
        ws = book.worksheet(title)
    except gspread.WorksheetNotFound:
        ws = book.add_worksheet(title=title, rows=max(len(values) + 10, 100), cols=max(len(values[0]) + 2, 10))
    ws.clear()
    if ws.row_count < len(values) or ws.col_count < len(values[0]):
        ws.resize(rows=max(ws.row_count, len(values) + 10), cols=max(ws.col_count, len(values[0])))
    ws.update(values, "A1", value_input_option="RAW")
    ws.freeze(rows=1)
    ws.format("1:1", {"textFormat": {"bold": True}})


class SheetsConfigError(RuntimeError):
    pass


def _load_credentials(path: str) -> Credentials:
    import json
    from pathlib import Path

    p = Path(path)
    raw = p.read_text(encoding="utf-8").strip() if p.exists() else ""
    if not raw:
        raise SheetsConfigError(f"service account key {path} is missing or empty "
                                "(GitHub: set the GOOGLE_SERVICE_ACCOUNT_JSON secret to the whole JSON key file)")
    try:
        info = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SheetsConfigError(f"service account key {path} is not valid JSON ({exc}); paste the whole file, "
                                "including the outer { }") from exc
    if info.get("type") != "service_account":
        raise SheetsConfigError("the JSON key is not a service account key (expected \"type\": \"service_account\")")
    return Credentials.from_service_account_info(info, scopes=SCOPES)


def export_to_sheets(settings: Settings, db: Database) -> str:
    creds = _load_credentials(settings.google_service_account_file)
    book = gspread.authorize(creds).open_by_key(settings.google_sheet_id)

    _write_tab(book, "SERP", _matrix(SERP_COLUMNS, serp_rows(db)))
    _write_tab(book, "Sites", _matrix(SITE_COLUMNS, site_rows(db)))
    header, hist = position_history(db)
    _write_tab(book, "Position history", _matrix(header, hist))
    _drop_default_empty_tab(book)
    return book.url


DEFAULT_TAB_NAMES = {"Sheet1", "Лист1", "Аркуш1", "Лист 1", "Feuille 1"}


def _drop_default_empty_tab(book: gspread.Spreadsheet) -> None:
    """A new spreadsheet opens on its empty default tab, which makes the export look empty. Remove it."""
    for ws in book.worksheets():
        if ws.title in DEFAULT_TAB_NAMES and not any(ws.get_values("A1:C3")):
            book.del_worksheet(ws)
    ours = [book.worksheet(t) for t in ("SERP", "Sites", "Position history")]
    book.reorder_worksheets(ours + [w for w in book.worksheets() if w.title not in {o.title for o in ours}])
