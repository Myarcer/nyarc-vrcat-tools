# Armature Diff Export: compare the rest poses of two armatures and save the difference as a preset.
# The preset holds pose transforms, so the normal preset loader moves a third rig the same way.

from dataclasses import dataclass
from typing import Literal, NotRequired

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

    def tail(self) -> Vector:
        return (self.absolute @ Vector((0.0, self.length, 0.0, 1.0))).xyz


@dataclass(frozen=True)
class _LengthOnly:
    ratio: float


@dataclass(frozen=True)
class _Moved:
    location: list[float]
    rotation: list[float]
    scale: list[float]


_Change = _LengthOnly | _Moved
_Rig = dict[str, _RestBone]


class _DiffBone(BoneTransform):
    precision_data: NotRequired[dict[str, list[float]]]


@dataclass(frozen=True)
class _XZ:
    # X/Z scale from mesh vertices (WIP checkbox). When on, the matrix X/Z stays where meshes give nothing.
    enabled: bool
    # Skinned meshes of the original and the modified rig, when the analysis is on and both rigs have some.
    meshes: tuple[list[Object], list[Object]] | None

    def mesh_scale(self, name: str, bone: _RestBone) -> tuple[float, float] | None:
        if self.meshes is None:
            return None
        head = bone.absolute.translation
        x, z, ok = analyze_bone_xyz_scaling_from_mesh(self.meshes[0], self.meshes[1], name, head, bone.tail())
        return (x, z) if ok else None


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


def _read_rest(view_layer: ViewLayer, rig: Object) -> _Rig:
    """Rest bones of rig, read in Edit mode. A rig that cannot enter Edit mode gives no bones."""
    try:
        bpy.ops.object.select_all(action="DESELECT")
        rig.select_set(state=True)
        view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
    except RuntimeError:
        return {}
    try:
        return {bone.name: _rest_bone(bone) for bone in armature_data(rig).edit_bones}
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")


def _read_rigs(context: Context, original: Object, modified: Object) -> tuple[_Rig, _Rig]:
    """Rest bones of both rigs. Mode, selection and active object come back afterwards."""
    view_layer = context.view_layer
    assert view_layer is not None
    start_mode, start_active = context.mode, view_layer.objects.active
    start_selected = list(context.selected_objects)
    if start_mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    try:
        return _read_rest(view_layer, original), _read_rest(view_layer, modified)
    finally:
        bpy.ops.object.select_all(action="DESELECT")
        for obj in start_selected:
            obj.select_set(state=True)
        view_layer.objects.active = start_active
        if start_mode == "POSE":
            bpy.ops.object.mode_set(mode="POSE")


def _clean(value: float, exact: float) -> float:
    return exact if abs(value - exact) < _NOISE else value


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
    location, rotation, scale = (base.relative.inverted() @ target.relative).decompose()
    rot = [v if abs(v) > _NOISE else 0.0 for v in (rotation.w, rotation.x, rotation.y, rotation.z)]
    if all(abs(v) < _NOISE for v in rot[1:]):
        rot = [1.0, 0.0, 0.0, 0.0]
    return _Moved(
        location=[v if abs(v) > _NOISE else 0.0 for v in (location.x, location.y, location.z)],
        rotation=rot,
        scale=[_clean(_clean(s, 1.0), 0.0) for s in (scale.x, scale.y, scale.z)],
    )


def _moved_scale(name: str, change: _Moved, base: _RestBone, target: _RestBone, xz: _XZ) -> list[float]:
    x, y, z = change.scale
    mesh_xz = xz.mesh_scale(name, target)
    if mesh_xz is not None:
        x, z = mesh_xz
    elif not xz.enabled or (xz.meshes is not None and should_skip_xz_scaling_analysis(name)):
        x, z = 1.0, 1.0
    if base.length > 0 and abs(target.length / base.length - 1.0) > 0.005:
        ratio = target.length / base.length
        # A uniform scale that matches the length change stays. Else Y takes the length ratio.
        uniform = abs(x - y) < 0.1 and abs(y - z) < 0.1 and abs(x - z) < 0.1 and abs(y - ratio) < 0.1
        if not uniform:
            y = ratio
    return [x, y, z]


def _entry(name: str, base: _RestBone, target: _Rig, out: dict[str, _DiffBone], xz: _XZ) -> _DiffBone | None:
    bone = target[name]
    match _change(base, bone):
        case None:
            return None
        case _LengthOnly(ratio=ratio):
            x, z = xz.mesh_scale(name, bone) or (1.0, 1.0)
            # A pure length change keeps the inherit_scale of the original rig.
            return {
                "location": [0.0, 0.0, 0.0],
                "rotation_quaternion": [1.0, 0.0, 0.0, 0.0],
                "scale": [x, ratio, z],
                "inherit_scale": base.inherit_scale,
            }
        case _Moved() as change:
            scale = _moved_scale(name, change, base, bone, xz)
            location = change.location
            # A FULL bone under a NONE parent got the parent scale in Edit mode.
            # The pose does not pass that scale on, so the entry divides it out.
            parent = bone.parent
            if bone.inherit_scale == "FULL" and parent in out and target[parent].inherit_scale == "NONE":
                factors = [1.0 / s if s != 0 else 1.0 for s in out[parent]["scale"]]
                scale = [s * f for s, f in zip(scale, factors, strict=True)]
                if any(abs(f - 1.0) > 0.001 for f in factors):
                    location = [v * f for v, f in zip(location, factors, strict=True)]
            return {
                "location": location,
                "rotation_quaternion": change.rotation,
                "scale": scale,
                "inherit_scale": bone.inherit_scale,
            }


