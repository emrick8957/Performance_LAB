"""Retain original deferred daily cells for admin-only integrity review."""
from collections import defaultdict
from datetime import date, time, timedelta
import re

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from .runtime import encode


def daily_evidence(path, fields):
    families = defaultdict(dict)
    for row in fields:
        if row["type"] == "日报源" and row["status"] == "暂缓":
            families[row["family"]][row["field"]] = row["row"]
    with path.open("rb") as source:
        book = load_workbook(source, read_only=True, data_only=False, keep_links=False)
        try:
            for sheet in book:
                family = re.sub(r"^\d{4}_\d{2}_", "", sheet.title).removesuffix("_部分")
                if family not in families:
                    continue
                rows = iter(sheet.values)
                header = next(rows, ())
                selected = [(i, field, families[family][field]) for i, field in enumerate(header)
                            if field in families[family]]
                for rownum, cells in enumerate(rows, 2):
                    for i, field, dictionary_row in selected:
                        value = cells[i] if i < len(cells) else None
                        if value is None:
                            continue
                        if isinstance(value,(date,time,timedelta)):
                            value = str(value)
                        cell = get_column_letter(i+1) + str(rownum)
                        yield ("daily",dictionary_row,sheet.title,cell,encode({
                            "field":field,"rawValue":value,"row":rownum,"status":"暂缓"}))
        finally:
            book.close()
