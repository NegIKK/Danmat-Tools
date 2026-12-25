"""Bevel data: edge or vertex attributes and Bevel modifiers on any number of objects.

A bevel lives on edges (attribute on the EDGE domain, modifier affects edges) or on
vertices (POINT domain, modifier affects vertices); every function works on both.

Works in Edit Mode (through bmesh layers, no mode switching) and in Object Mode
(through mesh attributes). A bevel spans every object of the scene that has
its modifier (same attribute name) - editing it edits them all.

Every change made while a bevel is created or extended is recorded in a
``Change`` so the modal can undo it exactly on cancel.
"""

import math
import os

import bmesh
import bpy

from . import pure

TAIL_TYPES = {"WEIGHTED_NORMAL", "TRIANGULATE"}
PRINT_OFFSET_NAME = "print-offset"
SMOOTH_GROUP = "Smooth by Angle"
SMOOTH_MOD = "Smooth by Angle"

# Modifier settings the bevel modal and the panel work with. ``width`` and
# ``width_pct`` of the Bevel modifier are one stored value: with offset_type
# PERCENT ``width`` holds the percentage, so only ``width`` is kept here.
PARAMS = (
    "offset_type", "width", "segments", "profile",
    "harden_normals", "use_clamp_overlap", "loop_slide",
)
DEFAULT_PARAMS = {
    "offset_type": "WIDTH", "width": 0.01, "segments": 1, "profile": 0.5,
    "harden_normals": False, "use_clamp_overlap": False, "loop_slide": False,
}


# Edge access ---------------------------------------------------------------------------
def is_edit(obj):
    return obj is not None and obj.mode == "EDIT"


def _bm(obj):
    return bmesh.from_edit_mesh(obj.data)


def _bm_items(bm, domain):
    return bm.verts if domain == "POINT" else bm.edges


def _layer(bm, domain, name):
    return _bm_items(bm, domain).layers.float.get(name)


def domain_of(obj, name):
    """EDGE or POINT: where the bevel attribute lives (its modifier decides when there is none yet)."""
    if obj is not None and obj.type == "MESH":
        if is_edit(obj):
            bm = _bm(obj)
            if bm.verts.layers.float.get(name) is not None:
                return "POINT"
            if bm.edges.layers.float.get(name) is not None:
                return "EDGE"
        else:
            attribute = obj.data.attributes.get(name)
            if attribute is not None:
                return "POINT" if attribute.domain == "POINT" else "EDGE"
        mod = find_mod(obj, name)
        if mod is not None and mod.affect == "VERTICES":
            return "POINT"
    return "EDGE"


def attrs(obj):
    """Bevel attribute names present on the object's mesh (edges and vertices)."""
    if obj is None or obj.type != "MESH":
        return []
    if is_edit(obj):
        bm = _bm(obj)
        names = list(bm.edges.layers.float.keys()) + list(bm.verts.layers.float.keys())
    else:
        names = [a.name for a in obj.data.attributes if a.domain in {"EDGE", "POINT"} and a.data_type == "FLOAT"]
    return sorted({n for n in names if pure.is_bevel_attr(n)}, key=pure.bevel_number)


def membership(obj, names=None):
    """{attr: set(indices with weight > 0)} - edge indices, or vertex indices for a vertex bevel."""
    result = {}
    names = attrs(obj) if names is None else names
    if not names:
        return result
    if is_edit(obj):
        bm = _bm(obj)
        for name in names:
            domain = domain_of(obj, name)
            layer = _layer(bm, domain, name)
            if layer is None:
                continue
            result[name] = {e.index for e in _bm_items(bm, domain) if e[layer] > 0.0}
        return result
    import numpy as np

    for name in names:
        attribute = obj.data.attributes.get(name)
        if attribute is None or attribute.domain not in {"EDGE", "POINT"}:
            continue
        count = len(obj.data.vertices) if attribute.domain == "POINT" else len(obj.data.edges)
        values = np.zeros(count, dtype=np.float32)
        attribute.data.foreach_get("value", values)
        result[name] = set(np.flatnonzero(values > 0.0).tolist())
    return result


def selected_items(obj, domain="EDGE"):
    if not is_edit(obj):
        return set()
    bm = _bm(obj)
    items = _bm_items(bm, domain)
    items.index_update()
    return {e.index for e in items if e.select and not e.hide}


def selected_edges(obj):
    return selected_items(obj, "EDGE")


