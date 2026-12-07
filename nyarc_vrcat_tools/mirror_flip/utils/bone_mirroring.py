# Bone mirroring for mirror flip.
# One routine finds or makes mirror bone for each given bone.

from contextlib import contextmanager

import bpy
from mathutils import Matrix

from ..naming import flip_side_name, add_side_to_name

# Centre bones lie within tolerance of mirror plane. Tolerance is part of bone length.
_CENTRE_TOLERANCE = 1e-3
# Bones with unrelated names count as mirror bone when head and tail lie within tolerance
# of mirrored head and tail. Tolerance is part of bone length.
_POSITION_TOLERANCE = 0.1


def axis_index(axis):
    return 'XYZ'.index(axis)


def mirror_frame(armature_obj):
    """Return matrix from armature space to mirror plane frame.

    Frame has world axes and its origin at armature origin. Mirror plane goes through
    armature origin, so avatars away from world origin mirror across their own middle.
    Without armature, frame is world space.
    """
    if armature_obj is None:
        return Matrix.Identity(4)
    world = armature_obj.matrix_world
    return Matrix.Translation(-world.translation) @ world


def world_reflection(armature_obj, axis):
    """Return world matrix that mirrors across mirror plane of armature."""
    origin = armature_obj.matrix_world.translation if armature_obj else None
    scale = Matrix.Identity(4)
    scale[axis_index(axis)][axis_index(axis)] = -1.0
    if origin is None:
        return scale
    return Matrix.Translation(origin) @ scale @ Matrix.Translation(-origin)


class MirrorResult:
    """Outcome of mirror_bones."""

    def __init__(self):
        # Bone name -> name of its mirror bone. Centre bones map to themselves.
        self.mapping = {}
        self.created = []
        self.updated = []


def mirror_bones(armature_obj, names, axis='X', overwrite=False, whole_chains=False, map_only=()):
    """Find or make mirror bone of each named bone. Armature must be in Edit mode.

    names: bones that get new mirror bones when none exist.
    overwrite: existing mirror bones move to exact mirror place and get mirror parent.
    whole_chains: new mirror bones bring their child bones along, and parent bones without
        mirror bone are made too. Use it when names come from mesh weights.
    map_only: bones that are only looked up. They never get new bones.
    """
    edit_bones = armature_obj.data.edit_bones
    index = axis_index(axis)
    frame = mirror_frame(armature_obj)
    scale = Matrix.Identity(4)
    scale[index][index] = -1.0
    reflect = frame.inverted() @ scale @ frame
    reflect_direction = reflect.to_3x3()
    result = MirrorResult()
    mapping = result.mapping

    def side_coordinates(bone):
        return (frame @ bone.head)[index], (frame @ bone.tail)[index]

    def on_plane(bone):
        head, tail = side_coordinates(bone)
        limit = max((frame.to_3x3() @ (bone.tail - bone.head)).length * _CENTRE_TOLERANCE, 1e-7)
        return abs(head) <= limit and abs(tail) <= limit

    def mirror_name(bone):
        flipped = flip_side_name(bone.name, axis)
        if flipped:
            return flipped
        positive = side_of_mirror_parent(bone)
        if positive is None:
            head, tail = side_coordinates(bone)
            # Mirror bone lies across mirror plane from source bone.
            positive = (head + tail) < 0.0
        return add_side_to_name(bone.name, positive_side=positive, axis=axis)

    def side_of_mirror_parent(bone):
        """Chains without side names keep one side marker, also when they cross mirror plane."""
        parent = bone.parent
        if parent is None or flip_side_name(parent.name, axis):
            return None
        target = mapping.get(parent.name)
        for positive in (True, False):
            if target == add_side_to_name(parent.name, positive_side=positive, axis=axis):
                return positive
        return None

    def bone_at_mirror_place(bone):
        """Some rigs name both sides differently: "LaceL_A00_L" and "LaceA00_R"."""
        head = reflect @ bone.head
        tail = reflect @ bone.tail
        limit = bone.length * _POSITION_TOLERANCE
        best, best_distance = None, limit
        for other in edit_bones:
            if other.name == bone.name:
                continue
            distance = max((other.head - head).length, (other.tail - tail).length)
            if distance > best_distance:
                continue
            # Bones with their own partner by name belong to that partner. Accessory bones
            # copied from finger bones must not take finger bones of opposite side.
            partner = flip_side_name(other.name, axis)
            if partner and partner != bone.name and partner in edit_bones:
                continue
            best, best_distance = other, distance
        return best

    def carries_both_sides(bone):
        """Bones above bones of both sides are centre bones, also when off mirror plane."""
        for child in bone.children_recursive:
            flipped = flip_side_name(child.name, axis)
            if flipped and flipped in edit_bones:
                return True
        return False

    def place(target, source):
        target.head = reflect @ source.head
        target.tail = reflect @ source.tail
        target.align_roll(reflect_direction @ source.z_axis)

    def set_parent(target, source, may_create):
        # Parents made here come alone. Their other child bones belong to other meshes.
        # When parent has no mirror bone and none is made, next bone above with mirror bone
        # or centre bone becomes parent. Source side parent would pull mirror bone across.
        parent_name = None
        for parent in source.parent_recursive:
            parent_name = resolve(parent, may_create, False, False)
            if parent_name:
                break
        if parent_name is None:
            target.parent = None
            return
        target.parent = edit_bones[parent_name]
        # Connected bones snap their head to parent tail. Keep connection only when mirrored
        # head is there, or new bone moves away from its mirror place.
        gap = (target.parent.tail - target.head).length
        target.use_connect = source.use_connect and gap <= max(source.length * 1e-4, 1e-7)

    def resolve(bone, may_create, may_overwrite, bring_children):
        """Return name of mirror bone of `bone`, or None when it has none."""
        name = bone.name
        if name in mapping:
            return mapping[name]

        flipped = flip_side_name(name, axis)
        other = edit_bones.get(flipped) if flipped else None
        if other is None:
            if on_plane(bone):
                mapping[name] = name
                return name
            if not flipped:
                other = edit_bones.get(mirror_name(bone))
            if other is None:
                other = bone_at_mirror_place(bone)
        if other is None and not flipped and carries_both_sides(bone):
            mapping[name] = name
            return name

        if other is not None:
            mapping[name] = other.name
            mapping.setdefault(other.name, name)
            if may_overwrite:
                place(other, bone)
                set_parent(other, bone, False)
                result.updated.append(other.name)
            return other.name

        if not may_create:
            return None

        child_names = [child.name for child in bone.children]
        new_bone = edit_bones.new(mirror_name(bone))
        new_name = new_bone.name
        mapping[name] = new_name
        mapping.setdefault(new_name, name)
        result.created.append(new_name)
        place(new_bone, bone)
        new_bone.use_deform = bone.use_deform
        new_bone.inherit_scale = bone.inherit_scale
        new_bone.use_inherit_rotation = bone.use_inherit_rotation
        new_bone.use_local_location = bone.use_local_location
        for collection in bone.collections:
            collection.assign(new_bone)
        set_parent(new_bone, bone, whole_chains)
        if bring_children:
            for child_name in child_names:
                resolve(edit_bones[child_name], True, False, True)
        return new_name

    def depth(name):
        return len(edit_bones[name].parent_recursive)

    # Parents go first, so each child finds mirror bone of its parent in mapping.
    requested = sorted((n for n in dict.fromkeys(names) if n in edit_bones), key=depth)
    for name in requested:
        resolve(edit_bones[name], True, overwrite, whole_chains)
    for name in map_only:
        if name in edit_bones:
            resolve(edit_bones[name], False, False, False)
    return result


