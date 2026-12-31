# Panel section of Shape Key Transfer: Single-Target and Multi-Target modes, method settings,
# Shape Key Workspace and help. The robust module reads DEPENDENCIES_AVAILABLE at each draw.

from typing import Any, Literal, cast

import bpy
from bpy.types import Context, Object, OperatorProperties, ShapeKey, UILayout, UIList, bpy_prop_collection

from ..common import Icon, nyarc_props, set_op_props
from . import robust
from .geometry import has_key, mesh_of
from .masks import mask_name
from .props import (
    Editing,
    ShapeKeyProps,
    ShapeKeySelectionItem,
    dropdown_and_list,
    edit_state,
    picked_key,
    schedule_edit_target,
    selection_target,
)

# Blender 4.4 renamed SEQUENCE_COLOR_* to STRIP_COLOR_*.
_SOME_ICON: Icon = cast(Icon, "STRIP_COLOR_02") if bpy.app.version >= (4, 4, 0) else "SEQUENCE_COLOR_02"


def _key_status(props: ShapeKeyProps, name: str) -> Literal["all", "some", "none"]:
    """How many of the dropdown and list targets have key name."""
    targets = dropdown_and_list(props)
    have = sum(1 for target in targets if has_key(target, name))
    return "none" if not have else "all" if have == len(targets) else "some"


class SHAPEKEY_UL_selection_list(UIList):
    """UI List for scrollable shape key selection"""

    def draw_item(  # noqa: PLR0913 -- Blender fixes the parameters of draw_item
        self,
        context: Context,
        layout: UILayout,
        data: Any | None,
        item: Any | None,
        icon: int | None,
        active_data: Any,
        active_property: str | None,
        index: int | None = 0,
        flt_flag: int | None = 0,
    ) -> None:
        assert isinstance(item, ShapeKeySelectionItem)
        if self.layout_type == "GRID":
            layout.alignment = "CENTER"
            layout.prop(item, "selected", text="", emboss=False)
            return
        row = layout.row(align=True)
        row.prop(item, "selected", text="")
        status = _key_status(nyarc_props(context), item.name)
        if status == "all":
            row.label(text=item.name, icon="SHAPEKEY_DATA")
            return
        sub = row.row()
        if status == "none":
            sub.alert = True
        sub.label(text=item.name, icon="SHAPEKEY_DATA" if status == "none" else _SOME_ICON)


def _fold(parent: UILayout, props: ShapeKeyProps, toggle: str, text: str, icon: Icon) -> bool:
    """Header row with an open/close arrow. True when the section is open."""
    is_open = bool(getattr(props, toggle))
    header = parent.row()
    header.prop(props, toggle, icon="TRIA_DOWN" if is_open else "TRIA_RIGHT", icon_only=True, emboss=False)
    header.label(text=text, icon=icon)
    return is_open


def _lines(col: UILayout, scale: float, lines: tuple[str, ...], icon: Icon = "INFO") -> None:
    """Small text lines. Only the first one has an icon."""
    col.scale_y = scale
    first, *rest = lines
    col.label(text=first, icon=icon)
    for text in rest:
        col.label(text=text)


def _slider(parent: UILayout, props: ShapeKeyProps, name: str, text: str, icon: Icon) -> None:
    label = parent.row()
    label.scale_y = 0.8
    label.label(text=text, icon=icon)
    parent.prop(props, name, text="", slider=True)


def draw_ui(layout: UILayout, context: Context) -> None:
    props = nyarc_props(context)
    source = props.shapekey_source_object
    layout.prop(props, "shapekey_multi_mode", text="Multi-Target Mode", icon="OUTLINER_OB_GROUP_INSTANCE")
    layout.separator(factor=0.5)
    layout.label(text="Source Mesh (with shape keys):")
    layout.prop(props, "shapekey_source_object", text="")
    if source:
        row = layout.row()
        row.label(text="Shape Keys:")
        row.operator("mesh.update_shapekey_list", text="", icon="FILE_REFRESH")
    layout.separator(factor=0.5)
    if props.shapekey_multi_mode:
        _draw_multi(layout, props)
    else:
        _draw_single(layout, context, props)
    if source:
        _draw_workspace(layout, context, props, source)
        _draw_help(layout, props)


