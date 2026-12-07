"""Core nozzle-fit calculation.

Ported from the 'Focus range calculation' sheet of
'Focus range calculation - Precitec 3.xlsx', restructured to match the
'Nozzle object.txt' / 'Nozzle clipping calculation.txt' domain model.

Method
------
The nozzle and cutting head form a handful of "constriction points" along the
optical axis: places where the beam must stay narrower than the available
bore, or the beam clips and burns the nozzle/head. Each constriction point has:

  - a bore diameter (how wide the opening is at that point), and
  - a position (how far it is from the nozzle tip).

Most constriction points belong to the nozzle itself (its series' own bore
geometry); one belongs to the cutting head (the holder's internal bore, which
every nozzle's beam must still pass through after leaving the nozzle).

For every constriction point we calculate the range of focus positions for
which the beam stays narrower than that bore. The overall allowed focus range
is the overlap of all of these per-point ranges, intersected with the cutting
head's own physical focus travel.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from nozzle_fit_tool.models import (
    CuttingHead,
    LaserSource,
    Machine,
    Nozzle,
    NozzleSeries,
    get_nozzle_series,
    nozzle_point_diameter_mm,
    zero_focus_offset_mm,
)
from nozzle_fit_tool.physics import distance_for_radius_mm, rayleigh_range_mm


@dataclass(frozen=True)
class ConstrictionPoint:
    """One place along the optical axis where the beam must pass through a bore."""

    group: str  # "outer" | "inner" | "booster" | "head_travel"
    name: str  # e.g. "outer_low", "holder_constriction", "focus_range"
    bore_diameter_mm: float  # 0 means "not applicable for this nozzle"
    position_from_tip_mm: float
    limits_focus_range: bool  # False if the bore never constrains the beam (e.g. diameter 0)
    highest_allowed_focus_mm: float | None  # relative to the plate; None if not limiting
    lowest_allowed_focus_mm: float | None  # relative to the plate; None if not limiting


@dataclass(frozen=True)
class FitResult:
    dtcp_mm: float  # distance from the nozzle tip to the plate (dTCP)
    rayleigh_range_mm: float
    magnification: float  # effective magnification used for this fit (fixed or selected)
    z_high_mm: float  # highest allowed focus position, relative to the plate
    z_low_mm: float  # lowest allowed focus position, relative to the plate
    points: list[ConstrictionPoint]

    def focus_fits(self, focus_position_mm: float) -> bool:
        """Whether a given focus position (relative to the plate) is within the allowed range."""
        return self.z_low_mm <= focus_position_mm <= self.z_high_mm


def _dtcp_mm(
    series: NozzleSeries,
    nozzle_gap_mm: float,
    bevel_angle_deg: float,
    *,
    apply_bevel_correction: bool,
) -> float:
    """Distance from the nozzle tip to the plate (dTCP).

    On machines where the focus value is referenced to the plate (e.g. V353,
    ``apply_bevel_correction=True``), a non-zero bevel angle tilts the nozzle, so the gap
    has to be projected onto the cutting axis using the nozzle series' bevel geometry
    (bevel_r/bevel_f, 0 for non-bevel series):

        dTCP = (nozzle_gap + R) / cos(angle) + F * tan(angle) - R

    On machines where the focus value is referenced to the nozzle tip instead (e.g.
    V342/V845), dTCP is simply the nozzle gap, unaffected by the bevel angle.
    """
    if not apply_bevel_correction:
        return nozzle_gap_mm
    bevel_angle_rad = math.radians(abs(bevel_angle_deg))
    projected_gap_mm = (nozzle_gap_mm + series.bevel_r_mm) / math.cos(bevel_angle_rad)
    bevel_correction_mm = series.bevel_f_mm * math.tan(bevel_angle_rad) - series.bevel_r_mm
    return projected_gap_mm + bevel_correction_mm


def _allowed_focus_range_for_point(
    bore_diameter_mm: float,
    position_from_tip_mm: float,
    *,
    series: NozzleSeries,
    source: LaserSource,
    magnification: float,
    rayleigh_range_mm: float,
    safety_factor: float,
    dtcp_mm: float,
    zero_focus_offset_mm: float,
) -> tuple[float, float] | None:
    """For one constriction point, returns (highest, lowest) allowed focus position
    [mm, relative to the plate], or None if the point never limits the focus range.

    The beam radius at distance z from the waist is w(z) = w0*sqrt(1+(z/Zr)^2) (see
    physics.beam_radius_mm). We need the two focus positions for which the beam radius
    at this point's position equals the bore radius (reduced by the safety margin):
    one with the waist above the point, one with the waist below it.
    """
    usable_radius_mm = bore_diameter_mm * (1 - safety_factor) / 2
    distance_from_waist_mm = distance_for_radius_mm(usable_radius_mm, source, magnification, rayleigh_range_mm)
    if distance_from_waist_mm is None:
        return None

    # Position of this point relative to the cutting head's 0-focus position, and back
    # again relative to the plate (the 0-focus offset cancels out between the two
    # conversions for points fixed to the nozzle itself, but we keep both steps to
    # mirror the spreadsheet exactly - it does NOT cancel for the head's own focus
    # travel limit, see compute_fit below).
    position_relative_to_focus_mm = position_from_tip_mm - zero_focus_offset_mm
    highest_focus_relative_to_nozzle = distance_from_waist_mm + position_relative_to_focus_mm
    lowest_focus_relative_to_nozzle = -distance_from_waist_mm + position_relative_to_focus_mm
    highest_allowed_focus_mm = highest_focus_relative_to_nozzle + dtcp_mm + zero_focus_offset_mm
    lowest_allowed_focus_mm = lowest_focus_relative_to_nozzle + dtcp_mm + zero_focus_offset_mm
    return highest_allowed_focus_mm, lowest_allowed_focus_mm


def compute_fit(
    nozzle: Nozzle,
    source: LaserSource,
    head: CuttingHead,
    machine: Machine,
    *,
    nozzle_gap_mm: float,
    bevel_angle_deg: float = 0.0,
    safety_factor: float = 0.05,
    magnification: float | None = None,
) -> FitResult:
    series = get_nozzle_series(nozzle.series_id)

    effective_magnification = magnification if head.variable_magnification else head.magnification
    if effective_magnification is None:
        raise ValueError("A magnification value is required for variable-magnification cutting heads.")

    apply_bevel_correction = machine.focus_reference == "plate"
    dtcp_mm = _dtcp_mm(series, nozzle_gap_mm, bevel_angle_deg, apply_bevel_correction=apply_bevel_correction)
    rayleigh_range = rayleigh_range_mm(source, effective_magnification)
    # Fixed per cutting head (see models.zero_focus_offset_mm) - independent of the
    # machine, so this is the same "absolute 0 point" regardless of which machine the
    # head/nozzle combination is mounted on.
    zero_focus_mm = zero_focus_offset_mm(series, head)

    groups_present = series.groups()
    constriction_position_mm = (
        head.holder_constriction_position_bevel_mm if series.is_bevel else head.holder_constriction_position_mm
    )

    points: list[ConstrictionPoint] = []

    def add_point(group: str, name: str, bore_diameter_mm: float, position_from_tip_mm: float) -> None:
        allowed_range = _allowed_focus_range_for_point(
            bore_diameter_mm, position_from_tip_mm,
            series=series, source=source, magnification=effective_magnification,
            rayleigh_range_mm=rayleigh_range, safety_factor=safety_factor, dtcp_mm=dtcp_mm,
            zero_focus_offset_mm=zero_focus_mm,
        )
        highest_mm, lowest_mm = allowed_range if allowed_range is not None else (None, None)
        points.append(ConstrictionPoint(
            group=group, name=name,
            bore_diameter_mm=bore_diameter_mm, position_from_tip_mm=position_from_tip_mm,
            limits_focus_range=allowed_range is not None,
            highest_allowed_focus_mm=highest_mm, lowest_allowed_focus_mm=lowest_mm,
        ))

    # Points defined by the nozzle's own series geometry (within the nozzle body).
    for point in series.points:
        add_point(point.group, point.name, nozzle_point_diameter_mm(nozzle, point), point.position_from_tip_mm)

    # The cutting head's own holder constriction: a fixed internal bore the beam must
    # still pass through after leaving the nozzle, independent of which nozzle is
    # mounted. Which diameter applies depends on which bore (outer/inner/booster) is
    # actually in use for this nozzle's series.
    if "outer" in groups_present:
        add_point("outer", "holder_constriction", head.holder_constriction_diameter_mm, constriction_position_mm)
    if "inner" in groups_present:
        inner_constriction_diameter_mm = (
            head.inner_higher_diameter_bevel_mm if series.is_bevel else head.inner_higher_diameter_straight_mm
        )
        add_point("inner", "holder_constriction", inner_constriction_diameter_mm, constriction_position_mm)
    if "booster" in groups_present:
        add_point("booster", "holder_constriction", head.holder_constriction_diameter_mm, constriction_position_mm)

    # The cutting head also has its own physical focus travel limit, independent of the
    # nozzle geometry. Convert it to plate-relative coordinates the same way as the points
    # above so it can be intersected with them below.
    head_high_mm, head_low_mm = head.focus_range_for_magnification(effective_magnification)
    head_highest_mm = head_high_mm + dtcp_mm + zero_focus_mm
    head_lowest_mm = head_low_mm + dtcp_mm + zero_focus_mm
    points.append(ConstrictionPoint(
        group="head_travel", name="focus_range", bore_diameter_mm=0.0, position_from_tip_mm=0.0,
        limits_focus_range=True,
        highest_allowed_focus_mm=head_highest_mm, lowest_allowed_focus_mm=head_lowest_mm,
    ))

    # The allowed focus range is the overlap of every point's individual range: the
    # lowest of all the "highest allowed" values, and the highest of all the "lowest
    # allowed" values.
    highest_values = [p.highest_allowed_focus_mm for p in points if p.limits_focus_range]
    lowest_values = [p.lowest_allowed_focus_mm for p in points if p.limits_focus_range]
    z_high_mm = min(highest_values)
    z_low_mm = max(lowest_values)

    return FitResult(
        dtcp_mm=dtcp_mm, rayleigh_range_mm=rayleigh_range, magnification=effective_magnification,
        z_high_mm=z_high_mm, z_low_mm=z_low_mm, points=points,
    )
