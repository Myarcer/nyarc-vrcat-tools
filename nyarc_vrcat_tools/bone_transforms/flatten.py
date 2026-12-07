# Flattened bone transforms: a pose expressed with inherit_scale NONE.
# When bones in history entries or presets use different inherit_scale modes, the same pose values
# give different shapes. Saves store the pose that rebuilds the shape under NONE, and loads set NONE.

from collections.abc import Iterable
from typing import Literal, NamedTuple, NotRequired, TypedDict

import bpy
from bpy.types import ArmatureBones, Bone, Object
from mathutils import Matrix, Quaternion, Vector

from ..common import armature_data

InheritScale = Literal["FULL", "FIX_SHEAR", "ALIGNED", "AVERAGE", "NONE", "NONE_LEGACY"]


class BoneTransform(TypedDict):
    location: list[float]
    rotation_quaternion: list[float]
    scale: list[float]
    inherit_scale: NotRequired[InheritScale]


# The loader skips transforms that are closer than this to identity, so the save does too.
_IDENTITY_TOLERANCE = 0.0001

# A solved basis that differs from its own loc/rot/scale rebuild by more than this holds shear.
_SHEAR_TOLERANCE = 1e-5


class _Solved(NamedTuple):
    bone: Bone
    location: Vector
    rotation: Quaternion
    scale: Vector
    # The bone's own inherit_scale when NONE gives shear, else None.
    kept_mode: InheritScale | None


def _convert(bone: Bone, matrix: Matrix, parent_pose: Matrix | None, *, invert: bool) -> Matrix:
    """Convert matrix between the local space and the pose space of bone.

    Blender does the math, so all inherit_scale modes and connected bones behave as in the viewport.
    """
    if bone.parent is None or parent_pose is None:
        return bone.convert_local_to_pose(matrix, bone.matrix_local, invert=invert)
    return bone.convert_local_to_pose(
        matrix,
        bone.matrix_local,
        parent_matrix=parent_pose,
        parent_matrix_local=bone.parent.matrix_local,
        invert=invert,
    )


def is_identity(location: Vector, rotation: Quaternion, scale: Vector) -> bool:
    t = _IDENTITY_TOLERANCE
    zeros = (location.x, location.y, location.z, rotation.x, rotation.y, rotation.z)
    ones = (rotation.w, scale.x, scale.y, scale.z)
    return all(abs(c) < t for c in zeros) and all(abs(c - 1.0) < t for c in ones)


def posed_bone_names(armature: Object) -> set[str]:
    """Names of pose bones whose location, rotation or scale is not identity."""
    pose = armature.pose
    assert pose is not None
    return {pb.name for pb in pose.bones if not is_identity(pb.location, pb.rotation_quaternion, pb.scale)}


def _with_descendants(bones: ArmatureBones, names: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for name in names:
        if name in bones:
            out.add(name)
            out.update(child.name for child in bones[name].children_recursive)
    return out


def _solve(flat_bone: Bone, bone: Bone, target: Matrix, parent_pose: Matrix | None) -> _Solved:
    """Find the basis that puts bone at its target pose under NONE, or under its own mode when NONE shears."""
    basis = _convert(flat_bone, target, parent_pose, invert=True)
    location, rotation, scale = basis.decompose()
    rebuilt = Matrix.LocRotScale(location, rotation, scale)
    tolerance = _SHEAR_TOLERANCE * max(1.0, abs(scale.x), abs(scale.y), abs(scale.z))
    if all(abs(basis[i][j] - rebuilt[i][j]) <= tolerance for i in range(3) for j in range(3)):
        return _Solved(flat_bone, location, rotation, scale, None)
    location, rotation, scale = _convert(bone, target, parent_pose, invert=True).decompose()
    return _Solved(bone, location, rotation, scale, bone.inherit_scale)


def _flatten(armature: Object, flat_bones: ArmatureBones, affected: set[str]) -> dict[str, BoneTransform]:
    bones = armature_data(armature).bones
    pose = armature.pose
    assert pose is not None
    ordered = sorted(bones, key=lambda b: len(b.parent_recursive))
    # The pose comes from the pose values and not from the evaluated pose,
    # so it is correct in Rest Position and before a depsgraph update.
    source: dict[str, Matrix] = {}
    for bone in ordered:
        parent = source[bone.parent.name] if bone.parent else None
        source[bone.name] = _convert(bone, pose.bones[bone.name].matrix_basis, parent, invert=False)

    rebuilt: dict[str, Matrix] = {}
    result: dict[str, BoneTransform] = {}
    for bone in (b for b in ordered if b.name in affected):
        parent = rebuilt.get(bone.parent.name, source[bone.parent.name]) if bone.parent else None
        solved = _solve(flat_bones[bone.name], bone, source[bone.name], parent)
        identity = is_identity(solved.location, solved.rotation, solved.scale)
        loc, rot, scale = (
            (Vector(), Quaternion(), Vector((1.0, 1.0, 1.0)))
            if identity
            else (solved.location, solved.rotation, solved.scale)
        )
        rebuilt[bone.name] = _convert(solved.bone, Matrix.LocRotScale(loc, rot, scale), parent, invert=False)
        if identity and solved.kept_mode is None:
            continue
        entry: BoneTransform = {
            "location": [loc.x, loc.y, loc.z],
            "rotation_quaternion": [rot.w, rot.x, rot.y, rot.z],
            "scale": [scale.x, scale.y, scale.z],
        }
        if solved.kept_mode is not None:
            entry["inherit_scale"] = solved.kept_mode
        result[bone.name] = entry
    return result


def flatten_bone_transforms_for_save(
    armature: Object, target_bone_names: Iterable[str]
) -> dict[str, BoneTransform]:
    """Return the pose transforms that rebuild the current pose with inherit_scale NONE.

    The preset loader sets NONE on each preset bone and all its descendants, so each bone gets the basis
    that gives its current armature-space pose under NONE. The solve uses the parent pose that the loader
    rebuilds, so an error cannot grow down a chain. A bone under a non-uniformly scaled parent can get
    shear from its own inherit_scale. A basis cannot hold shear, so that bone keeps its own mode in the
    'inherit_scale' key. Identity results are left out. The armature and the mode do not change.
    """
    # A descendant of a changed bone moves with it, and the loader sets NONE on it.
    affected = _with_descendants(armature_data(armature).bones, target_bone_names)
    flat_data = armature_data(armature).copy()
    try:
        for bone in flat_data.bones:
            bone.inherit_scale = "NONE"
        return _flatten(armature, flat_data.bones, affected)
    finally:
        bpy.data.armatures.remove(flat_data)


def prepare_bones_for_flattened_load(
    armature: Object, target_bone_names: Iterable[str]
) -> dict[str, InheritScale]:
    """Set inherit_scale NONE on the target bones and all their descendants.

    The armature ends active and in Pose mode. Returns the old mode of each changed bone.
    """
    view_layer = bpy.context.view_layer
    assert view_layer is not None
    view_layer.objects.active = armature
    # Edit mode writes its own bone copies back on exit, so the bones change outside it.
    if bpy.context.mode != "POSE":
        bpy.ops.object.mode_set(mode="POSE")
    bones = armature_data(armature).bones
    old_modes: dict[str, InheritScale] = {}
    for name in _with_descendants(bones, target_bone_names):
        old_modes[name] = bones[name].inherit_scale
        bones[name].inherit_scale = "NONE"
    view_layer.update()
    return old_modes