def _draw_single(layout: UILayout, context: Context, props: ShapeKeyProps) -> None:
    source, key = props.shapekey_source_object, picked_key(props)
    layout.label(text="Target Mesh:")
    # After a transfer the selection can be empty, but the target stays active.
    active = context.active_object
    fallback = active if active and active.type == "MESH" and active != source else None
    target = selection_target(props, context) or fallback
    layout.prop(props, "shapekey_target_object", text="")
    if target and not props.shapekey_target_object:
        layout.box().row().label(text=f"Using selected: {target.name}", icon="OUTLINER_OB_MESH")
    if source:
        layout.label(text="Shape Key to Transfer:")
        layout.prop(props, "shapekey_shape_key", text="")
    layout.separator(factor=0.5)
    if not (source and target and key):
        layout.label(text="Select source, target, and shape key", icon="INFO")
        return
    row = layout.row(align=True)
    row.scale_y = 1.5
    robust_on, smooth = props.shapekey_use_robust_transfer, props.shapekey_smooth_boundary
    if robust_on:
        row.operator("mesh.transfer_shape_key_robust", text="Robust Transfer Shape Key", icon="SMOOTHCURVE")
    else:
        text, icon = (
            ("Transfer + Generate Mask", "VPAINT_HLT") if smooth else ("Transfer Shape Key", "SHAPEKEY_DATA")
        )
        _key_flags(row.operator("mesh.transfer_shape_key", text=text, icon=icon), props)
    if smooth and not robust_on and mask_name(key) in target.vertex_groups:
        _draw_mask_buttons(layout, props)
    _draw_options(layout, props, multi=False)


def _draw_options(layout: UILayout, props: ShapeKeyProps, *, multi: bool) -> None:
    """Transfer Options box, then the settings of the transfer method. Multi mode shows the flags first."""
    layout.separator(factor=0.3)
    box = layout.box()
    box.label(text="Transfer Options:", icon="PREFERENCES")
    if multi:
        _existing_flags(box.column(), props, "Both options selected")
    else:
        box.column().prop(
            props, "shapekey_use_robust_transfer", text="Use Robust Transfer (Harmonic Inpainting)"
        )
    layout.separator(factor=0.2)
    if multi:
        box.column().prop(
            props, "shapekey_use_robust_transfer", text="Use Robust Transfer (Harmonic Inpainting)"
        )
    else:
        _existing_flags(box.column(), props, "Both enabled")
    guard = box.row(align=True)
    guard.prop(props, "shapekey_clipping_guard", text="Clipping Guard")
    if props.shapekey_clipping_guard:
        guard.prop(props, "shapekey_clipping_gap", text="Gap")
    _draw_method(layout, props, multi=multi)


def _existing_flags(col: UILayout, props: ShapeKeyProps, both: str) -> None:
    col.prop(props, "shapekey_skip_existing", text="Skip Existing Shape Keys")
    col.prop(props, "shapekey_override_existing", text="Override Existing Shape Keys")
    if props.shapekey_override_existing and props.shapekey_skip_existing:
        col.label(text=f"⚠️ {both} - Skip takes priority", icon="ERROR")


def _key_flags(op: OperatorProperties, props: ShapeKeyProps) -> None:
    set_op_props(
        op, override_existing=props.shapekey_override_existing, skip_existing=props.shapekey_skip_existing
    )


def _draw_mask_buttons(layout: UILayout, props: ShapeKeyProps) -> None:
    row = layout.row(align=True)
    row.scale_y = 1.3
    col = row.column(align=True)
    col.scale_x = 2.8
    col.alert = True
    col.operator("mesh.apply_smoothing_mask", text="Apply Smoothing", icon="SMOOTHCURVE")
    col = row.column(align=True)
    col.scale_x = 1.2
    col.operator("mesh.delete_smoothing_mask", text="Delete Mask", icon="TRASH")
    layout.row().prop(props, "shapekey_smooth_iterations", text="Smoothing Iterations", slider=True)


