# Pose history: each Apply as Rest Pose stores the pose it applied, so the panel can go back to an older rest.
# Entries live in shape key names on a small helper mesh. Its Armature modifier is the only link to the rig.
# Each entry holds the inverse of its pose, flattened to inherit_scale NONE.

import base64
import json
import time
import uuid
import zlib
from datetime import datetime
from typing import TYPE_CHECKING, Literal, NotRequired, TypedDict, cast

import bpy
from bpy.types import ArmatureModifier, Context, Event, Mesh, Object, Operator, UILayout, WindowManager
from mathutils import Matrix, Quaternion, Vector

from ..common import OpResult, armature_data, nyarc_props
from .flatten import (
    BoneTransform,
    InheritScale,
    flatten_bone_transforms_for_save,
    is_identity,
    posed_bone_names,
    prepare_bones_for_flattened_load,
)
from .preset_store import save_preset_to_file, sync_preset_list
from .unit_scale import SOURCE_WORLD_SCALE_KEY, armature_world_scale


class HistoryEntry(TypedDict):
    id: str
    timestamp: str
    type: str
    bone_count: int
    name: str
    bones: dict[str, BoneTransform]
    inherit_scale_state: dict[str, InheritScale]


class PoseHistory(TypedDict):
    version: str
    entries: list[HistoryEntry]


# Stored entry: name, type, bones as [location, rotation, scale, inherit_scale], modes kept for shear.
class _Payload(TypedDict):
    n: str
    t: str
    b: dict[str, tuple[list[float], list[float], list[float], InheritScale]]
    s: NotRequired[dict[str, InheritScale]]


_MESH_PREFIX = "VRCAT_PoseHistory"
# Blender cuts longer shape key names.
_NAME_LIMIT = 63
_MAX_ENTRIES = 100
_BASE64_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=")


# ---- Storage ----


def is_history_mesh(obj: Object) -> bool:
    return obj.type == "MESH" and _MESH_PREFIX in obj.name


def _linked_meshes(armature: Object) -> list[Object]:
    return [
        obj
        for obj in bpy.data.objects
        if is_history_mesh(obj)
        and any(isinstance(mod, ArmatureModifier) and mod.object == armature for mod in obj.modifiers)
    ]


def _key_names(obj: Object) -> list[str]:
    mesh = obj.data
    assert isinstance(mesh, Mesh)
    keys = mesh.shape_keys
    return [block.name for block in keys.key_blocks] if keys else []


def _find_history_mesh(armature: Object) -> Object | None:
    for obj in _linked_meshes(armature):
        if any(name.startswith(("V_", "VRCAT_")) for name in _key_names(obj)):
            return obj
    return None


def has_shape_key_pose_history(armature: Object) -> bool:
    return _find_history_mesh(armature) is not None


def get_pose_history(armature: Object) -> PoseHistory:
    obj = _find_history_mesh(armature)
    return {"version": "2.0", "entries": _read_entries(obj) if obj else []}


def get_pose_history_list(armature: Object) -> list[tuple[str, str, str, str]]:
    """Rows for the panel: (id, name, timestamp, type)."""
    return [(e["id"], e["name"], e["timestamp"], e["type"]) for e in get_pose_history(armature)["entries"]]


def _is_name_key(name: str) -> bool:
    """True for the custom name key V_{id}_NAME_{name}. Data keys hold the bone count in that place."""
    parts = name.split("_", 3)
    return len(parts) >= 3 and parts[0] == "V" and parts[2] == "NAME"


def _part_number(name: str) -> int:
    number = name.split("__P", 1)[1].split("_")[0]
    return int(number) if number.isdecimal() else 0


def _decode(text: str) -> _Payload | None:
    if len(text) < 4 or not set(text) <= _BASE64_CHARS:
        return None
    try:
        packed = base64.b64decode(text + "=" * (-len(text) % 4))
        raw: object = json.loads(zlib.decompress(packed)) if len(packed) >= 10 else None
    except (zlib.error, ValueError):
        return None
    if not isinstance(raw, dict) or "b" not in raw or "n" not in raw:
        return None
    return cast("_Payload", raw)


