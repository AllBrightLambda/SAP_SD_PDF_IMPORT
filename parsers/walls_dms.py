"""Parser for Walls / Unilever DMS "FAKTUR" PDF prints.

Pure Python, no Odoo imports, so it can be unit tested on its own.

Works on both layout-preserving text (pypdf layout mode, pdftotext -layout)
and the plain text produced by old PyPDF2.
"""
import re

RE_FAKTUR_NO = re.compile(r"No\.\s*Faktur\s*:\s*(\d+)")
RE_TGL_FAKTUR = re.compile(r"TGL\s*Faktur\s*:\s*(\d{1,2}/\d{1,2}/\d{4})")
RE_TGL_JTEMPO = re.compile(r"TGL\s*Jtempo\s*:\s*(\d{1,2}/\d{1,2}/\d{4})")
RE_CARA_BAYAR = re.compile(r"Cara\s*Bayar\s*:\s*([A-Z][A-Z ]*?)(?=\s{2,}|Comments|$)", re.M)
RE_SALESMAN = re.compile(r"Salesman\s*:\s*(.+?)(?=\s{2,}|\s\d{6,}/|$)", re.M)
RE_VEHICLE = re.compile(r"Vehicle\s*No\s*:\s*(.+?)(?=\s{2,}|JL|TGL|$)", re.M)
RE_DRIVER = re.compile(r"Driver\s*Name\s*:\s*(.+?)(?=\s{2,}|Cara|FAKTUR|$)", re.M)
RE_CUSTOMER = re.compile(r"(?<![\d])(\d{6,10})/(\S.*?)(?=\s{2,}|\s*$)", re.M)
RE_LINE = re.compile(
    r"^\s*(?P<code>\d{8})\s+(?P<name>.+?)\s+(?P<price>[\d.,]+)\s+"
    r"(?P<k>\d+)\.(?P<l>\d+)\.(?P<s>\d+)\s+(?P<amount>[\d.,]+)\s*(?P<note>.*)$"
)
RE_DPP = re.compile(r"DPP\s*:\s*([\d.,]+)")
RE_PPN = re.compile(r"(?<![A-Z.+] )PPN\s*:\s*([\d.,]+)")
RE_DISC = re.compile(r"Special\s*Discount\s*RP\s*:\s*([\d.,]+)")
RE_BONUS = re.compile(r"Bonus\s*Barang\s*RP\s*:\s*([\d.,]+)")
RE_TOTAL = re.compile(r"Nilai\s*Setelah\s*PPN\s*RP\s*:\s*([\d.,]+)")
RE_JUMLAH = re.compile(r"Jumlah\s*RP\s+([\d.,]+)")

# Lines that are never address text
ADDRESS_STOP = re.compile(r"FAKTUR|Faktur|Jtempo|Cara|Comments|Kepada|PCODE|:")


def parse_amount(text):
    """'169,464' -> 169464.0  (DMS uses ',' as thousands separator)."""
    if text is None:
        return 0.0
    text = text.strip()
    if not text:
        return 0.0
    if "," in text:
        text = text.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", text):
        # '169.464' style thousands separators
        text = text.replace(".", "")
    return float(text)


def _new_faktur(number):
    return {
        "number": number,
        "customer_code": False,
        "customer_name": False,
        "customer_address": [],
        "salesman": False,
        "vehicle": False,
        "driver": False,
        "payment_method": False,
        "invoice_date": False,
        "due_date": False,
        "lines": [],
        "dpp": None,
        "ppn": None,
        "discount": 0.0,
        "bonus": 0.0,
        "total": None,
        "jumlah": None,
    }


def _first(regex, text):
    m = regex.search(text)
    return m.group(1).strip() if m else False


def _parse_header(fk, page_lines):
    text = "\n".join(page_lines)
    for key, regex in (
        ("invoice_date", RE_TGL_FAKTUR),
        ("due_date", RE_TGL_JTEMPO),
        ("payment_method", RE_CARA_BAYAR),
        ("salesman", RE_SALESMAN),
        ("vehicle", RE_VEHICLE),
        ("driver", RE_DRIVER),
    ):
        if not fk[key]:
            fk[key] = _first(regex, text)

    if fk["customer_code"]:
        return
    for idx, line in enumerate(page_lines):
        m = RE_CUSTOMER.search(line)
        if not m:
            continue
        fk["customer_code"] = m.group(1)
        fk["customer_name"] = m.group(2).strip()
        col = m.start()
        # Address = the same column on the next few lines (layout text only)
        for nxt in page_lines[idx + 1: idx + 4]:
            if len(nxt) <= col:
                continue
            chunk = nxt[max(col - 2, 0):]
            chunk = re.split(r"\s{2,}", chunk.strip())[0].strip()
            if chunk and not ADDRESS_STOP.search(chunk) and not RE_LINE.match(nxt):
                fk["customer_address"].append(chunk)
        break


def parse_text(text):
    """Parse the full text of a DMS PDF.

    Returns a list of faktur dicts, in document order. A faktur that spans
    several pages ("Hal: 1/2", "Hal: 2/2") is merged into one dict.
    """
    pages = re.split(r"\f|(?=Hal\s*:\s*1/)|(?=Hal\s*:\s*\d+/\d+)", text)
    fakturs = {}
    order = []
    for page in pages:
        m = RE_FAKTUR_NO.search(page)
        if not m:
            continue
        number = m.group(1)
        if number not in fakturs:
            fakturs[number] = _new_faktur(number)
            order.append(number)
        fk = fakturs[number]
        page_lines = page.splitlines()
        _parse_header(fk, page_lines)

        for line in page_lines:
            lm = RE_LINE.match(line)
            if lm:
                fk["lines"].append({
                    "product_code": lm.group("code"),
                    "product_name": re.sub(r"\s+", " ", lm.group("name")).strip(),
                    "case_price_incl": parse_amount(lm.group("price")),
                    "qty_case": int(lm.group("k")),
                    "qty_dozen": int(lm.group("l")),
                    "qty_unit": int(lm.group("s")),
                    "amount": parse_amount(lm.group("amount")),
                    "note": lm.group("note").strip(),
                })

        for key, regex in (
            ("dpp", RE_DPP), ("ppn", RE_PPN), ("total", RE_TOTAL),
            ("jumlah", RE_JUMLAH),
        ):
            val = _first(regex, page)
            if val:
                fk[key] = parse_amount(val)
        for key, regex in (("discount", RE_DISC), ("bonus", RE_BONUS)):
            val = _first(regex, page)
            if val:
                fk[key] = parse_amount(val)

    return [fakturs[n] for n in order]


def pcs_from_name(name):
    """'PADDLE POP RAINBOW NEW MAX 48X50ML' -> 48."""
    m = re.search(r"\b(\d{1,3})\s*X\s*\d", name or "", re.I)
    return int(m.group(1)) if m else 0