def set_edges(obj, name, indices, value, domain=None):
    """Write ``value`` to the given edges (vertices for a vertex bevel). Creates the attribute
    on ``domain`` (default: the bevel's own, else EDGE) if needed.

    Returns (created, [(index, old_value)]) for undo.
    """
    domain = domain or domain_of(obj, name)
    indices = list(indices)
    created = False
    changed = []
    if is_edit(obj):
        bm = _bm(obj)
        items = _bm_items(bm, domain)
        layer = items.layers.float.get(name)
        if layer is None:
            layer = items.layers.float.new(name)
            created = True
        items.ensure_lookup_table()
        for index in indices:
            item = items[index]
            old = item[layer]
            if old != value:
                changed.append((index, old))
                item[layer] = value
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        return created, changed
    mesh = obj.data
    attribute = mesh.attributes.get(name)
    if attribute is None:
        attribute = mesh.attributes.new(name, "FLOAT", domain)
        created = True
    for index in indices:
        old = attribute.data[index].value
        if old != value:
            changed.append((index, old))
            attribute.data[index].value = value
    mesh.update()
    return created, changed


def restore_edges(obj, name, changed):
    if not changed:
        return
    if is_edit(obj):
        bm = _bm(obj)
        domain = domain_of(obj, name)
        items = _bm_items(bm, domain)
        layer = items.layers.float.get(name)
        if layer is None:
            return
        items.ensure_lookup_table()
        for index, old in changed:
            if index < len(items):
                items[index][layer] = old
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        return
    attribute = obj.data.attributes.get(name)
    if attribute is None:
        return
    for index, old in changed:
        if index < len(attribute.data):
            attribute.data[index].value = old
    obj.data.update()


def remove_attr(obj, name):
    if obj is None or obj.type != "MESH":
        return False
    if is_edit(obj):
        bm = _bm(obj)
        for items in (bm.edges, bm.verts):
            layer = items.layers.float.get(name)
            if layer is not None:
                items.layers.float.remove(layer)
                bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
                return True
        return False
    attribute = obj.data.attributes.get(name)
    if attribute is None:
        return False
    obj.data.attributes.remove(attribute)
    obj.data.update()
    return True


# Modifiers ----------------------------------------------------------------------------
def mod_attr(mod):
    """The bevel attribute a Bevel modifier reads (vertex weight when it affects vertices)."""
    return mod.vertex_weight if mod.affect == "VERTICES" else mod.edge_weight


def is_bevel_mod(mod):
    return mod.type == "BEVEL" and mod.limit_method == "WEIGHT" and pure.is_bevel_attr(mod_attr(mod))


def bevel_mods(obj):
    """{attr: modifier} of an object, in stack order."""
    if obj is None or not hasattr(obj, "modifiers"):
        return {}
    return {mod_attr(m): m for m in obj.modifiers if is_bevel_mod(m)}


def find_mod(obj, name):
    for mod in getattr(obj, "modifiers", ()):
        if is_bevel_mod(mod) and mod_attr(mod) == name:
            return mod
    return None


def group_objects(scene, name):
    """Every object of the scene that carries the bevel."""
    return [o for o in scene.objects if o.type == "MESH" and find_mod(o, name) is not None]


def used_numbers():
    numbers = []
    for obj in bpy.data.objects:
        for mod in getattr(obj, "modifiers", ()):
            if mod.type == "BEVEL":
                numbers.append(pure.bevel_number(mod.edge_weight))
                numbers.append(pure.bevel_number(mod.vertex_weight))
    for mesh in bpy.data.meshes:
        for attribute in mesh.attributes:
            numbers.append(pure.bevel_number(attribute.name))
    return numbers


def new_attr_name(extra_used=()):
    return pure.attr_name(pure.next_number(used_numbers() + list(extra_used)))


def read_params(mod):
    return {key: getattr(mod, key) for key in PARAMS}


def write_params(mod, params):
    # offset_type first: it decides what ``width`` means
    for key in sorted(params, key=lambda k: k != "offset_type"):
        value = params[key]
        if key in PARAMS and getattr(mod, key) != value:
            setattr(mod, key, value)


def _is_tail(mod):
    if mod.name == PRINT_OFFSET_NAME or mod.type in TAIL_TYPES:
        return True
    if getattr(mod, "use_pin_to_last", False):
        return True
    if mod.type == "NODES" and mod.node_group is not None and mod.node_group.name.startswith(SMOOTH_GROUP):
        return True
    return False


def target_index(obj, mod):
    """Stack position for a new bevel: after the last DNMT bevel, else before the
    first tail modifier (smoothing, weighted normal, print-offset), else last."""
    mods = [m for m in obj.modifiers if m != mod]
    last_bevel = None
    first_tail = None
    for index, other in enumerate(mods):
        if is_bevel_mod(other):
            last_bevel = index
        elif first_tail is None and _is_tail(other):
            first_tail = index
    from .stack_edit import is_edit_mesh

    frozen = max((k + 1 for k, m in enumerate(mods) if is_edit_mesh(m)), default=0)
    if last_bevel is not None:
        return max(last_bevel + 1, frozen)              # never among the modifiers an Edit Mesh has baked
    if first_tail is not None:
        return first_tail
    return len(mods)


