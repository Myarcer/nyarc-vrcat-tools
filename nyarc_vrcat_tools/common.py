# Small helpers that every tool uses: types that bpy stubs leave open, registration and object polls.

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any, Generic, Literal, Protocol, TypeVar

import bpy
from bpy.types import Armature, Context, Object, OperatorProperties, PropertyGroup, Scene, bpy_prop_collection
from numpy.typing import NDArray

if TYPE_CHECKING:
    from bpy.stub_internal.rna_enums import IconItems

    from .props import NyarcToolsProperties

    Icon = IconItems
else:
    # Stub-only type. At run time an icon is a plain string.
    Icon = str

OpResult = set[Literal["RUNNING_MODAL", "CANCELLED", "FINISHED", "PASS_THROUGH", "INTERFACE"]]

_Item = TypeVar("_Item", covariant=True)


class Items(Protocol, Generic[_Item]):
    """Collection property as Blender gives it. Stubs leave out add, remove, clear and move."""

    def __iter__(self) -> Iterator[_Item]: ...
    def __len__(self) -> int: ...
    def __getitem__(self, index: int) -> _Item: ...
    def add(self) -> _Item: ...
    def remove(self, index: int) -> None: ...
    def clear(self) -> None: ...
    def move(self, source: int, target: int) -> None: ...


def foreach_get(items: "bpy_prop_collection[Any]", attr: str, out: NDArray[Any]) -> None:
    """Fill out with attr of all items in one call."""
    items.foreach_get(attr, out)  # pyright: ignore[reportUnknownMemberType] -- stub leaves the array type open


def foreach_set(items: "bpy_prop_collection[Any]", attr: str, values: NDArray[Any]) -> None:
    items.foreach_set(attr, values)  # pyright: ignore[reportUnknownMemberType] -- stub leaves the array type open


def nyarc_props(context: Context) -> "NyarcToolsProperties":
    return getattr(scene_of(context), "nyarc_tools_props")  # noqa: B009 -- added at register, stubs do not know it


def scene_of(context: Context) -> Scene:
    scene = context.scene
    assert scene is not None
    return scene


def armature_data(obj: Object) -> Armature:
    """Return armature data of obj. Callers check obj.type first."""
    data = obj.data
    assert isinstance(data, Armature)
    return data


def set_op_props(op: OperatorProperties, **values: bool | int | float | str) -> None:
    """Fill properties of an operator button. Stubs do not know operator properties."""
    for key, value in values.items():
        setattr(op, key, value)


def register_classes(classes: tuple[type, ...]) -> None:
    for cls in classes:
        bpy.utils.register_class(cls)  # pyright: ignore[reportUnknownMemberType] -- stub leaves cls untyped


def unregister_classes(classes: tuple[type, ...]) -> None:
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)  # pyright: ignore[reportUnknownMemberType] -- stub leaves cls untyped


def add_scene_pointer(name: str, cls: type[PropertyGroup]) -> None:
    pointer = bpy.props.PointerProperty(type=cls)  # pyright: ignore[reportUnknownMemberType] -- stub leaves type untyped
    setattr(Scene, name, pointer)


def remove_scene_pointer(name: str) -> None:
    delattr(Scene, name)


def is_active_in_scene(obj: Object) -> bool:
    """True when the object shows in the current view layer."""
    # An object in an excluded or hidden collection, or in another scene, is not visible here.
    view_layer = bpy.context.view_layer
    return view_layer is None or obj.visible_get(view_layer=view_layer)


def armature_poll(_owner: object, obj: Object) -> bool:
    return obj.type == "ARMATURE" and is_active_in_scene(obj)


def mesh_poll(_owner: object, obj: Object) -> bool:
    return obj.type == "MESH" and is_active_in_scene(obj)
