# Scene properties of Shape Key Transfer, with their update callbacks.
# NyarcToolsProperties in props.py inherits ShapeKeyProps, so every name stays at scene.nyarc_tools_props.

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import bpy
from bpy.types import Context, Object, PropertyGroup

from ..common import Items, mesh_poll, nyarc_props
from .geometry import mesh_of
from .masks import clear_match_quality, mask_name

IslandMode = Literal["NONE", "EXCLUDE", "AVERAGE"]


def redraw_view3d(context: Context) -> None:
    for area in context.screen.areas if context.screen else ():
        if area.type == "VIEW_3D":
            area.tag_redraw()


def _clear_debug_colors(context: Context, target: Object | None) -> None:
    for obj in [target] if target else (context.scene.objects if context.scene else ()):
        if obj.type == "MESH":
            clear_match_quality(obj)


# A mode change from a property update or a panel draw fails, so a timer runs it on a later event loop tick.
# Each timer is a module function, so a new request replaces the waiting one. A lambda per redraw piles up.
_requests = {"paint_object": "", "paint_group": "", "edit_target": ""}


def _restart(timer: Callable[[], None], first_interval: float) -> None:
    if bpy.app.timers.is_registered(timer):
        bpy.app.timers.unregister(timer)
    bpy.app.timers.register(timer, first_interval=first_interval)


def _deferred_exit_weight_paint() -> None:
    if bpy.context.mode == "PAINT_WEIGHT":
        bpy.ops.object.mode_set(mode="OBJECT")


def schedule_exit_weight_paint() -> None:
    _restart(_deferred_exit_weight_paint, 0.01)


def _enter_weight_paint() -> None:
    target = bpy.data.objects.get(_requests["paint_object"])
    view_layer, group_name = bpy.context.view_layer, _requests["paint_group"]
    if target is None or view_layer is None:
        return
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    target.select_set(state=True)
    view_layer.objects.active = target
    if group_name in target.vertex_groups:
        target.vertex_groups.active_index = target.vertex_groups[group_name].index
    bpy.ops.object.mode_set(mode="WEIGHT_PAINT")


def schedule_enter_weight_paint(target: Object, group_name: str) -> None:
    if bpy.app.timers.is_registered(_deferred_exit_weight_paint):
        bpy.app.timers.unregister(_deferred_exit_weight_paint)
    _requests["paint_object"], _requests["paint_group"] = target.name, group_name
    _restart(_enter_weight_paint, 0.01)


def _set_edit_target() -> None:
    props, target = nyarc_props(bpy.context), bpy.data.objects.get(_requests["edit_target"])
    if target and props.shapekey_edit_target_mesh != target:
        props.shapekey_edit_target_mesh = target


def schedule_edit_target(name: str) -> None:
    # A panel draw cannot write properties, so a timer sets the Quick Edit target after the draw.
    _requests["edit_target"] = name
    if not bpy.app.timers.is_registered(_set_edit_target):
        bpy.app.timers.register(_set_edit_target, first_interval=0.0)


def cancel_timers() -> None:
    for timer in (_deferred_exit_weight_paint, _enter_weight_paint, _set_edit_target):
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)


def _on_skip_existing(self: "ShapeKeyProps", _context: Context) -> None:
    if self.shapekey_skip_existing and self.shapekey_override_existing:
        self.shapekey_override_existing = False


def _on_override_existing(self: "ShapeKeyProps", _context: Context) -> None:
    if self.shapekey_override_existing and self.shapekey_skip_existing:
        self.shapekey_skip_existing = False


def _on_source(self: "ShapeKeyProps", context: Context) -> None:
    self.update_shape_key_selections(context)


def _on_target(_self: "ShapeKeyProps", context: Context) -> None:
    if context.mode == "PAINT_WEIGHT":
        schedule_exit_weight_paint()
    # The old target is gone from the property, so every object loses its debug colors.
    _clear_debug_colors(context, None)
    redraw_view3d(context)


def _on_temp_target(self: "ShapeKeyProps", _context: Context) -> None:
    # The empty field adds a dropped mesh to the target list, then empties itself again.
    dropped = self.temp_target_object
    if dropped and (dropped == self.shapekey_source_object or self.add_target_object(dropped)):
        self.temp_target_object = None


