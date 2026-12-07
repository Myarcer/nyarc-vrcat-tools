# Preset buttons: save, load, rename and delete presets, plus the preset list and folder operators.

import os
from typing import TYPE_CHECKING, ClassVar, Literal, NamedTuple

import bpy
from bpy.types import Context, Event, Object, Operator

from ..common import OpResult, nyarc_props, scene_of
from .bone_names import check_bone_compatibility, get_compatibility_warning_message
from .flatten import flatten_bone_transforms_for_save, posed_bone_names
from .preset_load import load_preset
from .preset_store import (
    Preset,
    get_available_presets,
    get_presets_directory,
    load_preset_from_file,
    preset_path,
    save_preset_to_file,
    sync_preset_list,
)
from .props import armature_op
from .unit_scale import SOURCE_WORLD_SCALE_KEY, armature_world_scale


class _Saved(NamedTuple):
    preset: dict[str, object]
    bones: int
    # Bones without an own change that move with a changed parent.
    inherited: int


def _saved_preset(context: Context, armature: Object | None, name: str) -> _Saved | str:
    """Preset content to save, or the reason to refuse."""
    checks = (
        (armature is None, "Please select an armature first"),
        (not name, "Please enter a preset name"),
        # The user should see the pose that the preset saves.
        (
            context.mode != "POSE",
            "Please enter pose mode first to save transforms. Use 'Start Pose Mode' button.",
        ),
        (context.object != armature, "Selected armature must be active in pose mode to save transforms"),
    )
    refusal = next((text for failed, text in checks if failed), None)
    if refusal is not None:
        return refusal
    assert armature is not None
    changed = posed_bone_names(armature)
    # The flattened transforms also hold the descendants that move with a changed bone.
    bones = flatten_bone_transforms_for_save(armature, changed) if changed else {}
    if not bones:
        nothing = "No bone transforms to save - no statistical changes found"
        return "Flattening module failed to capture transforms" if changed else nothing
    preset: dict[str, object] = {
        "name": name,
        "source_armature": armature.name,
        "bone_count": len(bones),
        "bones": bones,
        "flattened": True,
        "created_date": scene_of(context).frame_current,
        # The loader reads this to convert locations to the units of the target armature.
        SOURCE_WORLD_SCALE_KEY: armature_world_scale(armature)[0],
    }
    return _Saved(preset, len(bones), len(set(bones) - changed))


class ARMATURE_OT_save_bone_transforms(Operator):
    """Save current bone transforms as a preset"""

    bl_idname = "armature.save_bone_transforms"
    bl_label = "Save Bone Transforms"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        name = props.bone_preset_name.strip()
        saved = _saved_preset(context, props.bone_armature_object, name)
        if isinstance(saved, str):
            self.report({"ERROR"}, saved)
            return {"CANCELLED"}
        try:
            save_preset_to_file(name, saved.preset)
        except OSError as e:
            self.report({"ERROR"}, f"Failed to save bone transforms: {e}")
            return {"CANCELLED"}
        own = saved.bones - saved.inherited
        totals = f"{saved.bones} bones total ({own} statistical + {saved.inherited} inherited)"
        self.report({"INFO"}, f"Saved preset '{name}': {totals}")
        sync_preset_list(props)
        return {"FINISHED"}


class _PresetOperator(Operator):
    if TYPE_CHECKING:
        preset_name: str
    else:
        preset_name: bpy.props.StringProperty(name="Preset Name")

    def _target(self, context: Context, failure: str) -> tuple[Object, Preset] | None:
        """Armature and preset file to load, or None after an error report."""
        armature = nyarc_props(context).bone_armature_object
        if armature is None or not self.preset_name:
            missing = "Please select an armature first" if armature is None else "No preset specified"
            self.report({"ERROR"}, missing)
            return None
        try:
            preset = load_preset_from_file(self.preset_name)
        except FileNotFoundError as e:
            error = str(e)
        except (OSError, ValueError, TypeError) as e:
            error = f"{failure}: {e}"
        else:
            if "bones" in preset:
                return armature, preset
            error = f"Preset '{self.preset_name}' is malformed (missing 'bones')"
        self.report({"ERROR"}, error)
        return None


