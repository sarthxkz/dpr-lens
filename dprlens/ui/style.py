"""Colours for severities and review statuses, as table cell styles, badges and summary cards."""
import html

SEVERITY = {"Critical": ("#8B0000", "#FFFFFF"), "Major": ("#E67E22", "#FFFFFF"),
            "Minor": ("#F4D03F", "#000000"), "Advisory": ("#5D6D7E", "#FFFFFF")}
STATUS = {"Pending": ("#E5E7E9", "#333333"), "Accepted": ("#2E7D32", "#FFFFFF"), "Rejected": ("#4D4D4D", "#FFFFFF")}
STATUS_DARK = {**STATUS, "Pending": ("#3A404A", "#E5E7E9"), "Rejected": ("#6B6B6B", "#FFFFFF")}  # neutral tones that stay visible on dark
NEUTRAL = {False: ("#F2F3F4", "#1C2833"), True: ("#262B33", "#E8EAED")}  # the Total card, by dark mode


def status_colours(dark=False):
    return STATUS_DARK if dark else STATUS


def cell(colours):
    """Styler function: background/text colour for a value found in `colours`."""
    return lambda v: f"background-color: {colours[v][0]}; color: {colours[v][1]}; font-weight: 600" if v in colours else ""


def badge(text, colours):
    bg, fg = colours.get(text, ("#E5E7E9", "#333333"))
    return f'<span style="background:{bg};color:{fg};padding:2px 10px;border-radius:4px;font-weight:600">{html.escape(text)}</span>'


def card(label, value, colours=None, dark=False):
    bg, fg = (colours or {}).get(label, NEUTRAL[dark])
    return (f'<div style="background:{bg};color:{fg};border-radius:6px;padding:10px 14px">'
            f'<div style="font-size:0.85rem">{html.escape(label)}</div><div style="font-size:1.8rem;font-weight:700">{value}</div></div>')


def style_table(df, dark=False):
    return df.style.map(cell(SEVERITY), subset=["Severity"]).map(cell(status_colours(dark)), subset=["Review status"])
