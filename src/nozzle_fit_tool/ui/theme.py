"""Shared light/dark theme toggle for both the main tool page and the data
configurator page, so the chosen theme survives navigating between them.

This is a native, single-user desktop app (see app.py's `ui.run(native=True)`),
so a plain module-level variable is enough to keep the two separately-routed
pages in sync - no per-user server storage needed."""
from __future__ import annotations

from nicegui import ui

_current_choice: str = "auto"
_CHOICE_TO_DARK_MODE_VALUE = {"auto": None, "light": False, "dark": True}


def build_theme_toggle() -> None:
    """Adds a 'Thema' select that switches between following the system theme,
    always light or always dark, and applies the current choice to this page."""
    dark_mode = ui.dark_mode(value=_CHOICE_TO_DARK_MODE_VALUE[_current_choice])

    def set_choice(choice: str) -> None:
        global _current_choice
        _current_choice = choice
        dark_mode.set_value(_CHOICE_TO_DARK_MODE_VALUE[choice])

    ui.label("Thema:")
    ui.select({"auto": "Systeem", "light": "Licht", "dark": "Donker"}, value=_current_choice,
              on_change=lambda e: set_choice(e.value)).classes("w-32")


# Plotly's own drag handling doesn't filter by mouse button, so a middle-button drag would
# otherwise ALSO trigger Plotly's normal box-zoom-select on mouseup. To avoid that, these
# listeners run in the CAPTURE phase (so they run before Plotly's own element-level
# listeners) and call stopPropagation() for middle-button events, fully taking over the
# gesture: we record the chart's axis ranges on mousedown, then shift them by the mouse
# delta (converted from screen pixels to data units) on every mousemove via Plotly.relayout.
_MIDDLE_MOUSE_PAN_JS = """
<script>
(function () {
    let drag = null;
    document.addEventListener('mousedown', (e) => {
        if (e.button !== 1) return;
        const plotEl = e.target.closest('.js-plotly-plot');
        if (!plotEl || !plotEl._fullLayout) return;
        e.preventDefault();
        e.stopPropagation();
        const xaxis = plotEl._fullLayout.xaxis;
        const yaxis = plotEl._fullLayout.yaxis;
        const size = plotEl._fullLayout._size;
        drag = {
            plotEl, startX: e.clientX, startY: e.clientY,
            x0: xaxis.range[0], x1: xaxis.range[1],
            y0: yaxis.range[0], y1: yaxis.range[1],
            pxWidth: size.w, pxHeight: size.h,
        };
    }, true);
    document.addEventListener('mousemove', (e) => {
        if (!drag) return;
        e.preventDefault();
        e.stopPropagation();
        const dxData = -(e.clientX - drag.startX) / drag.pxWidth * (drag.x1 - drag.x0);
        const dyData = (e.clientY - drag.startY) / drag.pxHeight * (drag.y1 - drag.y0);
        Plotly.relayout(drag.plotEl, {
            'xaxis.range': [drag.x0 + dxData, drag.x1 + dxData],
            'yaxis.range': [drag.y0 + dyData, drag.y1 + dyData],
        });
    }, true);
    document.addEventListener('mouseup', (e) => {
        if (e.button !== 1) return;
        if (drag) {
            e.preventDefault();
            e.stopPropagation();
        }
        drag = null;
    }, true);
    // suppress the browser's native middle-click autoscroll icon over charts
    document.addEventListener('auxclick', (e) => {
        if (e.button === 1 && e.target.closest('.js-plotly-plot')) e.preventDefault();
    }, true);
})();
</script>
"""

# The chart backgrounds are transparent (see plots.py) so they blend with the app's
# theme; this keeps Plotly's own SVG legend/axis text readable in dark mode, since
# Plotly always renders that text with a plain black fill regardless of page theme.
_DARK_MODE_PLOT_CSS = """
<style>
body.body--dark .js-plotly-plot text {
    fill: #e0e0e0 !important;
}
</style>
"""


def build_plotly_page_extras() -> None:
    """Adds the middle-mouse-drag-to-pan behaviour and dark-mode text-color fix shared
    by every page that embeds a Plotly chart (the main calculator and the data
    configurator's live geometry preview)."""
    ui.add_body_html(_MIDDLE_MOUSE_PAN_JS)
    ui.add_head_html(_DARK_MODE_PLOT_CSS)