def _timestamp(time_keys: list[str]) -> str:
    if time_keys:
        hex_time = time_keys[0].split("_T_")[1]
        if hex_time and all(c in "0123456789abcdefABCDEF" for c in hex_time):
            return datetime.fromtimestamp(int(hex_time, 16)).isoformat()
    return datetime.now().isoformat()


def _parse_entry(names: list[str]) -> HistoryEntry | None:
    """Build one entry from its keys.

    Keys: V_{id}_{count}_T_{hex time}, V_{id}_{count}___P{NN}_{data} for each part, V_{id}_NAME_{name}.
    """
    name_keys = [name for name in names if _is_name_key(name)]
    data_keys = [name for name in names if not _is_name_key(name)]
    parts = sorted((name for name in data_keys if "__P" in name), key=_part_number)
    head = parts[0].split("_") if parts else []
    if len(head) < 4 or not head[2].isdecimal():
        return None
    payload = _decode("".join(name.split("__P", 1)[1].partition("_")[2] for name in parts))
    if payload is None:
        return None
    bones: dict[str, BoneTransform] = {
        bone: {"location": loc, "rotation_quaternion": rot, "scale": scale, "inherit_scale": mode}
        for bone, (loc, rot, scale, mode) in payload["b"].items()
    }
    if not bones:
        return None
    custom_name = name_keys[0].partition("_NAME_")[2] if name_keys else ""
    return {
        "id": head[1],
        "timestamp": _timestamp([name for name in data_keys if "_T_" in name]),
        # Key names do not hold the type, so every entry loads as manual.
        "type": "manual",
        "bone_count": len(bones),
        "name": custom_name or payload["n"],
        "bones": bones,
        "inherit_scale_state": payload.get("s", {}),
    }


def _read_entries(obj: Object) -> list[HistoryEntry]:
    groups: dict[str, list[str]] = {}
    for name in _key_names(obj):
        if name.startswith("V_"):
            groups.setdefault(name.split("_")[1], []).append(name)
    entries = [entry for names in groups.values() if (entry := _parse_entry(names)) is not None]
    entries.sort(key=_id_number)
    return entries


def _id_number(entry: HistoryEntry) -> int:
    return int(entry["id"]) if entry["id"].isdecimal() else 9999


def _create_history_mesh(armature: Object) -> Object:
    name = f"{_MESH_PREFIX}_{uuid.uuid4().hex[:12]}"
    mesh = bpy.data.meshes.new(name + "_mesh")
    mesh.vertices.add(2)
    mesh.vertices[1].co = (0.0, 0.0, 0.001)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    if armature.users_collection:
        armature.users_collection[0].objects.link(obj)
    modifier = obj.modifiers.new(name="ArmatureLink", type="ARMATURE")
    assert isinstance(modifier, ArmatureModifier)
    modifier.object = armature
    obj["VRCAT_METADATA"] = True
    obj["VRCAT_VERSION"] = "2.0"
    obj["VRCAT_STORAGE_TYPE"] = "pose_history"
    return obj


def _reset_history_mesh(obj: Object, armature: Object) -> None:
    # The mesh stays visible but tiny at the armature, so a user can find and delete it.
    obj.hide_viewport = False
    obj.hide_render = True
    obj.hide_select = False
    view_layer = bpy.context.view_layer
    if view_layer is not None and obj.name in view_layer.objects:
        obj.hide_set(state=False)
    obj.scale = (0.001, 0.001, 0.001)
    obj.display_type = "WIRE"
    obj.location = armature.location


def _entry_key_names(entry_id: int, bone_count: int, data: str) -> list[str]:
    base = f"V_{entry_id}_{bone_count}_"
    room = _NAME_LIMIT - len(base) - len("__P00_")
    chunks = [data[i : i + room] for i in range(0, len(data), room)]
    return [f"{base}T_{int(time.time()):x}"] + [f"{base}__P{i:02d}_{chunk}" for i, chunk in enumerate(chunks)]


