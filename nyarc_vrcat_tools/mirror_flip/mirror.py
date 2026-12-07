# Bone and mesh mirroring for mirror flip.
# BoneMirror finds or makes the mirror bone of each given bone. Mesh functions make mirrored copies.

from collections.abc import Generator, Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, TypeVar

import bpy
import numpy as np
import numpy.typing as npt
from bpy.types import ArmatureModifier, Context, EditBone, Mesh, Object, PoseBone, ViewLayer
from mathutils import Matrix, Vector

from ..common import armature_data
from .naming import Axis, add_side_to_name, flip_side_name

if TYPE_CHECKING:
    from bpy.stub_internal.rna_enums import ObjectModeItems
    from bpy.types import bpy_prop_collection

# Centre bones lie within tolerance of mirror plane. Tolerance is part of bone length.
_CENTRE_TOLERANCE = 1e-3
# Bones with unrelated names count as mirror bone when head and tail lie within tolerance
# of mirrored head and tail. Tolerance is part of bone length.
_POSITION_TOLERANCE = 0.1
# Bones get new mirror bones only when mesh has larger weights on them.
# Weight paint often leaves smaller traces on bones that do not move mesh.
_SIGNIFICANT_WEIGHT = 0.1

# What resolve does for a bone without mirror bone: only look, make one bone, or make it with its child bones.
Create = Literal["lookup", "alone", "chain"]


def axis_reflection(axis: Axis) -> Matrix:
    scale = Matrix.Identity(4)
    index = "XYZ".index(axis)
    scale[index][index] = -1.0
    return scale


def mirror_frame(armature: Object) -> Matrix:
    """Return matrix from armature space to mirror plane frame.

    Frame has world axes and its origin at armature origin. Mirror plane goes through
    armature origin, so avatars away from world origin mirror across their own middle.
    """
    world = armature.matrix_world
    return Matrix.Translation(-world.translation) @ world


def world_reflection(armature: Object | None, axis: Axis) -> Matrix:
    """Return world matrix that mirrors across mirror plane of armature, or across world origin."""
    origin = armature.matrix_world.translation if armature else Vector()
    return Matrix.Translation(origin) @ axis_reflection(axis) @ Matrix.Translation(-origin)


