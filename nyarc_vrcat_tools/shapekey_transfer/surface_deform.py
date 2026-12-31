# Surface Deform transfer: bind a Surface Deform modifier on the target to the source,
# then apply it as a shape key. Every temporary change to the scene goes back at the end.

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Literal

import bmesh
import bpy
from bpy.types import (
    Armature,
    ArmatureModifier,
    Context,
    DisplaceModifier,
    Object,
    Operator,
    SubsurfModifier,
    SurfaceDeformModifier,
    TriangulateModifier,
    ViewLayer,
)

from ..common import armature_data, nyarc_props
from .clipping import guard_key
from .geometry import Ints, base_key_error, has_key, is_base_key, key_coords, mesh_of, set_key_movement
from .masks import generate_mask, paint_mask, process_islands
from .props import IslandMode, ShapeKeyProps, guard_gap

if TYPE_CHECKING:
    from bpy.stub_internal.rna_enums import ObjectModeItems

KeyPolicy = Literal["SKIP", "OVERRIDE", "RENAME"]


@dataclass(frozen=True)
class MaskReady:
    """The new key has a smoothing mask that the user edits next in Weight Paint."""

    group: str


TransferResult = Literal["DONE", "SKIPPED", "FAILED"] | MaskReady


@dataclass(frozen=True)
class SurfaceDeformSettings:
    policy: KeyPolicy
    strength: float
    falloff: float
    smooth_boundary: bool
    boundary_width: int
    # Number of blur passes on a new mask, 0 for none.
    blur: int
    island_mode: IslandMode
    island_threshold: float
    # Smallest distance that the Clipping Guard keeps, None when the guard is off.
    guard_gap: float | None


def key_policy(*, skip: bool, override: bool) -> KeyPolicy:
    """What a transfer does with a key name that the target has. Skip wins when both are on."""
    return "SKIP" if skip else "OVERRIDE" if override else "RENAME"


def surface_deform_settings(props: ShapeKeyProps, policy: KeyPolicy) -> SurfaceDeformSettings:
    return SurfaceDeformSettings(
        policy=policy,
        strength=props.shapekey_surface_deform_strength,
        falloff=props.shapekey_surface_deform_falloff,
        smooth_boundary=props.shapekey_smooth_boundary,
        boundary_width=props.shapekey_smooth_boundary_width,
        blur=props.shapekey_blur_iterations if props.shapekey_auto_blur_mask else 0,
        island_mode=props.shapekey_partial_island_mode,
        island_threshold=props.shapekey_partial_island_threshold,
        guard_gap=guard_gap(props),
    )


# Context modes that come back after the block. context.mode says EDIT_MESH where mode_set wants EDIT.
_RESTORED_MODES: dict[str, "ObjectModeItems"] = {"EDIT_MESH": "EDIT", "POSE": "POSE", "SCULPT": "SCULPT"}


@contextmanager
def object_mode(context: Context) -> Generator[ViewLayer]:
    """Run the block in Object Mode, then restore selection, active object and mode."""
    view_layer = context.view_layer
    assert view_layer is not None
    mode, active, selected = context.mode, view_layer.objects.active, list(context.selected_objects)
    if mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    try:
        yield view_layer
    finally:
        bpy.ops.object.select_all(action="DESELECT")
        for obj in selected:
            obj.select_set(state=True)
        view_layer.objects.active = active
        if mode in _RESTORED_MODES:
            bpy.ops.object.mode_set(mode=_RESTORED_MODES[mode])


