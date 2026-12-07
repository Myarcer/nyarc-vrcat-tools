# Pose Mode Bone Editor section of the main panel: pose controls, pose history, presets, diff export, guide.
# Draw code reads data only. The preset list changes in operators and in the folder watch timer.

import os
from datetime import datetime
from typing import Any

from bpy.types import Context, Object, UILayout, UIList

from ..common import Icon, nyarc_props, set_op_props
from .inherit_scale import has_mixed_inherit_scale
from .pose_history import get_pose_history_list, has_shape_key_pose_history
from .preset_merge import draw_merge_ui
from .preset_store import is_diff_preset, load_preset_from_file, preset_path
from .props import BoneProps, PresetListItem

# A longer pose name gets cut on its button and shows in full on a row below.
_BUTTON_NAME_CHARS = 20

_PRESET_TIPS = (
    "- Enter pose mode first, then save presets",
    "- Name presets with model name for easy identification",
    "- Presets work best on similar bone structures",
)
_GUIDE = (
    (
        "Pose Mode Workflow:",
        "1. ► Select armature → Start Pose Mode",
        "2. ⚙ Toggle Inherit Scale if needed",
        "3. ✋ Edit bone transforms manually",
        "4. 💾 Save as Transform Preset for reuse",
        "5. ✓ Apply as Rest Pose when done",
    ),
    (
        "Transform Presets:",
        "• Save/load bone scaling & positioning",
        "• Works across different armatures",
        "• Automatic inheritance flattening",
    ),
    (
        "Armature Diff Export:",
        "• Compare two armatures (original vs modified)",
        "• Extract only the differences as preset",
        "• Y-only scaling mode recommended",
    ),
)
_DIFF_WARNINGS: tuple[tuple[str, tuple[tuple[str, Icon | None], ...]], ...] = (
    (
        "IMPORTANT REQUIREMENT",
        (
            ("Modified armature must have been edited with Inherit Scale: NONE", None),
            ("(use 'Flatten Inheritance' first, or set all bones manually)", None),
            ("Otherwise transforms may have incorrect values", "INFO"),
        ),
    ),
    (
        "⚠️ SCALING LIMITATION",
        (
            ("Currently ONLY Y-axis scaling works correctly", None),
            ("X/Z scaling forced to 1.0 (coordinate space issues)", None),
            ("Use Y-only scaling for bone length changes", None),
        ),
    ),
)


class PRESET_UL_list(UIList):
    """Scrollable UIList for bone transform presets"""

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
        assert isinstance(item, PresetListItem)
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            row.label(text=item.name, icon="MOD_DISPLACE" if item.name.endswith("_diff") else "PRESET")
        elif self.layout_type == "GRID":
            layout.alignment = "CENTER"
            layout.label(text="", icon="PRESET")


def draw_ui(layout: UILayout, context: Context) -> None:
    props = nyarc_props(context)
    if props.bone_armature_object is None:
        layout.label(text="Select an armature in Quick Access above.", icon="INFO")
    else:
        layout.separator()
        draw_pose_controls_ui(layout, context, props)
        layout.separator()
        draw_presets_ui(layout, context, props)
        layout.separator()
    # Armature Diff Export works with any two armatures, so it shows without a picked armature.
    layout.separator()
    draw_diff_export_ui(layout, props)
    layout.separator()
    draw_usage_info(layout)


def draw_pose_controls_ui(layout: UILayout, context: Context, props: BoneProps) -> None:
    armature = props.bone_armature_object
    if armature is None:
        return
    box = layout.box()
    title = "Pose Mode Controls (Active)" if props.bone_editing_active else "Pose Mode Controls"
    box.label(text=title, icon="POSE_HLT")
    main = box.row()
    main.scale_y = 1.3
    if props.bone_editing_active and context.mode == "POSE":
        main.operator("armature.toggle_pose_mode", text="Stop Pose Mode", icon="PAUSE")
        row = box.row()
        row.scale_y = 1.2
        row.operator("armature.reset_and_stop_pose_mode", text="Reset & Stop Pose Mode", icon="LOOP_BACK")
        row = box.row()
        row.scale_y = 1.2
        row.operator("armature.apply_as_rest_pose", text="Apply as Rest Pose", icon="ARMATURE_DATA")
        draw_pose_history_ui(box, props)
    else:
        main.operator("armature.toggle_pose_mode", text="Start Pose Mode", icon="PLAY")
    _draw_inherit_scale(box.box(), armature)


def _draw_inherit_scale(box: UILayout, armature: Object) -> None:
    box.row().label(text="Inherit Scale", icon="BONE_DATA")
    # Bones are counted at draw time, so the warning follows every inherit scale change.
    if has_mixed_inherit_scale(armature):
        warning = box.row()
        warning.alert = True
        warning.label(text="⚠ Warning: Mixed inherit scale detected", icon="ERROR")
    row = box.row()
    row.scale_y = 1.1
    row.operator("armature.set_inherit_scale_all_none", text="Set All → None", icon="BONE_DATA")
    row.operator("armature.set_inherit_scale_all_full", text="Set All → Full", icon="BONE_DATA")
    box.row().label(text="Selected Bones", icon="RESTRICT_SELECT_OFF")
    row = box.row()
    row.scale_y = 1.0
    row.operator("armature.set_inherit_scale_selected_none", text="Selected → None", icon="BONE_DATA")
    row.operator("armature.set_inherit_scale_selected_full", text="Selected → Full", icon="BONE_DATA")


