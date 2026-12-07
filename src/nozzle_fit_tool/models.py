"""Data models for lens/nozzle fit calculations, loaded from the JSON files in ``data/``."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources

# Fixed physical relation between the 86%- and 99%-power-content beam parameter products
# (see 'Laser Beam Propagation.txt'): BPP_99% = BPP_86% * 1.517, for any Gaussian beam.
BPP_99_OVER_86_RATIO = 1.517


@dataclass(frozen=True)
class NozzlePoint:
    """One named point along a nozzle's own bore geometry (within the nozzle body),
    the same for every nozzle in a series - only the bore diameter at that point
    differs per individual nozzle (see Nozzle.point_diameter_overrides_mm)."""

    name: str
    group: str  # "outer" | "inner" | "booster" - which beam path this point belongs to
    position_from_tip_mm: float
    # If set, this point's bore diameter is fixed and the same for every nozzle in the
    # series (e.g. the 9mm back-bore opening shared by all single nozzles), overriding
    # the nozzle's own outer/inner diameter that would otherwise apply (see
    # nozzle_point_diameter_mm below). None (default) means "use the nozzle's own
    # diameter", as before.
    fixed_diameter_mm: float | None = None


@dataclass(frozen=True)
class ExternalProfilePoint:
    """One point of the nozzle's real external (outer housing) silhouette, scanned from
    a CAD cross-section - purely for the 2D/3D illustration, not used in the fit
    calculation (see NozzleSeries.external_profile)."""

    position_from_tip_mm: float
    radius_mm: float


@dataclass(frozen=True)
class NozzleSeries:
    """Geometry shared by every nozzle of one series (e.g. SS0, SD0, BS0)."""

    id: str
    name: str
    length_mm: float
    bevel_r_mm: float
    bevel_f_mm: float
    points: list[NozzlePoint]
    notes: str = ""
    # Real outer-housing silhouette (tip to back), ordered by position_from_tip_mm, for
    # drawing an accurate nozzle shape instead of a fixed illustrative wall thickness.
    # Empty for series without a scanned CAD cross-section yet.
    external_profile: list[ExternalProfilePoint] = field(default_factory=list)
    # Pitch of the metric mounting thread on the external profile's topmost straight
    # segment, purely so the 2D/3D drawing can show thread ribbles there - 0 (default)
    # draws that segment as a plain cylinder instead.
    thread_pitch_mm: float = 0.0

    @property
    def is_bevel(self) -> bool:
        return self.bevel_r_mm > 0

    def groups(self) -> set[str]:
        return {p.group for p in self.points}


@dataclass(frozen=True)
class Nozzle:
    id: str
    name_new: str
    catalog_number: str
    description: str
    series_id: str
    outer_diameter_mm: float
    inner_diameter_mm: float
    # Rare per-nozzle overrides of a series point's bore diameter, keyed by point name.
    # Almost always empty: a point's bore is simply this nozzle's outer/inner diameter.
    point_diameter_overrides_mm: dict[str, float] = field(default_factory=dict)


def nozzle_point_diameter_mm(nozzle: Nozzle, point: NozzlePoint) -> float:
    """The bore diameter of ``nozzle`` at one of its series' geometry points."""
    if point.name in nozzle.point_diameter_overrides_mm:
        return nozzle.point_diameter_overrides_mm[point.name]
    if point.fixed_diameter_mm is not None:
        return point.fixed_diameter_mm
    if point.group == "inner":
        return nozzle.inner_diameter_mm
    return nozzle.outer_diameter_mm  # "outer" and "booster" groups both use the outer diameter


@dataclass(frozen=True)
class LaserSource:
    id: str
    name: str
    manufacturer: str
    series: str
    max_power_kw: float
    wavelength_nm: float
    bpp_86_mm_mrad: float
    fiber_diameter_um: float
    notes: str = ""

    @property
    def bpp_99_mm_mrad(self) -> float:
        return self.bpp_86_mm_mrad * BPP_99_OVER_86_RATIO


@dataclass(frozen=True)
class CuttingHead:
    id: str
    name: str
    manufacturer: str
    series: str
    magnification: float
    # Distance from the ceramic tip to the head's fixed 0-focus position (see
    # zero_focus_offset_mm() below) - negative values mean 0-focus sits further towards
    # the material than the ceramic tip.
    nozzle_focus_offset_mm: float
    reference_nozzle_length_mm: float
    focus_range_high_mm: float
    focus_range_low_mm: float
    holder_constriction_diameter_mm: float
    holder_constriction_position_mm: float
    holder_constriction_position_bevel_mm: float
    inner_higher_diameter_straight_mm: float
    inner_higher_diameter_bevel_mm: float
    # Distance from an adapter's tip (instead of the ceramic) to the 0-focus position, for
    # heads that use an adapter between the ceramic and the nozzle. None = no adapter,
    # use nozzle_focus_offset_mm instead (see zero_focus_offset_mm() below).
    adapter_tip_to_zero_focus_mm: float | None = None
    # Variable-magnification heads: when True, `magnification` above is ignored and the
    # focus range bounds are computed from the two linear formulas below as a function of
    # the selected magnification (bound = slope * magnification + intercept). Placeholder
    # until real formulas are supplied.
    variable_magnification: bool = False
    magnification_min: float | None = None
    magnification_max: float | None = None
    focus_range_high_slope_mm: float | None = None
    focus_range_high_intercept_mm: float | None = None
    focus_range_low_slope_mm: float | None = None
    focus_range_low_intercept_mm: float | None = None
    notes: str = ""

    def focus_range_for_magnification(self, magnification: float) -> tuple[float, float]:
        """Returns (high, low) physical focus travel limits for the given magnification."""
        if not self.variable_magnification:
            return self.focus_range_high_mm, self.focus_range_low_mm
        assert self.focus_range_high_slope_mm is not None and self.focus_range_high_intercept_mm is not None
        assert self.focus_range_low_slope_mm is not None and self.focus_range_low_intercept_mm is not None
        high = self.focus_range_high_slope_mm * magnification + self.focus_range_high_intercept_mm
        low = self.focus_range_low_slope_mm * magnification + self.focus_range_low_intercept_mm
        return high, low