def _draw_multi(layout: UILayout, props: ShapeKeyProps) -> None:
    _draw_target_list(layout, props)
    _draw_key_list(layout, props)
    batch = layout.box()
    batch.label(text="Batch Transfer:", icon="MOD_ARRAY")
    targets, keys = props.get_target_objects_list(), props.get_selected_shape_keys()
    if props.shapekey_source_object:
        count = f"{len(keys)} shape key(s) → {len(targets)} target(s) = {len(targets) * len(keys)} operations"
        summary = count if targets and keys else "No targets or shape keys selected"
        batch.label(text=f"Batch Summary: {summary}", icon="INFO")
    if not (targets and keys and props.shapekey_source_object):
        batch.label(text="Add targets and select shape keys to enable batch transfer", icon="INFO")
        return
    row = batch.row()
    row.scale_y = 1.5
    _key_flags(
        row.operator("mesh.batch_transfer_shape_keys", text="Batch Transfer Shape Keys", icon="MODIFIER"),
        props,
    )
    masks = any(mask_name(key) in target.vertex_groups for target in targets for key in keys)
    if not props.shapekey_use_robust_transfer and props.shapekey_smooth_boundary and masks:
        row = batch.row(align=True)
        row.scale_y = 1.3
        row.alert = True
        row.operator("mesh.apply_all_smoothing", text="Apply All Smoothing", icon="SMOOTHCURVE")
        batch.row().prop(props, "shapekey_smooth_iterations", text="Smoothing Iterations", slider=True)
    _draw_options(layout, props, multi=True)


def _draw_target_list(layout: UILayout, props: ShapeKeyProps) -> None:
    box = layout.box()
    header = box.row()
    header.label(text="Target Meshes:", icon="OUTLINER_OB_MESH")
    header.operator("mesh.clear_target_objects", text="", icon="TRASH")
    for index, item in enumerate(props.shapekey_target_objects):
        if item.target_object:
            row = box.row()
            row.prop(item, "target_object", text="")
            set_op_props(row.operator("mesh.remove_target_object", text="", icon="X"), index=index)
    row = box.row()
    row.prop(props, "temp_target_object", text="")
    row.operator("mesh.add_target_object", text="", icon="ADD")
    if len(props.shapekey_target_objects) == 0:
        row = box.row()
        row.scale_y = 0.7
        row.label(text="💡 Multi-select meshes + click plus", icon="INFO")
    layout.separator(factor=0.5)


def _draw_key_list(layout: UILayout, props: ShapeKeyProps) -> None:
    box = layout.box()
    header = box.row()
    header.label(text="Shape Keys to Transfer:", icon="SHAPEKEY_DATA")
    if len(props.get_target_objects_list()) > 1:
        row = box.row()
        row.scale_y = 0.7
        row.label(text="Normal=All have it  Color icon=Some have it  Red=None have it", icon="INFO")
    items = props.shapekey_selected_keys
    if len(items) > 0:
        row = header.row()
        set_op_props(row.operator("mesh.select_all_shapekeys", text="", icon="CHECKBOX_HLT"), select=True)
        set_op_props(row.operator("mesh.select_all_shapekeys", text="", icon="CHECKBOX_DEHLT"), select=False)
    # Up to 10 keys show as plain rows. More keys scroll in a list.
    if len(items) > 10:
        names = ("shapekey_selected_keys", "shapekey_active_index")
        box.template_list(
            "SHAPEKEY_UL_selection_list",
            "",
            props,
            names[0],
            props,
            names[1],
            rows=10,
            maxrows=10,
            type="DEFAULT",
        )
    elif len(items) > 0:
        col = box.column(align=True)
        for item in items:
            row = col.row()
            status = _key_status(props, item.name)
            if status == "some":
                row.prop(item, "selected", text="")
                row.row().label(text=item.name, icon=_SOME_ICON)
                continue
            if status == "none":
                row.alert = True
            row.prop(item, "selected", text=item.name)
    layout.separator(factor=0.5)