def draw_pose_history_ui(parent_box: UILayout, props: BoneProps) -> None:
    """Pose History part of the pose controls. It shows only while pose editing is on."""
    armature = props.bone_armature_object
    if armature is None:
        return
    box = parent_box.box()
    header = box.row()
    show = props.pose_history_show_ui
    arrow = "TRIA_DOWN" if show else "TRIA_RIGHT"
    header.prop(props, "pose_history_show_ui", text="Pose History", icon=arrow)
    enable = header.row()
    enable.alignment = "RIGHT"
    on_icon = "CHECKBOX_HLT" if props.pose_history_enabled else "CHECKBOX_DEHLT"
    enable.prop(props, "pose_history_enabled", text="", icon=on_icon)
    enable.operator("armature.pose_history_education_popup", text="", icon="INFO")
    if not show:
        return
    if not props.pose_history_enabled:
        _draw_history_off(box)
        return
    entries = get_pose_history_list(armature)
    if not entries:
        _draw_no_history(box, armature)
        return
    count = box.row()
    count.scale_y = 0.8
    count.label(text=f"Found {len(entries)} history entries:", icon="INFO")
    # Newest first. Entry 1 is the original pose, so it is at the bottom.
    for entry in reversed(entries):
        _draw_history_entry(box, *entry)
    box.separator()
    manage = box.row()
    manage.alert = True
    manage.scale_y = 1.1
    manage.operator("armature.disable_and_delete_pose_history", text="🗑️ Disable & Delete All", icon="CANCEL")


def _draw_history_off(box: UILayout) -> None:
    row = box.row()
    row.alert = True
    row.alignment = "CENTER"
    row.label(text="Pose History Disabled", icon="CANCEL")
    tips = ("Enable checkbox above to start saving pose history", "Click [i] button for more information")
    for text in tips:
        row = box.row()
        row.scale_y = 0.8
        row.alignment = "CENTER"
        row.label(text=text)


def _draw_no_history(box: UILayout, armature: Object) -> None:
    if has_shape_key_pose_history(armature):
        row = box.row()
        row.alert = True
        row.label(text="Pose history detected, refreshing...", icon="FILE_REFRESH")
        row = box.row()
        row.scale_y = 0.8
        row.label(text="Try switching modes or wait a moment for UI update")
        row = box.row()
        row.scale_y = 1.1
        row.operator("armature.refresh_pose_history_ui", text="Refresh UI", icon="FILE_REFRESH")
        return
    row = box.row()
    row.alignment = "CENTER"
    row.label(text="Ready to save pose history!", icon="CHECKMARK")
    row = box.row()
    row.scale_y = 0.8
    row.alignment = "CENTER"
    row.label(text="History auto-saves when you 'Apply as Rest Pose'")


def _time_text(timestamp: str) -> str:
    try:
        return datetime.fromisoformat(timestamp).strftime("%m/%d %H:%M")
    except ValueError:
        return timestamp[:16].replace("T", " ")


def _draw_history_entry(box: UILayout, entry_id: str, name: str, timestamp: str, entry_type: str) -> None:
    original = entry_id == "1"
    long_name = len(name) > _BUTTON_NAME_CHARS
    short = name[:_BUTTON_NAME_CHARS] + "..." if long_name else name
    row = box.row()
    button = "Load Original Pose" if original else f"Load ({short})"
    revert = row.operator("armature.revert_pose_history", text=button)
    set_op_props(revert, entry_id=entry_id)
    rename = row.operator("armature.rename_pose_history", text="", icon="GREASEPENCIL", emboss=True)
    set_op_props(rename, entry_id=entry_id, current_name=name)
    # The menu has one item for each export direction.
    export = row.operator_menu_enum(
        "armature.export_pose_history_to_preset", "direction", text="", icon="EXPORT"
    )
    set_op_props(export, entry_id=entry_id)
    if original:
        row.label(text="Original Pose", icon="HOME")
        return
    icon = "LOOP_BACK" if entry_type == "before_apply_rest" else "RECOVER_LAST"
    row.label(text=_time_text(timestamp), icon=icon)
    if long_name:
        full = box.row()
        full.scale_y = 0.8
        full.label(text=f"   Full name: {name}", icon="BLANK1")


def _is_diff_file(name: str) -> bool:
    """True when the preset file is a diff export. A missing or broken file counts as a plain preset."""
    if not os.path.isfile(preset_path(name)):
        return False
    try:
        return is_diff_preset(load_preset_from_file(name))
    except (OSError, ValueError, TypeError):
        return False