def _inherited_location(name: str, entry: _DiffBone, out: dict[str, _DiffBone], base: _Rig) -> bool:
    """True when the location only shows how a scaled parent moved the bone in Edit mode.

    The pose moves the bone that way by itself.
    """
    parent = base[name].parent
    if parent not in out or not any(abs(v) > 0.001 for v in entry["location"]):
        return False
    mode = base[name].inherit_scale
    own_scale = any(abs(s - 1.0) > 0.01 for s in entry["scale"])
    if mode == "FULL" and not own_scale and any(abs(s - 1.0) > 0.01 for s in out[parent]["scale"]):
        return True
    ancestor = parent
    while mode != "NONE" and ancestor in out:
        if abs(out[ancestor]["scale"][1] - 1.0) > 0.01:
            return True
        ancestor = base[ancestor].parent
    return False


_FINGER_PARENTS = {
    f"{finger}_Proximal_{side[0]}": f"{side} wrist"
    for side in ("Left", "Right")
    for finger in ("Index", "Middle", "Ring", "Little", "Thumb")
}


def _precision_data(name: str, rig: _Rig) -> dict[str, list[float]] | None:
    """Target head and tail of a NONE finger under a FULL hand or wrist bone."""
    bone = rig[name]
    finger_parent = _FINGER_PARENTS.get(name)
    parent = finger_parent if finger_parent in rig else bone.parent
    if bone.inherit_scale != "NONE" or parent not in rig or rig[parent].inherit_scale != "FULL":
        return None
    if not any(k in parent.lower() for k in ("hand", "wrist")):
        return None
    head, tail = bone.absolute.translation, bone.tail()
    return {
        "target_head_position": [head.x, head.y, head.z],
        "target_tail_position": [tail.x, tail.y, tail.z],
    }


def diff_bones(base: _Rig, target: _Rig, xz: _XZ) -> dict[str, _DiffBone]:
    """Pose transforms that move base rest bones to target rest bones, in target bone order."""
    out: dict[str, _DiffBone] = {}
    for name in target:
        entry = _entry(name, base[name], target, out, xz) if name in base else None
        if entry is None:
            continue
        precision = _precision_data(name, target)
        if precision is not None:
            entry["precision_data"] = precision
        out[name] = entry
    for name, entry in out.items():
        if _inherited_location(name, entry, out, base):
            entry["location"] = [0.0, 0.0, 0.0]
    return out


def _skinned_meshes(rig: Object) -> list[Object]:
    return [
        obj
        for obj in bpy.data.objects
        if obj.type == "MESH"
        and any(isinstance(m, ArmatureModifier) and m.object == rig for m in obj.modifiers)
    ]


class _Refused(Exception):
    """The export stops with this report."""

    def __init__(self, level: Literal["ERROR", "WARNING"], text: str) -> None:
        super().__init__(text)
        self.level: Literal["ERROR", "WARNING"] = level


def _diff(
    context: Context, original: Object | None, modified: Object | None, name: str
) -> dict[str, _DiffBone]:
    if original is None or modified is None:
        which = "original/base" if original is None else "modified"
        raise _Refused("ERROR", f"Please select the {which} armature")
    if not name:
        raise _Refused("ERROR", "Please enter a preset name")
    if original == modified:
        raise _Refused("ERROR", "Original and modified armatures must be different objects")
    base, target = _read_rigs(context, original, modified)
    if not base or not target:
        which, rig = ("original", original) if not base else ("modified", modified)
        raise _Refused("ERROR", f"Could not read transforms from {which} armature '{rig.name}'")
    meshes = (_skinned_meshes(original), _skinned_meshes(modified))
    enabled = nyarc_props(context).bone_diff_enable_xz_scaling
    bones = diff_bones(base, target, _XZ(enabled, meshes if enabled and all(meshes) else None))
    if not bones:
        raise _Refused("WARNING", "No transform differences found between the two armatures")
    return bones


def _preset(
    name: str, original: Object, modified: Object, bones: dict[str, _DiffBone], frame: int
) -> dict[str, object]:
    return {
        "name": name,
        "source_armature": f"{original.name} -> {modified.name}",
        "bone_count": len(bones),
        "bones": bones,
        "created_date": frame,
        "diff_export": True,
        "original_armature": original.name,
        "modified_armature": modified.name,
        "description": "Bone differences converted to standard pose transforms (compatible with all loaders)",
        # The diff locations are in the units of the original armature.
        SOURCE_WORLD_SCALE_KEY: armature_world_scale(original)[0],
    }


class ARMATURE_OT_export_armature_diff(Operator):
    """Compare two armatures and export transform differences as a preset"""

    bl_idname = "armature.export_armature_diff"
    bl_label = "Export Armature Diff"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        original, modified = props.bone_diff_original_armature, props.bone_diff_modified_armature
        name = props.bone_diff_preset_name.strip()
        try:
            bones = _diff(context, original, modified, name)
            assert original is not None and modified is not None
            name = name if name.endswith("_diff") else name + "_diff"
            frame = scene_of(context).frame_current
            save_preset_to_file(name, _preset(name, original, modified, bones, frame))
        except _Refused as refused:
            self.report({refused.level}, str(refused))
            return {"CANCELLED"}
        except OSError as e:
            self.report({"ERROR"}, f"Failed to export armature diff: {e}")
            return {"CANCELLED"}
        sync_preset_list(props)
        count = len(bones)
        message = f"Exported diff preset '{name}': {count} bones with differences (auto-added _diff suffix)"
        self.report({"INFO"}, message)
        self.report({"INFO"}, f"Transform direction: {original.name} (original) → {modified.name} (modified)")
        return {"FINISHED"}
