import pytest
from dprlens.normalize import (kind_family, normalize_kind, normalize_unit, parse_chainage, parse_chainage_range,
                               parse_dimension, parse_number, to_metres)


@pytest.mark.parametrize("s,km", [("117+960", 117.96), ("Km 12+340", 12.34), ("km. 12 + 340", 12.34), ("12.340", 12.34),
                                  ("12340 m", 12.34), ("CH 5+05", 5.005), ("156+440", 156.44), (12.34, 12.34)])
def test_parse_chainage(s, km):
    assert parse_chainage(s) == pytest.approx(km)


@pytest.mark.parametrize("s", ["12340", "-", "abc", "12+340 to 13+500", ""])  # bare 12340: metres or km? not guessed
def test_parse_chainage_rejects(s):
    assert parse_chainage(s) is None


def test_parse_chainage_range():
    assert parse_chainage_range("12+340 to 13+500") == pytest.approx((12.34, 13.5))
    assert parse_chainage_range("Km 12+340 - Km 13+500") == pytest.approx((12.34, 13.5))
    assert parse_chainage_range("12.340-13.500") == pytest.approx((12.34, 13.5))
    assert parse_chainage_range("117+960") == (pytest.approx(117.96), None)
    assert parse_chainage_range("from here to there") is None


@pytest.mark.parametrize("s,v", [("1,23,456.50", 123456.5), ("Rs. 1,234/-", 1234.0), ("3.0 m", 3.0), ("(1,234)", -1234.0),
                                 ("-86398.6", -86398.6), ("12 Nos.", 12.0), (7, 7.0), ("1,234.50 Cum", 1234.5)])
def test_parse_number(s, v):
    assert parse_number(s) == v


@pytest.mark.parametrize("s", ["-", "", "NA", None, "Balancing", "80-100 kmph", "80 to 100"])  # ranges: no single value
def test_parse_number_none(s):
    assert parse_number(s) is None


@pytest.mark.parametrize("s,kind", [("Box Culvert", "box culvert"), ("RCC Pipe culvert", "pipe culvert"),
                                    ("Slab Culvert", "slab culvert"), ("culvert", "culvert"), ("Minor Bridge", "minor bridge"),
                                    ("Major bridge", "major bridge"), ("ROB", "ROB"), ("Road Over Bridge", "ROB"),
                                    ("VUP (Vehicular Underpass)", "VUP"), ("PUP", "PUP"), ("Pedestrian Underpass", "PUP"),
                                    ("Toll Plaza", "toll plaza"), ("", "unknown")])
def test_normalize_kind(s, kind):
    assert normalize_kind(s) == (kind, s.strip())  # original text kept


def test_kind_family():
    assert kind_family("box culvert") == kind_family("culvert") == "culvert"
    assert kind_family("minor bridge") == "bridge" and kind_family("ROB") == "ROB"


def test_units_are_flagged_not_guessed():
    assert to_metres(3000, "mm") == (3.0, None)
    assert to_metres(2.5, "m") == (2.5, None)
    assert to_metres(0.003, "km") == (3.0, None)
    assert to_metres(3.0, "") == (None, "ambiguous_unit")
    assert to_metres(3.0, "ft") == (None, "unknown_unit:ft")
    assert parse_dimension("3000 mm") == (3.0, None)
    assert parse_dimension("3.0 m") == (3.0, None)
    assert parse_dimension("3.0") == (None, "ambiguous_unit")
    assert parse_dimension("3.0", default_unit="m") == (3.0, None)


@pytest.mark.parametrize("a,b", [("Sqmt", "sqm"), ("Sq.m", "SQM"), ("Cum", "cu.m"), ("No", "Nos"), ("Rmt", "RM")])
def test_normalize_unit_spellings_agree(a, b):
    assert normalize_unit(a) == normalize_unit(b)