def _remove_keys(obj: Object, prefixes: tuple[str, ...]) -> None:
    mesh = obj.data
    assert isinstance(mesh, Mesh)
    if mesh.shape_keys is None:
        return
    for block in [b for b in mesh.shape_keys.key_blocks if b.name.startswith(prefixes)]:
        obj.shape_key_remove(block)


def _drop_old_entries(obj: Object) -> None:
    entries = _read_entries(obj)
    # Newest first, and entries from the same second sort by id. Entry 1 holds the original pose, so it stays.
    entries.sort(key=lambda e: (e["id"] == "1", e["timestamp"], _id_number(e)), reverse=True)
    for entry in entries[_MAX_ENTRIES:]:
        _remove_keys(obj, (f"V_{entry['id']}_", f"VRCAT_{entry['id']}_"))


def save_pose_history_snapshot(
    armature: Object, snapshot_name: str = "Pose", history_type: str = "manual"
) -> bool:
    """Store the inverse of the current pose as a new entry. False when the pose cannot be flattened."""
    names = posed_bone_names(armature)
    if not names:
        return True
    flat = flatten_bone_transforms_for_save(armature, names)
    if not flat:
        return False
    stored: dict[str, tuple[list[float], list[float], list[float], InheritScale]] = {}
    for bone, transform in flat.items():
        rotation = Quaternion(transform["rotation_quaternion"]).inverted()
        stored[bone] = (
            [-c for c in transform["location"]],
            [rotation.w, rotation.x, rotation.y, rotation.z],
            [1.0 / s if abs(s) > 0.0001 else 1.0 for s in transform["scale"]],
            "FULL",
        )
    payload: _Payload = {
        "n": snapshot_name,
        "t": history_type,
        "b": stored,
        # Bones with shear from their parent keep their own inherit_scale. Load and export read this.
        "s": {bone: t["inherit_scale"] for bone, t in flat.items() if "inherit_scale" in t},
    }
    data = base64.b64encode(zlib.compress(json.dumps(payload, separators=(",", ":")).encode())).decode(
        "ascii"
    )
    # After a cleanup the entry count is below the highest id, so only the highest id gives a free one.
    entries = get_pose_history(armature)["entries"]
    entry_id = max((int(e["id"]) for e in entries if e["id"].isdecimal()), default=0) + 1
    obj = _find_history_mesh(armature) or _create_history_mesh(armature)
    _reset_history_mesh(obj, armature)
    if not _key_names(obj):
        obj.shape_key_add(name="Basis")
    for key_name in _entry_key_names(entry_id, len(stored), data):
        obj.shape_key_add(name=key_name)
    _drop_old_entries(obj)
    return True


# ---- Revert and export ----


def _chain(entries: list[HistoryEntry], target: HistoryEntry) -> list[HistoryEntry]:
    """The target and every later entry, newest first. Their inverses compose back to the target state."""
    ordered = sorted(entries, key=lambda e: e["timestamp"])
    start = next(i for i, e in enumerate(ordered) if e["id"] == target["id"])
    return ordered[start:][::-1]


def _compose(chain: list[HistoryEntry], bone: str) -> tuple[Vector, Quaternion, Vector]:
    location = Vector((0.0, 0.0, 0.0))
    rotation = Quaternion((1.0, 0.0, 0.0, 0.0))
    scale = Vector((1.0, 1.0, 1.0))
    for entry in chain:
        data = entry["bones"].get(bone)
        if data is None:
            continue
        location += Vector(data["location"])
        rotation = Quaternion(data["rotation_quaternion"]) @ rotation
        factor = Vector(data["scale"])
        scale = Vector((scale.x * factor.x, scale.y * factor.y, scale.z * factor.z))
    return location, rotation, scale


def _enter_pose_mode(context: Context, armature: Object) -> None:
    if context.mode == "POSE" and context.object == armature:
        return
    # object.select_all fails in Edit and Pose mode, so leave them first.
    if context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    armature.select_set(state=True)
    view_layer = context.view_layer
    assert view_layer is not None
    view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode="POSE")


