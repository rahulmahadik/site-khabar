import csv
import io
from collections.abc import Iterable

from fastapi.responses import Response


def safe_cell(value):
    """Stops a spreadsheet from running text as a formula."""
    risky = isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r"))
    return f"'{value}" if risky else value


def csv_file(name: str, titles: list[str], rows: Iterable[list]) -> Response:
    sheet = io.StringIO()
    writer = csv.writer(sheet)
    writer.writerow(titles)
    writer.writerows([safe_cell(value) for value in row] for row in rows)
    # The mark at the start makes Excel read Indian scripts correctly.
    body = "\ufeff" + sheet.getvalue()
    headers = {"Content-Disposition": f'attachment; filename="{name}.csv"'}
    return Response(body, media_type="text/csv; charset=utf-8", headers=headers)
