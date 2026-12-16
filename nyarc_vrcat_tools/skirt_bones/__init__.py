# Skirt Bones: one PhysBone chain per skirt flap under SkirtRoot, plus smooth weights.

from typing import TYPE_CHECKING, cast

import bpy
from bpy.types import Context, Object, Operator, UILayout

from ..common import OpResult, armature_data, nyarc_props, register_classes, unregister_classes
from .rig import build_bones, check_armature, plan_chains, weight_skirt
from .scan import Settings, SkirtError, guess_parent_bone, skirt_armature, skirt_frame, skirt_mesh

if TYPE_CHECKING:
    from ..props import NyarcToolsProperties


class SkirtProps:
    """Skirt Bones part of NyarcToolsProperties"""

    if TYPE_CHECKING:
        skirt_parent_bone: str
        skirt_shape_key: str
        skirt_only_selected: bool
        skirt_segments: int
        skirt_auto_detect: bool
        skirt_even_chains: int
        skirt_sensitivity: float
        skirt_scan_height: float
        skirt_min_flap_deg: float
        skirt_max_gap_deg: float
        skirt_waist_blend: float
        skirt_last_result: str
    else:
        skirt_parent_bone: bpy.props.StringProperty(
            name="Parent Bone", description="Bone that holds the skirt. Empty: the hip bone"
        )
        skirt_shape_key: bpy.props.StringProperty(
            name="Shape Key", description="Shape key that the avatar shows in Unity. Empty: the base shape"
        )
        skirt_only_selected: bpy.props.BoolProperty(
            name="Only Selected Faces",
            description=(
                "Scan only the faces selected in Edit Mode. Use it for a dress: select the skirt part. "
                "Other parts below the waist follow the nearest skirt face"
            ),
        )
        skirt_segments: bpy.props.IntProperty(
            name="Bones per Chain",
            description="Deform bones in each chain, from waist to hem. An end bone comes on top",
            default=3,
            min=1,
            max=8,
        )
        skirt_auto_detect: bpy.props.BoolProperty(
            name="Find Pleat Folds",
            description="One chain between two pleat folds. Off, or fewer than 4 folds: chains spread evenly",
            default=True,
        )
        skirt_even_chains: bpy.props.IntProperty(
            name="Chain Count",
            description="Chain count for a skirt without pleats",
            default=12,
            min=4,
            max=48,
        )
        skirt_sensitivity: bpy.props.FloatProperty(
            name="Fold Depth",
            description=(
                "Smallest pleat fold depth, as a fraction of the skirt radius. "
                "Lower finds shallow pleats, higher ignores wrinkles"
            ),
            default=0.02,
            min=0.002,
            max=0.2,
            precision=4,
        )
        skirt_scan_height: bpy.props.FloatProperty(
            name="Scan Height",
            description="Height where the scan looks for pleats, from waist (0) to hem (1)",
            default=0.5,
            min=0.1,
            max=0.9,
            subtype="FACTOR",
        )
        skirt_min_flap_deg: bpy.props.FloatProperty(
            name="Smallest Pleat",
            description="Folds closer than this angle in degrees count as one",
            default=6.0,
            min=1.0,
            max=45.0,
        )
        skirt_max_gap_deg: bpy.props.FloatProperty(
            name="Widest Flap",
            description="A flap wider than this angle in degrees gets more chains",
            default=35.0,
            min=10.0,
            max=120.0,
        )
        skirt_waist_blend: bpy.props.FloatProperty(
            name="Waist Blend",
            description="Part of the skirt height where the waistband blends from body bones to skirt bones",
            default=0.3,
            min=0.0,
            max=1.0,
            subtype="FACTOR",
        )
        skirt_last_result: bpy.props.StringProperty(name="Last Result", default="")

    def skirt_settings(self) -> Settings:
        return Settings(
            segments=self.skirt_segments,
            scan_height=self.skirt_scan_height,
            sensitivity=self.skirt_sensitivity,
            min_flap_deg=self.skirt_min_flap_deg,
            max_gap_deg=self.skirt_max_gap_deg,
            even_chains=self.skirt_even_chains,
            auto_detect=self.skirt_auto_detect,
            only_selected=self.skirt_only_selected,
            waist_blend=self.skirt_waist_blend,
        )


