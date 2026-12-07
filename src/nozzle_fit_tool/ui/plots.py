"""Builds Plotly figures for the 2D cross-section/graph and the 3D view.

Positions are expressed in mm relative to the plate surface (z=0 at the plate,
positive = up towards the cutting head), matching the 'Beam shape
visualization' sheet's convention. The 2D figure is drawn as a schematic
cutaway illustration (filled shapes, no axes/gridlines) rather than a data
graph, so it reads as "a nozzle sliced in half with the beam inside it".
"""
from __future__ import annotations

import numpy as np
import plotly.graph_objects as go

from nozzle_fit_tool.fit import FitResult
from nozzle_fit_tool.models import (
    LaserSource,
    Nozzle,
    NozzlePoint,
    NozzleSeries,
    external_radius_mm,
    nozzle_point_diameter_mm,
)

# Color scheme: the nozzle is drawn in copper, the laser beam in shades of red.
COPPER = "#B87333"
COPPER_FILL = "rgba(184, 115, 51, 0.9)"
BEAM_RED_MANUAL = "#FF2222"  # the beam at the user-chosen focus position (always shown)
BEAM_RED_MANUAL_FILL = "rgba(255, 34, 34, 0.35)"
BEAM_RED_HIGH = "#8B0000"  # dark red: beam at the highest allowed focus (advanced mode)
BEAM_RED_LOW = "#FF8A80"  # light red: beam at the lowest allowed focus (advanced mode)
PLATE_GRAY = "#9E9E9E"
INSERT_GOLD = "#D4A017"  # the insert of a double nozzle (geometry preview only)
INSERT_GOLD_FILL = "rgba(212, 160, 23, 0.9)"
POINT_GROUP_COLORS = {"outer": "#FFFFFF", "booster": "#7FDBFF", "inner": "#FFE066"}

# The nozzle data only has the bore (hollow) radius at each point, not the nozzle's
# actual outer housing diameter. To still draw a solid-looking copper wall around the
# bore, we add a fixed illustrative wall thickness - this is for visualization only,
# not a measured dimension.
NOZZLE_WALL_THICKNESS_MM = 3.0

# Illustrative radial depth of the drawn thread ribbles (see _add_thread_ribbles) -
# not a measured thread dimension.
THREAD_RIBBLE_DEPTH_MM = 0.3

# Geometry preview only, for the insert of double nozzles - none of these are measured
# dimensions (no data for them exists yet): how much wider than its inner bore the insert
# is drawn, the gap between insert and chamber wall, and the insert's wall thickness at
# its open back end (which sets how far its bore flares out).
INSERT_OUTER_MARGIN_MM = 1.0
INSERT_GAP_MM = 0.4
INSERT_BORE_WALL_MM = 0.35


def _beam_radius_mm(z_mm: np.ndarray, focus_position_mm: float, source: LaserSource, magnification: float, rayleigh_range_mm: float) -> np.ndarray:
    """Vectorised version of physics.beam_radius_mm: w(z) = w0 * sqrt(1 + (z/Zr)^2),
    with z measured as distance from the focus position (the beam waist)."""
    distance_from_waist_mm = z_mm - focus_position_mm
    waist_radius_mm = magnification * source.fiber_diameter_um / 2 / 1000
    return waist_radius_mm * np.sqrt(1 + (distance_from_waist_mm / rayleigh_range_mm) ** 2)


def _nozzle_outline(result: FitResult, *, safety_margin: bool) -> tuple[list[float], list[float]]:
    """Returns (height_above_plate, radius) polyline points describing the nozzle as
    ONE continuous body, reusing the constriction points already computed by
    compute_fit() so the drawing always matches the calculation. Points from every
    group ("outer", "inner", "booster") are merged and ordered by distance from the
    tip, so e.g. a double nozzle's outer tip bore and inner insert bore are connected
    by a single wall instead of being drawn as separate, disconnected segments."""
    all_points = sorted(
        (p for p in result.points if p.group in ("outer", "inner", "booster") and p.bore_diameter_mm > 0),
        key=lambda p: p.position_from_tip_mm,
    )
    heights: list[float] = []
    radii: list[float] = []
    for point in all_points:
        height_above_plate_mm = result.dtcp_mm + point.position_from_tip_mm
        radius_mm = point.bore_diameter_mm * (1 - 0.05) / 2 if safety_margin else point.bore_diameter_mm / 2
        heights.append(height_above_plate_mm)
        radii.append(radius_mm)
    return heights, radii