def _draw_method(layout: UILayout, props: ShapeKeyProps, *, multi: bool) -> None:
    """Robust Transfer settings, or Advanced Options of Surface Deform."""
    layout.separator(factor=0.3)
    if not props.shapekey_use_robust_transfer:
        _draw_advanced(layout.box(), props)
        return
    box = layout.box()
    box.row().label(text="Robust Transfer Settings", icon="SMOOTHCURVE")
    if not robust.DEPENDENCIES_AVAILABLE:
        _draw_deps(box)
        return
    col = box.column(align=True)
    col.scale_y = 0.9
    distance = col.row(align=True)
    sub = distance.row(align=True)
    sub.enabled = not props.robust_auto_tune_distance
    sub.prop(props, "robust_distance_threshold", text="Distance Threshold", slider=True)
    distance.prop(props, "robust_auto_tune_distance", text="", icon="AUTO", toggle=True)
    col.prop(props, "robust_normal_threshold", text="Normal Threshold", slider=True)
    col.prop(props, "robust_use_pointcloud", text="Use Point Cloud Laplacian")
    col.prop(props, "robust_smooth_iterations", text="Post-Smooth Iterations", slider=True)
    col.separator()
    col.prop(props, "robust_handle_islands", text="Auto-Handle Unmatched Islands (Buttons, Patches)")
    col.separator()
    about = "Robust Transfer uses harmonic inpainting for smooth boundaries"
    if multi:
        note = "Note: Debug visualization is disabled in Multi-Target Mode"
        _lines(
            box.box().column(align=True), 0.7, (note, "Use Single-Target Mode to see match quality colors")
        )
        _lines(
            box.box().column(align=True),
            0.7,
            (about, "Works well with mismatched topology and disconnected parts"),
        )
    else:
        col.prop(props, "robust_show_debug", text="Show Match Quality Debug")
        _lines(
            box.box().column(align=True),
            0.7,
            (about, "Blue=perfect, Green=good, Yellow=acceptable, Red=inpainted"),
        )


def _draw_deps(box: UILayout) -> None:
    col = box.box().column(align=True)
    col.alert = True
    match robust.deps_state():
        case robust.LoadFailed(errors=errors):
            _deps_failed(col, errors)
        case robust.RestartNeeded():
            col.label(text="Dependencies installed!", icon="CHECKMARK")
            col.label(text="Restart Blender to activate Robust Transfer")
            col.separator(factor=0.5)
            info = col.column(align=True)
            info.scale_y = 0.7
            info.alert = False
            info.label(text="Use: F3 > Reload Scripts, or restart Blender", icon="INFO")
        case robust.Missing(names=names):
            col.label(text=f"Missing dependencies: {', '.join(names)}", icon="ERROR")
            col.label(text="Install required libraries to use Robust Transfer")
            col.separator()
            row = col.row()
            row.scale_y = 1.5
            row.operator("mesh.install_robust_dependencies", text="Install Dependencies", icon="IMPORT")
            col.separator(factor=0.5)
            lines = (
                "This will download scipy and robust-laplacian",
                "Takes ~30-60 seconds, restart Blender after",
            )
            _lines(col.column(align=True), 0.7, lines)
        case robust.Ready():
            pass


def _deps_failed(col: UILayout, errors: tuple[tuple[str, str], ...]) -> None:
    # A restart does not help here, so the panel shows the real import error.
    col.label(text="Dependencies installed, but they fail to load", icon="ERROR")
    info = col.column(align=True)
    info.scale_y = 0.7
    info.alert = False
    for name, text in errors:
        info.label(text=f"{name}: {text[:90]}")
    info.label(text="Full error: Window > Toggle System Console", icon="INFO")
    info.label(text="Another addon may load an old scipy (for example, an old Robust Weight Transfer)")
    col.separator()
    col.operator("mesh.install_robust_dependencies", text="Reinstall Dependencies", icon="FILE_REFRESH")


def _draw_advanced(box: UILayout, props: ShapeKeyProps) -> None:
    if not _fold(box, props, "shapekey_show_advanced", "Advanced Options", "PREFERENCES"):
        return
    col = box.column(align=True)
    col.scale_y = 0.9
    col.separator(factor=0.3)
    sub = col.box()
    if _fold(sub, props, "shapekey_show_surface_deform", "Surface Deform Parameters", "MOD_MESHDEFORM"):
        text = "Strength (0.0 - 1.0): Overall influence of deformation"
        _slider(sub.column(align=True), props, "shapekey_surface_deform_strength", text, "FORCE_FORCE")
        sub.separator(factor=0.3)
        text = "Falloff (0.1 - 16.0): Interpolation smoothness (lower = smoother)"
        _slider(sub.column(align=True), props, "shapekey_surface_deform_falloff", text, "SMOOTHCURVE")
    col.separator(factor=0.8)
    sub = col.box()
    if _fold(sub, props, "shapekey_show_smoothing", "Post-Transfer Smoothing", "MOD_SMOOTH"):
        _draw_smoothing(sub.column(align=True), props)
    col.separator(factor=0.8)
    sub = col.box()
    if _fold(sub, props, "shapekey_show_island_handling", "Partial Island Handling (WIP)", "MESH_CUBE"):
        _draw_islands(sub.column(align=True), props)
    col.separator(factor=0.8)
    sub = col.box()
    if _fold(sub, props, "shapekey_show_preprocessing", "Pre-processing Modifiers (EXPERIMENTAL)", "ERROR"):
        _draw_preprocessing(sub.column(align=True), props)


