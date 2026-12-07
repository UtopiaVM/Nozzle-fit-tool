"""Gaussian-beam propagation formulas.

Directly ported from the 'Focus range' sheet of
'Focus range calculation - Precitec 3.xlsx'. Standard Gaussian-beam optics,
using the same symbols as the spreadsheet:

    M2    beam quality factor                      (Excel symbol: M2)
    w0    beam radius at the waist/focus            (Excel: magnification*d_fiber/2)
    Zr    Rayleigh range                            (Excel symbol: Z_r)
    w(z)  beam radius at distance z from the waist:  w(z) = w0 * sqrt(1 + (z/Zr)^2)

All public functions take the mm/um/nm units used throughout the rest of the
app (not SI units), again to match the spreadsheet.
"""
from __future__ import annotations

import math

from nozzle_fit_tool.models import LaserSource


def beam_quality_m2(source: LaserSource) -> float:
    """Beam quality factor M2, derived from the beam parameter product at 99% power
    content (BPP_99) and the wavelength:

        M2 = BPP_99 / (wavelength / pi)   (wavelength and BPP_99 in consistent units, see below)

    Excel: ``M_2 = BPP_99/(wavelength/PI()/1000)``.
    """
    wavelength_um = source.wavelength_nm / 1000
    return source.bpp_99_mm_mrad / (wavelength_um / math.pi)


def waist_radius_mm(source: LaserSource, magnification: float) -> float:
    """Beam radius at the focus/waist, w0 [mm]."""
    waist_radius_um = magnification * source.fiber_diameter_um / 2
    return waist_radius_um / 1000


def rayleigh_range_mm(source: LaserSource, magnification: float) -> float:
    """Rayleigh range Zr [mm]: the distance from the waist at which the beam radius has
    grown by a factor sqrt(2):

        Zr = pi * w0^2 / (wavelength * M2)

    Excel symbol: ``Z_r``.
    """
    waist_radius_um = magnification * source.fiber_diameter_um / 2
    m2 = beam_quality_m2(source)
    return math.pi * waist_radius_um**2 / (source.wavelength_nm * m2)


def beam_radius_mm(
    distance_from_waist_mm: float,
    source: LaserSource,
    magnification: float,
    rayleigh_range: float | None = None,
) -> float:
    """Beam radius w(z) [mm] at ``distance_from_waist_mm`` from the focus/waist:

        w(z) = w0 * sqrt(1 + (z/Zr)^2)
    """
    zr = rayleigh_range if rayleigh_range is not None else rayleigh_range_mm(source, magnification)
    w0_mm = waist_radius_mm(source, magnification)
    return w0_mm * math.sqrt(1 + (distance_from_waist_mm / zr) ** 2)


def distance_for_radius_mm(
    radius_mm: float,
    source: LaserSource,
    magnification: float,
    rayleigh_range: float | None = None,
) -> float | None:
    """Inverse of :func:`beam_radius_mm`: the distance |z| from the focus/waist at which the
    beam reaches ``radius_mm``, found by solving ``w(z) = radius`` for z:

        z = Zr * sqrt((radius/w0)^2 - 1)

    Returns ``None`` if the radius is at or below the waist radius w0 (the beam never gets
    that narrow, so this point never limits the focus range) or if ``radius_mm <= 0``.
    """
    if radius_mm <= 0:
        return None
    zr = rayleigh_range if rayleigh_range is not None else rayleigh_range_mm(source, magnification)
    w0_mm = waist_radius_mm(source, magnification)
    radius_ratio_squared_minus_one = (radius_mm / w0_mm) ** 2 - 1
    if radius_ratio_squared_minus_one < 0:
        return None
    return zr * math.sqrt(radius_ratio_squared_minus_one)