class ARMATURE_OT_load_bone_transforms(_PresetOperator):
    """Load bone transforms from a preset"""

    bl_idname = "armature.load_bone_transforms"
    bl_label = "Load Bone Transforms"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context: Context) -> OpResult:
        target = self._target(context, "Failed to check compatibility")
        if target is None:
            return {"CANCELLED"}
        armature, preset = target
        pose = armature.pose
        assert pose is not None
        bones = list(preset.get("bones", {}))
        score, missing, _ = check_bone_compatibility([b.name for b in pose.bones], bones)
        warning = get_compatibility_warning_message(score, missing, armature.name, self.preset_name)
        if warning:
            # The dialog loads the preset when the user confirms it.
            dialog = armature_op("compatibility_warning")
            dialog("INVOKE_DEFAULT", message=warning, preset_name=self.preset_name)
            return {"FINISHED"}
        return load_preset(context, armature, preset, self)


class ARMATURE_OT_load_bone_transforms_confirmed(_PresetOperator):
    """Load bone transforms from a preset after compatibility warning"""

    bl_idname = "armature.load_bone_transforms_confirmed"
    bl_label = "Load Bone Transforms (Confirmed)"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    def execute(self, context: Context) -> OpResult:
        target = self._target(context, "Failed to load bone transforms")
        if target is None:
            return {"CANCELLED"}
        return load_preset(context, *target, self)


class ARMATURE_OT_compatibility_warning(Operator):
    """Warning about bone naming compatibility"""

    bl_idname = "armature.compatibility_warning"
    bl_label = "Bone Compatibility Warning"
    bl_options = {"REGISTER", "INTERNAL"}

    if TYPE_CHECKING:
        message: str
        preset_name: str
    else:
        message: bpy.props.StringProperty(name="Warning Message")
        preset_name: bpy.props.StringProperty(name="Preset Name")

    def execute(self, context: Context) -> OpResult:
        armature_op("load_bone_transforms_confirmed")(preset_name=self.preset_name)
        return {"FINISHED"}

    def invoke(self, context: Context, event: Event) -> OpResult:
        window_manager = context.window_manager
        assert window_manager is not None
        return window_manager.invoke_props_dialog(self, width=400)

    def draw(self, context: Context) -> None:
        layout = self.layout
        assert layout is not None
        layout.label(text="⚠️ Bone Naming Compatibility Warning", icon="ERROR")
        layout.separator()
        for line in self.message.split(". "):
            if line.strip():
                layout.label(text=line.strip() + ("." if not line.endswith(".") else ""))
        layout.separator()
        layout.label(text="Continue anyway?", icon="QUESTION")
        layout.label(text="(Some transforms may not apply correctly)")


class ARMATURE_OT_delete_bone_transforms(_PresetOperator):
    """Delete a bone transform preset"""

    bl_idname = "armature.delete_bone_transforms"
    bl_label = "Delete Preset"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context: Context) -> OpResult:
        name = self.preset_name
        path = preset_path(name)
        if not name or not os.path.exists(path):
            self.report({"ERROR"}, f"Preset '{name}' not found" if name else "No preset specified")
            return {"CANCELLED"}
        try:
            os.remove(path)
        except OSError as e:
            self.report({"ERROR"}, f"Failed to delete preset: {e}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Deleted preset '{self.preset_name}'")
        sync_preset_list(nyarc_props(context))
        return {"FINISHED"}

    def invoke(self, context: Context, event: Event) -> OpResult:
        window_manager = context.window_manager
        assert window_manager is not None
        return window_manager.invoke_confirm(self, event)

    def draw(self, context: Context) -> None:
        layout = self.layout
        assert layout is not None
        layout.label(text=f"Delete preset '{self.preset_name}'?")
        layout.label(text="This action cannot be undone.")


class ARMATURE_OT_list_presets(Operator):
    """Refresh the list of available presets"""

    bl_idname = "armature.list_presets"
    bl_label = "Refresh Presets"
    bl_options = {"REGISTER"}

    def execute(self, context: Context) -> OpResult:
        # Kept for old scripts and keymaps. The folder watch fills the list.
        self.report({"INFO"}, "Preset list refreshed")
        return {"FINISHED"}


class ARMATURE_OT_refresh_preset_list(Operator):
    """Reload preset list from disk"""

    bl_idname = "armature.refresh_preset_list"
    bl_label = "Refresh Presets"
    bl_options = {"REGISTER"}

    def execute(self, context: Context) -> OpResult:
        sync_preset_list(nyarc_props(context))
        return {"FINISHED"}