class BoneMirror:
    """Finds or makes mirror bones in one armature. Armature must be in Edit mode."""

    def __init__(self, armature: Object, axis: Axis, *, whole_chains: bool) -> None:
        self.armature = armature
        self.edit_bones = armature_data(armature).edit_bones
        self.axis: Axis = axis
        self.index = "XYZ".index(axis)
        self.frame = mirror_frame(armature)
        self.reflect = self.frame.inverted() @ axis_reflection(axis) @ self.frame
        # Mesh flips use whole chains. New mirror bones bring their child bones along.
        # Parent bones without mirror bone get one too.
        self.create: Create = "chain" if whole_chains else "alone"
        self.parent_create: Create = "alone" if whole_chains else "lookup"
        # Bone name -> name of its mirror bone. Centre bones map to themselves.
        self.mapping: dict[str, str] = {}
        self.created: list[str] = []
        self.updated: list[str] = []

    def mirror(self, names: Iterable[str], *, overwrite: bool = False) -> None:
        """Find or make mirror bone of each named bone.

        overwrite: existing mirror bones move to exact mirror place and get mirror parent.
        """
        # Parents go first, so each child finds mirror bone of its parent in mapping.
        requested = sorted((n for n in dict.fromkeys(names) if n in self.edit_bones), key=self.depth)
        for name in requested:
            self.resolve(self.edit_bones[name], self.create, overwrite=overwrite)

    def look_up(self, names: Iterable[str]) -> None:
        """Find mirror bones of named bones. No new bones are made."""
        for name in names:
            if name in self.edit_bones:
                self.resolve(self.edit_bones[name], "lookup")

    def depth(self, name: str) -> int:
        return len(self.edit_bones[name].parent_recursive)

    def side_coordinates(self, bone: EditBone) -> tuple[float, float]:
        return (self.frame @ bone.head)[self.index], (self.frame @ bone.tail)[self.index]

    def sources_only(self, names: list[str], active_name: str | None) -> list[str]:
        """Drop one bone of each selected left and right pair, so each pair has one source.

        Source side is side of active bone. When active bone has no side, source side
        is positive axis side.
        """

        def side(name: str) -> float:
            return sum(self.side_coordinates(self.edit_bones[name]))

        source_sign = 1.0
        if active_name in names and abs(side(active_name)) > 1e-7:
            source_sign = 1.0 if side(active_name) > 0.0 else -1.0
        selected = set(names)
        return [
            name
            for name in names
            if flip_side_name(name, self.axis) not in selected or side(name) * source_sign >= 0.0
        ]

    def resolve(self, bone: EditBone, create: Create, *, overwrite: bool = False) -> str | None:
        """Return name of mirror bone of bone, or None when it has none."""
        name = bone.name
        if name in self.mapping:
            return self.mapping[name]
        match self.find(bone):
            case "centre":
                self.mapping[name] = name
                return name
            case None:
                return None if create == "lookup" else self.make(bone, create)
            case other:
                self.link(name, other.name)
                if overwrite:
                    self.place(other, bone)
                    self.set_parent(other, bone, "lookup")
                    self.updated.append(other.name)
                return other.name

    def find(self, bone: EditBone) -> EditBone | Literal["centre"] | None:
        flipped = flip_side_name(bone.name, self.axis)
        if flipped and flipped in self.edit_bones:
            return self.edit_bones[flipped]
        if self.on_plane(bone):
            return "centre"
        other = None if flipped else self.edit_bones.get(self.mirror_name(bone))
        if other is None:
            other = self.bone_at_mirror_place(bone)
        if other is None and not flipped and self.carries_both_sides(bone):
            return "centre"
        return other

    def make(self, bone: EditBone, create: Literal["alone", "chain"]) -> str:
        child_names: list[str] = [child.name for child in bone.children]
        new_bone = self.edit_bones.new(self.mirror_name(bone))
        self.link(bone.name, new_bone.name)
        self.created.append(new_bone.name)
        self.place(new_bone, bone)
        new_bone.use_deform = bone.use_deform
        new_bone.inherit_scale = bone.inherit_scale
        new_bone.use_inherit_rotation = bone.use_inherit_rotation
        new_bone.use_local_location = bone.use_local_location
        for collection in bone.collections:
            collection.assign(new_bone)
        self.set_parent(new_bone, bone, self.parent_create)
        if create == "chain":
            for child_name in child_names:
                self.resolve(self.edit_bones[child_name], "chain")
        return new_bone.name

    def link(self, name: str, mirror_name: str) -> None:
        self.mapping[name] = mirror_name
        self.mapping.setdefault(mirror_name, name)

    def on_plane(self, bone: EditBone) -> bool:
        head, tail = self.side_coordinates(bone)
        length = (self.frame.to_3x3() @ (bone.tail - bone.head)).length
        limit = max(length * _CENTRE_TOLERANCE, 1e-7)
        return abs(head) <= limit and abs(tail) <= limit

    def mirror_name(self, bone: EditBone) -> str:
        flipped = flip_side_name(bone.name, self.axis)
        if flipped:
            return flipped
        positive = self.side_of_mirror_parent(bone)
        if positive is None:
            # Mirror bone lies across mirror plane from source bone.
            positive = sum(self.side_coordinates(bone)) < 0.0
        return add_side_to_name(bone.name, positive_side=positive, axis=self.axis)

    def side_of_mirror_parent(self, bone: EditBone) -> bool | None:
        # Chains without side names keep one side marker, also when they cross mirror plane.
        parent = bone.parent
        if parent is None or flip_side_name(parent.name, self.axis):
            return None
        target = self.mapping.get(parent.name)
        for positive in (True, False):
            if target == add_side_to_name(parent.name, positive_side=positive, axis=self.axis):
                return positive
        return None

    def bone_at_mirror_place(self, bone: EditBone) -> EditBone | None:
        # Some rigs name both sides differently: "LaceL_A00_L" and "LaceA00_R".
        head = self.reflect @ bone.head
        tail = self.reflect @ bone.tail
        best, best_distance = None, bone.length * _POSITION_TOLERANCE
        for other in self.edit_bones:
            distance = max((other.head - head).length, (other.tail - tail).length)
            if other.name == bone.name or distance > best_distance:
                continue
            # Bones with their own partner by name belong to that partner. Accessory bones
            # copied from finger bones must not take finger bones of opposite side.
            partner = flip_side_name(other.name, self.axis)
            if partner and partner != bone.name and partner in self.edit_bones:
                continue
            best, best_distance = other, distance
        return best

    def carries_both_sides(self, bone: EditBone) -> bool:
        # Bones above bones of both sides are centre bones, also when off mirror plane.
        flipped = (flip_side_name(child.name, self.axis) for child in bone.children_recursive)
        return any(name and name in self.edit_bones for name in flipped)

    def place(self, target: EditBone, source: EditBone) -> None:
        target.head = self.reflect @ source.head
        target.tail = self.reflect @ source.tail
        target.align_roll(self.reflect.to_3x3() @ source.z_axis)

    def set_parent(self, target: EditBone, source: EditBone, create: Create) -> None:
        # Parents made here come alone. Their other child bones belong to other meshes.
        # When parent has no mirror bone and none is made, next bone above with mirror bone
        # or centre bone becomes parent. Source side parent would pull mirror bone across.
        parents: list[EditBone] = source.parent_recursive
        found = (self.resolve(parent, create) for parent in parents)
        parent_name = next((name for name in found if name), None)
        if parent_name is None:
            target.parent = None
            return
        target.parent = parent = self.edit_bones[parent_name]
        # Connected bones snap their head to parent tail. Keep connection only when mirrored
        # head is there, or new bone moves away from its mirror place.
        gap = (parent.tail - target.head).length
        target.use_connect = source.use_connect and gap <= max(source.length * 1e-4, 1e-7)


