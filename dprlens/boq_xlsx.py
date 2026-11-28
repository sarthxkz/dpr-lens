"""BOQ rows read straight from the cost-estimate workbook's 'Abs-*' abstract sheets (no LLM).
Layout: Sr. No | Quantity | Unit | Reference | Description | Rate | Unit | Amount.
Rows come back in the same raw shape the LLM path returns (page 0, ref = 'Sheet!R<row>'),
so extract.validate() treats both paths alike."""
import re
import openpyxl

_pad = lambda r: tuple(r or ()) + (None,) * 8


def boq_rows(path):
    out = []
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    for ws in wb.worksheets:
        if not ws.title.lower().startswith("abs"):
            continue
        rows = list(ws.iter_rows(values_only=True))
        hdr = next((i for i, r in enumerate(rows)
                    if str(_pad(r)[0] or "").lower().startswith("sr") and str(_pad(r)[1] or "").lower().startswith("quantity")), None)
        if hdr is None:  # not the standard BOQ layout: skip the sheet
            continue
        for i in range(hdr + 1, len(rows)):
            r = _pad(rows[i])
            if not isinstance(r[0], (int, float)):  # item lines start with a serial number
                continue
            m = re.match(r"Item No\.?\s*(\S+)", str(_pad(rows[i + 1] if i + 1 < len(rows) else None)[4] or ""))
            out.append({"page": 0, "ref": f"{ws.title}!R{i + 1}",
                        "code": str(r[3]).strip() if r[3] else (m[1] if m else str(int(r[0]))),
                        "description": str(r[4] or ""), "unit": str(r[2] or ""),
                        "qty": r[1], "rate": r[5], "amount": r[7]})
    return out