def _draw_smoothing(col: UILayout, props: ShapeKeyProps) -> None:
    col.scale_y = 0.9
    col.prop(props, "shapekey_smooth_boundary", text="Auto-Generate Smoothing Mask")
    if not props.shapekey_smooth_boundary:
        return
    box = col.box()
    _slider(box, props, "shapekey_smooth_boundary_width", "Boundary Width (1 - 10 rings):", "MESH_GRID")
    box.separator(factor=0.3)
    _slider(box, props, "shapekey_smooth_iterations", "Smoothing Iterations (1 - 10):", "PREFERENCES")
    box.separator(factor=0.3)
    box.prop(props, "shapekey_auto_blur_mask", text="Auto-Blur Mask (Recommended)")
    if props.shapekey_auto_blur_mask:
        _slider(box, props, "shapekey_blur_iterations", "Blur Iterations (1 - 5):", "SMOOTHCURVE")
    box.separator(factor=0.5)
    _lines(box.column(align=True), 0.8, ("Workflow:",))
    flow = box.column(align=True)
    flow.scale_y = 0.75
    flow.label(text="1. 'Transfer + Generate Mask' creates mask + Weight Paint mode")
    flow.label(text="2. Edit mask: Paint/blur weights, exclude unwanted areas")
    flow.label(text="3. Red 'Apply Smoothing' button appears below transfer button")


_ISLAND_MODES: dict[str, tuple[str, Icon, str, str, str]] = {
    "EXCLUDE": (
        "EXCLUDE Mode:",
        "PANEL_CLOSE",
        "• Resets partially moved islands to basis shape",
        "• Preserves original mesh for small details",
        "• Use when buttons/accessories get distorted",
    ),
    "AVERAGE": (
        "AVERAGE Mode:",
        "ORIENTATION_GLOBAL",
        "• Applies uniform displacement to entire island",
        "• Moves buttons/details together as a unit",
        "• Keeps mesh intact, may need manual adjustment",
    ),
}


def _draw_islands(col: UILayout, props: ShapeKeyProps) -> None:
    col.scale_y = 0.9
    lines = ("Handle small mesh islands that are partially deformed", "(buttons, belts, small details)")
    _lines(col.column(align=True), 0.8, lines)
    col.separator(factor=0.3)
    col.label(text="Mode:", icon="PREFERENCES")
    col.prop(props, "shapekey_partial_island_mode", text="")
    col.separator(factor=0.5)
    _slider(
        col, props, "shapekey_partial_island_threshold", "Island Size Threshold (0.005 - 0.20):", "MESH_GRID"
    )
    col.separator(factor=0.4)
    info = col.column(align=True)
    _lines(info, 0.75, ("Max % of mesh to qualify as small island (0.05 = 5%)",))
    info.separator(factor=0.4)
    mode = props.shapekey_partial_island_mode
    if mode == "NONE":
        info.label(text="Island detection disabled when mode = NONE", icon="INFO")
        return
    info.label(text="Affects: Smoothing mask generation + partial island processing", icon="LINKED")
    col.separator(factor=0.3)
    title, icon, *bullets = _ISLAND_MODES[mode]
    _lines(col.box().column(align=True), 0.75, (title, *bullets), icon)