def _on_shape_key(self: "ShapeKeyProps", context: Context) -> None:
    # A shape key with a smoothing mask opens Weight Paint on that mask. Any other key closes it.
    target, key = self.shapekey_target_object, picked_key(self)
    group = mask_name(key or "")
    has_mask = target is not None and key is not None and group in target.vertex_groups
    if target and has_mask and context.mode != "PAINT_WEIGHT":
        schedule_enter_weight_paint(target, group)
    elif context.mode == "PAINT_WEIGHT" and not has_mask:
        schedule_exit_weight_paint()
    _clear_debug_colors(context, target)


def _on_robust_toggle(self: "ShapeKeyProps", context: Context) -> None:
    if context.mode == "PAINT_WEIGHT":
        schedule_exit_weight_paint()
    _clear_debug_colors(context, self.shapekey_target_object)


def _on_show_debug(self: "ShapeKeyProps", context: Context) -> None:
    if not self.robust_show_debug:
        _clear_debug_colors(context, None)


def _on_edit_mode_type(self: "ShapeKeyProps", context: Context) -> None:
    # Edit and Sculpt switch live while the user already edits a shape key.
    wanted = self.shapekey_edit_mode_type
    if (context.mode, wanted) in (("EDIT_MESH", "SCULPT"), ("SCULPT", "EDIT")):
        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.mode_set(mode=wanted)


def _on_symmetry(self: "ShapeKeyProps", context: Context) -> None:
    obj = context.object
    if context.mode in ("EDIT_MESH", "SCULPT") and obj and obj.type == "MESH":
        mesh = mesh_of(obj)
        mesh.use_mirror_x = self.shapekey_edit_symmetry_x
        mesh.use_mirror_y = self.shapekey_edit_symmetry_y
        mesh.use_mirror_z = self.shapekey_edit_symmetry_z


def _on_target_item(_self: "ShapeKeyTargetItem", context: Context) -> None:
    # The shape key list marks keys by how many targets have them, so it draws again.
    redraw_view3d(context)


class ShapeKeyTargetItem(PropertyGroup):
    """Individual target object for shape key transfer"""

    if TYPE_CHECKING:
        target_object: Object | None
    else:
        target_object: bpy.props.PointerProperty(
            name="Target Mesh",
            description="Mesh to transfer shape keys to",
            type=Object,
            poll=mesh_poll,
            update=_on_target_item,
        )


class ShapeKeySelectionItem(PropertyGroup):
    """Individual shape key selection state"""

    if TYPE_CHECKING:
        name: str
        selected: bool
    else:
        name: bpy.props.StringProperty(name="Shape Key Name", description="Name of the shape key")
        selected: bpy.props.BoolProperty(
            name="Selected", description="Whether this shape key is selected for transfer", default=False
        )


