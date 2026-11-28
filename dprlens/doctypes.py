"""Guess a DPR document's type from its file name (and first-page text if available)."""

DOC_TYPES = [  # first match wins
    ("drawings/GAD", ["gad", "general arrangement", "drawing", "plan & profile", "cross section"]),
    ("BOQ", ["boq", "bill of quantit"]),
    ("cost estimate", ["estimate", "abstract of cost", "rate analysis"]),
    ("technical schedule", ["schedule"]),
    ("design report", ["design report", "dpr", "feasibility", "report"]),
]


def guess_doc_type(name: str, text: str = "") -> str:
    hay = f"{name} {text}".lower()
    return next((t for t, kws in DOC_TYPES if any(k in hay for k in kws)), "other")
