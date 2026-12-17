"""Radial Array <-> Radial Cutter.

A part arrayed around the object it cuts / is attached to would be a dependency cycle (the
array reads the host, the host reads the part). Then the array moves onto the host as
DNMT Radial Cutter: the host reads the part, copies it around itself and joins / cuts.
Settings go along both ways:

    Radial Array on the part          Radial Cutter on the host
    Center Object = host        <->   Center Object empty (the host's origin)
    Center Object = other X     <->   Center Object = X
    Axes Of: This Object (part) <->   Axes Of: Copied Object
    Axes Of: Center Object      <->   Axes Of: This Object (host) or Center Object (X)
"""

from . import nodes

CUTTER = nodes.CUTTER
SHARED = ("Count", "Spread", "Angle", "Axis", "Bisect", "Mirror Wedge", "Wedge Rotation", "Merge by Distance", "Distance")
OPERATIONS = {'DIFFERENCE': "Difference", 'UNION': "Union", 'INTERSECT': "Intersect", 'JOIN': "Join"}
REFUSED = {'SLICE', 'PANEL'}
REFUSED_NOTE = "Slice / Panel do not work with copies around the host itself"


def around(part, host):
    """The part's Radial Array turning it around ``host`` (a cycle once the host uses the part)."""
    for mod in part.modifiers:
        if nodes.is_group(mod, nodes.RADIAL) and nodes.input_value(mod, "Center Object") is host:
            return mod
    return None


def cutter_of(host, part):
    """The Radial Cutter of ``host`` copying ``part``."""
    for mod in host.modifiers:
        if nodes.is_group(mod, CUTTER) and nodes.input_value(mod, "Object") is part:
            return mod
    return None


def add_cutter(host, part, operation, solver='EXACT', index=None):
    """A new Radial Cutter of ``part`` on ``host`` (at ``index`` in the stack, else last)."""
    from . import bools

    mod = nodes.add_modifier(host, CUTTER)
    mod.name = bools.base_name(part.name) if host.modifiers.get(bools.base_name(part.name)) is None else mod.name
    nodes.set_input(mod, "Object", part)
    nodes.set_input(mod, "Operation", OPERATIONS[operation])
    nodes.set_input(mod, "Solver", solver.title())
    if index is not None:
        host.modifiers.move(host.modifiers.find(mod.name), index)
    host.update_tag()
    return mod


def to_cutter(part, radial, host, operation, solver='EXACT', index=None):
    """Move the part's Radial Array onto ``host`` as a Radial Cutter, settings kept."""
    mod = add_cutter(host, part, operation, solver, index)
    for name in SHARED:
        value = nodes.input_value(radial, name)
        if value is not None:
            nodes.set_input(mod, name, value)
    center = nodes.input_value(radial, "Center Object")
    axes = nodes.input_value(radial, "Axes Of")
    nodes.set_input(mod, "Center Object", None if center is host else center)
    if axes == "This Object":
        nodes.set_input(mod, "Axes Of", "Copied Object")
    elif axes == "Center Object":
        nodes.set_input(mod, "Axes Of", "This Object" if center is host else "Center Object")
    part.modifiers.remove(radial)
    part.update_tag()
    return mod


def to_radial(host, cutter):
    """Back: the Radial Cutter's part gets a Radial Array around the host (or its Center
    Object), the cutter modifier goes. Returns the new Radial Array (None without a part)."""
    part = nodes.input_value(cutter, "Object")
    if part is None:
        return None
    mod = nodes.add_modifier(part, nodes.RADIAL)
    for name in SHARED:
        value = nodes.input_value(cutter, name)
        if value is not None:
            nodes.set_input(mod, name, value)
    center = nodes.input_value(cutter, "Center Object") or host
    axes = nodes.input_value(cutter, "Axes Of")
    nodes.set_input(mod, "Center Object", center)
    nodes.set_input(mod, "Axes Of", "This Object" if axes == "Copied Object" else "Center Object"
                    if axes in ("This Object", "Center Object") else "This Object")
    host.modifiers.remove(cutter)
    host.update_tag()
    part.update_tag()
    return mod


def used_by(host, part):
    """How ``host`` uses ``part``: ('BOOLEAN', mod) / ('PANEL', mod) / ('SLICE', mod) /
    ('ATTACH', mod) / ('CUTTER', mod) / (None, None)."""
    from . import bools
    from .utility_tree import users

    for mod in host.modifiers:
        if mod.type == 'BOOLEAN' and mod.operand_type == 'OBJECT' and mod.object is part:
            sliced = any(h.name.endswith(bools.SLICE_SUFFIX) and h.name.startswith(host.name) for h, _m in users(part))
            return ('SLICE' if sliced else 'BOOLEAN'), mod
        if mod.type == 'NODES' and getattr(mod.node_group, "name", "").startswith(bools.PANEL_GROUP) \
                and part in nodes.main_tools.modifier_objects(mod):
            return 'PANEL', mod
        if nodes.is_group(mod, nodes.ATTACH) and part in nodes.main_tools.modifier_objects(mod):
            return 'ATTACH', mod
        if nodes.is_group(mod, CUTTER) and nodes.input_value(mod, "Object") is part:
            return 'CUTTER', mod
    return None, None
