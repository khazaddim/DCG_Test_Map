"""Persistent mechanical-part viewer with an isolated reloadable wire model.

Run this file, edit bent_wire_hot_reload_world.py, save, and press Reload wire.
Camera controls survive reloads; failed edits leave the last good model active.
Sidebar sliders preview dimensions and a centered XY bend without changing the source file;
Reload wire restores the saved defaults.
There is deliberately no town, avatar, collision, or terrain infrastructure.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import importlib.util
from pathlib import Path
import sys
from threading import RLock
import traceback
from types import ModuleType

import dearcygui as dcg


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from Animation.draw_in_window_3d_framework import (
    Box3D, Camera3D, CpuRenderer3D, DrawInWindow3D, OverlapDepthSorter, Scene3D, TriangleMesh3D,
)
from Animation.draw_in_window_3d_framework.profiling import RenderTelemetry
from Animation.ported_demos import bent_wire_hot_reload_world as world


VIEW_W = 980
VIEW_H = 800
SIDEBAR_WIDTH = 300.0


@dataclass(frozen=True)
class WireParameters:
    length: float
    width: float
    thickness: float
    bend_angle_deg: float
    bend_radius: float
    bend_step_deg: float


@dataclass(frozen=True)
class WireWorld:
    module: ModuleType
    scene: Scene3D
    wire: Box3D | TriangleMesh3D
    parameters: WireParameters


def load_world_candidate(module: ModuleType) -> ModuleType:
    """Follow the town loader's fresh-source pattern without importing its world."""
    if module.__file__ is None:
        raise ValueError("Reloadable world must have a source file")
    path = Path(module.__file__)
    spec = importlib.util.spec_from_file_location(module.__name__, path)
    if spec is None:
        raise ImportError(f"Cannot load world source: {path}")
    candidate = importlib.util.module_from_spec(spec)
    exec(compile(path.read_bytes(), str(path), "exec"), candidate.__dict__)
    return candidate


def build_world(
    module: ModuleType, parameters: WireParameters | None = None,
) -> WireWorld:
    if parameters is None:
        parameters = WireParameters(
            module.WIRE_LENGTH, module.WIRE_WIDTH, module.WIRE_THICKNESS,
            module.BEND_ANGLE_DEG, module.BEND_RADIUS, module.BEND_STEP_DEG,
        )
    scene, wire = module.build_scene(**asdict(parameters))
    return WireWorld(module, scene, wire, parameters)


