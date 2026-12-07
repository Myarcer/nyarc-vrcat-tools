# Bone tools: Pose Mode Bone Editor, presets, Apply as Rest Pose, pose history, inherit scale, diff export.

from bpy.types import Context, UILayout

from ..common import register_classes, unregister_classes
from . import apply_rest, armature_diff, inherit_scale, pose_history, pose_mode, preset_merge, preset_ops, ui
from .preset_store import start_preset_watch, stop_preset_watch

_CLASSES = (
    *pose_mode.CLASSES,
    *preset_ops.CLASSES,
    *apply_rest.CLASSES,
    *inherit_scale.CLASSES,
    *pose_history.CLASSES,
    armature_diff.ARMATURE_OT_export_armature_diff,
    ui.PRESET_UL_list,
    *preset_merge.CLASSES,
)


def register() -> None:
    register_classes(_CLASSES)
    # The merge properties point to a class above, so they come after it.
    preset_merge.register_scene_props()
    start_preset_watch()


def unregister() -> None:
    stop_preset_watch()
    preset_merge.unregister_scene_props()
    unregister_classes(_CLASSES)


def draw_ui(layout: UILayout, context: Context) -> None:
    ui.draw_ui(layout, context)
