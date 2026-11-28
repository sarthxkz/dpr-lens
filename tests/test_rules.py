from dprlens.rules import run_all
from tests.fixtures import demo_data


def test_demo_findings():
    rules = {f.rule for f in run_all(demo_data())}
    # irc_* rules need limits from irc_rules.yaml, which ships blank on purpose (see tests/test_irc.py)
    assert {"chainage_continuity", "boq_arithmetic", "boq_duplicate", "schedule_consistency"} <= rules
