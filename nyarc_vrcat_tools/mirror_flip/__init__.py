# Mirror Flip Tools: flip accessories and bones from one side of avatar to opposite side.

from typing import TYPE_CHECKING

import bpy
from bpy.types import ArmatureEditBones, Context, Mesh, Object, Operator, PoseBone, PropertyGroup, UILayout

from ..common import (
    OpResult,
    add_scene_pointer,
    armature_data,
    register_classes,
    remove_scene_pointer,
    set_op_props,
    unregister_classes,
)
from .mirror import BoneMirror, MeshJob, edit_armature, mesh_job, mirror_mesh_object, weighted_bone_names
from .naming import Axis

# Panel and Flip Bones redo panel show side names. Mesh flip redo panels show short names.
_AXES = [
    ("X", "X-Axis (Left ↔ Right)", "Mirror across X-axis"),
    ("Y", "Y-Axis (Front ↔ Back)", "Mirror across Y-axis"),
    ("Z", "Z-Axis (Up ↔ Down)", "Mirror across Z-axis"),
]
_SHORT_AXES = [
    ("X", "X-Axis", "Mirror across X-axis (left/right)"),
    ("Y", "Y-Axis", "Mirror across Y-axis (front/back)"),
    ("Z", "Z-Axis", "Mirror across Z-axis (up/down)"),
]
_BONES_TIP = (
    "Give mirrored mesh opposite side bones and make missing bones. "
    "When off, copy keeps vertex groups of source mesh"
)


class MirrorFlipProperties(PropertyGroup):
    """Options of Mirror Flip Tools section"""

    if TYPE_CHECKING:
        auto_detect_bones: bool
        keep_original_selected: bool
        mirror_axis: Axis
        include_children: bool
        overwrite_existing: bool
    else:
        auto_detect_bones: bpy.props.BoolProperty(name="Flip Bones Too", description=_BONES_TIP, default=True)
        keep_original_selected: bpy.props.BoolProperty(
            name="Keep Original Selected", description="Keep original objects selected after flipping"
        )
        mirror_axis: bpy.props.EnumProperty(
            name="Mirror Axis", description="Axis to mirror across", items=_AXES
        )
        include_children: bpy.props.BoolProperty(
            name="Include Child Bones",
            description="Bones Only: also flip all bones below selected bones",
            default=True,
        )
        overwrite_existing: bpy.props.BoolProperty(
            name="Overwrite Existing",
            description=(
                "Bones Only: move existing opposite side bones to their exact mirror place. "
                "When off, only missing bones are made"
            ),
            default=True,
        )


def _flip_meshes(op: Operator, context: Context, axis: Axis, *, keep: bool, with_bones: bool) -> OpResult:
    view_layer = context.view_layer
    assert view_layer is not None
    active = view_layer.objects.active
    originals = [obj for obj in context.selected_objects if obj.type == "MESH"]
    jobs = [mesh_job(obj, obj.data, axis) for obj in originals if isinstance(obj.data, Mesh)]
    # Second click must not stack second copy on first copy.
    taken = [job for job in jobs if job.new_name and job.new_name in bpy.data.objects]
    for job in taken:
        text = f"'{job.new_name}' exists already. Delete or rename it to flip '{job.obj.name}' again"
        op.report({"WARNING"}, text)
    jobs = [job for job in jobs if job not in taken]
    if not jobs:
        return {"CANCELLED"}
    # Bones go first. When armature cannot enter Edit mode, no mesh copy stays behind.
    try:
        mappings, created = _mirror_bones(context, jobs, axis) if with_bones else ({}, 0)
    except RuntimeError as error:
        op.report({"ERROR"}, str(error))
        return {"CANCELLED"}
    copies = [mirror_mesh_object(job, axis, mappings.get(job.armature, {})) for job in jobs]
    # Copies share collections of their sources, so they are in view layer.
    for obj in originals:
        obj.select_set(state=keep)
    for copy in copies:
        copy.select_set(state=True)
    view_layer.objects.active = active if keep and active else copies[0]
    bones_text = f", made {created} new bone(s)" if with_bones else ""
    op.report({"INFO"}, f"Flipped {len(copies)} mesh(es){bones_text}")
    return {"FINISHED"}


def _mirror_bones(
    context: Context, jobs: list[MeshJob], axis: Axis
) -> tuple[dict[Object | None, dict[str, str]], int]:
    """Find or make mirror bones of weighted bones. Return bone mapping per armature and new bone count."""
    weighted: dict[Object, list[tuple[list[str], list[str]]]] = {}
    for job in jobs:
        if job.armature:
            weighted.setdefault(job.armature, []).append(weighted_bone_names(job.obj, job.mesh, job.armature))
    mappings: dict[Object | None, dict[str, str]] = {}
    created = 0
    for armature, names in weighted.items():
        with edit_armature(context, armature):
            mirror = BoneMirror(armature, axis, whole_chains=True)
            mirror.mirror(name for significant, _ in names for name in significant)
            mirror.look_up(name for _, with_group in names for name in with_group)
        mappings[armature] = mirror.mapping
        created += len(mirror.created)
    return mappings, created


