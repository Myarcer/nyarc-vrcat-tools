# Armature Diff Export: compare the rest poses of two armatures and save the difference as a preset.
# The preset holds pose transforms, so the normal preset loader moves a third rig the same way.

from dataclasses import dataclass

import bpy
from bpy.types import ArmatureModifier, Context, EditBone, Object, Operator, ViewLayer
from mathutils import Matrix, Vector

from ..common import OpResult, armature_data, nyarc_props, scene_of
from .diff_export.transforms_diff import analyze_bone_xyz_scaling_from_mesh, should_skip_xz_scaling_analysis
from .flatten import BoneTransform, InheritScale
from .preset_store import save_preset_to_file, sync_preset_list
from .unit_scale import SOURCE_WORLD_SCALE_KEY, armature_world_scale

# Relative matrix elements that differ by more than this count as a moved bone.
_MATRIX_TOLERANCE = 0.01
# Values closer than this to 0 or 1 are float noise and get exact values.
_NOISE = 1e-6


@dataclass(frozen=True)
class _RestBone:
    # Rest matrix relative to the parent, as the bone inherits it.
    relative: Matrix
    absolute: Matrix
    parent: str | None
    inherit_scale: InheritScale
    length: float


@dataclass(frozen=True)
class _LengthOnly:
    ratio: float


@dataclass(frozen=True)
class _Moved:
    location: list[float]
    rotation: list[float]
    scale: list[float]


_Change = _LengthOnly | _Moved


def _rest_bone(bone: EditBone) -> _RestBone:
    absolute = bone.matrix.copy()
    relative = absolute
    if bone.parent:
        parent = bone.parent.matrix.copy()
        if bone.inherit_scale == "NONE":
            # The bone ignores the parent scale, so its rest is relative to the unscaled parent.
            location, rotation, _ = parent.decompose()
            parent = Matrix.LocRotScale(location, rotation, (1.0, 1.0, 1.0))
        relative = parent.inverted() @ absolute
    parent_name = bone.parent.name if bone.parent else None
    return _RestBone(relative, absolute, parent_name, bone.inherit_scale, bone.length)


def _read_rest(view_layer: ViewLayer, rig: Object) -> dict[str, _RestBone]:
    """Rest bones of rig. Edit bone matrices can differ from Bone.matrix_local by float noise."""
    bpy.ops.object.select_all(action="DESELECT")
    rig.select_set(state=True)
    view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        return {bone.name: _rest_bone(bone) for bone in armature_data(rig).edit_bones}
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")


def _clean(value: float, exact: float) -> float:
    return exact if abs(value - exact) < _NOISE else value


def _moved(base: _RestBone, target: _RestBone) -> _Moved:
    location, rotation, scale = (base.relative.inverted() @ target.relative).decompose()
    rot = [v if abs(v) > _NOISE else 0.0 for v in (rotation.w, rotation.x, rotation.y, rotation.z)]
    if all(abs(v) < _NOISE for v in rot[1:]):
        rot = [1.0, 0.0, 0.0, 0.0]
    return _Moved(
        location=[v if abs(v) > _NOISE else 0.0 for v in (location.x, location.y, location.z)],
        rotation=rot,
        scale=[_clean(_clean(s, 1.0), 0.0) for s in (scale.x, scale.y, scale.z)],
    )


def _change(base: _RestBone, target: _RestBone) -> _Change | None:
    """How target differs from base: only in length, in its relative matrix, or not at all."""
    worst = max(abs(base.relative[i][j] - target.relative[i][j]) for i in range(4) for j in range(4))
    old, new = base.length, target.length
    if min(old, new) > 0:
        length_changed = max(old, new) / min(old, new) - 1.0 > 0.005
    else:
        length_changed = abs(old - new) > 0.001
    if worst <= _MATRIX_TOLERANCE and not length_changed:
        return None
    if worst < 0.005 and abs(old - new) > 0.001:
        return _LengthOnly(new / old if old > 0 else 1.0)
    return _moved(base, target)


# Refactor step: X/Z scale from mesh vertices stays until its own removal.
_Meshes = tuple[list[Object], list[Object]]


