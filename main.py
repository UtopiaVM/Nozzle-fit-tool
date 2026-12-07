import sys

# NiceGUI's native window runs in its own spawned process, re-importing this module - so this
# must run unconditionally at import time (not inside the __main__ guard below), and *before*
# pywebview's own (weaker) `SetProcessDPIAware()` call runs - whichever DPI-awareness call wins
# the race sticks, later calls are no-ops. WebView2 specifically needs Per-Monitor-V2 awareness;
# the older Per-Monitor-V1 (SetProcessDpiAwareness) is not enough and still leaves WebView2
# reporting mouse coordinates scaled by the display's scale factor, making drag-to-zoom
# overshoot the actual mouse movement whenever Windows display scaling isn't 100%.
if sys.platform == "win32":
    import ctypes
    try:
        dpi_awareness_per_monitor_v2 = ctypes.c_void_p(-4)
        if not ctypes.windll.user32.SetProcessDpiAwarenessContext(dpi_awareness_per_monitor_v2):
            raise OSError("SetProcessDpiAwarenessContext failed")
    except (AttributeError, OSError):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE (v1)
        except (AttributeError, OSError):
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except (AttributeError, OSError):
                pass

from nozzle_fit_tool.ui.app import main

if __name__ in {"__main__", "__mp_main__"}:
    main()
