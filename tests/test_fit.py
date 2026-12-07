"""Validates compute_fit() against reference values read directly from
'Focus range calculation - Precitec 3.xlsx' (sheet 'Focus range', nozzle PT345-15,
nozzle gap 0.8 mm, bevel angle 0 deg, safety factor 5%), adjusted for the
BPP99/BPP86 ratio of 1.517 (actual Voortman value) instead of the Excel
sheet's simplified 1.5."""
import pytest

from nozzle_fit_tool.fit import compute_fit
from nozzle_fit_tool.models import load_cutting_heads, load_machines, load_nozzles, load_sources

NOZZLE_ID = "PT345-15"
EXPECTED_Z_HIGH = 14.433256080973223
EXPECTED_Z_LOW = -11.833256080973221


def _get_default_setup():
    nozzle = next(n for n in load_nozzles() if n.id == NOZZLE_ID)
    source = load_sources()[0]
    head = load_cutting_heads()[0]
    machine = next(m for m in load_machines() if m.id == "v353")
    return nozzle, source, head, machine


def test_default_nozzle_matches_excel_reference():
    nozzle, source, head, machine = _get_default_setup()
    result = compute_fit(nozzle, source, head, machine, nozzle_gap_mm=0.8, bevel_angle_deg=0.0, safety_factor=0.05)
    assert result.z_high_mm == pytest.approx(EXPECTED_Z_HIGH, abs=1e-6)
    assert result.z_low_mm == pytest.approx(EXPECTED_Z_LOW, abs=1e-6)


def test_focus_fits_within_range():
    nozzle, source, head, machine = _get_default_setup()
    result = compute_fit(nozzle, source, head, machine, nozzle_gap_mm=0.8, bevel_angle_deg=0.0, safety_factor=0.05)
    assert result.focus_fits(0.0) is True
    assert result.focus_fits(100.0) is False
    assert result.focus_fits(-100.0) is False