class _MeshFlipOptions:
    if TYPE_CHECKING:
        keep_original_selected: bool
        mirror_axis: Axis
    else:
        keep_original_selected: bpy.props.BoolProperty(
            name="Keep Original Selected", description="Keep original objects selected after operation"
        )
        mirror_axis: bpy.props.EnumProperty(
            name="Mirror Axis", description="Axis to mirror across", items=_SHORT_AXES
        )

    @classmethod
    def poll(cls, context: Context) -> bool:
        return context.mode == "OBJECT" and any(obj.type == "MESH" for obj in context.selected_objects)


class OBJECT_OT_flip_mesh(_MeshFlipOptions, Operator):
    bl_idname = "object.flip_mesh"
    bl_label = "Flip Mesh"
    bl_description = "Make mirrored copy of each selected mesh. Bones and vertex groups do not change"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context: Context) -> OpResult:
        keep = self.keep_original_selected
        return _flip_meshes(self, context, self.mirror_axis, keep=keep, with_bones=False)

    def draw(self, context: Context) -> None:
        assert self.layout is not None
        self.layout.prop(self, "mirror_axis")
        self.layout.prop(self, "keep_original_selected")


class OBJECT_OT_flip_mesh_and_bones_combined(_MeshFlipOptions, Operator):
    bl_idname = "object.flip_mesh_and_bones_combined"
    bl_label = "Flip Mesh & Bones (Combined)"
    bl_description = (
        "Make mirrored copy of each selected mesh. Its weights go to opposite "
        "side bones, and missing bones are made"
    )
    bl_options = {"REGISTER", "UNDO"}

    if TYPE_CHECKING:
        auto_detect_bones: bool
    else:
        auto_detect_bones: bpy.props.BoolProperty(name="Flip Bones Too", description=_BONES_TIP, default=True)

    def execute(self, context: Context) -> OpResult:
        keep, bones = self.keep_original_selected, self.auto_detect_bones
        return _flip_meshes(self, context, self.mirror_axis, keep=keep, with_bones=bones)

    def draw(self, context: Context) -> None:
        assert self.layout is not None
        self.layout.prop(self, "mirror_axis")
        self.layout.prop(self, "auto_detect_bones")
        self.layout.prop(self, "keep_original_selected")


def _is_selected(bone: PoseBone) -> bool:
    # Blender 5.0 moved pose selection from Bone to PoseBone. Stubs know only the old place.
    selected: bool | None = getattr(bone, "select", None)
    return bone.bone.select if selected is None else selected


def _pose_selection(obj: Object) -> tuple[list[str], str | None]:
    """Return names of selected pose bones and name of active bone."""
    assert obj.pose is not None
    active = armature_data(obj).bones.active
    return [bone.name for bone in obj.pose.bones if _is_selected(bone)], active.name if active else None


def _edit_selection(edit_bones: ArmatureEditBones) -> tuple[list[str], str | None]:
    active = edit_bones.active
    return [bone.name for bone in edit_bones if bone.select], active.name if active else None