class HotReloadWireController:
    def __init__(
        self,
        viewport: DrawInWindow3D,
        prepared_world: WireWorld,
        status: dcg.Text,
        reload_status: dcg.Text,
    ) -> None:
        self._world_lock = RLock()
        self.viewport = viewport
        self.world = prepared_world
        self.scene_generation = 1
        self.status = status
        self.reload_status = reload_status
        self.dimension_sliders: list[dcg.Slider] = []
        self.bend_sliders: list[dcg.Slider] = []
        self._pending_parameters: WireParameters | None = None
        if self.viewport.telemetry is not None:
            self.viewport.telemetry.set_scene(self.scene_generation, {})
        self._update_status()

    def on_resize(self, *_: object) -> None:
        with self._world_lock:
            self.viewport.invalidate()

    def set_pitch(self, sender: dcg.Slider, *_: object) -> None:
        with self._world_lock:
            self.viewport.set_camera(replace(self.viewport.camera, pitch_deg=float(sender.value)))

    def set_yaw(self, sender: dcg.Slider, *_: object) -> None:
        with self._world_lock:
            self.viewport.set_camera(replace(self.viewport.camera, yaw_deg=float(sender.value)))

    def set_zoom(self, sender: dcg.Slider, *_: object) -> None:
        with self._world_lock:
            self.viewport.set_camera(replace(self.viewport.camera, zoom=float(sender.value)))

    def set_length(self, sender: dcg.Slider, *_: object) -> None:
        self._queue_parameter("length", float(sender.value))

    def set_width(self, sender: dcg.Slider, *_: object) -> None:
        self._queue_parameter("width", float(sender.value))

    def set_thickness(self, sender: dcg.Slider, *_: object) -> None:
        self._queue_parameter("thickness", float(sender.value))

    def set_bend_angle(self, sender: dcg.Slider, *_: object) -> None:
        self._queue_parameter("bend_angle_deg", float(sender.value))

    def set_bend_radius(self, sender: dcg.Slider, *_: object) -> None:
        self._queue_parameter("bend_radius", float(sender.value))

    def set_mesh_step(self, sender: dcg.Slider, *_: object) -> None:
        self._queue_parameter("bend_step_deg", float(sender.value))

    def _queue_parameter(self, name: str, value: float) -> None:
        with self._world_lock:
            self._pending_parameters = replace(
                self._pending_parameters or self.world.parameters, **{name: value},
            )

    def _sync_parameter_sliders(self) -> None:
        parameters = self.world.parameters
        for sliders, values in (
            (self.dimension_sliders, (parameters.length, parameters.width, parameters.thickness)),
            (self.bend_sliders, (
                parameters.bend_angle_deg, parameters.bend_radius, parameters.bend_step_deg,
            )),
        ):
            for slider, value in zip(sliders, values):
                slider.min_value = min(slider.min_value, value)
                slider.max_value = max(slider.max_value, value)
                slider.value = value

    def _publish_world(self, candidate: WireWorld) -> None:
        self.world = candidate
        self.viewport.scene = candidate.scene
        self.scene_generation += 1
        self._pending_parameters = None
        self.viewport.invalidate()
        if self.viewport.telemetry is not None:
            self.viewport.telemetry.set_scene(self.scene_generation, {})
        self._sync_parameter_sliders()
        self._update_status()

    def reload_world(self, *_: object) -> None:
        with self._world_lock:
            try:
                candidate = build_world(load_world_candidate(self.world.module))
            except Exception as error:
                self.reload_status.value = f"Reload failed: {type(error).__name__}: {error}"
                traceback.print_exc()
                return

            self._publish_world(candidate)
            self.reload_status.value = "Reloaded wire definition."

    def render_if_needed(self) -> None:
        with self._world_lock:
            if self._pending_parameters is not None:
                parameters = self._pending_parameters
                self._pending_parameters = None
                try:
                    candidate = build_world(self.world.module, parameters)
                except Exception as error:
                    self.reload_status.value = f"Update failed: {type(error).__name__}: {error}"
                    traceback.print_exc()
                    self._sync_parameter_sliders()
                else:
                    self._publish_world(candidate)
                    self.reload_status.value = "Live parameters applied (not saved)."
            if self.viewport.render_if_needed() is not None:
                self._update_status()

    def _update_status(self) -> None:
        parameters = self.world.parameters
        wire = self.world.wire
        geometry_status = (
            f"Mesh: {len(wire.vertices)} vertices, {len(wire.triangles)} triangles"
            if isinstance(wire, TriangleMesh3D) else "Box: 6 faces (no bend mesh)"
        )
        self.status.value = (
            f"Wire (model units)\n"
            f"L={parameters.length:g}  W={parameters.width:g}  T={parameters.thickness:g}\n"
            f"Bend={parameters.bend_angle_deg:g} deg  R(CL)={parameters.bend_radius:g}\n"
            f"Mesh step={parameters.bend_step_deg:g} deg\n"
            f"{geometry_status}\n"
            f"generation={self.scene_generation}"
        )