def add_mod(obj, name, params, domain="EDGE"):
    mod = obj.modifiers.new(pure.mod_name(pure.bevel_number(name)), "BEVEL")
    mod.limit_method = "WEIGHT"
    if domain == "POINT":
        mod.affect = "VERTICES"
        mod.vertex_weight = name
    else:
        mod.edge_weight = name
    mod.miter_outer = "MITER_ARC"
    mod.face_strength_mode = "FSTR_AFFECTED"
    mod.show_expanded = False
    mod.show_in_editmode = True
    write_params(mod, params)
    current = list(obj.modifiers).index(mod)
    wanted = target_index(obj, mod)
    if wanted != current:
        obj.modifiers.move(current, wanted)
    return mod


def marks_mod(obj, name):
    """The Edge Marks modifier that writes attribute ``name`` in the middle of the stack (stack_edit.py)."""
    from ..utilities import nodes

    for mod in getattr(obj, "modifiers", ()):
        if nodes.is_group(mod, nodes.EDGE_MARKS) and nodes.input_value(mod, "Attribute") == name:
            return mod
    return None


def remove_mod(obj, name):
    mod = find_mod(obj, name)
    if mod is None:
        return False
    marks = marks_mod(obj, name)
    if marks is not None:
        obj.modifiers.remove(marks)
        mod = find_mod(obj, name)
    obj.modifiers.remove(mod)
    return True


def has_smoothing(obj):
    for mod in obj.modifiers:
        if mod.type == "NODES" and mod.node_group is not None and mod.node_group.name.startswith(SMOOTH_GROUP):
            return True
    return False


def _smooth_group():
    group = bpy.data.node_groups.get(SMOOTH_GROUP)
    if group is not None:
        return group
    path = os.path.join(bpy.utils.system_resource("DATAFILES"), "assets", "nodes", "geometry_nodes_essentials.blend")
    if not os.path.isfile(path):
        return None
    try:
        with bpy.data.libraries.load(path) as (source, target):
            target.node_groups = [n for n in source.node_groups if n == SMOOTH_GROUP]
    except Exception:
        return None
    return bpy.data.node_groups.get(SMOOTH_GROUP)


def ensure_smoothing(obj, angle_degrees=30.0):
    """Add Smooth by Angle (pinned last) if the object has none. Returns the new
    modifier's name or None. Works in Edit Mode (no operator involved)."""
    if has_smoothing(obj):
        return None
    group = _smooth_group()
    if group is None:
        return None
    mod = obj.modifiers.new(SMOOTH_MOD, "NODES")
    mod.node_group = group
    mod.show_expanded = False
    try:
        mod.use_pin_to_last = True
        mod.show_group_selector = False
    except Exception:
        pass
    try:
        mod["Input_1"] = math.radians(angle_degrees)
    except Exception:
        pass
    return mod.name


# Changes --------------------------------------------------------------------------------
class Change:
    """What creating / extending a bevel did, to undo it on cancel."""

    def __init__(self, name):
        self.name = name
        self.new_mods = []        # object names that got the modifier now
        self.new_attrs = []       # object names whose mesh got the attribute now
        self.edges = {}           # object name -> [(index, old)]
        self.smoothing = {}       # object name -> modifier name

    @property
    def edge_count(self):
        return sum(len(v) for v in self.edges.values())

    def revert(self):
        for obj_name, mod_name in self.smoothing.items():
            obj = bpy.data.objects.get(obj_name)
            mod = obj.modifiers.get(mod_name) if obj is not None else None
            if mod is not None:
                obj.modifiers.remove(mod)
        for obj_name in self.new_mods:
            obj = bpy.data.objects.get(obj_name)
            if obj is not None:
                remove_mod(obj, self.name)
        for obj_name, changed in self.edges.items():
            obj = bpy.data.objects.get(obj_name)
            if obj is not None and obj_name not in self.new_attrs:
                restore_edges(obj, self.name, changed)
        for obj_name in self.new_attrs:
            obj = bpy.data.objects.get(obj_name)
            if obj is not None:
                remove_attr(obj, self.name)


def assign(objects_edges, name, params, smoothing=True, domain=None):
    """Put edges (vertices: ``domain`` POINT) into bevel ``name`` and make sure each object
    has its modifier. ``objects_edges``: [(object, indices)]. Objects with no items are skipped.
    """
    change = Change(name)
    for obj, indices in objects_edges:
        if not indices:
            continue
        where = domain or domain_of(obj, name)
        created, changed = set_edges(obj, name, indices, 1.0, where)
        if created:
            change.new_attrs.append(obj.name)
        if changed:
            change.edges[obj.name] = changed
        if find_mod(obj, name) is None:
            add_mod(obj, name, params, where)
            change.new_mods.append(obj.name)
            if smoothing:
                added = ensure_smoothing(obj)
                if added:
                    change.smoothing[obj.name] = added
    return change