def is_pose_bone_selected(pose_bone):
    # Blender 5.0 moved pose selection from Bone to PoseBone.
    if hasattr(pose_bone, "select"):
        return pose_bone.select
    return pose_bone.bone.select


@contextmanager
def edit_armature(context, armature_obj):
    """Put armature in Edit mode for one block, then restore mode, active object and hide state.

    Blender cannot enter Edit mode on hidden objects, so hidden armatures show during block.
    Raises RuntimeError when armature is not in view layer.
    """
    view_layer = context.view_layer
    if armature_obj.name not in view_layer.objects:
        raise RuntimeError(
            f"Armature '{armature_obj.name}' is not in view layer. Enable its collection, then flip again.")

    previous_active = view_layer.objects.active
    previous_mode = previous_active.mode if previous_active else 'OBJECT'
    was_hidden = armature_obj.hide_get()
    was_hidden_viewport = armature_obj.hide_viewport
    was_selected = armature_obj.select_get()

    if previous_active is not armature_obj and previous_mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    armature_obj.hide_viewport = False
    armature_obj.hide_set(False)
    view_layer.objects.active = armature_obj
    armature_obj.select_set(True)
    if armature_obj.mode != 'EDIT':
        bpy.ops.object.mode_set(mode='EDIT')
    try:
        yield
    finally:
        restore_mode = previous_mode if previous_active is armature_obj else 'OBJECT'
        if armature_obj.mode != restore_mode:
            bpy.ops.object.mode_set(mode=restore_mode)
        armature_obj.select_set(was_selected)
        armature_obj.hide_set(was_hidden)
        armature_obj.hide_viewport = was_hidden_viewport
        if previous_active is not armature_obj:
            view_layer.objects.active = previous_active
            if previous_active and previous_mode != 'OBJECT' and previous_active.mode != previous_mode:
                bpy.ops.object.mode_set(mode=previous_mode)
