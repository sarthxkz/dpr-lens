from dprlens.models import *

S = lambda d, p, r="": Source(doc=d, page=p, ref=r)


def demo_data():
    return {
        "segments": [
            Segment(start_km=0, end_km=10.0, source=S("schedule.pdf", 3)),
            Segment(start_km=10.5, end_km=20.0, source=S("schedule.pdf", 3)),   # gap
        ],
        "boq": [
            BoqItem(code="2.01", description="Excavation", unit="cum", qty=100, rate=50, amount=5000, source=S("boq.pdf", 1)),
            BoqItem(code="2.02", description="Embankment", unit="cum", qty=200, rate=60, amount=11000, source=S("boq.pdf", 1)),  # wrong
            BoqItem(code="2.01", description="Excavation", unit="cum", qty=100, rate=50, amount=5000, source=S("boq.pdf", 4)),  # dup
        ],
        "structures": [
            Structure(kind="Bridge", chainage_km=5.2, span_m=30, source=S("schedule.pdf", 5, "Table 2")),
            Structure(kind="Bridge", chainage_km=5.2, span_m=25, source=S("design.pdf", 12, "Sec 4.1")),  # mismatch
        ],
        "params": [Param(name="lane_width_m", value=3.0, unit="m", source=S("design.pdf", 8))],
    }