def _outer_profile_mm(series: NozzleSeries | None, dtcp_mm: float) -> tuple[list[float], list[float]]:
    """Returns (height_above_plate, radius) for the real scanned external silhouette
    of `series` (see NozzleSeries.external_profile), or ([], []) when not available."""
    if series is None or not series.external_profile:
        return [], []
    heights = [dtcp_mm + p.position_from_tip_mm for p in series.external_profile]
    radii = [p.radius_mm for p in series.external_profile]
    if series.thread_pitch_mm > 0:
        heights, radii = _add_thread_ribbles(heights, radii, pitch_mm=series.thread_pitch_mm)
    return heights, radii


def _add_thread_ribbles(heights: list[float], radii: list[float], *, pitch_mm: float) -> tuple[list[float], list[float]]:
    """Redraws the straight segment at the top of the profile (the mounting thread's
    plain-cylinder stand-in) as a crest/root/crest/... zigzag at the given pitch, so
    it reads as a metric (60 deg V-profile) thread instead of a bare post."""
    end = len(radii) - 1
    start = end
    while start > 0 and radii[start - 1] == radii[end]:
        start -= 1
    length = heights[end] - heights[start]
    if start == end or length <= 0:
        return heights, radii
    crest_radius = radii[end]
    root_radius = crest_radius - THREAD_RIBBLE_DEPTH_MM
    period_count = max(1, round(length / pitch_mm))
    step = length / (period_count * 2)
    ribbled_heights = [heights[start]]
    ribbled_radii = [crest_radius]
    for i in range(1, period_count * 2 + 1):
        ribbled_heights.append(heights[start] + i * step)
        ribbled_radii.append(root_radius if i % 2 else crest_radius)
    return heights[:start] + ribbled_heights, radii[:start] + ribbled_radii


def _with_scroll_zoom(fig: go.Figure) -> dict:
    """Converts a figure to the dict form ui.plotly needs to pick up a 'config', and
    enables scroll-to-zoom (mouse wheel zooms the chart instead of scrolling the page)."""
    figure_dict = fig.to_dict()
    figure_dict["config"] = {"scrollZoom": True}
    return figure_dict


def _nozzle_wall_traces(
    bore_heights: list[float], bore_radii: list[float],
    outer_heights: list[float], outer_radii: list[float],
    *, name: str, show_legend: bool,
    fill_color: str = COPPER_FILL, line_color: str = COPPER,
) -> list[go.Scatter]:
    """Builds the left/right copper wall strips for one nozzle part, so the bore
    itself stays hollow/transparent. The inner edge is always the actual bore
    polyline (never stretched/faked beyond its own known heights) and the outer edge
    is the series' real external_profile scan data when available - these two edges
    are drawn independently (not merged onto shared height samples), since accurate
    inner-contour scan data isn't available yet. Falls back to a fixed illustrative
    wall thickness added to the bore radius when there's no external_profile."""
    if outer_heights:
        outer = outer_heights, outer_radii
    else:
        outer = bore_heights, [r + NOZZLE_WALL_THICKNESS_MM for r in bore_radii]
    traces = []
    for side in (1, -1):
        wall_x = [side * r for r in bore_radii] + [side * r for r in reversed(outer[1])]
        wall_y = bore_heights + list(reversed(outer[0]))
        traces.append(go.Scatter(
            x=wall_x, y=wall_y, mode="lines", fill="toself",
            fillcolor=fill_color, line={"color": line_color, "width": 1},
            name=name, showlegend=show_legend and side == 1, hoverinfo="skip",
        ))
    return traces