class ARMATURE_OT_rename_preset(Operator):
    """Rename this preset"""

    bl_idname = "armature.rename_preset"
    bl_label = "Rename Preset"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    if TYPE_CHECKING:
        old_name: str
        new_name: str
    else:
        old_name: bpy.props.StringProperty(options={"HIDDEN"})
        new_name: bpy.props.StringProperty(name="New Name")

    def invoke(self, context: Context, event: Event) -> OpResult:
        self.new_name = self.old_name
        window_manager = context.window_manager
        assert window_manager is not None
        return window_manager.invoke_props_dialog(self, width=280)

    def draw(self, context: Context) -> None:
        assert self.layout is not None
        self.layout.prop(self, "new_name")

    def execute(self, context: Context) -> OpResult:
        new = self.new_name.strip()
        if new and new == self.old_name:
            return {"FINISHED"}
        stem = new.removesuffix(".json")
        src, dst = preset_path(self.old_name), preset_path(stem)
        checks = (
            (not new, "Name cannot be empty"),
            (not os.path.exists(src), f"Preset file not found: {self.old_name}.json"),
            (os.path.exists(dst), f"A preset named '{stem}' already exists"),
        )
        refusal = next((text for failed, text in checks if failed), None)
        try:
            if refusal is None:
                os.rename(src, dst)
        except OSError as e:
            refusal = f"Rename failed: {e}"
        if refusal is not None:
            self.report({"ERROR"}, refusal)
            return {"CANCELLED"}
        props = nyarc_props(context)
        sync_preset_list(props)
        # The selection stays on the renamed preset.
        names = [item.name for item in props.bone_preset_list]
        if stem in names:
            props.bone_preset_active_index = names.index(stem)
        self.report({"INFO"}, f"Renamed '{self.old_name}' → '{stem}'")
        return {"FINISHED"}


Scroll = Literal["UP", "DOWN", "TOP", "BOTTOM"]


class _ScrollOperator(Operator):
    # Scroll by whole pages of bone_presets_items_per_page. No button calls these since the list scrolls.
    bl_options = {"REGISTER", "UNDO"}

    if TYPE_CHECKING:
        step: ClassVar[Scroll]

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        count = len(get_available_presets())
        page = props.bone_presets_items_per_page
        last = max(0, (count - 1) // page * page)
        offset = min(props.bone_presets_scroll_offset, last)
        match self.step:
            case "TOP":
                props.bone_presets_scroll_offset = 0
            case "UP":
                props.bone_presets_scroll_offset = max(0, offset - page)
            case "DOWN":
                props.bone_presets_scroll_offset = min(last, offset + page)
            case "BOTTOM":
                if count:
                    props.bone_presets_scroll_offset = last
        # Down and Bottom stop on an empty folder.
        return {"FINISHED"} if count or self.step in ("TOP", "UP") else {"CANCELLED"}


class ARMATURE_OT_preset_scroll_up(_ScrollOperator):
    """Scroll up in preset list"""

    bl_idname = "armature.preset_scroll_up"
    bl_label = "Scroll Up"
    step = "UP"


class ARMATURE_OT_preset_scroll_down(_ScrollOperator):
    """Scroll down in preset list"""

    bl_idname = "armature.preset_scroll_down"
    bl_label = "Scroll Down"
    step = "DOWN"


class ARMATURE_OT_preset_scroll_to_top(_ScrollOperator):
    """Jump to the beginning of preset list"""

    bl_idname = "armature.preset_scroll_to_top"
    bl_label = "Go to Top"
    step = "TOP"


class ARMATURE_OT_preset_scroll_to_bottom(_ScrollOperator):
    """Jump to the end of preset list"""

    bl_idname = "armature.preset_scroll_to_bottom"
    bl_label = "Go to Bottom"
    step = "BOTTOM"


class WM_OT_open_presets_folder(Operator):
    """Open the presets folder in your system's file explorer"""

    bl_idname = "wm.open_presets_folder"
    bl_label = "Open Presets Folder"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context: Context) -> OpResult:
        folder = get_presets_directory()
        try:
            bpy.ops.wm.path_open(filepath=folder)
        except RuntimeError:
            self.report({"ERROR"}, f"Failed to open folder. Path: {folder}")
            return {"FINISHED"}
        self.report({"INFO"}, f"Opened: {folder}")
        return {"FINISHED"}


CLASSES = (
    ARMATURE_OT_save_bone_transforms,
    ARMATURE_OT_load_bone_transforms,
    ARMATURE_OT_load_bone_transforms_confirmed,
    ARMATURE_OT_compatibility_warning,
    ARMATURE_OT_delete_bone_transforms,
    ARMATURE_OT_list_presets,
    ARMATURE_OT_refresh_preset_list,
    ARMATURE_OT_rename_preset,
    ARMATURE_OT_preset_scroll_up,
    ARMATURE_OT_preset_scroll_down,
    ARMATURE_OT_preset_scroll_to_top,
    ARMATURE_OT_preset_scroll_to_bottom,
    WM_OT_open_presets_folder,
)
