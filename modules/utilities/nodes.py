"""Geometry Nodes modifiers of the add-on: Attach, Instance, Radial Array.

The node groups live in ``assets/dnmt_nodes.blend`` - made to be opened and edited by hand; the
add-on appends a group by name the first time it is needed, a group already in the file is used
as it is (so edits made inside a project stay).

One rule for the operator: the modifier goes on the active object, the other selected objects
are its inputs (attached objects / the instanced object / the center of the array).
"""

import pathlib

import bpy

from ...libs import main_tools

BLEND = pathlib.Path(__file__).resolve().parents[2] / "assets" / "dnmt_nodes.blend"
ATTACH, INSTANCE, RADIAL = "DNMT Attach", "DNMT Instance", "DNMT Radial Array"
CENTER_KEY = "dnmt_center"           # Empty standing in for an object as the center of an array
HOST_TYPES = {'MESH', 'CURVE', 'FONT'}

KINDS = [
    ('ATTACH', "Attach", "Join the selected objects to the active one without a boolean. "
                         "An existing Attach modifier gets them in its free slots", 'AUTOMERGE_ON', 0),
    ('INSTANCE', "Instance", "The active object shows the selected object's final geometry instead of its own", 'DUPLICATE', 1),
    ('RADIAL', "Radial Array", "Copies of the active object around its origin, or around the selected object. "
                              "F9: copies of the selected object added to the active one", 'MOD_ARRAY', 2),
]
GROUPS = {'ATTACH': ATTACH, 'INSTANCE': INSTANCE, 'RADIAL': RADIAL}


def node_group(name):
    """The group of this file, appended from the add-on's .blend when missing."""
    group = bpy.data.node_groups.get(name)
    if group is None or group.bl_idname != 'GeometryNodeTree':
        with bpy.data.libraries.load(str(BLEND), link=False) as (source, target):
            if name not in source.node_groups:
                raise RuntimeError(f"{name} is missing in {BLEND.name}")
            target.node_groups = [name]
        group = target.node_groups[0]
        if group.asset_data is not None:
            group.asset_clear()             # an asset of the library, not of every project
        group.use_fake_user = False
    group.is_modifier = True                # older files: the group could not be picked in a modifier
    return group


def object_slots(mod):
    """[(socket identifier, object or None)] of the modifier's Object inputs."""
    from .detach import _gn_object_inputs

    return _gn_object_inputs(mod)


def is_group(mod, name):
    return mod.type == 'NODES' and mod.node_group is not None and mod.node_group.name == name


def add_modifier(host, name):
    mod = host.modifiers.new(name, 'NODES')
    mod.node_group = node_group(name)
    return mod


def attach_objects(host, objects, new_modifier=False):
    """Put ``objects`` into Attach modifiers of ``host``: free slots first, a new modifier when
    there are none. Returns (modifiers used, objects that were attached already)."""
    from .detach import _set_gn

    mods = [m for m in host.modifiers if is_group(m, ATTACH)]
    there = set().union(*(main_tools.modifier_objects(m) for m in mods)) if mods else set()
    todo = [o for o in objects if o not in there]
    free = [] if new_modifier else [(m, ident) for m in mods for ident, value in object_slots(m) if value is None]
    used = []
    while todo:
        if not free:
            mod = add_modifier(host, ATTACH)
            free = [(mod, ident) for ident, _value in object_slots(mod)]
        mod, ident = free.pop(0)
        _set_gn(mod, ident, todo.pop(0))
        if mod not in used:
            used.append(mod)
    for mod in used:
        host.update_tag()
    return used, [o for o in objects if o in there]


def input_value(mod, name):
    """Value of a Geometry Nodes modifier input by its interface name (None when missing)."""
    for item in mod.node_group.interface.items_tree:
        if getattr(item, "in_out", None) == 'INPUT' and item.name == name:
            inputs = getattr(getattr(mod, "properties", None), "inputs", None)
            return getattr(inputs, item.identifier).value if inputs is not None else mod.get(item.identifier)
    return None


# --- array centers without dependency cycles ---------------------------------------------------
# Object Info makes a modifier wait for the whole geometry of its object, even when only the
# transform is read. A part arrayed around its host and then attached to / cut from that host is
# a cycle; an Empty at the host's origin gives the same center and axes without the geometry.

def is_center(obj):
    return bool(obj.get(CENTER_KEY))


def _geometry_sources(obj):
    """Objects whose geometry the modifiers of ``obj`` wait for."""
    from .utility_tree import OPTIONAL_OBJECT

    found = set()
    for mod in getattr(obj, "modifiers", ()):
        if mod.type not in OPTIONAL_OBJECT:          # those read only the transform
            found |= main_tools.modifier_objects(mod)
    found.discard(obj)
    return found


def _closure(obj):
    """``obj`` and everything its geometry depends on."""
    seen, todo = {obj}, [obj]
    while todo:
        for source in _geometry_sources(todo.pop()):
            if source not in seen:
                seen.add(source)
                todo.append(source)
    return seen