def prepare_for_bind(obj: Object) -> tuple[bool, str | None]:
    """Fix what breaks a bind. Return (changed, name of a temporary Triangulate modifier or None)."""
    mesh = mesh_of(obj)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    needs_triangles = any(len(face.verts) > 3 for face in bm.faces)
    open_edges = [edge for edge in bm.edges if not edge.is_manifold]
    # Boundary vertices count as manifold, so an open mesh keeps its vertices. No modifier splits edges.
    if open_edges and any(not vert.is_manifold for vert in bm.verts):
        bmesh.ops.split_edges(bm, edges=open_edges)
        bm.to_mesh(mesh)
        mesh.update()
    bm.free()
    if not needs_triangles:
        return bool(open_edges), None
    name = f"TEMP_Triangulate_{obj.name}"
    if name not in obj.modifiers:
        modifier = obj.modifiers.new(name=name, type="TRIANGULATE")
        assert isinstance(modifier, TriangulateModifier)
        modifier.quad_method = "BEAUTY"
        modifier.ngon_method = "BEAUTY"
        modifier.keep_custom_normals = True  # pyright: ignore[reportAttributeAccessIssue] -- stub lacks it
    return True, name


def _preprocessed_copy(context: Context, view_layer: ViewLayer, source: Object) -> Object | None:
    """Temporary copy of source with Subdivision and Displace, or None when both are off."""
    props = nyarc_props(context)
    if not (props.shapekey_use_subdivision or props.shapekey_use_displace):
        return None
    copy = source.copy()
    copy.data = mesh_of(source).copy()
    copy.name = f"TEMP_Preprocessing_{source.name}"
    assert context.collection is not None
    context.collection.objects.link(copy)
    view_layer.objects.active = copy
    if props.shapekey_use_subdivision:
        subdivision = copy.modifiers.new(name="Temp_Subdivision", type="SUBSURF")
        assert isinstance(subdivision, SubsurfModifier)
        subdivision.levels = subdivision.render_levels = props.shapekey_subdivision_levels
        if props.shapekey_subdivision_simple:
            subdivision.subdivision_type = "SIMPLE"
    if props.shapekey_use_displace:
        displace = copy.modifiers.new(name="Temp_Displace", type="DISPLACE")
        assert isinstance(displace, DisplaceModifier)
        displace.strength = props.shapekey_displace_strength
        displace.mid_level = props.shapekey_displace_midlevel
        displace.direction = props.shapekey_displace_direction
        bpy.ops.object.modifier_apply_as_shapekey(keep_modifier=True, modifier=displace.name)
        keys = mesh_of(copy).shape_keys
        assert keys is not None
        keys.key_blocks[-1].name = "Temp_Displacement"
        keys.key_blocks[-1].value = 1.0
        copy.modifiers.remove(displace)
    return copy


@contextmanager
def bind_session(op: Operator, context: Context, source: Object) -> Generator[Object]:
    """Object Mode, a preprocessed source copy and a source ready to bind while the block runs.

    Only the source is prepared. Surface Deform checks only its bind target, so a target keeps
    its own vertices and topology. Yield the source to transfer from. Remove the copy and
    temporary modifiers after.
    """
    with object_mode(context) as view_layer:
        copy = _preprocessed_copy(context, view_layer, source)
        working = copy or source
        modifier: str | None = None
        try:
            changed, modifier = prepare_for_bind(working)
            if changed:
                op.report({"INFO"}, f"Preparing source mesh '{working.name}' for compatibility...")
                op.report({"INFO"}, f"Source mesh '{working.name}' prepared successfully")
            yield working
        finally:
            if modifier and modifier in working.modifiers:
                working.modifiers.remove(working.modifiers[modifier])
            if copy:
                # object.delete leaves the copied mesh in the file and changes the selection.
                mesh = mesh_of(copy)
                bpy.data.objects.remove(copy, do_unlink=True)
                if mesh.users == 0:
                    bpy.data.meshes.remove(mesh)


def _zero_keys(obj: Object) -> dict[str, float]:
    keys = mesh_of(obj).shape_keys
    old = {key.name: key.value for key in keys.key_blocks} if keys else {}
    for key in keys.key_blocks if keys else ():
        key.value = 0.0
    return old


def _set_values(obj: Object, values: dict[str, float]) -> None:
    keys = mesh_of(obj).shape_keys
    for name, value in values.items() if keys else ():
        if keys and name in keys.key_blocks:
            keys.key_blocks[name].value = value


