"""Tolerant .xlsx reader.

The Unilever "Product Master Report" export contains cells typed as numbers
that hold text, which makes openpyxl crash. This reads the sheet XML directly
and returns every cell as a string.
"""
import io
import re
import zipfile

from lxml import etree

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
RELNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _col_index(ref):
    letters = re.match(r"[A-Z]+", ref).group(0)
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - 64)
    return idx - 1


def _first_sheet_path(zf):
    wb = etree.fromstring(zf.read("xl/workbook.xml"))
    sheet = wb.find(".//m:sheets/m:sheet", NS)
    rid = sheet.get("{%s}id" % RELNS) if sheet is not None else None
    if rid and "xl/_rels/workbook.xml.rels" in zf.namelist():
        rels = etree.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        for rel in rels:
            if rel.get("Id") == rid:
                target = rel.get("Target").lstrip("/")
                return target if target.startswith("xl/") else "xl/" + target
    return "xl/worksheets/sheet1.xml"


def read_rows(data):
    """Return the first sheet as a list of rows (lists of str)."""
    zf = zipfile.ZipFile(io.BytesIO(data))
    shared = []
    if "xl/sharedStrings.xml" in zf.namelist():
        sst = etree.fromstring(zf.read("xl/sharedStrings.xml"))
        for si in sst.findall("m:si", NS):
            shared.append("".join(si.itertext()))

    root = etree.fromstring(zf.read(_first_sheet_path(zf)))
    rows = []
    for row in root.iterfind(".//m:sheetData/m:row", NS):
        values = {}
        for c in row.iterfind("m:c", NS):
            ref = c.get("r")
            if not ref:
                continue
            ctype = c.get("t")
            if ctype == "inlineStr":
                is_el = c.find("m:is", NS)
                val = "".join(is_el.itertext()) if is_el is not None else ""
            else:
                v = c.find("m:v", NS)
                val = v.text if v is not None and v.text is not None else ""
                if ctype == "s" and val:
                    try:
                        val = shared[int(val)]
                    except (ValueError, IndexError):
                        pass
            values[_col_index(ref)] = val.strip()
        width = max(values) + 1 if values else 0
        rows.append([values.get(i, "") for i in range(width)])
    return rows