def _revert(context: Context, armature: Object, entries: list[HistoryEntry], target: HistoryEntry) -> int:
    """Pose the armature so that Apply as Rest Pose gives the target rest. Returns the posed bone count."""
    _enter_pose_mode(context, armature)
    pose = armature.pose
    assert pose is not None
    bpy.ops.pose.select_all(action="SELECT")
    bpy.ops.pose.transforms_clear()
    # select_all skips hidden bones and bones in hidden bone collections, so clear those directly.
    for pose_bone in pose.bones:
        pose_bone.matrix_basis = Matrix.Identity(4)
    chain = _chain(entries, target)
    names = {bone for entry in chain for bone in entry["bones"]}
    prepare_bones_for_flattened_load(armature, names)
    posed = 0
    for name in names:
        if name in pose.bones:
            location, rotation, scale = _compose(chain, name)
            pose_bone = pose.bones[name]
            pose_bone.location = location
            pose_bone.rotation_quaternion = rotation
            pose_bone.scale = scale
            posed += 1
    # A bone with shear from its parent was saved under its own inherit_scale, so it reverts under that mode.
    bones = armature_data(armature).bones
    for name, mode in target["inherit_scale_state"].items():
        if name in bones:
            bones[name].inherit_scale = mode
    armature_data(armature).pose_position = "POSE"
    view_layer = context.view_layer
    assert view_layer is not None
    view_layer.update()
    return posed


def _find_entry(armature: Object, entry_id: str) -> tuple[list[HistoryEntry], HistoryEntry | None]:
    entries = get_pose_history(armature)["entries"]
    return entries, next((e for e in entries if e["id"] == entry_id), None)


class ARMATURE_OT_revert_pose_history(Operator):
    """Clear current pose and revert to saved pose history state"""

    bl_idname = "armature.revert_pose_history"
    bl_label = "Revert to Pose History"
    bl_options = {"REGISTER", "UNDO"}

    if TYPE_CHECKING:
        entry_id: str
    else:
        entry_id: bpy.props.StringProperty(name="Entry ID")

    def execute(self, context: Context) -> OpResult:
        armature = nyarc_props(context).bone_armature_object
        if armature is None:
            self.report({"ERROR"}, "Please select an armature first")
            return {"CANCELLED"}
        entries, target = _find_entry(armature, self.entry_id)
        if target is None:
            self.report({"ERROR"}, f"History entry {self.entry_id} not found")
            return {"CANCELLED"}
        posed = _revert(context, armature, entries, target)
        self.report({"INFO"}, f"Reverted to '{target['name']}' - applied {posed} bone transforms")
        return {"FINISHED"}


ExportMode = Literal["HISTORICAL_TO_CURRENT", "CURRENT_TO_HISTORICAL", "SINGLE_POSE"]

# Each mode sets which rest the preset starts from and which rest it gives.
EXPORT_MODES: tuple[tuple[ExportMode, str, str], ...] = (
    (
        "HISTORICAL_TO_CURRENT",
        "Historical to Current Rest Pose",
        "Preset moves a rig in this historical state to the current rest pose",
    ),
    (
        "CURRENT_TO_HISTORICAL",
        "Current Rest Pose to Historical",
        "Preset moves a rig in the current rest pose back to this historical state, the same as Load",
    ),
    ("SINGLE_POSE", "Only This Pose", "Preset holds only the pose that this Apply as Rest Pose step applied"),
)
_EXPORT_LABELS = {key: label for key, label, _ in EXPORT_MODES}
_EXPORT_NAME_PREFIX: dict[ExportMode, str] = {
    "HISTORICAL_TO_CURRENT": "From",
    "CURRENT_TO_HISTORICAL": "To",
    "SINGLE_POSE": "Pose",
}


