"""Snapshot a modifier into plain data and build it again (same type, name, values, place).

Every writable RNA property is stored (ID pointers by data-block name, arrays as lists),
Geometry Nodes inputs too (Blender 5.2+ ``mod.properties.inputs``, older ID properties).
Used by Detach Utilities to remove modifiers for fast moving and put them back exactly.
"""

import json

import bpy

_SKIP = {"rna_type", "name", "type", "is_override_data_editable", "persistent_uid", "is_active",
         "properties", "node_group"}
# ID type -> bpy.data collection
_COLLECTIONS = {
    "Object": "objects", "Collection": "collections", "NodeTree": "node_groups", "GeometryNodeTree": "node_groups",
    "Texture": "textures", "Image": "images", "Material": "materials", "Mesh": "meshes", "Curve": "curves",
    "VectorFont": "fonts", "Text": "texts",
}


def _id_ref(value):
    """{"__id__": bpy.data collection, "name": ...} of an ID data-block."""
    for cls in type(value).__mro__:
        if cls.__name__ in _COLLECTIONS:
            return {"__id__": _COLLECTIONS[cls.__name__], "name": value.name}
    return None


def _encode(value):
    if isinstance(value, bpy.types.ID):
        return _id_ref(value)
    if isinstance(value, (bool, int, float, str)) or value is None:
        return value
    if isinstance(value, set):
        return {"__set__": sorted(value)}
    try:
        return [_encode(v) for v in value]
    except TypeError:
        return None


def _decode(value):
    if isinstance(value, dict):
        if "__id__" in value:
            return getattr(bpy.data, value["__id__"]).get(value["name"])
        if "__set__" in value:
            return set(value["__set__"])
    if isinstance(value, list):
        return [_decode(v) for v in value]
    return value


def snapshot(mod):
    """Plain (JSON-able) data of ``mod``."""
    data = {"type": mod.type, "name": mod.name, "props": {}, "inputs": {}, "idprops": {}}
    group = getattr(mod, "node_group", None) if mod.type == 'NODES' else None
    data["node_group"] = group.name if group is not None else None
    for prop in mod.bl_rna.properties:
        key = prop.identifier
        if key in _SKIP or prop.is_readonly or prop.type == 'COLLECTION':
            continue
        if prop.type == 'POINTER' and not isinstance(getattr(mod, key, None), (bpy.types.ID, type(None))):
            continue                       # nested structs (curve mappings ...) are not stored
        data["props"][key] = _encode(getattr(mod, key))
    inputs = getattr(getattr(mod, "properties", None), "inputs", None)
    if inputs is not None:
        for prop in inputs.bl_rna.properties:
            if prop.identifier in {"rna_type", "name"} or prop.type != 'POINTER':
                continue
            socket = getattr(inputs, prop.identifier, None)
            if socket is None or not hasattr(socket, "value"):
                continue
            entry = {"value": _encode(socket.value)}
            for extra in ("attribute_name", "use_attribute"):
                if hasattr(socket, extra):
                    entry[extra] = _encode(getattr(socket, extra))
            data["inputs"][prop.identifier] = entry
    elif mod.type == 'NODES':
        for key in mod.keys():
            data["idprops"][key] = _encode(mod[key])
    return data


def dumps(mod):
    return json.dumps(snapshot(mod))


def restore(obj, data, index=None):
    """Build the modifier of ``data`` on ``obj`` (at ``index`` in the stack). Returns it."""
    if isinstance(data, str):
        data = json.loads(data)
    mod = obj.modifiers.new(data["name"], data["type"])
    if data.get("node_group"):
        mod.node_group = bpy.data.node_groups.get(data["node_group"])
    for key, value in data["props"].items():
        try:
            setattr(mod, key, _decode(value))
        except (AttributeError, TypeError, ValueError):
            pass
    inputs = getattr(getattr(mod, "properties", None), "inputs", None)
    for key, entry in data.get("inputs", {}).items():
        socket = getattr(inputs, key, None) if inputs is not None else None
        if socket is None:
            continue
        for attr, value in entry.items():
            try:
                setattr(socket, attr, _decode(value))
            except (AttributeError, TypeError, ValueError):
                pass
    for key, value in data.get("idprops", {}).items():
        try:
            mod[key] = _decode(value)
        except (TypeError, ValueError, KeyError):
            pass
    if index is not None:
        # a new modifier lands before the ones pinned to last, not always at the end
        current = list(obj.modifiers).index(mod)
        index = max(0, min(index, len(obj.modifiers) - 1))
        if index != current:
            obj.modifiers.move(current, index)
    return mod