def _xz_scale(name: str, target: _RestBone, meshes: _Meshes | None) -> list[float] | None:
    if meshes is None:
        return None
    tail = (target.absolute @ Vector((0.0, target.length, 0.0, 1.0))).xyz
    x, z, ok = analyze_bone_xyz_scaling_from_mesh(meshes[0], meshes[1], name, target.absolute.translation, tail)
    return [x, z] if ok else None


def _moved_scale(name: str, change: _Moved, base: _RestBone, target: _RestBone, xz: str) -> list[float]:
    scale = list(change.scale)
    if xz == "OFF" or (xz == "MESH" and should_skip_xz_scaling_analysis(name)):
        scale = [1.0, scale[1], 1.0]
    if base.length > 0 and abs(target.length / base.length - 1.0) > 0.005:
        ratio = target.length / base.length
        x, y, z = scale
        # A uniform scale that matches the length change stays. Else Y takes the length ratio.
        if not (abs(x - y) < 0.1 and abs(y - z) < 0.1 and abs(x - z) < 0.1 and abs(y - ratio) < 0.1):
            scale = [x, ratio, z]
    return scale


def _precision_data(name: str, target: _RestBone, rig: dict[str, _RestBone]) -> dict[str, list[float]] | None:
    finger_parent = _FINGER_PARENTS.get(name)
    parent = finger_parent if finger_parent in rig else target.parent
    if target.inherit_scale != "NONE" or parent is None or parent not in rig:
        return None
    if rig[parent].inherit_scale != "FULL" or not any(k in parent.lower() for k in ("hand", "wrist")):
        return None
    head = target.absolute.translation
    tail = (target.absolute @ Vector((0.0, target.length, 0.0, 1.0))).xyz
    return {"target_head_position": [head.x, head.y, head.z], "target_tail_position": [tail.x, tail.y, tail.z]}


_FINGER_PARENTS = {
    f"{finger}_Proximal_{side}": f"{'Left' if side == 'L' else 'Right'} wrist"
    for side in ("L", "R")
    for finger in ("Index", "Middle", "Ring", "Little", "Thumb")
}


def _entry(name: str, base: _RestBone, target: dict[str, _RestBone], out: dict[str, BoneTransform], xz: str, meshes: _Meshes | None) -> BoneTransform | None:
    bone = target[name]
    change = _change(base, bone)
    match change:
        case None:
            return None
        case _LengthOnly(ratio=ratio):
            mesh_xz = _xz_scale(name, bone, meshes) if xz == "MESH" else None
            scale = [mesh_xz[0], ratio, mesh_xz[1]] if mesh_xz else [1.0, ratio, 1.0]
            # A pure length change keeps the inherit_scale of the original rig.
            return {"location": [0.0, 0.0, 0.0], "rotation_quaternion": [1.0, 0.0, 0.0, 0.0], "scale": scale, "inherit_scale": base.inherit_scale}
        case _Moved():
            mesh_xz = _xz_scale(name, bone, meshes) if xz == "MESH" else None
            if mesh_xz:
                change = _Moved(change.location, change.rotation, [mesh_xz[0], change.scale[1], mesh_xz[1]])
            scale = _moved_scale(name, change, base, bone, "ON" if mesh_xz else xz)
            location = change.location
            # A FULL bone under a NONE parent got the parent scale in edit mode, but the pose does not pass it on.
            parent = bone.parent
            if bone.inherit_scale == "FULL" and parent is not None and parent in target and target[parent].inherit_scale == "NONE" and parent in out:
                factors = [1.0 / s if s != 0 else 1.0 for s in out[parent]["scale"]]
                scale = [s * f for s, f in zip(scale, factors, strict=True)]
                if any(abs(f - 1.0) > 0.001 for f in factors):
                    location = [v * f for v, f in zip(location, factors, strict=True)]
            return {"location": location, "rotation_quaternion": change.rotation, "scale": scale, "inherit_scale": bone.inherit_scale}


def _inherited_location(name: str, entry: BoneTransform, out: dict[str, BoneTransform], base: dict[str, _RestBone]) -> bool:
    """True when the location only shows how a scaled parent moved the bone in edit mode. The pose does that itself."""
    parent = base[name].parent
    if parent is None or parent not in out or not any(abs(v) > 0.001 for v in entry["location"]):
        return False
    mode = base[name].inherit_scale
    if mode == "FULL" and any(abs(s - 1.0) > 0.01 for s in out[parent]["scale"]) and not any(abs(s - 1.0) > 0.01 for s in entry["scale"]):
        return True
    ancestor = parent
    while mode != "NONE" and ancestor is not None and ancestor in out:
        if abs(out[ancestor]["scale"][1] - 1.0) > 0.01:
            return True
        ancestor = base[ancestor].parent
    return False