class ShapeKeyProps:
    """Shape Key Transfer part of NyarcToolsProperties"""

    if TYPE_CHECKING:
        shapekey_source_object: Object | None
        shapekey_target_object: Object | None
        temp_target_object: Object | None
        shapekey_shape_key: str
        shapekey_target_objects: Items[ShapeKeyTargetItem]
        shapekey_selected_keys: Items[ShapeKeySelectionItem]
        shapekey_multi_mode: bool
        shapekey_skip_existing: bool
        shapekey_override_existing: bool
        shapekey_show_advanced: bool
        shapekey_show_surface_deform: bool
        shapekey_show_smoothing: bool
        shapekey_show_island_handling: bool
        shapekey_show_preprocessing: bool
        shapekey_surface_deform_strength: float
        shapekey_surface_deform_falloff: float
        shapekey_partial_island_mode: IslandMode
        shapekey_partial_island_threshold: float
        shapekey_smooth_boundary: bool
        shapekey_smooth_iterations: int
        shapekey_smooth_boundary_width: int
        shapekey_auto_blur_mask: bool
        shapekey_blur_iterations: int
        shapekey_use_subdivision: bool
        shapekey_subdivision_levels: int
        shapekey_subdivision_simple: bool
        shapekey_use_displace: bool
        shapekey_displace_strength: float
        shapekey_displace_midlevel: float
        shapekey_displace_direction: Literal["X", "Y", "Z", "NORMAL"]
        shapekey_active_index: int
        shapekey_workspace_expanded: bool
        shapekey_sync_enabled: bool
        shapekey_help_expanded: bool
        shapekey_edit_target_mesh: Object | None
        shapekey_edit_mode_type: Literal["EDIT", "SCULPT"]
        shapekey_edit_symmetry_x: bool
        shapekey_edit_symmetry_y: bool
        shapekey_edit_symmetry_z: bool
        shapekey_edit_prev_key_name: str
        shapekey_edit_prev_target_name: str
        shapekey_use_robust_transfer: bool
        robust_distance_threshold: float
        robust_auto_tune_distance: bool
        robust_normal_threshold: float
        robust_use_pointcloud: bool
        robust_smooth_iterations: int
        robust_show_debug: bool
        robust_handle_islands: bool
        shapekey_clipping_guard: bool
        shapekey_clipping_gap: float
    else:
        shapekey_source_object: bpy.props.PointerProperty(
            name="Source Mesh",
            description="Mesh with shape keys to transfer from (drag from Outliner)",
            type=Object,
            poll=mesh_poll,
            update=_on_source,
        )
        shapekey_target_object: bpy.props.PointerProperty(
            name="Target Mesh",
            description="Mesh to transfer shape keys to (drag from Outliner)",
            type=Object,
            poll=mesh_poll,
            update=_on_target,
        )
        temp_target_object: bpy.props.PointerProperty(
            name="Add Target Mesh",
            description="Drag mesh here to add as target",
            type=Object,
            poll=mesh_poll,
            update=_on_temp_target,
        )
        # Blender stores an enum value as item index. "NONE" stays first, so old files keep their choice.
        shapekey_shape_key: bpy.props.EnumProperty(
            name="Shape Key",
            description="Shape key to transfer",
            items=lambda self, context: self.get_shape_keys(context),
            default=0,
            update=_on_shape_key,
        )
        shapekey_target_objects: bpy.props.CollectionProperty(
            name="Target Objects",
            description="Collection of target meshes for batch transfer",
            type=ShapeKeyTargetItem,
        )
        shapekey_selected_keys: bpy.props.CollectionProperty(
            name="Selected Shape Keys",
            description="Collection of selected shape keys for batch transfer",
            type=ShapeKeySelectionItem,
        )
        shapekey_multi_mode: bpy.props.BoolProperty(
            name="Multi-Target Mode",
            description="Enable multi-target and multi-shape key transfer mode",
            default=True,
        )
        shapekey_skip_existing: bpy.props.BoolProperty(
            name="Skip Existing",
            description=(
                "Skip transfer if shape key already exists on target (mutually exclusive with Override)"
            ),
            default=True,
            update=_on_skip_existing,
        )
        shapekey_override_existing: bpy.props.BoolProperty(
            name="Override Existing",
            description="Replace existing shape keys with the same name (mutually exclusive with Skip)",
            default=False,
            update=_on_override_existing,
        )
        shapekey_show_advanced: bpy.props.BoolProperty(
            name="Show Advanced Options",
            description=(
                "Show advanced transfer options including Surface Deform parameters and pre-processing"
            ),
            default=False,
        )
        shapekey_show_surface_deform: bpy.props.BoolProperty(
            name="Show Surface Deform Parameters",
            description="Show Surface Deform modifier parameters",
            default=False,
        )
        shapekey_show_smoothing: bpy.props.BoolProperty(
            name="Show Post-Transfer Smoothing",
            description="Show post-transfer smoothing options",
            default=False,
        )
        shapekey_show_island_handling: bpy.props.BoolProperty(
            name="Show Partial Island Handling",
            description="Show partial island handling options",
            default=False,
        )
        shapekey_show_preprocessing: bpy.props.BoolProperty(
            name="Show Pre-processing", description="Show pre-processing options panel", default=False
        )
        shapekey_surface_deform_strength: bpy.props.FloatProperty(
            name="Surface Deform Strength",
            description="Surface Deform modifier strength - controls transfer intensity",
            default=1.0,
            min=0.0,
            max=1.0,
        )
        shapekey_surface_deform_falloff: bpy.props.FloatProperty(
            name="Surface Deform Falloff",
            description=(
                "Surface Deform falloff distance - lower values = smoother transitions on clothing edges"
            ),
            default=2.5,
            min=0.1,
            max=16.0,
        )
        shapekey_partial_island_mode: bpy.props.EnumProperty(
            name="Partial Island Handling",
            description=(
                "[WIP] How to handle small mesh islands that are partially deformed (buttons, belts, etc.)"
            ),
            items=[
                ("NONE", "None", "Don't modify partially moved islands"),
                ("EXCLUDE", "Exclude", "Reset partially moved islands to basis (no deformation)"),
                (
                    "AVERAGE",
                    "Average",
                    "Apply average displacement to entire island (move together uniformly)",
                ),
            ],
            default="NONE",
        )
        shapekey_partial_island_threshold: bpy.props.FloatProperty(
            name="Island Size Threshold",
            description=(
                "Maximum percentage of total mesh for an island to be considered 'small' (0.005 = 0.5%)"
            ),
            default=0.05,
            min=0.005,
            max=0.20,
            precision=3,
        )
        shapekey_smooth_boundary: bpy.props.BoolProperty(
            name="Smooth Cutoff Lines",
            description="Automatically smooth hard cutoff lines after transfer (post-processing)",
            default=False,
        )
        shapekey_smooth_iterations: bpy.props.IntProperty(
            name="Smoothing Iterations",
            description=(
                "Number of smoothing passes to apply to boundary region (each button click applies this many "
                "iterations)"
            ),
            default=2,
            min=1,
            max=10,
        )
        shapekey_smooth_boundary_width: bpy.props.IntProperty(
            name="Boundary Width",
            description="Number of vertex rings around cutoff line to smooth (larger = wider transition)",
            default=2,
            min=1,
            max=10,
        )
        shapekey_auto_blur_mask: bpy.props.BoolProperty(
            name="Auto-Blur Mask",
            description=(
                "Automatically blur the generated smoothing mask for softer transitions (recommended)"
            ),
            default=True,
        )
        shapekey_blur_iterations: bpy.props.IntProperty(
            name="Blur Iterations",
            description="Number of blur passes to apply to smoothing mask",
            default=2,
            min=1,
            max=5,
        )
        shapekey_use_subdivision: bpy.props.BoolProperty(
            name="Use Subdivision",
            description=(
                "Add subdivision to source mesh for better transfer quality (works on temporary copy)"
            ),
            default=False,
        )
        shapekey_subdivision_levels: bpy.props.IntProperty(
            name="Subdivision Levels",
            description="Number of subdivision levels to apply",
            default=1,
            min=0,
            max=6,
        )
        shapekey_subdivision_simple: bpy.props.BoolProperty(
            name="Simple Subdivision",
            description="Use simple subdivision instead of Catmull-Clark",
            default=False,
        )
        shapekey_use_displace: bpy.props.BoolProperty(
            name="Use Displace",
            description="Displace source geometry to get closer to target (works on temporary copy)",
            default=False,
        )
        shapekey_displace_strength: bpy.props.FloatProperty(
            name="Displace Strength", description="Strength of displacement", default=0.01, min=0.0, max=1.0
        )
        shapekey_displace_midlevel: bpy.props.FloatProperty(
            name="Displace Midlevel", description="Midlevel for displacement", default=0.8, min=0.0, max=1.0
        )
        shapekey_displace_direction: bpy.props.EnumProperty(
            name="Displace Direction",
            description="Direction of displacement",
            items=[
                ("X", "X", "Displace along X-axis"),
                ("Y", "Y", "Displace along Y-axis"),
                ("Z", "Z", "Displace along Z-axis"),
                ("NORMAL", "Normal", "Displace along vertex normals"),
            ],
            default="NORMAL",
        )
        shapekey_active_index: bpy.props.IntProperty(
            name="Active Shape Key Index",
            description="Currently active shape key in the scrollable list",
            default=0,
            min=0,
        )
        shapekey_workspace_expanded: bpy.props.BoolProperty(
            name="Show Shape Key Workspace",
            description="Show the Shape Key Workspace panel (preview, sync, and quick edit)",
            default=False,
        )
        shapekey_sync_enabled: bpy.props.BoolProperty(
            name="Enable Sync",
            description="Enable live synchronization of shape key values between meshes",
            default=False,
        )
        shapekey_help_expanded: bpy.props.BoolProperty(
            name="Show Help", description="Show/hide help information panel", default=False
        )
        shapekey_edit_target_mesh: bpy.props.PointerProperty(
            name="Edit Target Mesh",
            description="Mesh to enter edit/sculpt mode on for shape key editing",
            type=Object,
            poll=mesh_poll,
        )
        shapekey_edit_mode_type: bpy.props.EnumProperty(
            name="Edit Mode",
            description="Mode to enter for shape key editing",
            items=[
                ("EDIT", "Edit Mode", "Enter Edit Mode for vertex-level editing"),
                ("SCULPT", "Sculpt Mode", "Enter Sculpt Mode for brush-based editing"),
            ],
            default="SCULPT",
            update=_on_edit_mode_type,
        )
        shapekey_edit_symmetry_x: bpy.props.BoolProperty(
            name="X",
            description="Auto-enable X axis symmetry when entering edit mode",
            default=True,
            update=_on_symmetry,
        )
        shapekey_edit_symmetry_y: bpy.props.BoolProperty(
            name="Y",
            description="Auto-enable Y axis symmetry when entering edit mode",
            default=False,
            update=_on_symmetry,
        )
        shapekey_edit_symmetry_z: bpy.props.BoolProperty(
            name="Z",
            description="Auto-enable Z axis symmetry when entering edit mode",
            default=False,
            update=_on_symmetry,
        )
        shapekey_edit_prev_key_name: bpy.props.StringProperty(
            name="Previous Shape Key Name",
            description="Name of shape key being edited (for restore on exit)",
            default="",
        )
        shapekey_edit_prev_target_name: bpy.props.StringProperty(
            name="Previous Edit Target",
            description="Name of mesh being edited (for restore on exit)",
            default="",
        )
        shapekey_use_robust_transfer: bpy.props.BoolProperty(
            name="Use Robust Transfer",
            description=(
                "Use harmonic inpainting for smooth boundary transfer (replaces Advanced Options when "
                "enabled)"
            ),
            default=False,
            update=_on_robust_toggle,
        )
        robust_distance_threshold: bpy.props.FloatProperty(
            name="Distance Threshold",
            description=(
                "Maximum allowed distance between source and destination vertex (meters). Lower values = "
                "stricter matching, smoother inpainting results. Use Auto-Tune button for optimal value"
            ),
            default=0.05,
            min=0.0001,
            max=0.1,
            precision=4,
            subtype="DISTANCE",
        )
        robust_auto_tune_distance: bpy.props.BoolProperty(
            name="Auto-Tune Distance",
            description=(
                "Automatically compute distance threshold per target mesh based on vertex spacing (2× "
                "median). When enabled, the manual slider is ignored and the threshold is recalculated for "
                "each target on transfer"
            ),
            default=True,
        )
        robust_normal_threshold: bpy.props.FloatProperty(
            name="Normal Threshold",
            description=(
                "Minimum surface alignment between source and destination vertices (0=opposite directions, "
                "1=parallel). Higher values = stricter angle matching. 0.5 allows up to 60° difference, "
                "0.866 allows up to 30°"
            ),
            default=0.5,
            min=0.0,
            max=1.0,
            precision=3,
            subtype="FACTOR",
        )
        robust_use_pointcloud: bpy.props.BoolProperty(
            name="Point Cloud Laplacian",
            description=(
                "Use distance-based smoothing instead of mesh connectivity. Enable for disconnected mesh "
                "parts (buttons, patches) or if standard mode produces artifacts. Slower but more robust"
            ),
            default=False,
        )
        robust_smooth_iterations: bpy.props.IntProperty(
            name="Post-Smooth Iterations",
            description=(
                "Additional smoothing passes after harmonic inpainting (0 recommended - harmonic inpainting "
                "already produces smooth results). Higher values may blur shape key details"
            ),
            default=0,
            min=0,
            max=10,
        )
        robust_show_debug: bpy.props.BoolProperty(
            name="Show Match Quality Debug",
            description=(
                "Visualize match quality with vertex colors (Blue=perfect match, Green=good, "
                "Yellow=acceptable, Red=inpainted region). Auto-clears when disabled"
            ),
            default=False,
            update=_on_show_debug,
        )
        robust_handle_islands: bpy.props.BoolProperty(
            name="Handle Unmatched Islands",
            description=(
                "Automatically detect disconnected mesh parts (buttons, patches) with poor match coverage "
                "and enable Point Cloud Laplacian for them. Prevents clipping artifacts on small parts"
            ),
            default=True,
        )
        shapekey_clipping_guard: bpy.props.BoolProperty(
            name="Clipping Guard",
            description=(
                "After a transfer, move parts of the target out where the source pokes through. Parts that "
                "are inside the source at rest stay inside"
            ),
            default=False,
        )
        shapekey_clipping_gap: bpy.props.FloatProperty(
            name="Gap",
            description=(
                "Smallest distance that the Clipping Guard keeps between target and source. A part that is "
                "closer at rest keeps its own distance"
            ),
            default=0.0005,
            min=0.0,
            max=0.01,
            precision=4,
            subtype="DISTANCE",
        )

    def get_shape_keys(self, context: Context) -> list[tuple[str, str, str]]:
        """Items of the shape key dropdown: each key of the source except Basis."""
        names = _source_key_names(self)
        items = [(name, name, f"Shape key: {name}") for name in names]
        return [("NONE", "Select Shape Key", "Select a shape key"), *items]

    def update_shape_key_selections(self, context: Context) -> None:
        self.shapekey_selected_keys.clear()
        for name in _source_key_names(self):
            self.shapekey_selected_keys.add().name = name

    def get_selected_shape_keys(self) -> list[str]:
        return [item.name for item in self.shapekey_selected_keys if item.selected]

    def get_target_objects_list(self) -> list[Object]:
        return [item.target_object for item in self.shapekey_target_objects if item.target_object]

    def add_target_object(self, target: Object) -> bool:
        """Add a mesh to the target list. False when it is no mesh or already in the list."""
        if target.type != "MESH" or target in self.get_target_objects_list():
            return False
        self.shapekey_target_objects.add().target_object = target
        return True

    def remove_target_object(self, index: int) -> bool:
        if not 0 <= index < len(self.shapekey_target_objects):
            return False
        self.shapekey_target_objects.remove(index)
        return True

    def clear_target_objects(self) -> None:
        self.shapekey_target_objects.clear()


