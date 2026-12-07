"""NiceGUI front-end for the nozzle fit tool."""
from __future__ import annotations

from nicegui import ui

from nozzle_fit_tool import __version__
from nozzle_fit_tool.fit import compute_fit
from nozzle_fit_tool.models import (
    CuttingHead,
    LaserSource,
    Machine,
    Nozzle,
    get_nozzle_series,
    load_cutting_heads,
    load_machines,
    load_nozzles,
    load_sources,
)
from nozzle_fit_tool.ui.plots import build_2d_figure, build_3d_figure
from nozzle_fit_tool.ui.configurator import build_configurator_ui
from nozzle_fit_tool.ui.theme import build_plotly_page_extras, build_theme_toggle


def heads_for_machine(machine: Machine) -> list[CuttingHead]:
    return [h for h in load_cutting_heads() if machine.allows_cutting_head(h.id)]


def sources_for_machine(machine: Machine) -> list[LaserSource]:
    return [s for s in load_sources() if machine.allows_laser_source(s.id)]


def nozzles_for_machine(machine: Machine) -> list[Nozzle]:
    return [n for n in load_nozzles() if machine.allows_nozzle_series(n.series_id)]


class State:
    def __init__(self) -> None:
        self.machine = load_machines()[0]
        self.head = heads_for_machine(self.machine)[0]
        self.source = sources_for_machine(self.machine)[0]
        nozzles = nozzles_for_machine(self.machine)
        self.nozzle = next((n for n in nozzles if n.id == "PT345-15"), nozzles[0])
        self.nozzle_gap_mm: float = 0.8
        self.bevel_angle_deg: float = 0.0
        self.safety_factor_pct: float = 5.0
        self.material_thickness_mm: float = 25.4
        self.manual_focus_mm: float = 0.0
        self.advanced: bool = False


def _focus_offset_mm(machine: Machine, dtcp_mm: float) -> float:
    """Height above the plate of the point the machine's manual-focus input is measured from.

    "plate": the input is already relative to the plate (offset 0).
    "nozzle_tip": the input is relative to the nozzle tip, which sits dtcp_mm above the plate.
    """
    return dtcp_mm if machine.focus_reference == "nozzle_tip" else 0.0


def _manual_focus_label(machine: Machine) -> str:
    if machine.focus_reference == "nozzle_tip":
        return "Handmatige focuspositie t.o.v. onderkant nozzle [mm]"
    return "Handmatige focuspositie t.o.v. bovenkant plaat [mm]"


def _focus_reference_suffix(machine: Machine) -> str:
    return "t.o.v. onderkant nozzle" if machine.focus_reference == "nozzle_tip" else "t.o.v. bovenkant plaat"


