# Merge Presets: one preset that equals loading each source preset in order, with Apply as Rest after each.
# Apply as Rest puts the bone scale into the bone length and resets the pose scale to 1.
# So the next location is not scaled by the earlier scales, and a 4x4 matrix product would be wrong.
# Per bone, rotations chain, scales multiply per axis, and each location turns by the rotations before it.

import os
from typing import TYPE_CHECKING, ClassVar, Literal, Protocol, cast

import bpy
from bpy.types import Context, Event, Operator, PropertyGroup, Scene, UILayout
from mathutils import Quaternion, Vector

from ..common import Items, OpResult, nyarc_props, scene_of, set_op_props
from .preset_store import (
    Preset,
    PresetBone,
    load_preset_from_file,
    preset_path,
    save_preset_to_file,
    sync_preset_list,
)
from .props import armature_op
from .unit_scale import SOURCE_WORLD_SCALE_KEY, unit_factor

_Step = tuple[Vector, Quaternion, Vector]


class PresetMergeItem(PropertyGroup):
    """One entry in the ordered merge list."""

    if TYPE_CHECKING:
        name: str
    else:
        name: bpy.props.StringProperty(name="Preset Name")


class _MergeScene(Protocol):
    nyarc_preset_merge_list: Items[PresetMergeItem]
    nyarc_preset_merge_active_index: int
    nyarc_preset_merge_output_name: str
    nyarc_preset_merge_show_ui: bool


def _merge_scene(context: Context) -> _MergeScene:
    # register_scene_props adds these properties to Scene, so the stubs do not know them.
    return cast("_MergeScene", scene_of(context))


def _step(bone: PresetBone, factor: float) -> _Step:
    location = Vector(bone.get("location", (0.0, 0.0, 0.0))) * factor
    rotation = Quaternion(bone.get("rotation_quaternion", (1.0, 0.0, 0.0, 0.0)))
    return location, rotation, Vector(bone.get("scale", (1.0, 1.0, 1.0)))


def _compose(steps: list[_Step]) -> _Step:
    location, scale = Vector((0.0, 0.0, 0.0)), Vector((1.0, 1.0, 1.0))
    rotation = Quaternion((1.0, 0.0, 0.0, 0.0))
    for step_location, step_rotation, step_scale in steps:
        location = location + rotation @ step_location
        rotation = rotation @ step_rotation
        scale = Vector((scale.x * step_scale.x, scale.y * step_scale.y, scale.z * step_scale.z))
    return location, rotation, scale


def _entry(template: PresetBone, steps: list[_Step]) -> PresetBone:
    # Other keys such as inherit_scale come from the last source that has the bone.
    location, rotation, scale = _compose(steps)
    rotation = rotation.normalized()
    entry = template.copy()
    entry["location"] = [location.x, location.y, location.z]
    entry["rotation_quaternion"] = [rotation.w, rotation.x, rotation.y, rotation.z]
    entry["scale"] = [scale.x, scale.y, scale.z]
    return entry


def _reference_scale(sources: list[tuple[str, Preset]]) -> float | None:
    # Sources from a cm rig and a metre rig must share one unit before their locations add up.
    # The first source with a known scale sets the unit of the merged preset.
    return next((s for _, p in sources if (s := p.get("source_world_scale")) is not None), None)


def _merged(sources: list[tuple[str, Preset]], out_name: str, reference: float | None) -> dict[str, object]:
    steps: dict[str, list[_Step]] = {}
    templates: dict[str, PresetBone] = {}
    for _, preset in sources:
        scale = preset.get("source_world_scale")
        factor = 1.0 if scale is None or reference is None else unit_factor(float(scale), float(reference))
        # A bone that a source leaves out gets the identity step of that source.
        for name, bone in (preset.get("bones") or {}).items():
            steps.setdefault(name, []).append(_step(bone, factor))
            templates[name] = bone
    bones = {name: _entry(templates[name], bone_steps) for name, bone_steps in steps.items()}
    names = [name for name, _ in sources]
    merged: dict[str, object] = {
        "name": out_name,
        "source_armature": "merged:" + " + ".join(names),
        "bone_count": len(bones),
        "bones": bones,
        "flattened": True,
        "merged_from": names,
        "description": (
            "Merged preset (sequential composition). Loading this once and applying as rest is equivalent"
            " to loading the source presets in order, applying as rest between each."
        ),
    }
    if reference is not None:
        merged[SOURCE_WORLD_SCALE_KEY] = reference
    return merged


class _Refused(Exception):
    """The merge stops with this error report before it writes a file."""


