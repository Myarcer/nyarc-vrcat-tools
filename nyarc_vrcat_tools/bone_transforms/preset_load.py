# Preset load: put the pose of a preset on the armature, bone by bone, through the bone name mapper.

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

import bpy
from bpy.types import Context, Object, Operator, PoseBone
from mathutils import Quaternion, Vector

from ..common import OpResult, armature_data, nyarc_props
from .bone_names import map_bone_transforms
from .flatten import prepare_bones_for_flattened_load
from .pose_mode import select_for_pose
from .preset_store import Preset, PresetBone, is_diff_preset
from .props import armature_op
from .unit_scale import preset_location_factor

# The save leaves out transforms that are closer than this to identity, so the load skips them too.
_IDENTITY_TOLERANCE = 0.0001

_Level = Literal["INFO", "WARNING"]


@dataclass(frozen=True)
class Match:
    preset_bone: str
    armature_bone: str
    kind: Literal["exact", "semantic"]


def _near(value: float, values: Iterable[float]) -> bool:
    return all(abs(c - value) < _IDENTITY_TOLERANCE for c in values)


def _set_pose(pose_bone: PoseBone, bone: PresetBone, factor: float) -> bool:
    """Write the preset transform into pose_bone. False for an identity or incomplete transform."""
    if "location" not in bone or "rotation_quaternion" not in bone or "scale" not in bone:
        return False
    location = [c * factor for c in bone["location"]]
    rotation, scale = bone["rotation_quaternion"], bone["scale"]
    # The test reads the file values, before Blender rounds them to 32-bit floats.
    if _near(0.0, [*location, *rotation[1:]]) and _near(1.0, [rotation[0], *scale]):
        return False
    pose_bone.location = Vector(location)
    pose_bone.rotation_quaternion = Quaternion(rotation)
    pose_bone.scale = Vector(scale)
    return True


def _set_inherit_scale(armature: Object, bones: dict[str, PresetBone], matches: list[Match]) -> int:
    """Set the inherit_scale of each matched bone that the preset gives one. Return how many bones got it."""
    # Edit mode holds the bone settings. The load continues in Pose mode.
    bpy.ops.object.mode_set(mode="EDIT")
    edit_bones = armature_data(armature).edit_bones
    count = 0
    for match in matches:
        mode = bones[match.preset_bone].get("inherit_scale")
        if mode is not None and match.armature_bone in edit_bones:
            edit_bones[match.armature_bone].inherit_scale = mode
            count += 1
    bpy.ops.object.mode_set(mode="POSE")
    return count


def _apply_as_rest(op: Operator) -> bool:
    """Make the loaded diff pose the rest pose. Its reports become warnings of the load."""
    try:
        finished = armature_op("apply_as_rest_pose")() == {"FINISHED"}
    except RuntimeError as e:
        op.report({"WARNING"}, f"Diff preset loaded, but Apply as Rest Pose failed: {e}")
        return False
    if finished:
        op.report({"INFO"}, "Applied the diff preset as rest pose")
    else:
        op.report({"WARNING"}, "Diff preset loaded, but Apply as Rest Pose did not finish")
    return finished


def _summary(
    counts: tuple[int, int, int], missing: list[str], name: str, *, as_rest: bool
) -> tuple[_Level, str]:
    """Return (report level, text) for the end of the load."""
    exact, semantic, inherit = counts
    total = exact + semantic
    sums = f"{exact} exact + {semantic} semantic = {total} total"
    if missing:
        not_found = f"{len(missing)} bones not found: {', '.join(missing[:5])}"
        if semantic:
            scale = f", inherit_scale to {inherit} bones" if inherit else ""
            return "WARNING", f"Applied transforms: {sums}{scale}, {not_found}"
        scale = f" and inherit_scale to {inherit} bones" if inherit else ""
        return "WARNING", f"Applied transforms to {total} bones{scale}, {not_found}"
    rest = "Applied as rest pose - mesh deformation finalized."
    if semantic:
        scale = f" and inherit_scale to {inherit} bones" if inherit else ""
        tail = rest if as_rest else "Use 'Apply as Rest Pose' to make permanent."
        return "INFO", f"Successfully applied transforms: {sums}{scale} from preset '{name}'. {tail}"
    what = "transforms and inherit_scale" if inherit else "transforms"
    tail = rest if as_rest else "Use 'Apply as Rest Pose' to make the mesh deformation permanent."
    return "INFO", f"Successfully applied {what} to {total} bones from preset '{name}'. {tail}"


def _matches(armature: Object, bones: dict[str, PresetBone], op: Operator) -> tuple[list[Match], list[str]]:
    pose = armature.pose
    assert pose is not None
    exact, semantic, missing, _ = map_bone_transforms(bones, [b.name for b in pose.bones])
    op.report({"INFO"}, f"Found {len(semantic)} semantic matches - check console for details")
    # Exact matches go first, so a semantic match on the same armature bone wins.
    matches = [Match(p, a, "exact") for p, a in exact.items()]
    matches += [Match(p, a, "semantic") for p, a in semantic.items()]
    return matches, missing


def _start_pose(context: Context, armature: Object, preset: Preset, op: Operator) -> None:
    if context.mode != "POSE" or context.object != armature:
        select_for_pose(context, armature)
    armature_data(armature).pose_position = "POSE"
    nyarc_props(context).bone_editing_active = True
    if not preset.get("flattened", False):
        legacy = "Loading legacy preset - applying flattening context for inheritance consistency"
        op.report({"WARNING"}, legacy)
    # The names are the preset names, not the mapped armature names.
    prepare_bones_for_flattened_load(armature, set(preset.get("bones", {})))


def load_preset(context: Context, armature: Object, preset: Preset, op: Operator) -> OpResult:
    """Put the preset pose on armature in Pose mode. Preset bones and children get inherit_scale NONE."""
    props = nyarc_props(context)
    bones = preset.get("bones", {})
    try:
        _start_pose(context, armature, preset, op)
        factor, unit_message = preset_location_factor(preset, armature)
        if unit_message:
            op.report({"INFO"}, unit_message)
        matches, missing = _matches(armature, bones, op)
        pose = armature.pose
        assert pose is not None
        applied = [m.kind for m in matches
                   if _set_pose(pose.bones[m.armature_bone], bones[m.preset_bone], factor)]
        has_modes = any("inherit_scale" in bone for bone in bones.values())
        inherit = _set_inherit_scale(armature, bones, matches) if has_modes else 0
        view_layer = context.view_layer
        assert view_layer is not None and view_layer.depsgraph is not None
        view_layer.update()
        view_layer.depsgraph.update()
    except RuntimeError as e:
        op.report({"ERROR"}, f"Failed to load bone transforms: {e}")
        return {"CANCELLED"}
    # A diff preset gives the rest pose of the modified rig, so Apply as Rest Pose makes it permanent.
    as_rest = props.apply_precision_correction and is_diff_preset(preset) and _apply_as_rest(op)
    counts = (applied.count("exact"), applied.count("semantic"), inherit)
    level, text = _summary(counts, missing, preset.get("name", "Unknown"), as_rest=as_rest)
    op.report({level}, text)
    return {"FINISHED"}