def _posed_armatures(objects: tuple[Object, ...]) -> list[Armature]:
    """Armatures in pose position that deform one of objects."""
    found = {
        armature_data(mod.object)
        for obj in objects
        for mod in obj.modifiers
        if isinstance(mod, ArmatureModifier) and mod.object and mod.object.type == "ARMATURE"
    }
    return [data for data in found if data.pose_position == "POSE"]


@contextmanager
def _rest_state(source: Object, target: Object) -> Generator[ViewLayer]:
    """Zero all key values, rest the armatures and mute target modifiers while the block runs."""
    view_layer = bpy.context.view_layer
    assert view_layer is not None
    # Surface Deform writes the absolute position into the new key, so a key that is on adds its movement.
    # Values go back by name, because an override removes the old target key.
    values = [(obj, _zero_keys(obj)) for obj in (source, target)]
    # Surface Deform writes the posed position into the new key, but shape keys are rest-pose data.
    rested = _posed_armatures((source, target))
    for data in rested:
        data.pose_position = "REST"
    view_layer.update()
    # The apply runs Surface Deform alone on the original mesh, so the bind must see that mesh.
    # Mirror adds vertices and Displace moves them. The Armature modifier is in rest position, so it stays.
    muted = [mod.name for mod in target.modifiers if mod.type != "ARMATURE" and mod.show_viewport]
    for name in muted:
        target.modifiers[name].show_viewport = False
    view_layer.update()
    try:
        yield view_layer
    finally:
        for name in muted:
            if name in target.modifiers:
                target.modifiers[name].show_viewport = True
        for data in rested:
            data.pose_position = "POSE"
        for obj, old in values:
            _set_values(obj, old)


def _focus(view_layer: ViewLayer, active: Object, other: Object) -> None:
    view_layer.objects.active = active
    active.select_set(state=True)
    other.select_set(state=False)


def _bind(op: Operator, view_layer: ViewLayer, modifier: SurfaceDeformModifier, target: Object) -> bool:
    """Bind modifier on target to its source. False after an error report."""
    source = modifier.target
    assert source is not None
    _focus(view_layer, target, source)
    op.report({"INFO"}, f"Binding Surface Deform - Source: {source.name}, Target: {target.name}")
    try:
        with bpy.context.temp_override(object=target):  # pyright: ignore[reportUnknownMemberType] -- stub leaves keywords untyped
            bpy.ops.object.surfacedeform_bind(modifier=modifier.name)
        view_layer.update()
    except RuntimeError as error:
        op.report({"ERROR"}, f"Surface Deform binding failed: {error}")
        return False
    # The bind operator returns FINISHED also when it cannot bind, and then the new key has no movement.
    if not modifier.is_bound:
        cannot = f"Surface Deform cannot bind '{target.name}' to '{source.name}'. Try Robust Transfer"
        op.report({"ERROR"}, cannot)
    return modifier.is_bound


def _apply(op: Operator, view_layer: ViewLayer, source: Object, target: Object, key_name: str) -> bool:
    """Show key key_name on source, then apply the bound modifier as new key. False after an error report."""
    keys = mesh_of(source).shape_keys
    assert keys is not None
    _focus(view_layer, source, target)
    keys.key_blocks[key_name].value = 1.0
    view_layer.update()
    _focus(view_layer, target, source)
    try:
        bpy.ops.object.modifier_apply_as_shapekey(keep_modifier=False, modifier=f"SurfaceDeform_{key_name}")
    except RuntimeError as error:
        op.report({"ERROR"}, f"Modifier apply as shape key failed: {error}")
        return False
    op.report({"INFO"}, "Modifier applied as shape key successfully")
    return True