def _source(name: str) -> Preset:
    try:
        preset = load_preset_from_file(name)
    except (OSError, ValueError, TypeError) as e:
        raise _Refused(f"Failed to load preset '{name}': {e}") from e
    if "bones" not in preset:
        raise _Refused(f"Preset '{name}' is malformed (missing 'bones')")
    # Diff and precision presets depend on the rest pose between two loads, which a merged preset cannot hold.
    bones = (preset.get("bones") or {}).values()
    if preset.get("diff_export") or any("precision_data" in bone for bone in bones):
        raise _Refused(
            f"Preset '{name}' uses diff_export/precision_data. Merging precision presets is not supported"
            " because precision corrections depend on rest-pose state between applies."
        )
    return preset


def _is_unflattened(name: str) -> bool:
    try:
        return not load_preset_from_file(name).get("flattened", False)
    except (OSError, ValueError, TypeError):
        # The merge reports a missing or broken file when it runs.
        return False


class ARMATURE_OT_preset_merge_add(Operator):
    """Add a preset to the merge list (presets are composed in order, emulating sequential apply-as-rest)"""

    bl_idname = "armature.preset_merge_add"
    bl_label = "Add Preset to Merge"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    if TYPE_CHECKING:
        selected_index: int
    else:
        # Index into nyarc_tools_props.bone_preset_list.
        selected_index: bpy.props.IntProperty(default=0, min=0)

    def invoke(self, context: Context, event: Event) -> OpResult:
        props = nyarc_props(context)
        sync_preset_list(props)
        if self.selected_index >= len(props.bone_preset_list):
            self.selected_index = max(0, len(props.bone_preset_list) - 1)
        window_manager = context.window_manager
        assert window_manager is not None
        return window_manager.invoke_props_dialog(self, width=320)

    def draw(self, context: Context) -> None:
        layout = self.layout
        assert layout is not None
        props = nyarc_props(context)
        if not props.bone_preset_list:
            layout.label(text="No presets found — save one first", icon="INFO")
            return
        layout.label(text="Pick a preset to append:")
        layout.template_list(
            "PRESET_UL_list", "merge_picker", props, "bone_preset_list", self, "selected_index",
            rows=6, maxrows=10, type="DEFAULT",
        )
        layout.label(text="Order = sequential apply-as-rest order.", icon="INFO")

    def execute(self, context: Context) -> OpResult:
        presets = nyarc_props(context).bone_preset_list
        if not presets or self.selected_index >= len(presets):
            self.report({"WARNING"}, "No presets available" if not presets else "No preset selected")
            return {"CANCELLED"}
        _merge_scene(context).nyarc_preset_merge_list.add().name = presets[self.selected_index].name
        # The dialog opens again, so the user can add the next preset at once.
        armature_op("preset_merge_add")("INVOKE_DEFAULT")
        return {"FINISHED"}


class ARMATURE_OT_preset_merge_remove(Operator):
    """Remove the entry at the given index from the merge list"""

    bl_idname = "armature.preset_merge_remove"
    bl_label = "Remove from Merge"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    if TYPE_CHECKING:
        index: int
    else:
        index: bpy.props.IntProperty(default=-1)

    def execute(self, context: Context) -> OpResult:
        scene = _merge_scene(context)
        entries = scene.nyarc_preset_merge_list
        if not 0 <= self.index < len(entries):
            return {"CANCELLED"}
        entries.remove(self.index)
        if scene.nyarc_preset_merge_active_index >= len(entries):
            scene.nyarc_preset_merge_active_index = max(0, len(entries) - 1)
        return {"FINISHED"}


class ARMATURE_OT_preset_merge_move(Operator):
    """Reorder an entry in the merge list"""

    bl_idname = "armature.preset_merge_move"
    bl_label = "Move Merge Entry"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    if TYPE_CHECKING:
        index: int
        direction: Literal["UP", "DOWN"]
    else:
        index: bpy.props.IntProperty(default=-1)
        direction: bpy.props.EnumProperty(items=[("UP", "Up", ""), ("DOWN", "Down", "")], default="UP")

    def execute(self, context: Context) -> OpResult:
        entries = _merge_scene(context).nyarc_preset_merge_list
        target = self.index - 1 if self.direction == "UP" else self.index + 1
        if not (0 <= self.index < len(entries) and 0 <= target < len(entries)):
            return {"CANCELLED"}
        entries.move(self.index, target)
        return {"FINISHED"}


class ARMATURE_OT_preset_merge_clear(Operator):
    """Clear the merge list"""

    bl_idname = "armature.preset_merge_clear"
    bl_label = "Clear Merge List"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    def execute(self, context: Context) -> OpResult:
        _merge_scene(context).nyarc_preset_merge_list.clear()
        return {"FINISHED"}


