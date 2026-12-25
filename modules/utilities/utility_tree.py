"""Utilities as a tree, for Manage Utilities.

A row is a modifier of a host that references an object (Boolean cutter, Mirror object,
Geometry Nodes input ...), in modifier stack order; an object in two modifiers gives two rows.
A row's object can have utilities of its own: that is the next level of the tree.

Removing:
- ``remove_row`` (X): the modifier only (a node modifier with more objects, like DNMT Attach,
  only lets go of this one); an object no longer used anywhere becomes a normal
  object again (shown, textured, no prefix, unparented keeping transform), a proxy is deleted.
- ``plan_delete`` / ``apply_delete`` (Shift+X): the object with its whole subtree: its own
  utilities and proxies used by nothing else, every modifier in the file pointing at them,
  meshes and the panel node group left without users. Ordinary children are reparented
  keeping their world transform.
"""

from collections import namedtuple

import bpy

from ...libs import main_tools

Row = namedtuple("Row", "host mod obj")

PROXY_KEY = "dnmt_proxy"
PROXY_PART_KEY = "dnmt_proxy_part"      # a utility copied for a proxy by make_unique (D)
# Modifiers where the object is optional: clear the pointer instead of removing the modifier.
OPTIONAL_OBJECT = {'MIRROR', 'ARRAY', 'SIMPLE_DEFORM', 'DISPLACE', 'CAST', 'WAVE', 'NORMAL_EDIT', 'SCREW', 'UV_PROJECT'}


# --- rows -----------------------------------------------------------------------------------

def rows(host, exclude_mirror=False, skip=()):
    """Rows of ``host`` in stack order; objects in ``skip`` (the path) are left out (no cycles)."""
    out = []
    for mod in main_tools.utility_modifiers(host, exclude_mirror):
        for obj in sorted(main_tools.modifier_objects(mod), key=lambda o: o.name):
            if obj is host or obj in skip or not obj.users_scene:   # deleted, still held by the modifier
                continue
            out.append(Row(host, mod, obj))
    return out


def has_children(obj, exclude_mirror=False, skip=()):
    return bool(rows(obj, exclude_mirror, skip))


def is_proxy(obj):
    return bool(obj.get(PROXY_KEY))


def has_print_offset(obj):
    from ..mods import print_offset

    return print_offset.get_mod(obj) is not None


# --- users ----------------------------------------------------------------------------------

def users(obj):
    """[(host, mod)] of every modifier in the file using ``obj`` (bevel marks only follow it)."""
    from . import nodes

    found = []
    for host in bpy.data.objects:
        if host is obj:
            continue
        for mod in getattr(host, "modifiers", ()):
            if obj in main_tools.modifier_objects(mod) and not nodes.is_group(mod, nodes.EDGE_MARKS):
                found.append((host, mod))
    return found


def _pointer_props(mod, obj):
    return [p.identifier for p in mod.bl_rna.properties
            if p.type == 'POINTER' and getattr(p.fixed_type, "identifier", "") == 'Object'
            and getattr(mod, p.identifier, None) is obj]


def detach(host, mod, obj):
    """Stop ``mod`` using ``obj``: clear the pointer when the modifier works without it,
    else remove the modifier. Returns 'cleared' or 'removed'."""
    if release(host, mod, obj):
        return 'cleared'
    props = _pointer_props(mod, obj)
    if mod.type in OPTIONAL_OBJECT and props:
        for prop in props:
            setattr(mod, prop, None)
        return 'cleared'
    _remove_modifier(host, mod)
    return 'removed'


def keeps_working(host, mod, obj):
    """A node modifier that goes on without ``obj``: it has other objects too (DNMT Attach), or
    the object is optional (the center of DNMT Radial Array)."""
    from . import nodes

    if mod.type != 'NODES':
        return False
    if nodes.is_group(mod, nodes.RADIAL) or nodes.is_group(mod, nodes.DISTRIBUTE):
        return True                                     # the center / proximity / axis object is optional
    if nodes.is_group(mod, nodes.CUTTER):
        return nodes.input_value(mod, "Object") is not obj
    return bool(main_tools.modifier_objects(mod) - {obj, host})


def release(host, mod, obj):
    """Empty the Object slots holding ``obj`` and take it out of the modifier's collections.
    False when the modifier has to be removed instead."""
    from . import bools
    from .detach import _gn_object_inputs, _set_gn

    if not keeps_working(host, mod, obj):
        return False
    for identifier, value in _gn_object_inputs(mod):
        if value is obj:
            _set_gn(mod, identifier, None)
    for value in main_tools.geonodes_input_values(mod):
        if isinstance(value, bpy.types.Collection):
            for collection in (value, *value.children_recursive):
                if obj.name in collection.objects:
                    collection.objects.unlink(obj)
    if not obj.users_collection:
        bools.link_like(obj, host)
    host.update_tag()
    return True


def _remove_modifier(host, mod):
    group = getattr(mod, "node_group", None) if mod.type == 'NODES' else None
    host.modifiers.remove(mod)
    _drop_group(group)


def _drop_group(group):
    from .bools import PANEL_GROUP

    if group is not None and group.users == 0 and group.name.startswith(PANEL_GROUP) and not group.use_fake_user:
        bpy.data.node_groups.remove(group)


# --- X: remove the modifier ----------------------------------------------------------------

