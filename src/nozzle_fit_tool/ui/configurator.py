"""Graphical editor for the JSON data files in data/ (nozzle series, nozzles,
laser sources, cutting heads, machines), so adding/editing equipment doesn't
require hand-editing JSON. Forms are built from each dataclass's own fields
(see models.py), so the editor automatically stays in sync with the model."""
from __future__ import annotations

import json
import re
import typing
import types
from dataclasses import dataclass, fields, is_dataclass
from importlib import resources
from typing import Any, Callable

from nicegui import ui

from nozzle_fit_tool.models import (
    CuttingHead,
    ExternalProfilePoint,
    LaserSource,
    Machine,
    Nozzle,
    NozzlePoint,
    NozzleSeries,
    clear_data_caches,
    get_nozzle_series,
    load_cutting_heads,
    load_machines,
    load_nozzle_series,
    load_nozzles,
    load_sources,
)
from nozzle_fit_tool.ui.plots import build_geometry_preview_figure
from nozzle_fit_tool.ui.theme import build_plotly_page_extras, build_theme_toggle


@dataclass
class DatasetSpec:
    key: str
    label: str
    filename: str
    cls: type
    loader: Callable[[], list]


DATASETS = [
    DatasetSpec("nozzle_series", "Nozzle-series", "nozzle_series.json", NozzleSeries, load_nozzle_series),
    DatasetSpec("nozzles", "Nozzles", "nozzles.json", Nozzle, load_nozzles),
    DatasetSpec("sources", "Laserbronnen", "sources.json", LaserSource, load_sources),
    DatasetSpec("cutting_heads", "Snijkoppen", "cutting_heads.json", CuttingHead, load_cutting_heads),
    DatasetSpec("machines", "Machines", "machines.json", Machine, load_machines),
]

# Fields that reference the id of another dataset get a dropdown of valid ids
# instead of a free-text input, to avoid typos breaking cross-references.
REFERENCE_OPTIONS: dict[str, Callable[[], dict[str, str]]] = {
    "series_id": lambda: {s.id: f"{s.id} ({s.name})" for s in load_nozzle_series()},
    "supported_nozzle_series": lambda: {s.id: f"{s.id} ({s.name})" for s in load_nozzle_series()},
    "supported_cutting_heads": lambda: {h.id: h.name for h in load_cutting_heads()},
    "supported_laser_sources": lambda: {s.id: s.name for s in load_sources()},
}


def _data_path(filename: str):
    return resources.files("nozzle_fit_tool.data").joinpath(filename)


# Field (in priority order) used as the basis for a new item's auto-generated id.
_ID_SOURCE_FIELDS = ("name", "name_new")


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.strip().lower()).strip("-")
    return slug or "item"


def _unique_id(base: str, existing_ids: set[str]) -> str:
    if base not in existing_ids:
        return base
    suffix = 2
    while f"{base}-{suffix}" in existing_ids:
        suffix += 1
    return f"{base}-{suffix}"


def _to_jsonable(value: Any) -> Any:
    """Recursively converts a (possibly nested) dataclass instance into plain
    dicts/lists/primitives, ready for json.dump."""
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: _to_jsonable(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, list):
        return [_to_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _to_jsonable(v) for k, v in value.items()}
    return value


def _save_dataset(spec: DatasetSpec, items: list) -> None:
    data = [_to_jsonable(item) for item in items]
    with _data_path(spec.filename).open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    clear_data_caches()


def _is_optional(tp: Any) -> tuple[bool, Any]:
    # typing.get_origin() returns typing.Union for typing.Optional[X]/typing.Union[X, None],
    # but types.UnionType for the PEP 604 "X | None" syntax models.py actually uses - both
    # must be checked, or these fields silently fall back to a plain (non-optional) text widget.
    origin = typing.get_origin(tp)
    if origin is typing.Union or origin is types.UnionType:
        args = [a for a in typing.get_args(tp) if a is not type(None)]
        if len(args) == 1:
            return True, args[0]
    return False, tp


def _default_for(tp: Any) -> Any:
    optional, inner = _is_optional(tp)
    if optional:
        return None
    origin = typing.get_origin(inner)
    if origin is list:
        return []
    if origin is dict:
        return {}
    if inner is str:
        return ""
    if inner is float:
        return 0.0
    if inner is int:
        return 0
    if inner is bool:
        return False
    return None