def zero_focus_offset_mm(series: NozzleSeries, head: CuttingHead) -> float:
    """Distance from a mounted nozzle's tip up to the cutting head's 0-focus position
    (see 'Machine, laser source and cutting head objects.txt'). The 0-focus position is
    fixed per cutting head - from the ceramic tip (`nozzle_focus_offset_mm`), or from an
    adapter's tip instead (`adapter_tip_to_zero_focus_mm`) when one is used - so this is
    the single source of truth for it; only the distance from THIS series' own (possibly
    longer/shorter) tip up to that fixed point changes per series."""
    head_zero_focus_mm = (
        head.adapter_tip_to_zero_focus_mm if head.adapter_tip_to_zero_focus_mm is not None
        else head.nozzle_focus_offset_mm
    )
    return series.length_mm - head.reference_nozzle_length_mm - head_zero_focus_mm


@dataclass(frozen=True)
class Machine:
    id: str
    name: str
    # What the "manual focus position" input is measured from on this machine:
    # "plate" = relative to the plate surface, "nozzle_tip" = relative to the nozzle tip.
    focus_reference: str = "plate"
    # Allow-lists restricting which equipment is valid for this machine. An empty list
    # means "all loaded items of that type are allowed" (used for machines not yet scoped).
    supported_nozzle_series: list[str] = field(default_factory=list)
    supported_cutting_heads: list[str] = field(default_factory=list)
    supported_laser_sources: list[str] = field(default_factory=list)
    notes: str = ""

    def allows_nozzle_series(self, series_id: str) -> bool:
        return not self.supported_nozzle_series or series_id in self.supported_nozzle_series

    def allows_cutting_head(self, head_id: str) -> bool:
        return not self.supported_cutting_heads or head_id in self.supported_cutting_heads

    def allows_laser_source(self, source_id: str) -> bool:
        return not self.supported_laser_sources or source_id in self.supported_laser_sources


def _load_json(filename: str) -> list[dict]:
    with resources.files("nozzle_fit_tool.data").joinpath(filename).open("r", encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def load_nozzle_series() -> list[NozzleSeries]:
    series_list = []
    for item in _load_json("nozzle_series.json"):
        points = [NozzlePoint(**p) for p in item["points"]]
        external_profile = [ExternalProfilePoint(**p) for p in item.get("external_profile", [])]
        series_list.append(NozzleSeries(**{**item, "points": points, "external_profile": external_profile}))
    return series_list


def external_radius_mm(series: NozzleSeries, position_from_tip_mm: float) -> float | None:
    """Linearly interpolates (clamped at the ends) the real outer radius at a given
    position from the tip, or None if `series` has no scanned external_profile."""
    profile = series.external_profile
    if not profile:
        return None
    if position_from_tip_mm <= profile[0].position_from_tip_mm:
        return profile[0].radius_mm
    if position_from_tip_mm >= profile[-1].position_from_tip_mm:
        return profile[-1].radius_mm
    for a, b in zip(profile, profile[1:]):
        if a.position_from_tip_mm <= position_from_tip_mm <= b.position_from_tip_mm:
            if a.position_from_tip_mm == b.position_from_tip_mm:  # vertical step (flat shoulder)
                return b.radius_mm
            t = (position_from_tip_mm - a.position_from_tip_mm) / (b.position_from_tip_mm - a.position_from_tip_mm)
            return a.radius_mm + t * (b.radius_mm - a.radius_mm)
    return profile[-1].radius_mm


@lru_cache(maxsize=1)
def _nozzle_series_by_id() -> dict[str, NozzleSeries]:
    return {s.id: s for s in load_nozzle_series()}


def get_nozzle_series(series_id: str) -> NozzleSeries:
    return _nozzle_series_by_id()[series_id]


@lru_cache(maxsize=1)
def load_nozzles() -> list[Nozzle]:
    return [Nozzle(**item) for item in _load_json("nozzles.json")]


@lru_cache(maxsize=1)
def load_sources() -> list[LaserSource]:
    return [LaserSource(**item) for item in _load_json("sources.json")]


@lru_cache(maxsize=1)
def load_cutting_heads() -> list[CuttingHead]:
    return [CuttingHead(**item) for item in _load_json("cutting_heads.json")]


@lru_cache(maxsize=1)
def load_machines() -> list[Machine]:
    return [Machine(**item) for item in _load_json("machines.json")]


def clear_data_caches() -> None:
    """Clears all lru_cache-backed JSON loaders above, so the next load_*() call
    re-reads the data/ files from disk. Call this after writing changes to them
    (e.g. from the graphical data configurator)."""
    load_nozzle_series.cache_clear()
    _nozzle_series_by_id.cache_clear()
    load_nozzles.cache_clear()
    load_sources.cache_clear()
    load_cutting_heads.cache_clear()
    load_machines.cache_clear()