def _name_new_key(op: Operator, target: Object, key_name: str, policy: KeyPolicy) -> str:
    """Give the key that the apply made its final name. Return that name."""
    keys = mesh_of(target).shape_keys
    assert keys is not None
    new = keys.key_blocks[-1]
    if policy == "OVERRIDE":
        # The old key changes only now, so a failed transfer keeps it.
        old = keys.key_blocks.get(key_name)
        if old:
            # The old key takes the new shape, so its place in the list, slider range and drivers stay.
            set_key_movement(target, old, key_coords(new) - key_coords(keys.reference_key))
            target.shape_key_remove(new)
            op.report({"INFO"}, f"Overriding existing shape key '{key_name}' on '{target.name}'")
            return key_name
        new.name = key_name
        return key_name
    names = {key.name for key in keys.key_blocks}
    final, counter = key_name, 0
    while final in names:
        counter += 1
        final = f"{key_name}.{counter:03d}"
    new.name = final
    if final != key_name:
        op.report({"INFO"}, f"Shape key created as '{final}' (original name was taken)")
    return final


def _after_apply(
    op: Operator, target: Object, key_name: str, settings: SurfaceDeformSettings, guard: Callable[[], None]
) -> TransferResult:
    """Partial islands, Clipping Guard and smoothing mask on the new key."""
    averaged: Ints | None = None
    if settings.island_mode != "NONE":
        exclude = settings.island_mode == "EXCLUDE"
        op.report({"INFO"}, f"{'Excluding' if exclude else 'Averaging'} partially moved islands...")
        count, averaged = process_islands(target, key_name, settings.island_mode, settings.island_threshold)
        if count > 0:
            op.report({"INFO"}, f"{'Excluded' if exclude else 'Averaged'} {count} partially moved islands")
    guard()
    if not settings.smooth_boundary:
        return "DONE"
    op.report({"INFO"}, f"Generating smoothing mask for '{key_name}'...")
    islands = settings.island_threshold if settings.island_mode != "NONE" else None
    group = generate_mask(target, key_name, settings.boundary_width, settings.blur, islands)
    if group is None:
        op.report({"WARNING"}, "No boundary detected for smoothing mask")
        return "DONE"
    op.report({"INFO"}, f"Smoothing mask '{group}' created")
    if settings.island_mode == "AVERAGE" and averaged is not None and len(averaged):
        paint_mask(target, key_name, averaged)
        op.report({"INFO"}, f"Painted {len(averaged)} averaged vertices in smoothing mask (orange)")
    return MaskReady(group)


def _missing(
    op: Operator, source: Object, target: Object, key_name: str, policy: KeyPolicy
) -> TransferResult | None:
    """Result when the transfer cannot start, else None."""
    source_keys = mesh_of(source).shape_keys
    if source_keys is None or key_name not in source_keys.key_blocks:
        op.report(
            {"ERROR"},
            f"Shape key '{key_name}' not found" if source_keys else "Source object has no shape keys",
        )
        return "FAILED"
    if policy == "SKIP" and has_key(target, key_name):
        op.report({"INFO"}, f"Skipping '{key_name}' - already exists on '{target.name}'")
        return "SKIPPED"
    if policy == "OVERRIDE" and is_base_key(target, key_name):
        op.report({"ERROR"}, base_key_error(target, key_name))
        return "FAILED"
    return None


def transfer_surface_deform(
    op: Operator, source: Object, target: Object, key_name: str, settings: SurfaceDeformSettings
) -> TransferResult:
    """Transfer key key_name from source to target. Callers run this inside bind_session."""
    if (result := _missing(op, source, target, key_name, settings.policy)) is not None:
        return result
    name = f"SurfaceDeform_{key_name}"
    with _rest_state(source, target) as view_layer:
        modifier = target.modifiers.new(name=name, type="SURFACE_DEFORM")
        assert isinstance(modifier, SurfaceDeformModifier)
        modifier.target = source
        modifier.strength = settings.strength
        modifier.falloff = settings.falloff
        try:
            if not (
                _bind(op, view_layer, modifier, target) and _apply(op, view_layer, source, target, key_name)
            ):
                return "FAILED"
            final = _name_new_key(op, target, key_name, settings.policy)
            guard = partial(guard_key, op, (source, key_name), (target, final), settings.guard_gap)
            return _after_apply(op, target, final, settings, guard)
        finally:
            # A failed bind or apply leaves the modifier on the target.
            if name in target.modifiers:
                target.modifiers.remove(target.modifiers[name])
