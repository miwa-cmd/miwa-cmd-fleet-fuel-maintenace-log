"""CSV downloads. Text that starts with = + - @ would run as a formula in Excel, so it is made plain text first."""
import csv
import io


def safe_cell(value):
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def to_csv(header, rows):
    """UTF-8 with a BOM so Excel shows the text right. `rows` are lists in the same order as `header`."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    for row in rows:
        writer.writerow([safe_cell(cell) for cell in row])
    return "\ufeff" + out.getvalue()