def _preset_bones(
    entries: list[HistoryEntry], target: HistoryEntry, direction: ExportMode
) -> dict[str, BoneTransform]:
    # Each entry holds the inverse of the one pose that its Apply as Rest Pose step applied.
    # Their composition moves the current rest back to the historical state.
    match direction:
        case "SINGLE_POSE":
            chain, invert = [target], True
        case "HISTORICAL_TO_CURRENT":
            chain, invert = _chain(entries, target), True
        case "CURRENT_TO_HISTORICAL":
            chain, invert = _chain(entries, target), False
    kept_modes = target["inherit_scale_state"]
    out: dict[str, BoneTransform] = {}
    for bone in dict.fromkeys(name for entry in chain for name in entry["bones"]):
        location, rotation, scale = _compose(chain, bone)
        if invert:
            location = -location
            rotation = rotation.inverted()
            scale = Vector(tuple(1.0 / s if abs(s) > 0.0001 else 1.0 for s in scale))
        # A bone that keeps its own inherit_scale needs its entry even with an identity transform.
        if is_identity(location, rotation, scale) and bone not in kept_modes:
            continue
        out[bone] = {
            "location": [location.x, location.y, location.z],
            "rotation_quaternion": [rotation.w, rotation.x, rotation.y, rotation.z],
            "scale": [scale.x, scale.y, scale.z],
            # NONE like Load and Apply as Rest Pose, except a bone that keeps its own mode because of shear.
            "inherit_scale": kept_modes.get(bone, "NONE"),
        }
    return out


class ARMATURE_OT_export_pose_history_to_preset(Operator):
    """Save this pose history entry as a preset"""

    bl_idname = "armature.export_pose_history_to_preset"
    bl_label = "Save Preset from Pose History"
    bl_options = {"REGISTER", "UNDO"}

    if TYPE_CHECKING:
        entry_id: str
        direction: ExportMode
        preset_name: str
    else:
        entry_id: bpy.props.StringProperty(name="Entry ID")
        direction: bpy.props.EnumProperty(
            name="Save Preset",
            description="Save this pose history entry as a preset",
            items=EXPORT_MODES,
            default="HISTORICAL_TO_CURRENT",
        )
        preset_name: bpy.props.StringProperty(
            name="Preset Name", description="Name for the exported preset", default="History Export"
        )

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        armature = props.bone_armature_object
        if armature is None:
            self.report({"ERROR"}, "Please select an armature first")
            return {"CANCELLED"}
        entries, target = _find_entry(armature, self.entry_id)
        if target is None:
            self.report({"ERROR"}, f"History entry {self.entry_id} not found")
            return {"CANCELLED"}
        bones = _preset_bones(entries, target, self.direction)
        preset = {
            "name": self.preset_name,
            "created_from": "pose_history",
            "source_entry": target["name"],
            "export_mode": self.direction,
            "bone_count": len(bones),
            "bones": bones,
            # The merge tool accepts only flattened presets, and these hold flattened transforms.
            "flattened": True,
            # The loader reads this to convert locations to the units of the target armature.
            SOURCE_WORLD_SCALE_KEY: armature_world_scale(armature)[0],
        }
        try:
            save_preset_to_file(self.preset_name, preset)
        except OSError as e:
            self.report({"ERROR"}, f"Failed to export preset: {e}")
            return {"CANCELLED"}
        sync_preset_list(props)
        message = f"Exported history '{target['name']}' as preset '{self.preset_name}' ({len(bones)} bones)"
        self.report({"INFO"}, message)
        return {"FINISHED"}

    def invoke(self, context: Context, event: Event) -> OpResult:
        # The menu sets only the entry and the mode, so the default name comes from both.
        if not self.properties.is_property_set("preset_name"):  # pyright: ignore[reportUnknownMemberType] -- stub leaves property untyped
            armature = nyarc_props(context).bone_armature_object
            target = _find_entry(armature, self.entry_id)[1] if armature else None
            entry_name = target["name"] if target else "History"
            self.preset_name = f"{_EXPORT_NAME_PREFIX[self.direction]}_{entry_name.replace(' ', '_')[:15]}"
        return _window_manager(context).invoke_props_dialog(self, width=360)

    def draw(self, context: Context) -> None:
        layout = _layout(self)
        layout.label(text=_EXPORT_LABELS[self.direction], icon="EXPORT")
        layout.prop(self, "preset_name")


def _layout(op: Operator) -> UILayout:
    layout = op.layout
    assert layout is not None
    return layout


def _window_manager(context: Context) -> WindowManager:
    wm = context.window_manager
    assert wm is not None
    return wm