def build_2d_figure(
    result: FitResult,
    source: LaserSource,
    series: NozzleSeries | None = None,
    *,
    material_thickness_mm: float,
    manual_focus_mm: float,
    z_min_mm: float,
    z_max_mm: float,
    advanced: bool = False,
) -> dict:
    z_mm = np.linspace(z_min_mm, z_max_mm, 400)
    fig = go.Figure()

    manual_radius_mm = _beam_radius_mm(z_mm, manual_focus_mm, source, result.magnification, result.rayleigh_range_mm)
    beam_outline_x = list(manual_radius_mm) + list(-manual_radius_mm[::-1])
    beam_outline_y = list(z_mm) + list(z_mm[::-1])
    fig.add_trace(go.Scatter(
        x=beam_outline_x, y=beam_outline_y, mode="lines", fill="toself",
        fillcolor=BEAM_RED_MANUAL_FILL, line={"color": BEAM_RED_MANUAL, "width": 2},
        name="Laserstraal (handmatige focus)",
    ))

    if advanced:
        for label, focus_mm, color in [
            ("Hoogste focus (Z_high)", result.z_high_mm, BEAM_RED_HIGH),
            ("Laagste focus (Z_low)", result.z_low_mm, BEAM_RED_LOW),
        ]:
            radius_mm = _beam_radius_mm(z_mm, focus_mm, source, result.magnification, result.rayleigh_range_mm)
            fig.add_trace(go.Scatter(x=radius_mm, y=z_mm, mode="lines", name=label, line={"color": color, "width": 1.5, "dash": "dot"}))
            fig.add_trace(go.Scatter(x=-radius_mm, y=z_mm, mode="lines", line={"color": color, "width": 1.5, "dash": "dot"}, showlegend=False))
            fig.add_hline(y=focus_mm, line={"color": color, "dash": "dot", "width": 1})

    nozzle_outer_max_radius = 0.0
    heights, radii = _nozzle_outline(result, safety_margin=False)
    outer_heights, outer_radii = _outer_profile_mm(series, result.dtcp_mm)
    if heights or outer_heights:
        nozzle_outer_max_radius = max(outer_radii) if outer_radii else max(radii) + NOZZLE_WALL_THICKNESS_MM
        for trace in _nozzle_wall_traces(heights, radii, outer_heights, outer_radii, name="Nozzle", show_legend=True):
            fig.add_trace(trace)

    beam_max_radius_mm = max(
        _beam_radius_mm(np.array([z_min_mm, z_max_mm]), manual_focus_mm, source, result.magnification, result.rayleigh_range_mm).max(),
        _beam_radius_mm(np.array([z_min_mm, z_max_mm]), result.z_high_mm, source, result.magnification, result.rayleigh_range_mm).max(),
        _beam_radius_mm(np.array([z_min_mm, z_max_mm]), result.z_low_mm, source, result.magnification, result.rayleigh_range_mm).max(),
        1.0,
    )
    plate_half_width_mm = max(beam_max_radius_mm, nozzle_outer_max_radius) * 4.0

    # Material plate: a wide, solid-filled gray block drawn behind the beam/nozzle so the
    # beam appears to cut straight through it.
    fig.add_shape(
        type="rect", layer="below",
        x0=-plate_half_width_mm, x1=plate_half_width_mm, y0=-material_thickness_mm, y1=0,
        fillcolor=PLATE_GRAY, line={"color": PLATE_GRAY, "width": 1},
    )

    fig.update_layout(
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02},
        margin={"l": 10, "r": 10, "t": 40, "b": 10},
        # Transparent instead of a fixed white, so the chart blends with the app's
        # current light/dark theme instead of always showing a white box.
        paper_bgcolor="rgba(0, 0, 0, 0)",
        plot_bgcolor="rgba(0, 0, 0, 0)",
    )
    fig.update_xaxes(visible=False, scaleanchor="y", scaleratio=1)
    fig.update_yaxes(visible=False)
    return _with_scroll_zoom(fig)