def _draw_selected_preset(box: UILayout, props: BoneProps, name: str) -> None:
    # One file read per draw serves the Load button and the options box.
    diff = _is_diff_file(name)
    as_rest = props.apply_precision_correction and diff
    actions = box.row(align=True)
    actions.scale_y = 1.2
    load = actions.operator(
        "armature.load_bone_transforms",
        text="Apply Pose" if as_rest else "Load",
        icon="ARMATURE_DATA" if as_rest else "IMPORT",
    )
    set_op_props(load, preset_name=name)
    set_op_props(actions.operator("armature.rename_preset", text="", icon="GREASEPENCIL"), old_name=name)
    set_op_props(actions.operator("armature.delete_bone_transforms", text="", icon="X"), preset_name=name)
    # Apply as Rest Pose after Load acts only on diff presets.
    if diff:
        box.separator()
        options = box.box()
        options.label(text="Diff Preset Options:", icon="MODIFIER_DATA")
        options.row().prop(props, "apply_precision_correction")


def draw_presets_ui(layout: UILayout, context: Context, props: BoneProps) -> None:
    box = layout.box()
    header = box.row()
    show = props.bone_presets_show_ui
    header.prop(props, "bone_presets_show_ui", icon="TRIA_DOWN" if show else "TRIA_RIGHT", icon_only=True)
    header.label(text="Transform Presets", icon="PRESET")
    if not show:
        return
    box.label(text="Preset Name:")
    box.prop(props, "bone_preset_name", text="")
    save = box.row()
    save.scale_y = 1.2
    save.operator("armature.save_bone_transforms", text="Save Current Pose as Preset", icon="EXPORT")
    box.separator()
    _draw_preset_list(box, props)
    box.separator()
    folder = box.row()
    folder.scale_y = 0.9
    folder.operator("wm.open_presets_folder", text="Open Presets Folder", icon="FILE_FOLDER")
    box.separator()
    draw_merge_ui(box, context)
    tips = box.box()
    tips.scale_y = 0.8
    tips.label(text="Tips:", icon="INFO")
    for text in _PRESET_TIPS:
        tips.label(text=text)


def _draw_preset_list(box: UILayout, props: BoneProps) -> None:
    presets = props.bone_preset_list
    list_header = box.row()
    list_header.label(text=f"Available Presets ({len(presets)} total):")
    list_header.operator("armature.refresh_preset_list", text="", icon="FILE_REFRESH")
    if not presets:
        box.label(text="No presets found - save one first!", icon="INFO")
    else:
        box.template_list(
            "PRESET_UL_list", "", props, "bone_preset_list", props, "bone_preset_active_index",
            rows=8, maxrows=12, type="DEFAULT",
        )
        if 0 <= props.bone_preset_active_index < len(presets):
            _draw_selected_preset(box, props, presets[props.bone_preset_active_index].name)


def draw_diff_export_ui(layout: UILayout, props: BoneProps) -> None:
    box = layout.box()
    header = box.row()
    show = props.bone_diff_show_ui
    header.prop(props, "bone_diff_show_ui", icon="TRIA_DOWN" if show else "TRIA_RIGHT", icon_only=True)
    header.label(text="Armature Diff Export", icon="MODIFIER_DATA")
    if not show:
        return
    box.label(text="Compare two armatures and export differences:")
    for title, lines in _DIFF_WARNINGS:
        _draw_warning(box.box(), title, lines)
    box.separator()
    for text, prop in (
        ("Original/Base Armature:", "bone_diff_original_armature"),
        ("Modified Armature:", "bone_diff_modified_armature"),
        ("Diff Preset Name:", "bone_diff_preset_name"),
    ):
        box.label(text=text)
        box.prop(props, prop, text="")
    box.separator()
    ready = bool(props.bone_diff_original_armature and props.bone_diff_modified_armature
                 and props.bone_diff_preset_name.strip())
    export = box.row()
    export.scale_y = 1.3
    if not ready:
        export.enabled = False
    export.operator("armature.export_armature_diff", text="Export Transform Differences", icon="EXPORT")
    info = box.row()
    info.scale_y = 0.8
    if ready:
        info.label(text="Ready to export differences as preset", icon="FILE_TICK")
    else:
        info.label(text="Select both armatures and enter preset name", icon="INFO")


def _draw_warning(box: UILayout, title: str, lines: tuple[tuple[str, Icon | None], ...]) -> None:
    box.alert = True
    box.row().label(text=title, icon="ERROR")
    for text, icon in lines:
        row = box.row()
        row.scale_y = 0.8
        if icon is None:
            row.label(text=text)
        else:
            row.label(text=text, icon=icon)


def draw_usage_info(layout: UILayout) -> None:
    box = layout.box()
    box.label(text="Quick Start Guide", icon="INFO")
    col = box.column(align=True)
    col.scale_y = 0.9
    for i, lines in enumerate(_GUIDE):
        if i:
            col.separator()
        for text in lines:
            col.label(text=text)