class ARMATURE_OT_flip_bones(Operator):
    bl_idname = "armature.flip_bones"
    bl_label = "Flip Bones"
    bl_description = (
        "Make or update opposite side bones for selected bones. "
        "Select bones in Edit Mode or Pose Mode. No mesh is necessary"
    )
    bl_options = {"REGISTER", "UNDO"}

    if TYPE_CHECKING:
        mirror_axis: Axis
        include_children: bool
        overwrite_existing: bool
    else:
        mirror_axis: bpy.props.EnumProperty(
            name="Mirror Axis", description="Axis to mirror across", items=_AXES
        )
        include_children: bpy.props.BoolProperty(
            name="Include Child Bones", description="Also flip all bones below selected bones", default=True
        )
        overwrite_existing: bpy.props.BoolProperty(
            name="Overwrite Existing",
            description=(
                "Move existing opposite side bones to their exact mirror place. "
                "When off, only missing bones are made"
            ),
            default=True,
        )

    @classmethod
    def poll(cls, context: Context) -> bool:
        obj = context.active_object
        modes = {"OBJECT", "EDIT_ARMATURE", "POSE"}
        return obj is not None and obj.type == "ARMATURE" and context.mode in modes

    def execute(self, context: Context) -> OpResult:
        obj = context.active_object
        assert obj is not None
        # Edit mode does not show pose selection on Blender 5, so read it before mode change.
        pose_selection = _pose_selection(obj) if context.mode == "POSE" else None
        try:
            with edit_armature(context, obj):
                mirror = BoneMirror(obj, self.mirror_axis, whole_chains=False)
                selection = _edit_selection(mirror.edit_bones) if pose_selection is None else pose_selection
                names = self._flip(mirror, *selection)
        except RuntimeError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        if not names:
            self.report({"ERROR"}, "No bones selected. Select bones in Edit Mode or Pose Mode")
            return {"CANCELLED"}
        if mirror.created or mirror.updated:
            centred = sum(1 for name in names if mirror.mapping.get(name) == name)
            kept = f", {centred} centre bone(s) kept" if centred else ""
            counts = f"{len(mirror.created)} new, {len(mirror.updated)} updated{kept}"
            self.report({"INFO"}, f"Flipped bones: {counts}")
            return {"FINISHED"}
        if targets := mirror.targets(names):
            self.report({"INFO"}, f"{len(targets)} bone(s) have mirror bones already. Nothing changed")
        else:
            self.report({"WARNING"}, "Selected bones are on mirror plane. Nothing to flip")
        return {"CANCELLED"}

    def _flip(self, mirror: BoneMirror, names: list[str], active_name: str | None) -> list[str]:
        if self.include_children:
            children = [child.name for name in names for child in mirror.edit_bones[name].children_recursive]
            names = list(dict.fromkeys(names + children))
        names = mirror.sources_only(names, active_name)
        mirror.mirror(names, overwrite=self.overwrite_existing)
        if mirror.created or mirror.updated:
            # Flipped bones become selection, same as Blender's Symmetrize.
            targets = mirror.targets(names)
            for bone in mirror.edit_bones:
                bone.select = bone.select_head = bone.select_tail = bone.name in targets
        return names

    def draw(self, context: Context) -> None:
        assert self.layout is not None
        self.layout.prop(self, "mirror_axis")
        self.layout.prop(self, "include_children")
        self.layout.prop(self, "overwrite_existing")


def _mesh_hint(context: Context) -> str:
    if context.mode != "OBJECT":
        return "Go to Object Mode to flip meshes"
    count = sum(1 for obj in context.selected_objects if obj.type == "MESH")
    return f"Will flip: {count} mesh(es)" if count else "Select meshes to flip"


def _bone_hint(context: Context) -> str:
    obj = context.active_object
    if obj is None or obj.type != "ARMATURE":
        return "Select armature, then its bones"
    match context.mode:
        case "EDIT_ARMATURE":
            count = sum(1 for bone in armature_data(obj).edit_bones if bone.select)
        case "POSE":
            count = len(context.selected_pose_bones or ())
        case _:
            return "Uses bones selected in Edit Mode"
    return f"Will flip: {count} selected bone(s)" if count else "Select bones to flip"


def draw_ui(layout: UILayout, context: Context) -> None:
    props: MirrorFlipProperties = getattr(context.scene, "mirror_flip_props")  # noqa: B009 -- added at register
    layout.prop(props, "mirror_axis", text="Axis")

    col = layout.box().column(align=True)
    col.label(text="Mesh with Bones", icon="MESH_DATA")
    row = col.row(align=True)
    row.scale_y = 1.2
    op = row.operator("object.flip_mesh_and_bones_combined", text="Flip to Other Side", icon="MOD_MIRROR")
    auto, keep = props.auto_detect_bones, props.keep_original_selected
    set_op_props(op, auto_detect_bones=auto, keep_original_selected=keep, mirror_axis=props.mirror_axis)
    col.label(text=_mesh_hint(context), icon="INFO")
    col.prop(props, "auto_detect_bones")
    col.prop(props, "keep_original_selected")

    col = layout.box().column(align=True)
    col.label(text="Bones Only", icon="BONE_DATA")
    row = col.row(align=True)
    row.scale_y = 1.2
    op = row.operator("armature.flip_bones", text="Flip Selected Bones", icon="MOD_MIRROR")
    children, overwrite = props.include_children, props.overwrite_existing
    set_op_props(op, mirror_axis=props.mirror_axis, include_children=children, overwrite_existing=overwrite)
    col.label(text=_bone_hint(context), icon="INFO")
    col.prop(props, "include_children")
    col.prop(props, "overwrite_existing")


_CLASSES = (MirrorFlipProperties, OBJECT_OT_flip_mesh, ARMATURE_OT_flip_bones,
            OBJECT_OT_flip_mesh_and_bones_combined)


def register() -> None:
    register_classes(_CLASSES)
    add_scene_pointer("mirror_flip_props", MirrorFlipProperties)


def unregister() -> None:
    remove_scene_pointer("mirror_flip_props")
    unregister_classes(_CLASSES)