def _build_points_editor(
    container, points: list[NozzlePoint], on_change: Callable[[], None] | None = None,
) -> Callable[[], list[NozzlePoint]]:
    """Editable sub-table for NozzleSeries.points: one row per NozzlePoint, so
    the geometry points that drive the fit calculation and 2D/3D drawing can
    be added/edited/removed directly."""
    notify_change = on_change or (lambda: None)
    rows: list[dict[str, Any]] = [
        {
            "name": p.name, "group": p.group, "position_from_tip_mm": p.position_from_tip_mm,
            "fixed_diameter_mm": p.fixed_diameter_mm,
        }
        for p in points
    ]

    with container:
        ui.label("Geometriepunten (points)").classes("font-semibold mt-2")
        ui.label("Positie = afstand van de nozzle-tip in mm. Groep = welk straalpad dit punt begrenst.").classes("text-xs text-gray-500")
        ui.label("Vaste diameter = optioneel, voor punten met een diameter die niet van de individuele nozzle afhangt (bv. het 9mm gat boven in de nozzle). Leeg = gebruik de diameter van de nozzle zelf.").classes("text-xs text-gray-500")
        row_column = ui.column().classes("w-full gap-1")

    def render() -> None:
        row_column.clear()
        with row_column:
            for i, row in enumerate(rows):
                with ui.row().classes("w-full items-center gap-2 no-wrap"):
                    name_input = ui.input("naam", value=row["name"]).classes("w-32")
                    group_select = ui.select(["outer", "inner", "booster"], value=row["group"], label="groep").classes("w-28")
                    pos_input = ui.input("positie v.a. tip [mm]", value=str(row["position_from_tip_mm"])).classes("w-40")
                    fixed_diameter_value = row["fixed_diameter_mm"]
                    fixed_input = ui.input(
                        "vaste diameter [mm]",
                        value="" if fixed_diameter_value is None else str(fixed_diameter_value),
                    ).classes("w-40")
                    name_input.on_value_change(lambda e, r=row: (r.__setitem__("name", e.value), notify_change()))
                    group_select.on_value_change(lambda e, r=row: (r.__setitem__("group", e.value), notify_change()))
                    pos_input.on_value_change(
                        lambda e, r=row: (r.__setitem__("position_from_tip_mm", float(e.value or 0)), notify_change())
                    )
                    fixed_input.on_value_change(
                        lambda e, r=row: (
                            r.__setitem__("fixed_diameter_mm", float(e.value) if e.value else None), notify_change(),
                        )
                    )
                    ui.button(icon="delete", on_click=lambda _, i=i: (rows.pop(i), render(), notify_change())).props("flat dense color=red")

    def add_row() -> None:
        rows.append({"name": "nieuw_punt", "group": "outer", "position_from_tip_mm": 0.0, "fixed_diameter_mm": None})
        render()
        notify_change()

    with container:
        ui.button("+ Punt toevoegen", on_click=add_row).props("flat dense")
    render()

    def getter() -> list[NozzlePoint]:
        return [
            NozzlePoint(
                name=r["name"], group=r["group"], position_from_tip_mm=float(r["position_from_tip_mm"]),
                fixed_diameter_mm=r["fixed_diameter_mm"],
            )
            for r in rows
        ]

    return getter


