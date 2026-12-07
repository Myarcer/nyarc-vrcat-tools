# Bone tools: Pose Mode Bone Editor, presets, Apply as Rest Pose, pose history, inherit scale, Armature Diff Export.

from bpy.types import Context, UILayout

from ..common import register_classes, unregister_classes
from . import apply_rest, armature_diff, inherit_scale, pose_history, presets
from .operators import OPERATOR_CLASSES
from .ui.panels import draw_ui as _draw_panels

_CLASSES = (
    *OPERATOR_CLASSES,
    *apply_rest.classes,
    *inherit_scale.CLASSES,
    *pose_history.CLASSES,
    armature_diff.ARMATURE_OT_export_armature_diff,
    *presets.PRESET_UL_CLASSES,
    *presets.SCROLL_CLASSES,
    *presets.MERGE_CLASSES,
)


def register() -> None:
    register_classes(_CLASSES)
    # The merge properties point to a class above, so they come after it.
    presets.register_merge_props()
    presets.start_preset_watch()


def unregister() -> None:
    presets.stop_preset_watch()
    presets.unregister_merge_props()
    unregister_classes(_CLASSES)


def draw_ui(layout: UILayout, context: Context) -> None:
    _draw_panels(layout, context)