def diff_bones(base: dict[str, _RestBone], target: dict[str, _RestBone], xz: str, meshes: _Meshes | None) -> dict[str, BoneTransform]:
    """Pose transforms that move base rest bones to target rest bones, in target bone order."""
    out: dict[str, BoneTransform] = {}
    for name, bone in target.items():
        if name not in base:
            continue
        entry = _entry(name, base[name], target, out, xz, meshes)
        if entry is None:
            continue
        precision = _precision_data(name, bone, target)
        if precision is not None:
            entry["precision_data"] = precision
        out[name] = entry
    for name, entry in out.items():
        if _inherited_location(name, entry, out, base):
            entry["location"] = [0.0, 0.0, 0.0]
    return out


def _skinned_meshes(rig: Object) -> list[Object]:
    return [obj for obj in bpy.data.objects if obj.type == "MESH" and any(isinstance(m, ArmatureModifier) and m.object == rig for m in obj.modifiers)]


def _input_error(original: Object | None, modified: Object | None, name: str) -> str | None:
    if original is None:
        return "Please select the original/base armature"
    if modified is None:
        return "Please select the modified armature"
    if not name:
        return "Please enter a preset name"
    if original == modified:
        return "Original and modified armatures must be different objects"
    return None


class ARMATURE_OT_export_armature_diff(Operator):
    """Compare two armatures and export transform differences as a preset"""

    bl_idname = "armature.export_armature_diff"
    bl_label = "Export Armature Diff"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        original, modified = props.bone_diff_original_armature, props.bone_diff_modified_armature
        name = props.bone_diff_preset_name.strip()
        error = _input_error(original, modified, name)
        if error or original is None or modified is None:
            self.report({"ERROR"}, error or "")
            return {"CANCELLED"}
        if not name.endswith("_diff"):
            name += "_diff"

        view_layer = context.view_layer
        assert view_layer is not None
        start_mode, start_active = context.mode, view_layer.objects.active
        start_selected = list(context.selected_objects)
        if start_mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            base = _read_rest(view_layer, original)
            target = _read_rest(view_layer, modified)
        finally:
            bpy.ops.object.select_all(action="DESELECT")
            for obj in start_selected:
                obj.select_set(state=True)
            view_layer.objects.active = start_active
            if start_mode == "POSE":
                bpy.ops.object.mode_set(mode="POSE")
        if not base or not target:
            empty = original if not base else modified
            self.report({"ERROR"}, f"Could not read transforms from {'original' if not base else 'modified'} armature '{empty.name}'")
            return {"CANCELLED"}

        meshes = (_skinned_meshes(original), _skinned_meshes(modified))
        has_meshes = bool(meshes[0] and meshes[1])
        xz = ("MESH" if has_meshes else "ON") if props.bone_diff_enable_xz_scaling else "OFF"
        bones = diff_bones(base, target, xz, meshes if xz == "MESH" else None)
        if not bones:
            self.report({"WARNING"}, "No transform differences found between the two armatures")
            return {"CANCELLED"}
        preset = {
            "name": name,
            "source_armature": f"{original.name} -> {modified.name}",
            "bone_count": len(bones),
            "bones": bones,
            "created_date": scene_of(context).frame_current,
            "diff_export": True,
            "original_armature": original.name,
            "modified_armature": modified.name,
            "description": "Bone differences converted to standard pose transforms (compatible with all loaders)",
            # The diff locations are in the units of the original armature.
            SOURCE_WORLD_SCALE_KEY: armature_world_scale(original)[0],
        }
        try:
            save_preset_to_file(name, preset)
        except OSError as e:
            self.report({"ERROR"}, f"Failed to export armature diff: {e}")
            return {"CANCELLED"}
        sync_preset_list(props)
        message = f"Exported diff preset '{name}': {len(bones)} bones with differences (auto-added _diff suffix)"
        self.report({"INFO"}, message)
        self.report({"INFO"}, f"Transform direction: {original.name} (original) → {modified.name} (modified)")
        return {"FINISHED"}