def restore_object(obj, host=None):
    """A former utility back to a normal object."""
    from . import bools

    obj.display_type = 'TEXTURED'
    obj.hide_render = False
    obj.hide_viewport = False
    obj.visible_shadow = True
    try:
        obj.hide_set(False)
    except RuntimeError:
        pass
    obj.name = bools.base_name(obj.name)
    if obj.parent is not None and (host is None or obj.parent is host):
        bools.parent_keep(obj, None)


def remove_row(row):
    """Remove the row's modifier; returns what happened to the object:
    'kept' (used elsewhere), 'restored', 'deleted' (proxy). A Radial Cutter's part gets its
    Radial Array around the host back; Distribute only lets go of its Proximity / Axis Object."""
    from . import nodes

    from . import radial

    host, mod, obj = row
    if nodes.is_group(mod, nodes.CUTTER) and nodes.input_value(mod, "Object") is obj:
        radial.to_radial(host, mod)                     # the array goes back onto the part
    elif nodes.is_group(mod, nodes.DISTRIBUTE):
        release(host, mod, obj)                         # the copies stay, full size without the object
    elif not (main_tools.modifier_objects(mod) - {obj, host} and release(host, mod, obj)):
        _remove_modifier(host, mod)
    if users(obj):
        return 'kept'
    if is_proxy(obj):
        # the utilities copied for it (make_unique) go too, unless something else uses them
        parts = [o for o in nodes._own_utilities(obj) if o.get(PROXY_PART_KEY)]
        gone = {obj, *parts}
        parts = [o for o in parts if all(h in gone for h, _m in users(o))]
        delete_objects([obj, *parts])
        return 'deleted'
    restore_object(obj, host)
    return 'restored'


# --- Shift+X: delete the subtree -----------------------------------------------------------

def plan_delete(row):
    """{'objects': [...], 'detach': [(host, mod, obj)], 'reparent': [(child, new parent)]}"""
    from . import nodes

    doomed = []

    def visit(obj):
        if obj in doomed or obj is row.host:
            return
        doomed.append(obj)
        for sub in rows(obj, skip={row.host, *doomed}):
            visit(sub.obj)
        for child in obj.children:
            if is_proxy(child):
                visit(child)

    visit(row.obj)
    # utilities still used outside the subtree stay
    changed = True
    while changed:
        changed = False
        for obj in doomed[1:]:
            outside = [h for h, _m in users(obj) if h not in doomed]
            if outside and not is_proxy(obj):
                doomed.remove(obj)
                changed = True
    detach_list = []
    for obj in doomed:
        for host, mod in users(obj):
            if host not in doomed:
                detach_list.append((host, mod, obj))
    reparent = []
    for obj in doomed:
        for child in obj.children:
            if child not in doomed:
                new_parent = obj.parent
                while new_parent is not None and new_parent in doomed:
                    new_parent = new_parent.parent
                reparent.append((child, new_parent))
    return {'objects': doomed, 'detach': detach_list, 'reparent': reparent}


def describe_plan(plan, limit=8):
    names = [o.name for o in plan['objects']]
    lines = [f"Delete {len(names)} object(s): " + ", ".join(names[:limit]) + (" ..." if len(names) > limit else "")]
    removed = sum(1 for h, m, o in plan['detach'] if m.type not in OPTIONAL_OBJECT and not keeps_working(h, m, o))
    cleared = len(plan['detach']) - removed
    lines.append(f"{removed} modifier(s) removed" + (f", {cleared} cleared" if cleared else ""))
    if plan['reparent']:
        lines.append(f"{len(plan['reparent'])} child object(s) keep their place")
    return lines


def apply_delete(plan):
    from . import bools

    done = set()
    for host, mod, obj in plan['detach']:
        key = (host.name, mod.name)
        if key in done or host.modifiers.get(mod.name) is None:
            continue
        if detach(host, mod, obj) == 'removed':
            done.add(key)
    for child, parent in plan['reparent']:
        bools.parent_keep(child, parent)
    delete_objects(plan['objects'])


def delete_objects(objects):
    """Delete objects and the meshes / curves they leave without users."""
    datas = []
    for obj in list(objects):
        if obj.data is not None:
            datas.append(obj.data)
        bpy.data.objects.remove(obj, do_unlink=True)
    for data in datas:
        try:
            if data.users == 0:
                getattr(bpy.data, _data_collection(data)).remove(data)
        except (ReferenceError, AttributeError, KeyError):
            pass


def _data_collection(data):
    return {
        bpy.types.Mesh: "meshes", bpy.types.Curve: "curves", bpy.types.Lattice: "lattices",
        bpy.types.Armature: "armatures",
    }.get(type(data), "meshes")


# --- proxy tools ----------------------------------------------------------------------------

def toggle_print_offset(obj, value):
    """P: add / remove the print-offset Solidify. Returns True when it is on afterwards."""
    from ..mods import print_offset

    mod = print_offset.get_mod(obj)
    if mod is not None:
        obj.modifiers.remove(mod)
        return False
    print_offset.ensure_mod(obj, value)
    return True


def make_unique(obj):
    """D: an instancing proxy gets the original's mesh, copies of its modifiers and of the utilities
    parented under it, so the stack stays editable (text / curve original: the geometry is baked);
    a shared mesh gets its own copy. Returns True when something changed."""
    from . import bools, nodes

    source = bools.proxy_source(obj)
    if source is not None:
        if source.type == obj.type:
            made = nodes.instance_to_original(obj)
            if made is not None:
                for util in made:
                    util[PROXY_PART_KEY] = True
                return True
        return bools.bake_proxy(obj, bpy.context.evaluated_depsgraph_get())
    if obj.data is None or obj.data.users <= 1:
        return False
    obj.data = obj.data.copy()
    return True