def _build_external_profile_editor(
    container, profile: list[ExternalProfilePoint], on_change: Callable[[], None] | None = None,
) -> Callable[[], list[ExternalProfilePoint]]:
    """Editable sub-table for NozzleSeries.external_profile: one row per scanned
    (position_from_tip_mm, radius_mm) point of the real outer-housing silhouette,
    used to draw an accurate nozzle shape instead of a fixed illustrative wall
    thickness. Typically filled in once from a CAD cross-section, not by hand."""
    notify_change = on_change or (lambda: None)
    rows: list[dict[str, Any]] = [
        {"position_from_tip_mm": p.position_from_tip_mm, "radius_mm": p.radius_mm} for p in profile
    ]

    with container:
        ui.label("Extern profiel (external_profile)").classes("font-semibold mt-2")
        ui.label("Echte buitenomtrek uit CAD-doorsnede: positie v.a. tip [mm] -> buitenstraal [mm]. Leeg = illustratieve vaste wanddikte.").classes("text-xs text-gray-500")
        row_column = ui.column().classes("w-full gap-1")

    def render() -> None:
        row_column.clear()
        with row_column:
            for i, row in enumerate(rows):
                with ui.row().classes("w-full items-center gap-2 no-wrap"):
                    pos_input = ui.input("positie v.a. tip [mm]", value=str(row["position_from_tip_mm"])).classes("w-40")
                    radius_input = ui.input("buitenstraal [mm]", value=str(row["radius_mm"])).classes("w-40")
                    pos_input.on_value_change(
                        lambda e, r=row: (r.__setitem__("position_from_tip_mm", float(e.value or 0)), notify_change())
                    )
                    radius_input.on_value_change(
                        lambda e, r=row: (r.__setitem__("radius_mm", float(e.value or 0)), notify_change())
                    )
                    ui.button(icon="delete", on_click=lambda _, i=i: (rows.pop(i), render(), notify_change())).props("flat dense color=red")

    def add_row() -> None:
        rows.append({"position_from_tip_mm": 0.0, "radius_mm": 0.0})
        render()
        notify_change()

    with container:
        ui.button("+ Profielpunt toevoegen", on_click=add_row).props("flat dense")
    render()

    def getter() -> list[ExternalProfilePoint]:
        return [
            ExternalProfilePoint(position_from_tip_mm=float(r["position_from_tip_mm"]), radius_mm=float(r["radius_mm"]))
            for r in sorted(rows, key=lambda r: float(r["position_from_tip_mm"]))
        ]

    return getter


def _build_simple_widget(
    container, field_name: str, tp: Any, value: Any, on_change: Callable[[], None] | None = None,
) -> Callable[[], Any]:
    """Builds one input widget for a flat field and returns a getter that reads
    its current, correctly-typed value back. If `on_change` is given, it's called
    on every edit (e.g. to refresh a live preview), in addition to the getter."""
    optional, inner = _is_optional(tp)
    origin = typing.get_origin(inner)
    options_fn = REFERENCE_OPTIONS.get(field_name)
    notify_change = on_change or (lambda: None)

    with container:
        if options_fn is not None:
            options = options_fn()
            if origin is list:
                # Checkboxes instead of a multi-select dropdown: these reference lists
                # (heads, series, sources) stay short, so all options fit on screen at once.
                selected = set(value or [])
                ui.label(field_name)
                checkboxes: dict[str, Any] = {}
                with ui.column().classes("w-full gap-1 pl-2"):
                    for opt_id, opt_label in options.items():
                        checkboxes[opt_id] = ui.checkbox(opt_label, value=opt_id in selected, on_change=notify_change)
                return lambda: [opt_id for opt_id, cb in checkboxes.items() if cb.value]
            select = ui.select(options, value=value or None, label=field_name, on_change=notify_change).classes("w-full")
            return lambda: select.value
        if inner is bool:
            checkbox = ui.checkbox(field_name, value=bool(value), on_change=notify_change)
            return lambda: checkbox.value
        if inner is float or inner is int:
            text = ui.input(field_name, value="" if value is None else str(value), on_change=notify_change).classes("w-full")

            def getter_number() -> Any:
                raw = text.value.strip()
                if raw == "":
                    if optional:
                        return None
                    raw = "0"
                return int(raw) if inner is int else float(raw)

            return getter_number
        if origin is dict:
            lines = "\n".join(f"{k}: {v}" for k, v in (value or {}).items())
            text = ui.textarea(f"{field_name} (regel per item: naam: waarde)", value=lines, on_change=notify_change).classes("w-full")

            def getter_dict() -> Any:
                result: dict[str, float] = {}
                for line in text.value.splitlines():
                    line = line.strip()
                    if not line or ":" not in line:
                        continue
                    key, _, raw_val = line.partition(":")
                    result[key.strip()] = float(raw_val.strip())
                return result

            return getter_dict
        if origin is list:
            text = ui.textarea(f"{field_name} (komma-gescheiden)", value=", ".join(value or []), on_change=notify_change).classes("w-full")
            return lambda: [v.strip() for v in text.value.split(",") if v.strip()]
        if field_name == "notes":
            textarea = ui.textarea(field_name, value=value or "", on_change=notify_change).classes("w-full")
            return lambda: textarea.value
        text = ui.input(field_name, value="" if value is None else str(value), on_change=notify_change).classes("w-full")
        return lambda: text.value


