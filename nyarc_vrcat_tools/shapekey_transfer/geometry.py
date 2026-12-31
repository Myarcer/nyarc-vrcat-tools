# Mesh data as numpy arrays. Masks and Robust Transfer read and write whole arrays, not single vertices.

from typing import Any

import numpy as np
from bpy.types import Mesh, Object, ShapeKey, bpy_prop_collection
from numpy.typing import NDArray

from ..common import foreach_get, foreach_set

Floats = NDArray[np.float64]
Ints = NDArray[np.int64]
Bools = NDArray[np.bool_]


def mesh_of(obj: Object) -> Mesh:
    """Return mesh data of obj. Callers check obj.type first."""
    data = obj.data
    assert isinstance(data, Mesh)
    return data


def has_key(obj: Object, key_name: str) -> bool:
    keys = mesh_of(obj).shape_keys
    return keys is not None and key_name in keys.key_blocks


def read_array(
    items: "bpy_prop_collection[Any]", attr: str, width: int, dtype: type[np.generic]
) -> NDArray[Any]:
    """Attribute attr of all items as an array with width columns."""
    values = np.empty(len(items) * width, dtype)
    foreach_get(items, attr, values)
    return values.reshape(-1, width)


def write_array(items: "bpy_prop_collection[Any]", attr: str, values: NDArray[Any]) -> None:
    foreach_set(items, attr, values.ravel())


def key_coords(key: ShapeKey) -> Floats:
    return read_array(key.data, "co", 3, np.float32).astype(np.float64)


def set_key_coords(key: ShapeKey, coords: Floats) -> None:
    write_array(key.data, "co", coords.astype(np.float32))


def is_base_key(obj: Object, key_name: str) -> bool:
    """True for the first key of the list. It is the mesh itself, so a transfer must not write to it."""
    keys = mesh_of(obj).shape_keys
    return keys is not None and keys.reference_key.name == key_name


def base_key_error(obj: Object, key_name: str) -> str:
    return (
        f"'{key_name}' is the base key of '{obj.name}', so it cannot be replaced. "
        "Move the real base key to the top of the list"
    )


def set_key_movement(obj: Object, key: ShapeKey, movement: Floats) -> None:
    """Give a key this movement in local space, against the key that it is relative to."""
    keys = mesh_of(obj).shape_keys
    assert keys is not None
    if key.relative_key == key:
        # Such a key never moves the mesh.
        key.relative_key = keys.reference_key
    # The vertex group of a replaced key would scale the new movement down.
    key.vertex_group = ""
    set_key_coords(key, key_coords(key.relative_key) + movement)


def vertex_coords(mesh: Mesh) -> Floats:
    return read_array(mesh.vertices, "co", 3, np.float32).astype(np.float64)


def edge_pairs(mesh: Mesh) -> Ints:
    return read_array(mesh.edges, "vertices", 2, np.int32).astype(np.int64)


def group_weights(obj: Object, group_index: int) -> Floats:
    """Weight of each vertex in one vertex group, 0 for vertices outside it."""
    mesh = mesh_of(obj)
    weights = np.zeros(len(mesh.vertices))
    for vertex in mesh.vertices:
        for element in vertex.groups:
            if element.group == group_index:
                weights[vertex.index] = element.weight
    return weights


def directed_edges(pairs: Ints) -> Ints:
    """Each edge once in each direction, sorted by first vertex, duplicates removed."""
    both = np.concatenate([pairs, pairs[:, ::-1]]).reshape(-1, 2)
    return np.unique(both, axis=0)


def neighbor_sum(edges: Ints, values: Floats) -> Floats:
    """Sum of values over the neighbors of each vertex. edges come from directed_edges."""
    return np.bincount(edges[:, 0], weights=values[edges[:, 1]], minlength=len(values)).astype(np.float64)


def components(count: int, pairs: Ints) -> Ints:
    """Label of each vertex: lowest vertex index of its connected part."""
    labels = np.arange(count, dtype=np.int64)
    while True:
        lowest = np.minimum(labels[pairs[:, 0]], labels[pairs[:, 1]])
        merged = labels.copy()
        np.minimum.at(merged, pairs[:, 0], lowest)
        np.minimum.at(merged, pairs[:, 1], lowest)
        # Each label points to a vertex with an equal or lower label, so following it once more is safe.
        merged = merged[merged]
        if np.array_equal(merged, labels):
            return labels
        labels = merged