def _tag_redraw(context: Context, area_type: str) -> None:
    screen = context.screen
    assert screen is not None
    for area in screen.areas:
        if area.type == area_type:
            area.tag_redraw()


def _rename_entry(context: Context, armature: Object, entry_id: str, name: str) -> bool:
    """Store name in the V_{id}_NAME_{name} key. False when the entry or its mesh is missing."""
    obj = _find_history_mesh(armature)
    view_layer = context.view_layer
    if obj is None or view_layer is None or _find_entry(armature, entry_id)[1] is None:
        return False
    _reset_history_mesh(obj, armature)
    # The helper mesh ends active and selected after a rename, as in released versions.
    view_layer.objects.active = obj
    try:
        obj.select_set(state=True)
    except RuntimeError:
        # The mesh is not in the view layer.
        return False
    prefix = f"V_{entry_id}_NAME_"
    _remove_keys(obj, (prefix,))
    obj.shape_key_add(name=(prefix + name)[:_NAME_LIMIT])
    return True


class ARMATURE_OT_rename_pose_history(Operator):
    """Rename this pose history entry"""

    bl_idname = "armature.rename_pose_history"
    bl_label = "Rename Pose"
    bl_options = {"REGISTER", "UNDO"}

    if TYPE_CHECKING:
        entry_id: str
        current_name: str
        new_name: str
    else:
        entry_id: bpy.props.StringProperty(name="Entry ID")
        current_name: bpy.props.StringProperty(name="Current Name", default="")
        new_name: bpy.props.StringProperty(name="New Name", description="New name for this pose", default="")

    def execute(self, context: Context) -> OpResult:
        armature = nyarc_props(context).bone_armature_object
        if armature is None:
            self.report({"ERROR"}, "Please select an armature first")
            return {"CANCELLED"}
        new_name = self.new_name.strip()
        if not new_name:
            self.report({"ERROR"}, "Please enter a valid name")
            return {"CANCELLED"}
        if not _rename_entry(context, armature, self.entry_id, new_name):
            self.report({"ERROR"}, "Failed to rename entry")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Renamed entry to '{new_name}'")
        _tag_redraw(context, "PROPERTIES")
        return {"FINISHED"}

    def invoke(self, context: Context, event: Event) -> OpResult:
        if not self.new_name:
            self.new_name = self.current_name
        return _window_manager(context).invoke_props_dialog(self, width=400)

    def draw(self, context: Context) -> None:
        col = _layout(self).column()
        if self.current_name:
            info_row = col.row()
            info_row.label(text=f"Current: {self.current_name}", icon="INFO")
            col.separator()
        col.prop(self, "new_name")


class ARMATURE_OT_pose_history_education_popup(Operator):
    """Learn about the pose history system"""

    bl_idname = "armature.pose_history_education_popup"
    bl_label = "About Pose History"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, context: Context) -> OpResult:
        return {"FINISHED"}

    def invoke(self, context: Context, event: Event) -> OpResult:
        return _window_manager(context).invoke_props_dialog(self, width=500)

    def draw(self, context: Context) -> None:
        col = _layout(self).column()
        col.scale_y = 1.2
        title_row = col.row()
        title_row.alignment = "CENTER"
        title_row.label(text="Pose History System Enabled", icon="INFO")
        col.separator()
        info_col = col.box().column()
        info_col.scale_y = 0.9
        info_col.label(text="What happens when enabled:", icon="DISCLOSURE_TRI_RIGHT")
        info_col.label(text="• Auto-saves pose state before each 'Apply as Rest Pose' operation")
        info_col.label(text="• Creates hidden metadata object: [ArmatureName]_VRCAT_PoseHistory")
        info_col.label(text="• Enables 'Load Original Pose' and pose revert functionality")
        info_col.label(text="• Works seamlessly with your existing workflow")
        col.separator()
        tech_col = col.box().column()
        tech_col.scale_y = 0.9
        tech_col.label(text="Technical details:", icon="DISCLOSURE_TRI_RIGHT")
        tech_col.label(text="• Non-destructive: Doesn't modify your armature or mesh data")
        tech_col.label(text="• Storage: Metadata stored in shape keys on hidden helper object")
        tech_col.label(text="• File size: Minimal increase (~1-5KB per pose state)")
        tech_col.label(text="• Unity: Can be deleted before export, or kept (small file size)")
        col.separator()
        confirm_row = col.row()
        confirm_row.alignment = "CENTER"
        confirm_row.label(text="You can disable this anytime in the Pose History section", icon="CHECKMARK")