# Illustrative stand-in nozzle used to preview a NozzleSeries' geometry when no real
# nozzle of that series exists yet (e.g. a brand new series) - its diameters are purely
# representative, not a real catalog item.
_PREVIEW_PLACEHOLDER_NOZZLE = Nozzle(
    id="__preview__", name_new="preview", catalog_number="", description="",
    series_id="", outer_diameter_mm=3.0, inner_diameter_mm=1.5,
)


def _representative_nozzle(series_id: str | None) -> Nozzle:
    """Picks a real nozzle belonging to `series_id` to preview a NozzleSeries' geometry
    at realistic bore sizes, falling back to an illustrative placeholder when none
    exists yet."""
    if series_id is not None:
        match = next((n for n in load_nozzles() if n.series_id == series_id), None)
        if match is not None:
            return match
    return _PREVIEW_PLACEHOLDER_NOZZLE


def _open_edit_dialog(spec: DatasetSpec, items: list, item: Any | None, refresh: Callable[[], None]) -> None:
    is_new = item is None
    cls = spec.cls
    hints = typing.get_type_hints(cls)
    getters: dict[str, Callable[[], Any]] = {}
    show_preview = cls in (Nozzle, NozzleSeries)
    preview_plot = None
    # Fixed at dialog-open time (not re-derived live): which series' nozzles to borrow
    # diameters from when previewing a NozzleSeries being edited.
    representative_nozzle = _representative_nozzle(item.id if cls is NozzleSeries and not is_new else None)

    def refresh_preview() -> None:
        """Redraws the live geometry preview (bore + outer wall only, no laser beam or
        fit math) from the form's current field values. Silently keeps the last good
        preview on invalid/incomplete input (e.g. a field cleared mid-edit)."""
        if preview_plot is None:
            return
        try:
            if cls is Nozzle:
                series_id = getters["series_id"]()
                if not series_id:
                    return
                series = get_nozzle_series(series_id)
                nozzle = Nozzle(
                    id="__preview__", name_new="preview", catalog_number="", description="",
                    series_id=series_id,
                    outer_diameter_mm=getters["outer_diameter_mm"](),
                    inner_diameter_mm=getters["inner_diameter_mm"](),
                    point_diameter_overrides_mm=getters["point_diameter_overrides_mm"](),
                )
            else:
                series = NozzleSeries(
                    id="__preview__", name="preview",
                    length_mm=getters["length_mm"](),
                    bevel_r_mm=getters["bevel_r_mm"](),
                    bevel_f_mm=getters["bevel_f_mm"](),
                    points=getters["points"](),
                    external_profile=getters["external_profile"](),
                    thread_pitch_mm=getters["thread_pitch_mm"](),
                )
                nozzle = representative_nozzle
            preview_plot.update_figure(build_geometry_preview_figure(series, nozzle))
        except Exception:
            pass

    dialog_classes = "w-full max-w-7xl" if show_preview else "w-full max-w-2xl"
    with ui.dialog() as dialog, ui.card().classes(dialog_classes):
        ui.label(("Nieuw item: " if is_new else "Bewerken: ") + spec.label).classes("text-lg font-semibold")
        if is_new:
            ui.label("Id wordt automatisch gegenereerd op basis van de naam.").classes("text-xs text-gray-500")
        with ui.row().classes("w-full gap-4 items-start no-wrap"):
            with ui.column().classes("flex-1 gap-2") as form:
                for f in fields(cls):
                    if f.name == "id" and is_new:
                        continue  # auto-generated in save_item() below
                    tp = hints[f.name]
                    current = _default_for(tp) if is_new else getattr(item, f.name)
                    if f.name == "points" and cls is NozzleSeries:
                        getters[f.name] = _build_points_editor(form, current, on_change=refresh_preview)
                    elif f.name == "external_profile" and cls is NozzleSeries:
                        getters[f.name] = _build_external_profile_editor(form, current, on_change=refresh_preview)
                    else:
                        getters[f.name] = _build_simple_widget(form, f.name, tp, current, on_change=refresh_preview)

            if show_preview:
                with ui.column().classes("w-[36rem] gap-1"):
                    ui.label("Live voorbeeld (doorsnede)").classes("font-semibold")
                    ui.label("Alleen de vorm (boring + wand); geen laserstraal/berekening. Beweeg de muis over een punt om te zien welk veld je moet aanpassen. Bij dubbele nozzles is de insert (goud) apart getekend, naar een echte doorsnede; de buitenmaat van de insert en de kamer eromheen zijn illustratief.").classes("text-xs text-gray-500")
                    preview_plot = ui.plotly({}).classes("w-full h-[700px]")

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Annuleren", on_click=dialog.close).props("flat")

            def save_item() -> None:
                try:
                    values = {name: getter() for name, getter in getters.items()}
                    if is_new:
                        source_value = next((values[f] for f in _ID_SOURCE_FIELDS if values.get(f)), "item")
                        existing_ids = {getattr(i, "id") for i in items}
                        values["id"] = _unique_id(_slugify(str(source_value)), existing_ids)
                    new_item = cls(**values)
                except (ValueError, TypeError) as exc:
                    ui.notify(f"Ongeldige invoer: {exc}", type="negative")
                    return
                other_items = items if is_new else [i for i in items if i is not item]
                if any(getattr(i, "id") == new_item.id for i in other_items):
                    ui.notify(f"Id '{new_item.id}' bestaat al.", type="negative")
                    return
                if is_new:
                    items.append(new_item)
                else:
                    items[items.index(item)] = new_item
                _save_dataset(spec, items)
                dialog.close()
                refresh()
                ui.notify("Opgeslagen.", type="positive")

            ui.button("Opslaan", on_click=save_item).props("color=primary")

    dialog.open()
    if show_preview:
        # Deferred past the dialog's own open transition: calling update_figure() while
        # the dialog (and its Plotly container) is still animating open leads Plotly to
        # compute its initial axis ranges from a collapsed/zero-size container, locking
        # in a wildly wrong scale that a later resize doesn't correct.
        ui.timer(0.2, refresh_preview, once=True)


