from . import chainage, boq, consistency, irc

ALL_RULES = [chainage.run, boq.run, consistency.run, irc.run]


def run_all(data: dict):
    findings = []
    for r in ALL_RULES:
        findings += r(data)
    order = {"Critical": 0, "Major": 1, "Minor": 2, "Advisory": 3}
    return sorted(findings, key=lambda f: order[f.severity])