def build_3d_figure(
    result: FitResult,
    source: LaserSource,
    series: NozzleSeries | None = None,
    *,
    focus_position_mm: float,
    z_min_mm: float,
    z_max_mm: float,
) -> dict:
    z_mm = np.linspace(z_min_mm, z_max_mm, 80)
    theta = np.linspace(0, 2 * np.pi, 40)
    beam_radius_mm = _beam_radius_mm(z_mm, focus_position_mm, source, result.magnification, result.rayleigh_range_mm)

    theta_grid, z_grid = np.meshgrid(theta, z_mm)
    beam_radius_grid = np.tile(beam_radius_mm.reshape(-1, 1), (1, theta.size))
    beam_x = beam_radius_grid * np.cos(theta_grid)
    beam_y = beam_radius_grid * np.sin(theta_grid)

    fig = go.Figure()
    fig.add_trace(go.Surface(x=beam_x, y=beam_y, z=z_grid, colorscale=[[0, BEAM_RED_MANUAL], [1, BEAM_RED_MANUAL]], opacity=0.5, showscale=False, name="Laserstraal"))

    heights, radii = _nozzle_outline(result, safety_margin=False)
    outer_heights, outer_radii = _outer_profile_mm(series, result.dtcp_mm)
    nozzle_heights_src, nozzle_radii_src = (outer_heights, outer_radii) if outer_heights else (
        heights, [r + NOZZLE_WALL_THICKNESS_MM for r in radii]
    )
    if nozzle_heights_src:
        nozzle_heights = np.array(nozzle_heights_src)
        nozzle_radii = np.array(nozzle_radii_src)
        theta_grid2, nozzle_height_grid = np.meshgrid(theta, nozzle_heights)
        nozzle_radius_grid = np.tile(nozzle_radii.reshape(-1, 1), (1, theta.size))
        nozzle_x = nozzle_radius_grid * np.cos(theta_grid2)
        nozzle_y = nozzle_radius_grid * np.sin(theta_grid2)
        fig.add_trace(go.Surface(x=nozzle_x, y=nozzle_y, z=nozzle_height_grid, colorscale=[[0, COPPER], [1, COPPER]], opacity=0.55, showscale=False, name="Nozzle"))

    fig.update_layout(
        scene={
            "xaxis_title": "x [mm]",
            "yaxis_title": "y [mm]",
            "zaxis_title": "hoogte t.o.v. plaat [mm]",
            "aspectmode": "data",
            "bgcolor": "rgba(0, 0, 0, 0)",
        },
        margin={"l": 0, "r": 0, "t": 20, "b": 0},
        paper_bgcolor="rgba(0, 0, 0, 0)",
    )
    return _with_scroll_zoom(fig)


def _clipped_outer_profile_mm(series: NozzleSeries, max_height_mm: float) -> tuple[list[float], list[float]]:
    """Like _outer_profile_mm(series, dtcp_mm=0.0), but truncated to
    position_from_tip_mm <= max_height_mm (with an interpolated point exactly at the
    cutoff). Without this, a series whose external_profile reaches further than its own
    bore `points` (e.g. a scanned mounting thread beyond the last modelled bore point)
    would make _nozzle_wall_traces draw a wall segment folding back past geometry we
    have no bore data for, self-intersecting into a bowtie shape. build_2d_figure
    doesn't need this because its FitResult also includes the cutting head's own
    holder-constriction bore point, which normally extends the bore range out far
    enough to avoid the mismatch - this geometry-only preview has no cutting head."""
    if not series.external_profile or series.external_profile[-1].position_from_tip_mm <= max_height_mm:
        return _outer_profile_mm(series, dtcp_mm=0.0)
    kept = [(p.position_from_tip_mm, p.radius_mm) for p in series.external_profile if p.position_from_tip_mm <= max_height_mm]
    cutoff_radius_mm = external_radius_mm(series, max_height_mm)
    if cutoff_radius_mm is not None:
        kept.append((max_height_mm, cutoff_radius_mm))
    heights = [h for h, _ in kept]
    radii = [r for _, r in kept]
    if series.thread_pitch_mm > 0:
        heights, radii = _add_thread_ribbles(heights, radii, pitch_mm=series.thread_pitch_mm)
    return heights, radii


def _diameter_source_hint(nozzle: Nozzle, point: NozzlePoint) -> str:
    """Names the exact field that sets this point's bore diameter, mirroring the
    precedence in models.nozzle_point_diameter_mm."""
    if point.name in nozzle.point_diameter_overrides_mm:
        return f"Nozzles → point_diameter_overrides_mm → regel '{point.name}: ...'"
    if point.fixed_diameter_mm is not None:
        return f"Nozzle-series → punt '{point.name}' → vaste diameter [mm]"
    if point.group == "inner":
        return "Nozzles → inner_diameter_mm"
    return "Nozzles → outer_diameter_mm"


def _point_hover_text(point: NozzlePoint, diameter_mm: float, nozzle: Nozzle) -> str:
    return (
        f"<b>{point.name}</b> (groep: {point.group})<br>"
        f"diameter: {diameter_mm:g} mm<br>"
        f"&nbsp;&nbsp;→ aanpassen: {_diameter_source_hint(nozzle, point)}<br>"
        f"positie v.a. tip: {point.position_from_tip_mm:g} mm<br>"
        f"&nbsp;&nbsp;→ aanpassen: Nozzle-series → punt '{point.name}' → positie v.a. tip [mm]"
    )


