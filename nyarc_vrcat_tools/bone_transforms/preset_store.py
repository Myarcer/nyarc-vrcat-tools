# Preset files: one JSON file per preset in the user scripts folder. The file name is the preset name.
# The name inside the file stays as saved, so a renamed preset still shows its old name in reports.

import json
import os
from collections.abc import Mapping
from typing import TYPE_CHECKING, TypedDict, cast

import bpy

from .flatten import InheritScale

if TYPE_CHECKING:
    from .props import BoneProps

WATCH_INTERVAL_SECONDS = 1.0


class PresetBone(TypedDict, total=False):
    # Load skips a bone without location, rotation_quaternion or scale. Merge reads identity for each one.
    # Old diff exports also wrote precision_data. Load ignores it, and merge refuses such a preset.
    location: list[float]
    rotation_quaternion: list[float]
    scale: list[float]
    inherit_scale: InheritScale


class Preset(TypedDict, total=False):
    # Old versions wrote no "flattened" key, and old diff exports no "source_world_scale" key.
    name: str
    bones: dict[str, PresetBone]
    flattened: bool
    diff_export: bool
    source_world_scale: float


def _folder() -> str:
    scripts = bpy.utils.user_resource("SCRIPTS")  # pyright: ignore[reportUnknownMemberType] -- stub leaves resource_type untyped
    return os.path.join(scripts, "addons", "nyarc_tools_presets")


def get_presets_directory() -> str:
    """Folder of the preset files. It is made when it is missing."""
    os.makedirs(_folder(), exist_ok=True)
    return _folder()


def preset_path(name: str) -> str:
    return os.path.join(_folder(), f"{name}.json")


def is_diff_preset(preset: Preset) -> bool:
    """True for a preset from Armature Diff Export."""
    return bool(preset.get("diff_export", False))


def get_available_presets() -> list[str]:
    """Preset names, newest file first."""
    folder = get_presets_directory()
    files = [name for name in os.listdir(folder) if name.endswith(".json")]
    # The sort is stable, so files with the same time keep their folder order.
    files.sort(key=lambda name: os.path.getmtime(os.path.join(folder, name)), reverse=True)
    return [name[:-5] for name in files]


def sync_preset_list(props: "BoneProps", names: list[str] | None = None) -> bool:
    """Make props.bone_preset_list match the preset files on disk. Return True if it changed."""
    if names is None:
        names = get_available_presets()
    if [item.name for item in props.bone_preset_list] == names:
        return False
    # Keep the selection on the same preset, because a new file moves all other rows down.
    active = props.bone_preset_active_index
    selected = props.bone_preset_list[active].name if 0 <= active < len(props.bone_preset_list) else None
    props.bone_preset_list.clear()
    for name in names:
        props.bone_preset_list.add().name = name
    if selected in names:
        props.bone_preset_active_index = names.index(selected)
    else:
        props.bone_preset_active_index = min(active, max(0, len(names) - 1))
    return True


def _redraw_view3d() -> None:
    window_manager = bpy.context.window_manager
    for window in window_manager.windows if window_manager else ():
        for area in window.screen.areas if window.screen else ():
            if area.type == "VIEW_3D":
                area.tag_redraw()


def _watch_presets_folder() -> float:
    # Files can change outside the addon: Explorer, another Blender, a copied preset.
    # A timer is the only place that can write the list, because draw code must not change data.
    try:
        names = get_available_presets()
    except OSError:
        # A file can go away during the scan. Blender stops a timer that raises, so the next run tries again.
        return WATCH_INTERVAL_SECONDS
    changed = False
    for scene in bpy.data.scenes:
        props: BoneProps | None = getattr(scene, "nyarc_tools_props", None)
        if props is not None and sync_preset_list(props, names):
            changed = True
    if changed:
        _redraw_view3d()
    return WATCH_INTERVAL_SECONDS


def start_preset_watch() -> None:
    # Persistent, so the timer also runs after a .blend file loads.
    if not bpy.app.timers.is_registered(_watch_presets_folder):
        bpy.app.timers.register(_watch_presets_folder, first_interval=0.1, persistent=True)


def stop_preset_watch() -> None:
    if bpy.app.timers.is_registered(_watch_presets_folder):
        bpy.app.timers.unregister(_watch_presets_folder)


def save_preset_to_file(preset_name: str, preset_data: Mapping[str, object]) -> str:
    """Write the preset file and return its path."""
    get_presets_directory()
    path = preset_path(preset_name)
    with open(path, "w") as f:
        json.dump(preset_data, f, indent=2)
    return path


def load_preset_from_file(preset_name: str) -> Preset:
    """Read the preset file. A file that holds no JSON object raises TypeError."""
    path = preset_path(preset_name)
    if not os.path.exists(path):
        raise FileNotFoundError(f"Preset '{preset_name}' not found")
    with open(path) as f:
        data: object = json.load(f)
    if not isinstance(data, dict):
        raise TypeError(f"Preset '{preset_name}' is not a JSON object")
    return cast("Preset", data)