def build_ui(
    context: dcg.Context, *,
    telemetry: RenderTelemetry | None = None,
    primary: bool = True,
    window_width: int | str = "fillx",
) -> HotReloadWireController:
    prepared = build_world(world)
    camera = Camera3D(target=(0.0, 0.0, 0.0), yaw_deg=25.0, pitch_deg=52.0, zoom=5.0)
    with dcg.Window(
        context, label="Bent wire - hot-reload modeling",
        width=window_width, height="filly", primary=primary, x=0, y=0,
    ) as window:
        with dcg.HorizontalLayout(
            context, parent=window, width="fillx", height="filly",
        ) as content:
            controls = dcg.ChildWindow(
                context, parent=content, width=SIDEBAR_WIDTH, height="filly",
            )
            with dcg.ChildWindow(
                context, parent=content, width="fillx", height="filly", no_scrollbar=True,
            ) as viewport_area:
                viewport = DrawInWindow3D(
                    context, parent=viewport_area, width="fillx", height="filly",
                    scene=prepared.scene, camera=camera,
                    renderer=CpuRenderer3D(sorter=OverlapDepthSorter()),
                    telemetry=telemetry,
                )
            with controls:
                dcg.Text(context, parent=controls, value="Wire dimensions - live")
                dcg.Text(
                    context, parent=controls, wrap=SIDEBAR_WIDTH - 24,
                    value="Sliders preview geometry without saving. Length is fixed along the centerline.",
                )
                status = dcg.Text(context, parent=controls, value="")
                reload_status = dcg.Text(
                    context, parent=controls, value="Wire definition loaded.",
                    wrap=SIDEBAR_WIDTH - 24,
                )
                controller = HotReloadWireController(viewport, prepared, status, reload_status)
                for label, value, maximum, callback in (
                    ("Length", prepared.parameters.length, 200.0, controller.set_length),
                    ("Width", prepared.parameters.width, 20.0, controller.set_width),
                    ("Thickness", prepared.parameters.thickness, 20.0, controller.set_thickness),
                ):
                    controller.dimension_sliders.append(dcg.Slider(
                        context, parent=controls, label=label, width=SIDEBAR_WIDTH - 110,
                        min_value=min(0.1, value), max_value=max(maximum, value),
                        value=value, callback=callback,
                    ))
                dcg.Text(context, parent=controls, value="Midpoint bend - XY plane")
                dcg.Text(
                    context, parent=controls, wrap=SIDEBAR_WIDTH - 24,
                    value="0 deg is straight. Radius is to the centerline and must exceed half the width.",
                )
                for label, value, minimum, maximum, callback in (
                    ("Angle (deg)", prepared.parameters.bend_angle_deg, 0.0, 90.0, controller.set_bend_angle),
                    ("Radius", prepared.parameters.bend_radius, 0.1, 50.0, controller.set_bend_radius),
                    ("Step (deg)", prepared.parameters.bend_step_deg, 1.0, 45.0, controller.set_mesh_step),
                ):
                    controller.bend_sliders.append(dcg.Slider(
                        context, parent=controls, label=label, width=SIDEBAR_WIDTH - 110,
                        min_value=min(minimum, value), max_value=max(maximum, value),
                        value=value, callback=callback,
                    ))
                dcg.Text(
                    context, parent=controls, wrap=SIDEBAR_WIDTH - 24,
                    value="Mesh resolution: larger steps use fewer triangles. Minimum two bend segments.",
                )
                dcg.Text(
                    context, parent=controls, wrap=SIDEBAR_WIDTH - 24,
                    value="Edit bent_wire_hot_reload_world.py and reload to use saved defaults.",
                )
                dcg.Button(context, parent=controls, label="Reload wire", callback=controller.reload_world)
                dcg.Text(context, parent=controls, value="Camera")
                dcg.Slider(
                    context, parent=controls, label="Pitch (deg)",
                    min_value=0.0, max_value=85.0, value=camera.pitch_deg,
                    width=SIDEBAR_WIDTH - 110, callback=controller.set_pitch,
                )
                dcg.Slider(
                    context, parent=controls, label="Yaw (deg)",
                    min_value=-180.0, max_value=180.0, value=camera.yaw_deg,
                    width=SIDEBAR_WIDTH - 110, callback=controller.set_yaw,
                )
                dcg.Slider(
                    context, parent=controls, label="Zoom",
                    min_value=0.25, max_value=16.0, value=camera.zoom,
                    width=SIDEBAR_WIDTH - 110, callback=controller.set_zoom,
                )
            viewport.handlers += [dcg.ResizeHandler(context, callback=controller.on_resize)]
    return controller


def main() -> None:
    context = dcg.Context()
    context.viewport.initialize(title="Traction motor wire - hot reload", width=VIEW_W, height=VIEW_H)
    controller = build_ui(context)
    while context.running:
        controller.render_if_needed()
        context.viewport.render_frame()


if __name__ == "__main__":
    main()
