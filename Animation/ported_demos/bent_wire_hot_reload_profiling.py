"""Launch the reloadable bent wire with the shared CPU profiling panel."""

from __future__ import annotations

from pathlib import Path
import sys
import traceback

import dearcygui as dcg

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from Animation.draw_in_window_3d_framework.profiling import RenderTelemetry
from Animation.draw_in_window_3d_framework.profiling_panel import ProfilingPanel
from Animation.ported_demos import bent_wire_hot_reload as host


OUTPUT_DIRECTORY = REPO_ROOT / "profiling-output" / "bent-wire"
HOST_WIDTH = 680
WINDOW_WIDTH = 1360
WINDOW_HEIGHT = 760


def build_ui(
    context: dcg.Context,
    *,
    output_directory: Path = OUTPUT_DIRECTORY,
) -> tuple[host.HotReloadWireController, ProfilingPanel]:
    telemetry = RenderTelemetry(enabled=True)
    controller = host.build_ui(
        context, telemetry=telemetry, primary=False, window_width=HOST_WIDTH,
    )
    panel = ProfilingPanel(
        context, telemetry, output_directory=output_directory,
    )
    panel.window.x = HOST_WIDTH
    panel.window.y = 0
    panel.window.height = "filly"
    return controller, panel


def main(
    *,
    output_directory: Path = OUTPUT_DIRECTORY,
) -> None:
    context = dcg.Context()
    context.viewport.initialize(
        title="DCG Test Map - Bent Wire CPU profiling",
        width=WINDOW_WIDTH,
        height=WINDOW_HEIGHT,
    )
    controller, panel = build_ui(context, output_directory=output_directory)
    try:
        while context.running:
            panel.process_actions()
            revision = controller.viewport.last_render_revision
            try:
                controller.render_if_needed()
            except Exception as error:
                panel.message.value = f"Rebuild failed: {type(error).__name__}: {error}"
                traceback.print_exc()
                controller.viewport._dirty = False
            panel.refresh(rebuilt=controller.viewport.last_render_revision != revision)
            context.viewport.render_frame()
    finally:
        panel.shutdown()


if __name__ == "__main__":
    main()