def is_pose_bone_selected(pose_bone: PoseBone) -> bool:
    # Blender 5.0 moved pose selection from Bone to PoseBone. Stubs know only the old place.
    selected: bool | None = getattr(pose_bone, "select", None)
    return pose_bone.bone.select if selected is None else selected


@contextmanager
def edit_armature(context: Context, armature: Object) -> Generator[None]:
    """Put armature in Edit mode for one block, then restore mode, active object and hide state.

    Blender cannot enter Edit mode on hidden objects, so hidden armatures show during block.
    Raises RuntimeError when armature is not in view layer.
    """
    view_layer = context.view_layer
    assert view_layer is not None
    if armature.name not in view_layer.objects:
        raise RuntimeError(
            f"Armature '{armature.name}' is not in view layer. Enable its collection, then flip again."
        )
    previous_active = view_layer.objects.active
    previous_mode: ObjectModeItems = previous_active.mode if previous_active else "OBJECT"
    was_hidden = armature.hide_get()
    was_hidden_viewport = armature.hide_viewport
    was_selected = armature.select_get()

    if previous_active is not armature and previous_mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    armature.hide_viewport = False
    armature.hide_set(state=False)
    view_layer.objects.active = armature
    armature.select_set(state=True)
    if armature.mode != "EDIT":
        bpy.ops.object.mode_set(mode="EDIT")
    try:
        yield
    finally:
        restore_mode = previous_mode if previous_active is armature else "OBJECT"
        if armature.mode != restore_mode:
            bpy.ops.object.mode_set(mode=restore_mode)
        armature.select_set(state=was_selected)
        armature.hide_set(state=was_hidden)
        armature.hide_viewport = was_hidden_viewport
        if previous_active is not armature:
            _reactivate(view_layer, previous_active, previous_mode)


def _reactivate(view_layer: ViewLayer, obj: Object | None, mode: "ObjectModeItems") -> None:
    view_layer.objects.active = obj
    if obj and mode not in {"OBJECT", obj.mode}:
        bpy.ops.object.mode_set(mode=mode)


def armature_of(mesh_obj: Object) -> Object | None:
    """Return armature that deforms mesh, or None."""
    for modifier in mesh_obj.modifiers:
        if isinstance(modifier, ArmatureModifier) and modifier.object:
            return modifier.object
    parent = mesh_obj.parent
    return parent if parent and parent.type == "ARMATURE" else None


def weighted_bone_names(mesh_obj: Object, mesh: Mesh, armature: Object) -> tuple[list[str], list[str]]:
    """Return (bones with significant weight, all bones with vertex group)."""
    groups = mesh_obj.vertex_groups
    highest = [0.0] * len(groups)
    for vertex in mesh.vertices:
        for element in vertex.groups:
            highest[element.group] = max(highest[element.group], element.weight)
    bones = armature_data(armature).bones
    with_group = [group for group in groups if group.name in bones]
    significant = [group.name for group in with_group if highest[group.index] > _SIGNIFICANT_WEIGHT]
    return significant, [group.name for group in with_group]


_Item = TypeVar("_Item", bound=np.generic)


def _read(items: "bpy_prop_collection[Any]", attr: str, values: npt.NDArray[_Item]) -> npt.NDArray[_Item]:
    items.foreach_get(attr, values)  # pyright: ignore[reportUnknownMemberType] -- stub leaves array dtype open
    return values


def _corner_keys(mesh: Mesh) -> npt.NDArray[np.int64]:
    """Return one number per face corner that names its face and vertex."""
    corner_vertex = _read(mesh.loops, "vertex_index", np.empty(len(mesh.loops), dtype=np.int64))
    totals = _read(mesh.polygons, "loop_total", np.empty(len(mesh.polygons), dtype=np.int64))
    corner_face = np.repeat(np.arange(len(totals), dtype=np.int64), totals)
    return corner_face * (len(mesh.vertices) + 1) + corner_vertex