def center_empty(host):
    """The Empty at the origin of ``host`` (a child without own transform), made when missing."""
    from . import bools

    for child in host.children:
        if is_center(child):
            return child
    empty = bpy.data.objects.new(f"{bools.base_name(host.name)}_center", None)
    empty[CENTER_KEY] = True
    empty.empty_display_type = 'ARROWS'
    empty.empty_display_size = 0.1
    bools.link_like(empty, host)
    empty.parent = host
    return empty


def free_centers(host):
    """Replace the array centers that depend on their own array, among everything ``host`` is
    made of. All other settings stay. Returns the changed objects."""
    changed = []
    for obj in _closure(host):
        for mod in getattr(obj, "modifiers", ()):
            center = input_value(mod, "Center Object") if is_group(mod, RADIAL) else None
            if center is not None and center is not obj and obj in _closure(center):
                from .bools import set_gn_input
                set_gn_input(mod, "Center Object", center_empty(center))
                obj.update_tag()
                changed.append(obj)
    return changed


class OBJECT_OT_dnmt_add_nodes(bpy.types.Operator):
    bl_idname = "object.dnmt_add_nodes"
    bl_label = "DNMT Nodes"
    bl_description = "The modifier goes on the active object, the other selected objects are its inputs"
    bl_options = {'REGISTER', 'UNDO'}

    kind: bpy.props.EnumProperty(name="Modifier", items=KINDS, default='ATTACH')  # type: ignore
    new_modifier: bpy.props.BoolProperty(
        name="New Modifier", description="Do not fill the free slots of an existing Attach modifier", default=False)  # type: ignore
    as_utility: bpy.props.BoolProperty(
        name="Make Utilities", description="Attached objects: utility display, not rendered, parented to the active object",
        default=True)  # type: ignore
    array_selected: bpy.props.BoolProperty(
        name="Array Selected Object", description="Copies of the selected object are added to the active one, around "
        "the active object's origin. Off: the active object is copied around the selected one", default=False)  # type: ignore

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.active_object is not None and context.active_object.type in HOST_TYPES

    @classmethod
    def description(cls, context, properties):
        return dict((i[0], i[2]) for i in KINDS)[properties.kind]

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        if self.kind == 'ATTACH':
            layout.prop(self, "new_modifier")
            layout.prop(self, "as_utility")
        elif self.kind == 'RADIAL':
            layout.prop(self, "array_selected")
            if self.array_selected:
                layout.prop(self, "as_utility")

    def execute(self, context):
        from . import bools

        host = context.active_object
        others = sorted((o for o in context.selected_objects if o is not host), key=lambda o: o.name)
        if self.kind == 'ATTACH':
            others = [o for o in others if o.type in bools.PROXY_TYPES]
        elif len(others) > 1:
            self.report({'WARNING'}, "Select one object besides the active one")
            return {'CANCELLED'}

        if self.kind == 'ATTACH' and others:
            used, known = attach_objects(host, others, self.new_modifier)
            for obj in others:
                if self.as_utility and obj not in known:
                    bools.apply_utility_display(obj)
                    bools.parent_keep(obj, host)
            free_centers(host)
            note = f"Attached {len(others) - len(known)} object(s)"
            if known:
                note += f"; {len(known)} attached already"
            self.report({'INFO'}, note)
            return {'FINISHED'}

        mod = add_modifier(host, GROUPS[self.kind])
        if others and self.kind == 'RADIAL' and self.array_selected:
            if not (bools.set_gn_input(mod, "Array Other Object", True) and bools.set_gn_input(mod, "Object", others[0])):
                host.modifiers.remove(mod)
                self.report({'WARNING'}, f"This file has an older {RADIAL}: rename that node group and try again")
                return {'CANCELLED'}
            if self.as_utility:
                bools.apply_utility_display(others[0])
                bools.parent_keep(others[0], host)
        elif others:
            bools.set_gn_input(mod, "Object" if self.kind == 'INSTANCE' else "Center Object", others[0])
        free_centers(host)
        scale = host.matrix_world.to_scale()
        if self.kind == 'RADIAL' and max(scale) - min(scale) > 1e-4 * max(abs(v) for v in scale):
            self.report({'WARNING'}, "The object has a non-uniform scale: the circle is squashed until it is applied (Ctrl+A)")
        return {'FINISHED'}


class OBJECT_MT_dnmt_nodes(bpy.types.Menu):
    bl_idname = "OBJECT_MT_dnmt_nodes"
    bl_label = "DNMT Nodes"

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'EXEC_REGION_WIN'
        for ident, label, _desc, icon, _n in KINDS:
            layout.operator(OBJECT_OT_dnmt_add_nodes.bl_idname, text=label, icon=icon).kind = ident


classes = (OBJECT_OT_dnmt_add_nodes, OBJECT_MT_dnmt_nodes)
MENUS = ("VIEW3D_MT_object", "OBJECT_MT_modifier_add")      # Object menu, Add Modifier


def menu_item(self, context):
    self.layout.menu(OBJECT_MT_dnmt_nodes.bl_idname, icon='GEOMETRY_NODES')


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    for name in MENUS:
        getattr(bpy.types, name).append(menu_item)


def unregister():
    for name in MENUS:
        getattr(bpy.types, name).remove(menu_item)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
