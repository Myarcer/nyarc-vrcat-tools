# Mirror Flip Tools: flip accessories and bones from one side of avatar to opposite side.

from typing import TYPE_CHECKING

import bpy
from bpy.types import ArmatureEditBones, Context, Mesh, Object, Operator, PropertyGroup, UILayout, ViewLayer

from ..common import (
    OpResult,
    add_scene_pointer,
    armature_data,
    register_classes,
    remove_scene_pointer,
    scene_of,
    set_op_props,
    unregister_classes,
)
from .mirror import (
    BoneMirror,
    MeshJob,
    armature_of,
    edit_armature,
    is_pose_bone_selected,
    mirror_mesh_object,
    mirrored_object_name,
    weighted_bone_names,
)
from .naming import Axis

# Panel and Flip Bones redo panel show side names. Mesh flip redo panels show short names.
_AXIS_ITEMS = [
    ("X", "X-Axis (Left ↔ Right)", "Mirror across X-axis"),
    ("Y", "Y-Axis (Front ↔ Back)", "Mirror across Y-axis"),
    ("Z", "Z-Axis (Up ↔ Down)", "Mirror across Z-axis"),
]
_SHORT_AXIS_ITEMS = [
    ("X", "X-Axis", "Mirror across X-axis (left/right)"),
    ("Y", "Y-Axis", "Mirror across Y-axis (front/back)"),
    ("Z", "Z-Axis", "Mirror across Z-axis (up/down)"),
]
_AUTO_BONES_DESCRIPTION = (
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
        auto_detect_bones: bpy.props.BoolProperty(
            name="Flip Bones Too", description=_AUTO_BONES_DESCRIPTION, default=True
        )
        keep_original_selected: bpy.props.BoolProperty(
            name="Keep Original Selected",
            description="Keep original objects selected after flipping",
            default=False,
        )
        mirror_axis: bpy.props.EnumProperty(
            name="Mirror Axis", description="Axis to mirror across", items=_AXIS_ITEMS, default="X"
        )
        include_children: bpy.props.BoolProperty(
            name="Include Child Bones",
            description="Bones Only: also flip all bones below selected bones",
            default=True,
        )
        overwrite_existing: bpy.props.BoolProperty(
            name="Overwrite Existing",
            description=(
                "Bones Only: move existing opposite side bones to their exact mirror "
                "place. When off, only missing bones are made"
            ),
            default=True,
        )


def _props(context: Context) -> MirrorFlipProperties:
    return getattr(scene_of(context), "mirror_flip_props")  # noqa: B009 -- added at register, stubs do not know it


def _mesh_jobs(op: Operator, context: Context, axis: Axis) -> list[MeshJob]:
    jobs: list[MeshJob] = []
    for obj in context.selected_objects:
        mesh = obj.data
        if not isinstance(mesh, Mesh):
            continue
        armature = armature_of(obj)
        new_name = mirrored_object_name(obj, mesh, armature, axis)
        # Second click must not stack second copy on first copy.
        if new_name and new_name in bpy.data.objects:
            op.report(
                {"WARNING"}, f"'{new_name}' exists already. Delete or rename it to flip '{obj.name}' again"
            )
            continue
        jobs.append(MeshJob(obj, mesh, armature, new_name))
    return jobs


def _mirror_job_bones(context: Context, jobs: list[MeshJob], axis: Axis) -> list[BoneMirror]:
    """Find or make mirror bones of weighted bones of each mesh, one BoneMirror per armature."""
    requests: dict[Object, tuple[list[str], list[str]]] = {}
    for job in jobs:
        if job.armature is not None:
            significant, with_group = weighted_bone_names(job.obj, job.mesh, job.armature)
            entry = requests.setdefault(job.armature, ([], []))
            entry[0].extend(significant)
            entry[1].extend(with_group)
    mirrors: list[BoneMirror] = []
    for armature, (significant, with_group) in requests.items():
        with edit_armature(context, armature):
            mirror = BoneMirror(armature, axis, whole_chains=True)
            mirror.mirror(significant)
            mirror.look_up(with_group)
        mirrors.append(mirror)
    return mirrors


def _flip_meshes(
    op: Operator, context: Context, axis: Axis, *, keep_selected: bool, with_bones: bool
) -> OpResult:
    view_layer = context.view_layer
    assert view_layer is not None
    originals = [obj for obj in context.selected_objects if obj.type == "MESH"]
    original_active = view_layer.objects.active
    jobs = _mesh_jobs(op, context, axis)
    if not jobs:
        return {"CANCELLED"}
    # Bones go first. When armature cannot enter Edit mode, no mesh copy stays behind.
    try:
        mirrors = _mirror_job_bones(context, jobs, axis) if with_bones else []
    except RuntimeError as error:
        op.report({"ERROR"}, str(error))
        return {"CANCELLED"}
    mappings: dict[Object | None, dict[str, str]] = {mirror.armature: mirror.mapping for mirror in mirrors}
    copies = [mirror_mesh_object(job, axis, mappings.get(job.armature, {})) for job in jobs]
    _select_copies(view_layer, originals, copies, original_active, keep_selected=keep_selected)
    created = sum(len(mirror.created) for mirror in mirrors)
    bones_text = f", made {created} new bone(s)" if with_bones else ""
    op.report({"INFO"}, f"Flipped {len(copies)} mesh(es){bones_text}")
    return {"FINISHED"}


def _select_copies(
    view_layer: ViewLayer,
    originals: list[Object],
    copies: list[Object],
    active: Object | None,
    *,
    keep_selected: bool,
) -> None:
    if not keep_selected:
        for obj in originals:
            obj.select_set(state=False)
    for copy in copies:
        if copy.name in view_layer.objects:
            copy.select_set(state=True)
    if keep_selected and active:
        view_layer.objects.active = active
    elif copies[0].name in view_layer.objects:
        view_layer.objects.active = copies[0]


class _MeshFlipOptions:
    if TYPE_CHECKING:
        keep_original_selected: bool
        mirror_axis: Axis
    else:
        keep_original_selected: bpy.props.BoolProperty(
            name="Keep Original Selected",
            description="Keep original objects selected after operation",
            default=False,
        )
        mirror_axis: bpy.props.EnumProperty(
            name="Mirror Axis", description="Axis to mirror across", items=_SHORT_AXIS_ITEMS, default="X"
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
        return _flip_meshes(self, context, self.mirror_axis, keep_selected=keep, with_bones=False)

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
        auto_detect_bones: bpy.props.BoolProperty(
            name="Flip Bones Too", description=_AUTO_BONES_DESCRIPTION, default=True
        )

    def execute(self, context: Context) -> OpResult:
        keep = self.keep_original_selected
        return _flip_meshes(
            self, context, self.mirror_axis, keep_selected=keep, with_bones=self.auto_detect_bones
        )

    def draw(self, context: Context) -> None:
        assert self.layout is not None
        self.layout.prop(self, "mirror_axis")
        self.layout.prop(self, "auto_detect_bones")
        self.layout.prop(self, "keep_original_selected")


def _pose_selection(obj: Object) -> tuple[list[str], str | None]:
    """Return names of selected pose bones and name of active bone."""
    pose = obj.pose
    assert pose is not None
    active = armature_data(obj).bones.active
    return [bone.name for bone in pose.bones if is_pose_bone_selected(bone)], active.name if active else None


def _edit_selection(edit_bones: ArmatureEditBones) -> tuple[list[str], str | None]:
    active = edit_bones.active
    return [bone.name for bone in edit_bones if bone.select], active.name if active else None


def _targets(mirror: BoneMirror, names: list[str]) -> set[str]:
    """Return mirror bones of named bones, without centre bones."""
    return {mirror.mapping[name] for name in names if mirror.mapping.get(name, name) != name}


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
            name="Mirror Axis", description="Axis to mirror across", items=_AXIS_ITEMS, default="X"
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
        return (
            obj is not None and obj.type == "ARMATURE" and context.mode in {"OBJECT", "EDIT_ARMATURE", "POSE"}
        )

    def execute(self, context: Context) -> OpResult:
        obj = context.active_object
        assert obj is not None
        # Edit mode does not show pose selection on Blender 5, so read it before mode change.
        pose_selection = _pose_selection(obj) if context.mode == "POSE" else None
        try:
            with edit_armature(context, obj):
                mirror = BoneMirror(obj, self.mirror_axis, whole_chains=False)
                names = self._flip(mirror, pose_selection or _edit_selection(mirror.edit_bones))
        except RuntimeError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        if not names:
            self.report({"ERROR"}, "No bones selected. Select bones in Edit Mode or Pose Mode")
            return {"CANCELLED"}
        return self._report_result(mirror, names)

    def _flip(self, mirror: BoneMirror, selection: tuple[list[str], str | None]) -> list[str]:
        """Mirror selected bones. Return names of source bones."""
        names, active_name = selection
        if not names:
            return names
        if self.include_children:
            children = [child.name for name in names for child in mirror.edit_bones[name].children_recursive]
            names = list(dict.fromkeys(names + children))
        names = mirror.sources_only(names, active_name)
        mirror.mirror(names, overwrite=self.overwrite_existing)
        if mirror.created or mirror.updated:
            # Flipped bones become selection, same as Blender's Symmetrize.
            targets = _targets(mirror, names)
            for bone in mirror.edit_bones:
                bone.select = bone.select_head = bone.select_tail = bone.name in targets
        return names

    def _report_result(self, mirror: BoneMirror, names: list[str]) -> OpResult:
        targets = _targets(mirror, names)
        if not mirror.created and not mirror.updated:
            if targets:
                self.report({"INFO"}, f"{len(targets)} bone(s) have mirror bones already. Nothing changed")
            else:
                self.report({"WARNING"}, "Selected bones are on mirror plane. Nothing to flip")
            return {"CANCELLED"}
        centred = sum(1 for name in names if mirror.mapping.get(name) == name)
        centred_text = f", {centred} centre bone(s) kept" if centred else ""
        self.report(
            {"INFO"}, f"Flipped bones: {len(mirror.created)} new, {len(mirror.updated)} updated{centred_text}"
        )
        return {"FINISHED"}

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
    props = _props(context)
    layout.prop(props, "mirror_axis", text="Axis")

    col = layout.box().column(align=True)
    col.label(text="Mesh with Bones", icon="MESH_DATA")
    row = col.row(align=True)
    row.scale_y = 1.2
    op = row.operator(
        OBJECT_OT_flip_mesh_and_bones_combined.bl_idname, text="Flip to Other Side", icon="MOD_MIRROR"
    )
    set_op_props(
        op,
        auto_detect_bones=props.auto_detect_bones,
        keep_original_selected=props.keep_original_selected,
        mirror_axis=props.mirror_axis,
    )
    col.label(text=_mesh_hint(context), icon="INFO")
    col.prop(props, "auto_detect_bones")
    col.prop(props, "keep_original_selected")

    col = layout.box().column(align=True)
    col.label(text="Bones Only", icon="BONE_DATA")
    row = col.row(align=True)
    row.scale_y = 1.2
    op = row.operator(ARMATURE_OT_flip_bones.bl_idname, text="Flip Selected Bones", icon="MOD_MIRROR")
    set_op_props(
        op,
        mirror_axis=props.mirror_axis,
        include_children=props.include_children,
        overwrite_existing=props.overwrite_existing,
    )
    col.label(text=_bone_hint(context), icon="INFO")
    col.prop(props, "include_children")
    col.prop(props, "overwrite_existing")


_CLASSES = (
    MirrorFlipProperties,
    OBJECT_OT_flip_mesh,
    ARMATURE_OT_flip_bones,
    OBJECT_OT_flip_mesh_and_bones_combined,
)


def register() -> None:
    register_classes(_CLASSES)
    add_scene_pointer("mirror_flip_props", MirrorFlipProperties)


def unregister() -> None:
    remove_scene_pointer("mirror_flip_props")
    unregister_classes(_CLASSES)