def _draw_preprocessing(col: UILayout, props: ShapeKeyProps) -> None:
    col.scale_y = 0.9
    row = col.row()
    row.scale_y = 0.8
    row.label(text="Works on temporary copy - original mesh unchanged", icon="INFO")
    col.separator(factor=0.5)
    col.row().prop(props, "shapekey_use_subdivision", text="Subdivision Surface")
    if props.shapekey_use_subdivision:
        box = col.box()
        box.prop(props, "shapekey_subdivision_levels", text="Levels", slider=True)
        box.row().prop(props, "shapekey_subdivision_simple", text="Simple Subdivision")
        row = box.row()
        row.scale_y = 0.7
        row.label(text="(Use for hard edges/mechanical parts)", icon="INFO")
    col.separator(factor=0.3)
    col.row().prop(props, "shapekey_use_displace", text="Displace")
    if props.shapekey_use_displace:
        box = col.box()
        box.row().label(text="Strength (0.0 - 1.0):")
        box.prop(props, "shapekey_displace_strength", text="", slider=True)
        box.row().label(text="Midlevel (0.0 - 1.0):")
        box.prop(props, "shapekey_displace_midlevel", text="", slider=True)
        box.prop(props, "shapekey_displace_direction", text="Direction")


def _workspace_targets(props: ShapeKeyProps, context: Context) -> list[Object]:
    if props.shapekey_multi_mode:
        return list(dict.fromkeys(props.get_target_objects_list()))
    target = selection_target(props, context)
    return [target] if target else []


def _draw_workspace(layout: UILayout, context: Context, props: ShapeKeyProps, source: Object) -> None:
    """Live sync sliders and Quick Edit buttons for the keys of the source."""
    layout.separator(factor=0.5)
    box = layout.box()
    if not _fold(box, props, "shapekey_workspace_expanded", "Shape Key Workspace", "TOOL_SETTINGS"):
        return
    keys = mesh_of(source).shape_keys
    if keys is None:
        box.label(text="No shape keys found in source mesh", icon="INFO")
        return
    if context.mode in ("EDIT_MESH", "SCULPT"):
        row = box.row()
        row.scale_y = 1.3
        row.alert = True
        row.operator("mesh.exit_shapekey_edit", text="Exit Edit Mode", icon="LOOP_BACK")
        box.separator(factor=0.3)
    targets = _workspace_targets(props, context)
    if not targets:
        box.label(text="No target meshes selected", icon="INFO")
        return
    if props.shapekey_edit_target_mesh not in targets:
        schedule_edit_target(targets[0].name)
    _draw_target_picker(box, props, targets)
    box.separator(factor=0.3)
    box.row(align=True).prop(props, "shapekey_edit_mode_type", expand=True)
    row = box.row(align=True)
    row.label(text="Sym:", icon="MOD_MIRROR")
    for axis in "XYZ":
        row.prop(props, f"shapekey_edit_symmetry_{axis.lower()}", text=axis, toggle=True)
    row = box.row(align=True)
    row.prop(props, "shapekey_sync_enabled", text="Live Sync", icon="LINKED")
    row.operator("mesh.reset_shape_key_values", text="Reset", icon="X")
    row.operator("mesh.clear_live_preview_modifiers", text="Clear", icon="MODIFIER")
    box.separator(factor=0.3)
    _draw_key_rows(box, props, keys.key_blocks, targets)


def _draw_target_picker(box: UILayout, props: ShapeKeyProps, targets: list[Object]) -> None:
    row = box.row()
    row.scale_y = 0.8
    if len(targets) == 1:
        row.label(text=f"Target: {targets[0].name}", icon="OUTLINER_OB_MESH")
        return
    row.label(text="Target:", icon="OUTLINER_OB_MESH")
    # Three buttons per row. Empty labels fill the last row.
    for start in range(0, len(targets), 3):
        row = box.row(align=True)
        row.scale_y = 0.85
        chunk = targets[start : start + 3]
        for target in chunk:
            on = props.shapekey_edit_target_mesh == target
            button = row.operator(
                "mesh.set_quick_edit_target", text=target.name, depress=on, icon="CHECKMARK" if on else "NONE"
            )
            set_op_props(button, target_name=target.name)
        for _ in range(3 - len(chunk)):
            row.label(text="")


