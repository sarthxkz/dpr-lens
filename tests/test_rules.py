from dprlens.rules import run_all
from tests.fixtures import demo_data


def test_demo_findings():
    rules = {f.rule for f in run_all(demo_data())}
    assert {"chainage_continuity", "boq_arithmetic", "boq_duplicate",
            "schedule_consistency", "irc_lane_width_m"} <= rules