def _custom_normals(mesh: Mesh, local: Matrix) -> npt.NDArray[np.floating[Any]]:
    """Return custom normals as mirrored directions, sorted by face and vertex of each corner."""
    normals = _read(mesh.corner_normals, "vector", np.empty(len(mesh.loops) * 3, dtype=np.float32))
    normal_matrix = np.array(local.to_3x3().inverted().transposed(), dtype=np.float32)
    normals = normals.reshape(-1, 3) @ normal_matrix.T
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    normals = normals / np.where(lengths > 0.0, lengths, np.float32(1.0))
    return normals[np.argsort(_corner_keys(mesh), kind="stable")]


@dataclass(frozen=True)
class MeshJob:
    obj: Object
    mesh: Mesh
    armature: Object | None
    # new_name is None when object lies on mirror plane. Then copy gets Blender number suffix.
    new_name: str | None


def mirror_mesh_object(job: MeshJob, axis: Axis, mapping: dict[str, str]) -> Object:
    """Return copy of object with its mesh mirrored across mirror plane of its armature.

    Copy keeps object transform of source, so no object gets negative scale.
    Vertex groups and shape keys of copy follow bone mapping to mirror bone names.
    """
    copy = job.obj.copy()
    copy.data = copy_mesh = job.mesh.copy()
    for collection in job.obj.users_collection:
        collection.objects.link(copy)
    world = job.obj.matrix_world
    local = world.inverted() @ world_reflection(job.armature, axis) @ world

    # Blender stores custom normals relative to face corners. Read them as directions before
    # mirror step and write them back after it, or mirrored copy gets wrong shading.
    custom_normals = _custom_normals(copy_mesh, local) if copy_mesh.has_custom_normals else None
    copy_mesh.transform(local, shape_keys=True)
    # Mirror step turns each face inside out. Flip gives faces their outside again.
    copy_mesh.flip_normals()
    if custom_normals is not None:
        # Flip changes corner order in each face. Face and vertex of each corner stay.
        restored = np.empty_like(custom_normals)
        restored[np.argsort(_corner_keys(copy_mesh), kind="stable")] = custom_normals
        copy_mesh.normals_split_custom_set(restored.tolist())  # pyright: ignore[reportUnknownMemberType] -- stub leaves array dtype open
    copy_mesh.update()
    if job.new_name:
        copy.name = job.new_name
    _remap_vertex_groups(copy, mapping)
    _rename_shape_keys(copy_mesh, mapping)
    return copy


def mirrored_object_name(mesh_obj: Object, mesh: Mesh, armature: Object | None, axis: Axis) -> str | None:
    """Return name for mirrored copy of object, or None when object lies on mirror plane."""
    flipped = flip_side_name(mesh_obj.name, axis)
    if flipped or not mesh.vertices:
        return flipped
    index = "XYZ".index(axis)
    plane = armature.matrix_world.translation[index] if armature else 0.0
    # Vertex positions give side. Object bound box can be out of date after mesh edits.
    points = _read(mesh.vertices, "co", np.empty(len(mesh.vertices) * 3, dtype=np.float32))
    row = np.array(mesh_obj.matrix_world, dtype=np.float32)[index]
    distances = points.reshape(-1, 3) @ row[:3] + row[3] - plane
    low, high = float(distances.min()), float(distances.max())
    middle = (low + high) / 2.0
    if abs(middle) <= max((high - low) * 1e-3, 1e-7):
        return None
    # Copy lies across mirror plane from source.
    return add_side_to_name(mesh_obj.name, positive_side=middle < 0.0, axis=axis)


def _remap_vertex_groups(mesh_obj: Object, mapping: dict[str, str]) -> None:
    """Rename vertex groups of mirrored mesh to mirror bones.

    Two steps through temporary names, because meshes with weights on both sides swap
    "Leg.L" and "Leg.R".
    """
    groups = mesh_obj.vertex_groups
    moves = [
        (group, mapping[group.name]) for group in groups if mapping.get(group.name, group.name) != group.name
    ]
    moving = {group.name for group, _ in moves}
    # When another group that stays has target name, both groups keep their names.
    pending = [(group, target) for group, target in moves if target not in groups or target in moving]
    for number, (group, _) in enumerate(pending):
        group.name = f"__nyarc_flip_{number}"
    for group, target in pending:
        group.name = target


def _rename_shape_keys(mesh: Mesh, mapping: dict[str, str]) -> None:
    """Shape keys named after bones follow those bones to their mirror names."""
    keys = mesh.shape_keys
    if not keys:
        return
    pairs = sorted(
        ((old, new) for old, new in mapping.items() if old != new),
        key=lambda pair: len(pair[0]),
        reverse=True,
    )
    for key in keys.key_blocks[1:]:
        pair = next((pair for pair in pairs if pair[0] in key.name), None)
        if pair:
            key.name = key.name.replace(*pair)