class ARMATURE_OT_preset_merge_execute(Operator):
    """Merge the selected presets into a new preset file. Equivalent to applying them in order."""

    bl_idname = "armature.preset_merge_execute"
    bl_label = "Create Merged Preset"
    bl_options = {"REGISTER", "UNDO"}

    if TYPE_CHECKING:
        output_name: str
        overwrite: bool
        confirm_non_flattened: bool
    else:
        output_name: bpy.props.StringProperty(
            name="New Preset Name",
            description="Filename (without .json) for the merged preset",
            default="MergedPreset",
        )
        overwrite: bpy.props.BoolProperty(name="Overwrite if exists", default=False)
        confirm_non_flattened: bpy.props.BoolProperty(
            name="Merge non-flattened sources anyway",
            description=(
                "Some sources are not tagged as flattened. Composition assumes a "
                "flattened (inherit_scale=NONE) context; results may be wrong for "
                "parent-scale-inheriting bones. Tick to proceed at your own risk."
            ),
            default=False,
        )

    # Invoke fills this for the dialog: source presets without the flattened tag.
    _non_flattened_names: ClassVar[list[str]] = []

    def invoke(self, context: Context, event: Event) -> OpResult:
        scene = _merge_scene(context)
        if len(scene.nyarc_preset_merge_list) < 2:
            self.report({"ERROR"}, "Add at least 2 presets to the merge list first")
            return {"CANCELLED"}
        # The name that the user typed in the panel is the default.
        if scene.nyarc_preset_merge_output_name.strip():
            self.output_name = scene.nyarc_preset_merge_output_name.strip()
        self.confirm_non_flattened = False
        names = [item.name for item in scene.nyarc_preset_merge_list]
        type(self)._non_flattened_names = [name for name in names if _is_unflattened(name)]
        window_manager = context.window_manager
        assert window_manager is not None
        return window_manager.invoke_props_dialog(self, width=380)

    def draw(self, context: Context) -> None:
        layout = self.layout
        assert layout is not None
        entries = _merge_scene(context).nyarc_preset_merge_list
        layout.label(text=f"Merging {len(entries)} presets in this order:")
        col = layout.column(align=True)
        for i, item in enumerate(entries):
            col.label(text=f"  {i + 1}. {item.name}")
        layout.separator()
        layout.prop(self, "output_name")
        layout.prop(self, "overwrite")
        non_flat = type(self)._non_flattened_names
        if non_flat:
            warn = layout.box()
            warn.label(text="Non-flattened source(s) detected:", icon="ERROR")
            warn.label(text=", ".join(non_flat))
            warn.label(text="Composition assumes flattened (inherit_scale=NONE).")
            warn.prop(self, "confirm_non_flattened")
        layout.label(text="Per bone: matrices compose in order (M1 · M2 · …).", icon="INFO")

    def _sources(self, names: list[str]) -> tuple[str, list[tuple[str, Preset]]]:
        """Output name and source presets. Raises _Refused before any file changes."""
        if len(names) < 2:
            raise _Refused("Add at least 2 presets to the merge list first")
        out_name = self.output_name.strip()
        if not out_name:
            raise _Refused("Output preset name is required")
        out_name = out_name.removesuffix(".json")
        if os.path.exists(preset_path(out_name)) and not self.overwrite:
            raise _Refused(f"'{out_name}' already exists. Tick 'Overwrite if exists' to replace.")
        sources = [(name, _source(name)) for name in names]
        # The composition is only exact when every bone uses inherit_scale NONE.
        non_flat = [name for name, preset in sources if not preset.get("flattened", False)]
        if non_flat and not self.confirm_non_flattened:
            raise _Refused(
                f"Non-flattened presets: {', '.join(non_flat)}. Tick 'Merge non-flattened sources anyway' to"
                " proceed, or re-save them via the standard apply-as-rest workflow first."
            )
        return out_name, sources

    def execute(self, context: Context) -> OpResult:
        names = [item.name for item in _merge_scene(context).nyarc_preset_merge_list]
        try:
            out_name, sources = self._sources(names)
            reference = _reference_scale(sources)
            merged = _merged(sources, out_name, reference)
            save_preset_to_file(out_name, merged)
        except _Refused as refused:
            self.report({"ERROR"}, str(refused))
            return {"CANCELLED"}
        except OSError as e:
            self.report({"ERROR"}, f"Failed to save merged preset: {e}")
            return {"CANCELLED"}
        sync_preset_list(nyarc_props(context))
        counts = ", ".join(f"{name}({len(preset.get('bones') or {})})" for name, preset in sources)
        self.report({"INFO"}, f"Saved '{out_name}.json' — {merged['bone_count']} bones merged from: {counts}")
        unknown = [name for name, preset in sources if preset.get("source_world_scale") is None]
        if reference is not None and unknown:
            self.report(
                {"WARNING"},
                f"No armature scale in: {', '.join(unknown)}."
                f" Their locations are used as if saved at scale {float(reference):g}.",
            )
        return {"FINISHED"}


