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


def export_to_sheets(settings: Settings, db: Database) -> str:
    creds = Credentials.from_service_account_file(settings.google_service_account_file, scopes=SCOPES)
    book = gspread.authorize(creds).open_by_key(settings.google_sheet_id)

    _write_tab(book, "SERP", _matrix(SERP_COLUMNS, serp_rows(db)))
    _write_tab(book, "Sites", _matrix(SITE_COLUMNS, site_rows(db)))
    header, hist = position_history(db)
    _write_tab(book, "Position history", _matrix(header, hist))
    return book.url