def _render_dataset(spec: DatasetSpec) -> None:
    items: list = list(spec.loader())

    ui.label(spec.label).classes("text-lg font-semibold")
    table = ui.table(
        columns=[
            {"name": "id", "label": "Id", "field": "id"},
            {"name": "name", "label": "Naam", "field": "name"},
        ],
        rows=[],
        row_key="id",
        selection="single",
    ).classes("w-full")

    def refresh() -> None:
        nonlocal items
        items = list(spec.loader())
        table.rows = [{"id": i.id, "name": getattr(i, "name", getattr(i, "name_new", ""))} for i in items]
        table.selected = []
        table.update()

    def edit_selected() -> None:
        if not table.selected:
            ui.notify("Selecteer eerst een item.", type="warning")
            return
        item = next(i for i in items if i.id == table.selected[0]["id"])
        _open_edit_dialog(spec, items, item, refresh)

    def delete_selected() -> None:
        if not table.selected:
            ui.notify("Selecteer eerst een item.", type="warning")
            return
        item = next(i for i in items if i.id == table.selected[0]["id"])
        items.remove(item)
        _save_dataset(spec, items)
        refresh()
        ui.notify("Verwijderd.", type="positive")

    with ui.row().classes("gap-2"):
        ui.button("+ Nieuw item", on_click=lambda: _open_edit_dialog(spec, items, None, refresh)).props("flat")
        ui.button("Bewerken", on_click=edit_selected).props("flat")
        ui.button("Verwijderen", on_click=delete_selected).props("flat color=red")

    refresh()


def build_configurator_ui() -> None:
    build_plotly_page_extras()
    ui.label("Gegevensconfiguratie").classes("text-2xl font-bold")
    ui.label("Bewerk hier de JSON-bestanden onder data/: nozzle-series, nozzles, laserbronnen, snijkoppen en machines.").classes("text-sm text-gray-500")
    with ui.row().classes("items-center gap-2"):
        ui.button("← Terug naar rekentool", on_click=lambda: ui.navigate.to("/")).props("flat")
        build_theme_toggle()

    with ui.tabs().classes("w-full") as tabs:
        tab_by_key = {spec.key: ui.tab(spec.label) for spec in DATASETS}
    with ui.tab_panels(tabs, value=tab_by_key[DATASETS[0].key]).classes("w-full"):
        for spec in DATASETS:
            with ui.tab_panel(tab_by_key[spec.key]):
                _render_dataset(spec)