class ARMATURE_OT_pose_history_disable_warning(Operator):
    """Info about disabling pose history"""

    bl_idname = "armature.pose_history_disable_warning"
    bl_label = "Pose History Disabled"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, context: Context) -> OpResult:
        return {"FINISHED"}

    def invoke(self, context: Context, event: Event) -> OpResult:
        return _window_manager(context).invoke_props_dialog(self, width=420)

    def draw(self, context: Context) -> None:
        col = _layout(self).column()
        col.scale_y = 1.1
        col.label(text="Pose History Disabled", icon="INFO")
        col.separator()
        box_col = col.box().column()
        box_col.scale_y = 0.9
        box_col.label(text="Auto-saving is now off. No new snapshots will be created.")
        box_col.label(text="Existing history data is kept until you remove it.")
        box_col.separator()
        box_col.label(text="To fully remove Pose History data:", icon="TRASH")
        box_col.label(text="Delete the generated metadata object from your scene.")
        box_col.label(text="(It's a hidden mesh named after your armature)")


class ARMATURE_OT_refresh_pose_history_ui(Operator):
    """Force refresh the pose history UI display"""

    bl_idname = "armature.refresh_pose_history_ui"
    bl_label = "Refresh Pose History"
    bl_options = {"REGISTER"}

    def execute(self, context: Context) -> OpResult:
        _tag_redraw(context, "PROPERTIES")
        view_layer = context.view_layer
        assert view_layer is not None
        view_layer.update()
        self.report({"INFO"}, "Pose history UI refreshed")
        return {"FINISHED"}


class ARMATURE_OT_disable_and_delete_pose_history(Operator):
    """Turn off pose history and permanently delete all stored entries and metadata"""

    bl_idname = "armature.disable_and_delete_pose_history"
    bl_label = "Disable & Delete All Pose History"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context: Context) -> OpResult:
        props = nyarc_props(context)
        armature = props.bone_armature_object
        if armature is None:
            self.report({"ERROR"}, "Please select an armature first")
            return {"CANCELLED"}
        props.pose_history_enabled = False
        # Old versions named the mesh after the armature.
        legacy_name = f"{armature.name}_VRCAT_PoseHistory"
        found = _linked_meshes(armature) + [
            obj for obj in bpy.data.objects if obj.type == "MESH" and obj.name == legacy_name
        ]
        for obj in dict.fromkeys(found):
            mesh = obj.data
            bpy.data.objects.remove(obj)
            if isinstance(mesh, Mesh):
                bpy.data.meshes.remove(mesh)
        if found:
            self.report({"INFO"}, f"Pose history disabled and all data deleted for '{armature.name}'")
        else:
            self.report({"INFO"}, f"Pose history disabled for '{armature.name}' (no stored data found)")
        return {"FINISHED"}

    def invoke(self, context: Context, event: Event) -> OpResult:
        return _window_manager(context).invoke_confirm(self, event)

    def draw(self, context: Context) -> None:
        col = _layout(self).column()
        col.alert = True
        col.label(text="⚠ This will permanently delete all pose history!", icon="ERROR")
        col.separator()
        col.label(text="• Disables pose history system")
        col.label(text="• Removes all stored pose entries")
        col.label(text="• Deletes metadata object")
        col.separator()
        col.label(text="This action cannot be undone!", icon="CANCEL")


CLASSES = (
    ARMATURE_OT_revert_pose_history,
    ARMATURE_OT_rename_pose_history,
    ARMATURE_OT_pose_history_education_popup,
    ARMATURE_OT_pose_history_disable_warning,
    ARMATURE_OT_refresh_pose_history_ui,
    ARMATURE_OT_export_pose_history_to_preset,
    ARMATURE_OT_disable_and_delete_pose_history,
)