def _source_key_names(props: ShapeKeyProps) -> list[str]:
    source = props.shapekey_source_object
    keys = mesh_of(source).shape_keys if source and source.type == "MESH" else None
    return [key.name for key in keys.key_blocks if key.name and key.name != "Basis"] if keys else []


# Tools find their targets in different ways. Each function below keeps one of them.
def selection_target(props: ShapeKeyProps, context: Context) -> Object | None:
    """Target dropdown, else first selected mesh that is not the source."""
    source = props.shapekey_source_object
    selected = (obj for obj in context.selected_objects if obj.type == "MESH" and obj != source)
    return props.shapekey_target_object or next(selected, None)


def sync_targets(props: ShapeKeyProps, context: Context) -> set[Object]:
    """Meshes that follow the source key values: selection target and target list."""
    target = selection_target(props, context)
    return {*props.get_target_objects_list(), *([target] if target else [])}


def dropdown_and_list(props: ShapeKeyProps) -> list[Object]:
    """Target dropdown and target list. A mesh in both counts twice."""
    target = props.shapekey_target_object
    return [*([target] if target else []), *props.get_target_objects_list()]


def mask_target(props: ShapeKeyProps, context: Context) -> Object | None:
    """Target dropdown, else active mesh. The mask tools work on the mesh in Weight Paint."""
    active = context.active_object
    return props.shapekey_target_object or (active if active and active.type == "MESH" else None)


def guard_gap(props: ShapeKeyProps) -> float | None:
    """Smallest distance that the Clipping Guard keeps, None when the guard is off."""
    return props.shapekey_clipping_gap if props.shapekey_clipping_guard else None


def picked_key(props: ShapeKeyProps) -> str | None:
    """Shape key of the dropdown, None when the dropdown shows no key."""
    key = props.shapekey_shape_key
    return key if key and key != "NONE" else None


@dataclass(frozen=True)
class Editing:
    """Shape key that Quick Edit has open. None stands for no open key."""

    key: str
    target: str


def edit_state(props: ShapeKeyProps) -> Editing | None:
    key, target = props.shapekey_edit_prev_key_name, props.shapekey_edit_prev_target_name
    return Editing(key, target) if key else None


def set_edit_state(props: ShapeKeyProps, state: Editing | None) -> None:
    props.shapekey_edit_prev_key_name = state.key if state else ""
    props.shapekey_edit_prev_target_name = state.target if state else ""