def remove_bevel(scene, name):
    """Delete a bevel everywhere: modifiers and attributes. Returns object count."""
    count = 0
    for obj in scene.objects:
        if obj.type != "MESH":
            continue
        removed = remove_mod(obj, name)
        removed = remove_attr(obj, name) or removed
        count += int(removed)
    return count


def remove_from_selected_edges(objects, name):
    """Edit Mode: take the selected edges out of bevel ``name`` only; an object left
    without edges of it loses the modifier and the attribute. Returns edges taken out."""
    total = 0
    for obj in objects:
        members = membership(obj, [name]).get(name, set())
        hit = members & selected_items(obj, domain_of(obj, name))
        if not hit:
            continue
        set_edges(obj, name, hit, 0.0)
        total += len(hit)
        if not (members - hit):
            remove_mod(obj, name)
            if not _used_by_other(obj, name):
                remove_attr(obj, name)
    return total


def remove_from_object(obj, name):
    """Bevel ``name`` off one object (modifier + attribute); other objects keep it."""
    removed = remove_mod(obj, name)
    if not _used_by_other(obj, name):
        removed = remove_attr(obj, name) or removed
    return removed


def _edge_values(obj, name):
    """{index: weight} of the bevel attribute (edges or vertices)."""
    if is_edit(obj):
        bm = _bm(obj)
        domain = domain_of(obj, name)
        layer = _layer(bm, domain, name)
        if layer is None:
            return {}
        return {e.index: e[layer] for e in _bm_items(bm, domain) if e[layer] != 0.0}
    attribute = obj.data.attributes.get(name)
    if attribute is None:
        return {}
    return {i: d.value for i, d in enumerate(attribute.data) if d.value != 0.0}


def make_unique(objects, name):
    """Split ``objects`` off bevel ``name`` into a new bevel with the same edges, weights and
    settings; the other objects keep ``name``. Returns the new attribute name."""
    new = new_attr_name()
    for obj in objects:
        mod = find_mod(obj, name)
        if mod is None:
            continue
        domain = domain_of(obj, name)
        values = _edge_values(obj, name)
        by_value = {}
        for index, value in values.items():
            by_value.setdefault(value, []).append(index)
        for value, indices in by_value.items():
            set_edges(obj, new, indices, value, domain)
        if domain == "POINT":
            mod.vertex_weight = new
        else:
            mod.edge_weight = new
        mod.name = pure.mod_name(pure.bevel_number(new))
        marks = marks_mod(obj, name)
        if marks is not None:
            from ..utilities import nodes
            nodes.set_input(marks, "Attribute", new)
        if not _used_by_other(obj, name):
            remove_attr(obj, name)
    return new


def unassign_selected(objects):
    """Take selected edges out of every bevel; a bevel left with no edges on an
    object is removed from it. Returns number of edges taken out."""
    total = 0
    for obj in objects:
        selected = {"EDGE": selected_items(obj, "EDGE"), "POINT": selected_items(obj, "POINT")}
        if not selected["EDGE"] and not selected["POINT"]:
            continue
        for name, edges in membership(obj).items():
            hit = edges & selected[domain_of(obj, name)]
            if not hit:
                continue
            set_edges(obj, name, hit, 0.0)
            total += len(hit)
            if not (edges - hit):
                remove_mod(obj, name)
                remove_attr(obj, name)
    return total


def cleanup(scene):
    """Remove bevel attributes without a modifier, modifiers without edges.
    Returns (attributes removed, modifiers removed)."""
    removed_attrs = 0
    removed_mods = 0
    for obj in scene.objects:
        if obj.type != "MESH":
            continue
        members = membership(obj)
        from .stack_edit import frozen_count

        frozen = {m.name for m in list(obj.modifiers)[:frozen_count(obj)]}      # their edges come back with Restore
        for name, mod in list(bevel_mods(obj).items()):
            if mod.name in frozen:
                continue
            if not members.get(name) and marks_mod(obj, name) is None:
                obj.modifiers.remove(mod)
                removed_mods += 1
        mods = bevel_mods(obj)
        for name in list(members):
            if name not in mods and not _used_by_other(obj, name):
                remove_attr(obj, name)
                removed_attrs += 1
    return removed_attrs, removed_mods


def _used_by_other(obj, name):
    """A shared mesh keeps the attribute while another user still has the modifier."""
    for other in bpy.data.objects:
        if other is not obj and other.data is obj.data and find_mod(other, name) is not None:
            return True
    return False