def draw_merge_ui(layout: UILayout, context: Context) -> None:
    """Merge Presets part of the Transform Presets section."""
    scene = scene_of(context)
    merge = _merge_scene(context)
    box = layout.box()
    header = box.row()
    show = merge.nyarc_preset_merge_show_ui
    arrow = "TRIA_DOWN" if show else "TRIA_RIGHT"
    header.prop(scene, "nyarc_preset_merge_show_ui", icon=arrow, icon_only=True)
    header.label(text="Merge Presets", icon="AUTOMERGE_ON")
    if not show:
        return
    box.label(text="Combine multiple presets into one (apply order matters):", icon="INFO")
    buttons = box.row(align=True)
    buttons.operator("armature.preset_merge_add", text="Add Preset", icon="ADD")
    buttons.operator("armature.preset_merge_clear", text="Clear", icon="X")
    entries = merge.nyarc_preset_merge_list
    if len(entries) == 0:
        box.label(text="(empty — add presets above)", icon="INFO")
    else:
        _draw_entries(box.box(), entries)
    box.separator()
    _draw_create(box, context, len(entries))


def _draw_create(box: UILayout, context: Context, count: int) -> None:
    name_row = box.row(align=True)
    name_row.label(text="Output name:")
    name_row.prop(scene_of(context), "nyarc_preset_merge_output_name", text="")
    create = box.row()
    create.scale_y = 1.3
    create.enabled = count >= 2
    create.operator("armature.preset_merge_execute", text="Create Merged Preset", icon="AUTOMERGE_ON")
    info = box.box()
    info.scale_y = 0.8
    info.label(text="Emulates sequential apply-as-rest of the source presets in order.", icon="INFO")
    info.label(text="Per bone: local TRS matrices are composed (M1 · M2 · …), then re-decomposed.")
    unsupported = "Non-flattened sources need confirmation. Diff/precision presets are not supported."
    info.label(text=unsupported, icon="ERROR")


def _draw_entries(list_box: UILayout, entries: Items[PresetMergeItem]) -> None:
    list_box.label(text=f"Apply order ({len(entries)} entries):")
    for i, item in enumerate(entries):
        row = list_box.row(align=True)
        row.label(text=f"{i + 1}.", icon="PRESET")
        row.label(text=item.name)
        up = row.operator("armature.preset_merge_move", text="", icon="TRIA_UP")
        set_op_props(up, index=i, direction="UP")
        down = row.operator("armature.preset_merge_move", text="", icon="TRIA_DOWN")
        set_op_props(down, index=i, direction="DOWN")
        set_op_props(row.operator("armature.preset_merge_remove", text="", icon="X"), index=i)


CLASSES = (
    PresetMergeItem,
    ARMATURE_OT_preset_merge_add,
    ARMATURE_OT_preset_merge_remove,
    ARMATURE_OT_preset_merge_move,
    ARMATURE_OT_preset_merge_clear,
    ARMATURE_OT_preset_merge_execute,
)

# The merge state lives on Scene, outside nyarc_tools_props, under these names since its first version.
if TYPE_CHECKING:
    _SCENE_PROPS: dict[str, object]
else:
    _SCENE_PROPS = {
        "nyarc_preset_merge_list": bpy.props.CollectionProperty(type=PresetMergeItem),
        "nyarc_preset_merge_active_index": bpy.props.IntProperty(default=0),
        "nyarc_preset_merge_output_name": bpy.props.StringProperty(
            name="Merged Preset Name",
            description="Filename (without .json) for the merged preset",
            default="MergedPreset",
        ),
        "nyarc_preset_merge_show_ui": bpy.props.BoolProperty(name="Show Merge Presets", default=False),
    }


def register_scene_props() -> None:
    """Add the merge properties to Scene. PresetMergeItem must be registered first."""
    for name, prop in _SCENE_PROPS.items():
        setattr(Scene, name, prop)


def unregister_scene_props() -> None:
    for name in _SCENE_PROPS:
        delattr(Scene, name)