def build_ui() -> None:
    state = State()
    build_plotly_page_extras()
    with ui.row().classes("w-full items-center justify-between"):
        ui.label("Nozzle fit tool").classes("text-2xl font-bold")
        ui.button("Gegevens bewerken", icon="settings", on_click=lambda: ui.navigate.to("/configurator")).props("flat")
    ui.label("Berekent of de laserstraal in de gekozen snijnozzle past, over de volledige focusrange.").classes("text-sm text-gray-500")

    # Elements only relevant for advanced users; hidden by default to keep the tool simple.
    advanced_elements: list[ui.element] = []

    with ui.row().classes("items-center gap-2"):
        ui.label("Modus:")
        ui.toggle({False: "Eenvoudig", True: "Geavanceerd"}, value=state.advanced,
                  on_change=lambda e: set_advanced(e.value))
        build_theme_toggle()

    # Left sidebar with all settings, nozzle/beam representation to the right of it.
    with ui.row().classes("w-full gap-4 items-start no-wrap"):
        with ui.column().classes("w-80 gap-4"):
            with ui.card().classes("w-full"):
                ui.label("Configuratie").classes("text-lg font-semibold")
                ui.select({m.id: m.name for m in load_machines()}, value=state.machine.id, label="Machinetype",
                          on_change=lambda e: set_machine(e.value)).classes("w-full")
                head_select = ui.select({h.id: h.name for h in heads_for_machine(state.machine)}, value=state.head.id, label="Snijkop",
                          on_change=lambda e: (setattr(state, "head", next(h for h in load_cutting_heads() if h.id == e.value)), recompute())).classes("w-full")
                source_select = ui.select({s.id: s.name for s in sources_for_machine(state.machine)}, value=state.source.id, label="Bron",
                          on_change=lambda e: (setattr(state, "source", next(s for s in load_sources() if s.id == e.value)), recompute())).classes("w-full")
                nozzle_select = ui.select({n.id: f"{n.name_new} ({n.description})" for n in nozzles_for_machine(state.machine)}, value=state.nozzle.id, label="Nozzle",
                          on_change=lambda e: (setattr(state, "nozzle", next(n for n in load_nozzles() if n.id == e.value)), recompute())).classes("w-full")

            with ui.card().classes("w-full"):
                ui.label("Procesparameters").classes("text-lg font-semibold")
                ui.number("Nozzle gap [mm]", value=state.nozzle_gap_mm, step=0.1, format="%.2f",
                           on_change=lambda e: (setattr(state, "nozzle_gap_mm", e.value), recompute())).classes("w-full")
                bevel_input = ui.number("Bevelhoek [°]", value=state.bevel_angle_deg, step=1.0, format="%.1f",
                                         on_change=lambda e: (setattr(state, "bevel_angle_deg", e.value), recompute())).classes("w-full")
                safety_input = ui.number("Veiligheidsfactor [%]", value=state.safety_factor_pct, step=1.0, format="%.1f",
                                          on_change=lambda e: (setattr(state, "safety_factor_pct", e.value), recompute())).classes("w-full")
                advanced_elements += [bevel_input, safety_input]
                ui.number("Plaatdikte [mm]", value=state.material_thickness_mm, step=0.1, format="%.1f",
                           on_change=lambda e: (setattr(state, "material_thickness_mm", e.value), recompute())).classes("w-full")
                manual_focus_input = ui.number(_manual_focus_label(state.machine), value=state.manual_focus_mm, step=0.1, format="%.2f",
                                                on_change=lambda e: (setattr(state, "manual_focus_mm", e.value), recompute())).classes("w-full")

            with ui.card().classes("w-full"):
                ui.label("Resultaat").classes("text-lg font-semibold")
                result_labels = {
                    "verdict": ui.label().classes("text-xl font-bold"),
                    "z_high": ui.label(),
                    "z_low": ui.label(),
                    "dtcp": ui.label(),
                    "rayleigh": ui.label(),
                }
                advanced_elements += [result_labels["dtcp"], result_labels["rayleigh"]]

        with ui.column().classes("flex-1 gap-4"):
            with ui.tabs().classes("w-full") as tabs:
                tab_2d = ui.tab("2D doorsnede + grafiek")
                tab_3d = ui.tab("3D weergave")
            with ui.tab_panels(tabs, value=tab_2d).classes("w-full"):
                with ui.tab_panel(tab_2d):
                    plot_2d = ui.plotly({}).classes("w-full h-[600px]")
                with ui.tab_panel(tab_3d):
                    plot_3d = ui.plotly({}).classes("w-full h-[600px]")
            advanced_elements.append(tab_3d)

            with ui.expansion("Details per begrenzingspunt", icon="list").classes("w-full") as details_expansion:
                details_table = ui.table(
                    columns=[
                        {"name": "group", "label": "Onderdeel", "field": "group"},
                        {"name": "tier", "label": "Punt", "field": "tier"},
                        {"name": "bore", "label": "Boordiameter [mm]", "field": "bore"},
                        {"name": "position", "label": "Positie v.a. tip [mm]", "field": "position"},
                        {"name": "high", "label": "Hoogste focus [mm]", "field": "high"},
                        {"name": "low", "label": "Laagste focus [mm]", "field": "low"},
                    ],
                    rows=[],
                ).classes("w-full")
            advanced_elements.append(details_expansion)

    ui.label(f"v{__version__}").classes("text-xs text-gray-400")

    def set_advanced(is_advanced: bool) -> None:
        state.advanced = is_advanced
        for element in advanced_elements:
            element.set_visibility(is_advanced)
        if not is_advanced and tabs.value == tab_3d:
            tabs.value = tab_2d
        recompute()

    def set_machine(machine_id: str) -> None:
        new_machine = next(m for m in load_machines() if m.id == machine_id)
        # Convert the manual focus value so the actual physical focus height doesn't jump
        # when switching to a machine with a different focus-position reference point.
        old_result = compute_fit(
            state.nozzle, state.source, state.head, state.machine,
            nozzle_gap_mm=state.nozzle_gap_mm,
            bevel_angle_deg=state.bevel_angle_deg,
            safety_factor=state.safety_factor_pct / 100,
        )
        old_offset_mm = _focus_offset_mm(state.machine, old_result.dtcp_mm)

        # Switching machine may restrict which head/source/nozzle are still valid.
        new_heads = heads_for_machine(new_machine)
        new_sources = sources_for_machine(new_machine)
        new_nozzles = nozzles_for_machine(new_machine)
        state.machine = new_machine
        if state.head.id not in {h.id for h in new_heads}:
            state.head = new_heads[0]
        if state.source.id not in {s.id for s in new_sources}:
            state.source = new_sources[0]
        if state.nozzle.id not in {n.id for n in new_nozzles}:
            state.nozzle = new_nozzles[0]
        head_select.set_options({h.id: h.name for h in new_heads}, value=state.head.id)
        source_select.set_options({s.id: s.name for s in new_sources}, value=state.source.id)
        nozzle_select.set_options({n.id: f"{n.name_new} ({n.description})" for n in new_nozzles}, value=state.nozzle.id)

        new_result = compute_fit(
            state.nozzle, state.source, state.head, state.machine,
            nozzle_gap_mm=state.nozzle_gap_mm,
            bevel_angle_deg=state.bevel_angle_deg,
            safety_factor=state.safety_factor_pct / 100,
        )
        new_offset_mm = _focus_offset_mm(new_machine, new_result.dtcp_mm)
        state.manual_focus_mm = state.manual_focus_mm + old_offset_mm - new_offset_mm
        manual_focus_input.props(f'label="{_manual_focus_label(new_machine)}"')
        manual_focus_input.value = state.manual_focus_mm
        recompute()

    def recompute() -> None:
        result = compute_fit(
            state.nozzle, state.source, state.head, state.machine,
            nozzle_gap_mm=state.nozzle_gap_mm,
            bevel_angle_deg=state.bevel_angle_deg,
            safety_factor=state.safety_factor_pct / 100,
        )
        offset_mm = _focus_offset_mm(state.machine, result.dtcp_mm)
        manual_focus_plate_mm = state.manual_focus_mm + offset_mm
        reference_suffix = _focus_reference_suffix(state.machine)

        fits = result.focus_fits(manual_focus_plate_mm)
        result_labels["verdict"].text = "✅ Straal past in nozzle" if fits else "❌ Straal past NIET in nozzle"
        result_labels["verdict"].classes(replace="text-xl font-bold " + ("text-green-600" if fits else "text-red-600"))
        result_labels["z_high"].text = f"Hoogste toegestane focus ({reference_suffix}): {result.z_high_mm - offset_mm:.2f} mm"
        result_labels["z_low"].text = f"Laagste toegestane focus ({reference_suffix}): {result.z_low_mm - offset_mm:.2f} mm"
        result_labels["dtcp"].text = f"dTCP: {result.dtcp_mm:.3f} mm"
        result_labels["rayleigh"].text = f"Rayleigh-lengte: {result.rayleigh_range_mm:.3f} mm"

        z_min = -(state.material_thickness_mm + 10)
        z_max = max(40.0, result.z_high_mm + 5)
        series = get_nozzle_series(state.nozzle.series_id)
        plot_2d.update_figure(build_2d_figure(
            result, state.source, series,
            material_thickness_mm=state.material_thickness_mm,
            manual_focus_mm=manual_focus_plate_mm,
            z_min_mm=z_min, z_max_mm=z_max,
            advanced=state.advanced,
        ))
        plot_3d.update_figure(build_3d_figure(
            result, state.source, series,
            focus_position_mm=manual_focus_plate_mm,
            z_min_mm=z_min, z_max_mm=z_max,
        ))
        details_table.rows = [
            {
                "group": point.group, "tier": point.name,
                "bore": round(point.bore_diameter_mm, 3), "position": round(point.position_from_tip_mm, 3),
                "high": round(point.highest_allowed_focus_mm, 3) if point.highest_allowed_focus_mm is not None else "n.v.t.",
                "low": round(point.lowest_allowed_focus_mm, 3) if point.lowest_allowed_focus_mm is not None else "n.v.t.",
            }
            for point in result.points
        ]
        details_table.update()

    set_advanced(state.advanced)


def main() -> None:
    @ui.page("/")
    def index_page() -> None:
        build_ui()

    @ui.page("/configurator")
    def configurator_page() -> None:
        build_configurator_ui()

    ui.run(title=f"Nozzle fit tool v{__version__}", native=True, window_size=(1400, 950), reload=False)


if __name__ in {"__main__", "__mp_main__"}:
    main()