def _draw_key_rows(
    parent: UILayout, props: ShapeKeyProps, keys: "bpy_prop_collection[ShapeKey]", targets: list[Object]
) -> None:
    """One value slider and one edit button per key."""
    key = picked_key(props)
    names = props.get_selected_shape_keys() if props.shapekey_multi_mode else [key] if key else []
    if not names:
        multi = "Select shape keys above to preview/edit"
        parent.label(text=multi if props.shapekey_multi_mode else "Select a shape key above", icon="INFO")
        return
    edit_target = props.shapekey_edit_target_mesh or targets[0]
    icon: Icon = "EDITMODE_HLT" if props.shapekey_edit_mode_type == "EDIT" else "SCULPTMODE_HLT"
    for name in (name for name in names if name in keys):
        row = parent.split(factor=0.85, align=True)
        slider = row.row(align=True)
        if not props.shapekey_sync_enabled:
            slider.enabled = False
        slider.prop(keys[name], "value", text=name, slider=True)
        active = edit_state(props) == Editing(name, edit_target.name)
        button = row.operator("mesh.enter_shapekey_edit", text="", icon=icon, depress=active)
        set_op_props(button, target_name=edit_target.name, shape_key_name=name)
    missing = sum(1 for target in targets if mesh_of(target).shape_keys is None)
    if missing:
        parent.separator(factor=0.2)
        row = parent.row()
        row.scale_y = 0.7
        row.label(text=f"{missing} target(s) need shape key transfer first", icon="LIGHT")


_HELP_INTRO = {
    False: """Single Target Mode:
• Select source mesh with shape keys
• Select target mesh (dropdown or viewport)
• Choose one shape key to transfer
• Set transfer options:
  ☑️ Override Existing: Replace if exists
  ☑️ Skip Existing: Skip if exists
• Click 'Transfer Shape Key'""",
    True: """Multi-Target Mode:
• Select source mesh with shape keys
• Click refresh to load shape keys
• Check shape keys you want to transfer
• Select target meshes and click + to add them
• Set transfer options:
  ☑️ Override Existing: Replace existing shape keys
  ☑️ Skip Existing: Skip if shape key already exists
• Click 'Batch Transfer Shape Keys'""",
}
# A line "## ICON Title" is a section title with its icon. A line "--" is a small gap.
_HELP_SECTIONS = """## MOD_SHRINKWRAP Clipping Guard (Optional):
• Moves the target out where the source pokes through
• Works with both transfer methods, at key value 1.0
• Parts inside the source at rest stay inside
• Gap: Smallest distance to keep
• Best source: only the part under the target
  - Example: only the tongue, without teeth and lips
--
## PREFERENCES Advanced Options (Optional):
## MOD_MESHDEFORM Surface Deform Parameters:
• Strength: Overall influence (1.0 = full, 0.5 = half)
• Cloth far from the body (wide skirt, bra bridge):
  - Can stretch here. Robust Transfer stretches less
• Falloff: Interpolation smoothness between faces
  - Lower = smoother interpolation (less artifacts)
  - Default 2.5 works for most cases
## MOD_SMOOTH Post-Transfer Smoothing:
• 'Transfer + Generate Mask' switches to Weight Paint
• Red = smooth boundary, Blue = preserved
• Auto-Blur Mask (Recommended): Smooths generated masks
• Edit mask by painting/blurring weights as needed
• Red 'Apply Smoothing' button appears after transfer
--
## MESH_CUBE Partial Island Handling (WIP):
• Controls small mesh islands (buttons, belts, details)
• NONE: Disables island detection entirely (default)
• EXCLUDE: Resets partially moved islands to basis
• AVERAGE: Applies uniform displacement to island
• Island Size Threshold: Max % to qualify as small island
• Affects both mask generation and island processing
• Keeps mesh intact, may need manual Edit mode tweaks
--
## MODIFIER Pre-processing Modifiers:
• Improves quality on difficult transfers
• Works on temporary copy (original unchanged)
• Subdivision: Adds geometry for better sampling
  - Use for low-poly → high-poly transfers
  - Simple mode: For hard edges/mechanical
• Displace: Moves geometry closer to target
  - Use when meshes don't align well
  - Start with low strength (0.01-0.1)"""


def _draw_help(layout: UILayout, props: ShapeKeyProps) -> None:
    box = layout.box()
    if not _fold(box, props, "shapekey_help_expanded", "How to Use", "INFO"):
        return
    for text in _HELP_INTRO[props.shapekey_multi_mode].splitlines():
        box.label(text=text)
    box.separator()
    for line in _HELP_SECTIONS.splitlines():
        if line == "--":
            box.separator(factor=0.5)
        elif line.startswith("## "):
            _, icon, title = line.split(" ", 2)
            box.label(text=title, icon=cast(Icon, icon))
        else:
            box.label(text=line)