def build_geometry_preview_figure(series: NozzleSeries, nozzle: Nozzle) -> dict:
    """Minimal cross-section preview for the data configurator: just the bore (from
    `series.points`, at `nozzle`'s own diameters) and outer wall (`series`'
    external_profile, or an illustrative wall thickness) - no laser beam or fit math,
    unlike build_2d_figure. Used so editing a Nozzle's or NozzleSeries' fields
    immediately shows what shape they produce.

    Every bore point (and external-profile point) is drawn as a hoverable marker at its
    exact position/radius, whose tooltip names the field(s) to edit to move it.

    Double nozzles (series with "inner" points) are drawn as an outer nozzle body with
    a separate insert inside it, since the inner bore belongs to the insert and is not
    a continuation of the outer tip bore. Following a real SD0 cross-section, the insert
    stands in a chamber from the open back of the nozzle; its inner-bore points are the
    narrow neck at its top, flaring out towards the back. The insert's outer radius, the
    chamber around it and the flare are illustrative (no data for them exists), see the
    INSERT_* constants.

    The vertical axis is position from the nozzle tip (tip at 0), not height above the
    plate, since there's no dTCP/focus context here.
    """
    drawn_points = sorted(
        (
            (p, nozzle_point_diameter_mm(nozzle, p))
            for p in series.points if p.group in ("outer", "inner", "booster")
        ),
        key=lambda t: t[0].position_from_tip_mm,
    )
    drawn_points = [(p, dia) for p, dia in drawn_points if dia > 0]
    insert_points = [(p, dia) for p, dia in drawn_points if p.group == "inner"]
    body_points = [(p, dia) for p, dia in drawn_points if p.group != "inner"]
    if not body_points:
        # No outer/booster bore at all: nothing for an insert to sit in, draw it as the body.
        body_points, insert_points = insert_points, []

    heights = [p.position_from_tip_mm for p, _ in body_points]
    radii = [dia / 2 for _, dia in body_points]
    insert_heights = [p.position_from_tip_mm for p, _ in insert_points]
    insert_radii = [dia / 2 for _, dia in insert_points]

    fig = go.Figure()
    chamber_radius_mm: float | None = None
    insert_outer_radius_mm = 0.0
    insert_bore_heights: list[float] = []
    insert_bore_radii: list[float] = []
    if insert_points:
        top_mm = max(series.length_mm, *heights, *insert_heights)
        insert_outer_radius_mm = max(insert_radii) + INSERT_OUTER_MARGIN_MM
        chamber_radius_mm = max(insert_outer_radius_mm, max(radii)) + INSERT_GAP_MM
        # Outer body: tip bore, then a chamber (wide enough to hold the insert) up to the top.
        body_bore_heights = heights + ([heights[-1], top_mm] if top_mm > heights[-1] else [heights[-1]])
        body_bore_radii = radii + [chamber_radius_mm] * (2 if top_mm > heights[-1] else 1)
        outer_heights, outer_radii = _clipped_outer_profile_mm(series, top_mm)
        # The insert stands in the chamber from the open back of the nozzle: its inner-bore
        # points are the narrow neck at its top, which then flares out towards the back.
        flare_radius_mm = max(insert_outer_radius_mm - INSERT_BORE_WALL_MM, max(insert_radii))
        insert_bore_heights = insert_heights + ([top_mm] if top_mm > insert_heights[-1] else [])
        insert_bore_radii = insert_radii + ([flare_radius_mm] if top_mm > insert_heights[-1] else [])
    else:
        body_bore_heights, body_bore_radii = heights, radii
        outer_heights, outer_radii = (
            _clipped_outer_profile_mm(series, max(heights)) if heights else _outer_profile_mm(series, dtcp_mm=0.0)
        )
        top_mm = max(heights) if heights else series.length_mm

    if body_bore_heights or outer_heights:
        for trace in _nozzle_wall_traces(body_bore_heights, body_bore_radii, outer_heights, outer_radii, name="Nozzle", show_legend=False):
            fig.add_trace(trace)
    if len(insert_bore_heights) >= 2:
        for trace in _nozzle_wall_traces(
            insert_bore_heights, insert_bore_radii,
            [insert_heights[0], top_mm], [insert_outer_radius_mm] * 2,
            name="Insert", show_legend=False, fill_color=INSERT_GOLD_FILL, line_color=INSERT_GOLD,
        ):
            fig.add_trace(trace)

    # Point/length labels use text-mode scatter traces rather than fig.add_annotation():
    # annotations pad the axis autorange to fit their rendered text width, which (combined
    # with the x/y scaleanchor below) blows up the apparent nozzle size to a tiny sliver -
    # scatter text doesn't affect autorange the same way.
    if outer_radii:
        max_radius_mm = max(radii + insert_radii + outer_radii)
    elif radii or insert_radii:
        max_radius_mm = max(radii + insert_radii) + NOZZLE_WALL_THICKNESS_MM
    else:
        max_radius_mm = NOZZLE_WALL_THICKNESS_MM
    label_x = max_radius_mm * 1.15

    if drawn_points:
        # One marker per side, exactly on the bore edge, so it can be hovered from either wall.
        marker_x = [dia / 2 for _, dia in drawn_points] + [-dia / 2 for _, dia in drawn_points]
        marker_y = [p.position_from_tip_mm for p, _ in drawn_points] * 2
        hover_texts = [_point_hover_text(p, dia, nozzle) for p, dia in drawn_points] * 2
        marker_colors = [POINT_GROUP_COLORS.get(p.group, "#FFFFFF") for p, _ in drawn_points] * 2
        fig.add_trace(go.Scatter(
            x=marker_x, y=marker_y, mode="markers",
            marker={"color": marker_colors, "size": 8, "line": {"color": "#222222", "width": 1.5}},
            text=hover_texts, hoverinfo="text", showlegend=False,
        ))
        fig.add_trace(go.Scatter(
            x=[label_x] * len(drawn_points), y=[p.position_from_tip_mm for p, _ in drawn_points],
            text=[p.name for p, _ in drawn_points],
            mode="text", textposition="middle right", textfont={"size": 10}, cliponaxis=False,
            showlegend=False, hoverinfo="skip",
        ))

    profile_points = [
        (i, p) for i, p in enumerate(series.external_profile, start=1) if p.position_from_tip_mm <= top_mm
    ]
    if profile_points:
        profile_x = [p.radius_mm for _, p in profile_points] + [-p.radius_mm for _, p in profile_points]
        profile_y = [p.position_from_tip_mm for _, p in profile_points] * 2
        profile_hover = [
            f"<b>extern profiel, punt {i}</b><br>positie v.a. tip: {p.position_from_tip_mm:g} mm<br>"
            f"buitenstraal: {p.radius_mm:g} mm<br>&nbsp;&nbsp;→ aanpassen: Nozzle-series → "
            f"Extern profiel (external_profile) → rij {i}"
            for i, p in profile_points
        ] * 2
        fig.add_trace(go.Scatter(
            x=profile_x, y=profile_y, mode="markers",
            marker={"color": "#BBBBBB", "size": 7, "symbol": "diamond", "line": {"color": "#222222", "width": 1}},
            text=profile_hover, hoverinfo="text", showlegend=False,
        ))

    if series.length_mm > 0:
        fig.add_hline(y=series.length_mm, line={"color": "#888888", "dash": "dash", "width": 1})
        fig.add_trace(go.Scatter(
            x=[0.0, label_x], y=[series.length_mm] * 2, text=["", "lengte (length_mm)"],
            mode="markers+text", textposition="middle right", textfont={"size": 10}, cliponaxis=False,
            marker={"color": "#888888", "size": 7, "symbol": "square"},
            hovertext=[
                f"<b>length_mm</b>: {series.length_mm:g} mm<br>&nbsp;&nbsp;→ aanpassen: Nozzle-series → length_mm"
            ] * 2,
            hoverinfo="text", showlegend=False,
        ))

    fig.update_layout(
        margin={"l": 10, "r": 130, "t": 20, "b": 10},
        paper_bgcolor="rgba(0, 0, 0, 0)",
        plot_bgcolor="rgba(0, 0, 0, 0)",
        showlegend=False,
        hoverlabel={"align": "left"},
    )
    fig.update_xaxes(
        title_text="straal [mm]", scaleanchor="y", scaleratio=1, zeroline=True,
        range=[-max_radius_mm * 1.1, max_radius_mm * 1.75],
    )
    fig.update_yaxes(
        title_text="positie v.a. tip [mm]", zeroline=True, zerolinecolor="rgba(128, 128, 128, 0.6)",
        range=[-1.0, top_mm + 1.0],
    )
    return _with_scroll_zoom(fig)