def add_skirt_bones(context: Context, skirt: Object, parent_bone: str, settings: Settings, shape: str) -> str:
    """Add the chains and weight the skirt. Return the result text. Empty parent_bone means the hip bone."""
    armature = skirt_armature(skirt)
    parent = parent_bone or guess_parent_bone(armature)
    if not parent:
        raise SkirtError("No hip bone found. Set the Parent Bone.")
    check_armature(context, armature, parent)
    frame = skirt_frame(skirt, shape or None, only_selected=settings.only_selected)
    layout, chains = plan_chains(frame, settings)
    build_bones(context, armature, parent, chains)
    count = weight_skirt(skirt, parent, settings, frame)
    match layout.layout:
        case "pleats":
            return f"{layout.folds} folds found, {len(chains)} chains, {count} vertices weighted"
        case "even":
            return f"{len(chains)} chains spread evenly, {count} vertices weighted"


def _skirt(context: Context) -> Object | None:
    obj = context.active_object
    return obj if obj is not None and obj.type == "MESH" else None


class OBJECT_OT_nyarc_add_skirt_bones(Operator):
    """Add bone chains between the pleat folds under the parent bone, then weight the skirt to them"""

    bl_idname = "object.nyarc_add_skirt_bones"
    bl_label = "Add Skirt Bones"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context: Context) -> bool:
        return context.mode == "OBJECT" and _skirt(context) is not None

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        skirt = _skirt(context)
        assert skirt is not None
        try:
            result = add_skirt_bones(
                context, skirt, props.skirt_parent_bone, props.skirt_settings(), props.skirt_shape_key
            )
        except SkirtError as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        props.skirt_last_result = result
        self.report({"INFO"}, result)
        return {"FINISHED"}


def _draw_scan(layout: UILayout, props: "NyarcToolsProperties") -> None:
    box = layout.box()
    box.prop(props, "skirt_auto_detect")
    col = box.column()
    col.enabled = props.skirt_auto_detect
    col.prop(props, "skirt_sensitivity")
    col.prop(props, "skirt_scan_height")
    col.prop(props, "skirt_min_flap_deg")
    col.prop(props, "skirt_max_gap_deg")
    box.prop(props, "skirt_even_chains")


def draw_ui(layout: UILayout, context: Context) -> None:
    props = nyarc_props(context)
    skirt = _skirt(context)
    if skirt is None:
        layout.label(text="Select the skirt mesh", icon="INFO")
        return
    # Stubs leave out None.
    armature = cast("Object | None", skirt.find_armature())
    layout.label(text=skirt.name, icon="MESH_DATA")
    if armature is None:
        layout.label(text="The skirt has no Armature modifier", icon="ERROR")
        return
    layout.prop_search(props, "skirt_parent_bone", armature_data(armature), "bones")
    if not props.skirt_parent_bone:
        layout.label(text=f"Empty: {guess_parent_bone(armature) or 'no hip bone found'}", icon="BONE_DATA")
    mesh = skirt_mesh(skirt)
    if mesh.shape_keys:
        layout.prop_search(props, "skirt_shape_key", mesh.shape_keys, "key_blocks")
    row = layout.row()
    row.prop(props, "skirt_only_selected")
    if props.skirt_only_selected:
        row.label(text=f"{sum(vert.select for vert in mesh.vertices)} vertices")
    layout.prop(props, "skirt_segments")
    _draw_scan(layout, props)
    layout.prop(props, "skirt_waist_blend")
    layout.operator(OBJECT_OT_nyarc_add_skirt_bones.bl_idname, icon="BONE_DATA")
    if props.skirt_last_result:
        layout.label(text=props.skirt_last_result, icon="CHECKMARK")


_CLASSES = (OBJECT_OT_nyarc_add_skirt_bones,)


def register() -> None:
    register_classes(_CLASSES)


def unregister() -> None:
    unregister_classes(_CLASSES)
