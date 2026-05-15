"""HTML table extraction utilities (stdlib only)."""

from __future__ import annotations

from html.parser import HTMLParser


class _SimpleTableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_table = False
        self.in_tr = False
        self.in_cell = False
        self.cell_tag = ""
        self.cur_text = []
        self.cur_row = []
        self.rows = []

    def handle_starttag(self, tag, attrs):
        t = (tag or "").lower()
        if t == "table":
            self.in_table = True
        elif self.in_table and t == "tr":
            self.in_tr = True
            self.cur_row = []
        elif self.in_table and self.in_tr and t in {"td", "th"}:
            self.in_cell = True
            self.cell_tag = t
            self.cur_text = []

    def handle_data(self, data):
        if self.in_table and self.in_tr and self.in_cell:
            self.cur_text.append(data)

    def handle_endtag(self, tag):
        t = (tag or "").lower()
        if t in {"td", "th"} and self.in_cell and self.cell_tag == t:
            text = "".join(self.cur_text).strip()
            self.cur_row.append(text)
            self.in_cell = False
            self.cell_tag = ""
            self.cur_text = []
        elif t == "tr" and self.in_tr:
            if self.cur_row:
                self.rows.append(self.cur_row)
            self.cur_row = []
            self.in_tr = False
        elif t == "table" and self.in_table:
            self.in_table = False


def extract_col3_col4(table_html: str) -> list[dict]:
    """Extract 3rd/4th column values (1-based) from a single HTML table.

    Returns list of dicts:
      {"row_index": int, "col3": str, "col4": str}

    Raises ValueError on malformed/unusable html.
    """
    if not isinstance(table_html, str) or "<table" not in table_html.lower():
        raise ValueError("Invalid HTML: no <table> tag found")

    parser = _SimpleTableParser()
    try:
        parser.feed(table_html)
        parser.close()
    except Exception as e:
        raise ValueError(f"Malformed HTML table: {e}")

    rows = parser.rows
    if not rows:
        raise ValueError("Malformed HTML table: no rows parsed")

    out = []
    for i, row in enumerate(rows):
        if len(row) < 4:
            continue
        c3 = (row[2] or "").strip()
        c4 = (row[3] or "").strip()
        # skip all-empty rows in target columns
        if not c3 and not c4:
            continue
        out.append({
            "row_index": i,
            "col3": c3,
            "col4": c4,
        })

    if not out:
        raise ValueError("No usable values found in table columns 3 and 4")

    return out


def extract_table_fields(table_html: str) -> dict:
    """Extract all parsed fields from a single HTML table.

    Returns:
      {
        "rows": [
          {"row_index": int, "cells": [str, ...]},
          ...
        ],
        "row_count": int,
        "column_count_max": int,
      }

    Raises ValueError on malformed/unusable html.
    """
    if not isinstance(table_html, str) or "<table" not in table_html.lower():
        raise ValueError("Invalid HTML: no <table> tag found")

    parser = _SimpleTableParser()
    try:
        parser.feed(table_html)
        parser.close()
    except Exception as e:
        raise ValueError(f"Malformed HTML table: {e}")

    rows = parser.rows
    if not rows:
        raise ValueError("Malformed HTML table: no rows parsed")

    rows_out = []
    max_cols = 0
    for i, row in enumerate(rows):
        cells = [str(c).strip() for c in row]
        rows_out.append({
            "row_index": i,
            "cells": cells,
        })
        if len(cells) > max_cols:
            max_cols = len(cells)

    return {
        "rows": rows_out,
        "row_count": len(rows_out),
        "column_count_max": max_cols,
    }
