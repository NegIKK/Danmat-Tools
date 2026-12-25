"""Geometry Nodes modifiers of the add-on: Attach, Instance, Radial Array, Radial Cutter, Distribute,
Surface Insert, Support Boolean.

The node groups live in ``assets/dnmt_nodes.blend`` - made to be opened and edited by hand; the
add-on appends a group by name the first time it is needed, a group already in the file is used
as it is (so edits made inside a project stay). Everything works without the add-on: no
helper objects, no drivers.

The active object is the one everything is about, the operator works by what is selected:
- Attach: the selected objects are joined to the active one;
- Instance: every selected object shows the active one's final geometry;
- Radial Array: one object - copies of itself around its origin; more - every selected object is
  copied around the active one. A selected object the active one already cuts / attaches gets a
  Radial Cutter on the active one instead (radial.py: no dependency cycle);
- Surface Insert: the selected meshes with an open edge are inserted into the active one's surface
  (support loops for Subdivision, nothing done to normals), slots like Attach;
- Support Boolean (experimental): the selected closed meshes cut the active one with support loops
  on both sides of the seam.
"Make Instance Real" turns an instance back into a real copy: the original's mesh, modifiers and
their utilities.
"""

import pathlib

import bpy

from ...libs import main_tools

BLEND = pathlib.Path(__file__).resolve().parents[2] / "assets" / "dnmt_nodes.blend"
ATTACH, INSTANCE, RADIAL, CUTTER = "DNMT Attach", "DNMT Instance", "DNMT Radial Array", "DNMT Radial Cutter"
DISTRIBUTE = "DNMT Distribute"
SURFACE_INSERT, SUPPORT_BOOLEAN = "DNMT Surface Insert", "DNMT Support Boolean"
EDGE_MARKS = "DNMT Edge Marks"            # bevel weights in the middle of the stack: mods/stack_edit.py
SLOTTED = (ATTACH, SURFACE_INSERT, SUPPORT_BOOLEAN)     # Object 1..5 + Collection: free slots filled first
INTERNAL = ("DNMT Radial Step", "DNMT Radial Wedge", "DNMT Radial Copies", "DNMT Mesh Boolean",
            "DNMT Distribute Layout", "DNMT Distribute Grid", "DNMT Distribute Shape",
            "DNMT Distribute Falloff", "DNMT Insert Objects", "DNMT Index Boolean", "DNMT Even Offset",
            "DNMT Imprint")                 # parts of other groups
HOST_TYPES = {'MESH', 'CURVE', 'FONT'}

KINDS = [
    ('ATTACH', "Attach", "Join the selected objects to the active one without a boolean. "
                         "An existing Attach modifier gets them in its free slots", 'AUTOMERGE_ON', 0),
    ('INSTANCE', "Instance", "Every selected object shows the active object's final geometry instead of its own, "
                             "in its own place. One object: a new instance of it, moved at once (like Alt+D)", 'DUPLICATE', 1),
    ('RADIAL', "Radial Array", "One object: copies of it around its origin. More objects: every selected one is "
                              "copied around the active one; one the active already cuts / attaches: Radial Cutter on "
                              "the active (F9: Radial Cutter Join for all)", 'MOD_ARRAY', 2),
    ('DISTRIBUTE', "Distribute", "Copies of the active object on a grid / cylinder / disc. A second selected object "
                                 "becomes its Proximity Object: copies inside it, smaller towards its edge", 'GRID', 3),
    ('INSERT', "Surface Insert", "The selected meshes with an open edge are inserted into the active one's surface: "
                                 "the edge and Loops rings lie on it (support loops for Subdivision), the surface is "
                                 "cut and welded. Normals are not touched", 'MOD_SHRINKWRAP', 4),
    ('SUPPORT', "Support Boolean", "Experimental: the selected closed meshes cut the active one (Difference) with "
                                   "support loops on both sides of the seam, like a flat bevel", 'MOD_BEVEL', 5),
]
GROUPS = {'ATTACH': ATTACH, 'INSTANCE': INSTANCE, 'RADIAL': RADIAL, 'DISTRIBUTE': DISTRIBUTE,
          'INSERT': SURFACE_INSERT, 'SUPPORT': SUPPORT_BOOLEAN}
# menu inputs: item names in order (before 5.2 a menu value is a number, 2 + the item's place)
MENUS_OF = {
    "Spread": ("Full Circle", "Arc"), "Axis": ("X", "Y", "Z"),
    "Axes Of": ("This Object", "Center Object", "Copied Object"),
    "Operation": ("Join", "Difference", "Union", "Intersect"), "Solver": ("Exact", "Float", "Manifold"),
    "Type": ("Square", "Diagonal", "Hexagonal"), "Fill": ("Count", "Size"), "Anchor": ("Center", "Corner"),
    "Shape": ("Flat", "Cylinder", "Disc"), "Falloff": ("None", "Axis", "Object"), "Falloff Axis": ("X", "Y", "Z"),
    "Blend Falloff": ("Linear", "Smooth"), "Direction": ("Insert Axis", "Insert Normal"),
    "Inner Part": ("Follow Surface", "As Modeled"), "Boolean": ("Difference", "Union", "Intersect"),
}
MENU_BASE = 2


def _append(name):
    """Append a group (with the groups it uses). A used group the file has already is kept: the
    appended copy (name.001) gives way to it."""
    before = set(bpy.data.node_groups)
    with bpy.data.libraries.load(str(BLEND), link=False) as (source, target):
        if name not in source.node_groups:
            raise RuntimeError(f"{name} is missing in {BLEND.name}")
        target.node_groups = [name]
    group = target.node_groups[0]
    for new in set(bpy.data.node_groups) - before:
        if new.asset_data is not None:
            new.asset_clear()             # an asset of the library, not of every project
        new.use_fake_user = False
        base = new.name.rsplit(".", 1)[0]
        if new is not group and base in INTERNAL and base != new.name and base in bpy.data.node_groups:
            new.user_remap(bpy.data.node_groups[base])
            bpy.data.node_groups.remove(new)
    return group


def node_group(name):
    """The group of this file, appended from the add-on's .blend when missing."""
    group = bpy.data.node_groups.get(name)
    if group is None or group.bl_idname != 'GeometryNodeTree':
        group = _append(name)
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


def attach_objects(host, objects, new_modifier=False, group=ATTACH):
    """Put ``objects`` into ``group`` modifiers of ``host`` (Attach, Surface Insert, Support Boolean):
    free slots first, a new modifier when there are none. Returns (modifiers used, objects that were
    there already)."""
    from .detach import _set_gn

    mods = [m for m in host.modifiers if is_group(m, group)]
    there = set().union(*(main_tools.modifier_objects(m) for m in mods)) if mods else set()
    todo = [o for o in objects if o not in there]
    free = [] if new_modifier else [(m, ident) for m in mods for ident, value in object_slots(m) if value is None]
    used = []
    while todo:
        if not free:
            mod = add_modifier(host, group)
            if group != ATTACH:
                from . import bools
                set_input(mod, "Solver", {'EXACT': "Exact", 'FLOAT': "Float"}.get(bools.default_solver(), "Manifold"))
            free = [(mod, ident) for ident, _value in object_slots(mod)]
        mod, ident = free.pop(0)
        _set_gn(mod, ident, todo.pop(0))
        if mod not in used:
            used.append(mod)
    for mod in used:
        host.update_tag()
    return used, [o for o in objects if o in there]


def _item(mod, name):
    for item in mod.node_group.interface.items_tree:
        if getattr(item, "in_out", None) == 'INPUT' and item.name == name:
            return item
    return None


def input_value(mod, name):
    """Value of a Geometry Nodes modifier input by its interface name (None when missing).
    Menus give the item's name in every version."""
    item = _item(mod, name)
    if item is None:
        return None
    inputs = getattr(getattr(mod, "properties", None), "inputs", None)
    if inputs is not None:
        return getattr(getattr(inputs, item.identifier), "value", None)
    value = mod.get(item.identifier)
    if item.socket_type == 'NodeSocketMenu' and isinstance(value, int):
        names = MENUS_OF.get(name, ())
        return names[value - MENU_BASE] if 0 <= value - MENU_BASE < len(names) else None
    if hasattr(value, "to_list"):
        value = value.to_list()
    return value


def set_input(mod, name, value):
    """Set an input by its interface name; menus by item name. False when it is missing."""
    item = _item(mod, name)
    if item is None:
        return False
    inputs = getattr(getattr(mod, "properties", None), "inputs", None)
    if inputs is not None:
        getattr(inputs, item.identifier).value = value
    else:
        if item.socket_type == 'NodeSocketMenu' and isinstance(value, str):
            names = MENUS_OF.get(name, ())
            if value not in names:
                return False
            value = MENU_BASE + names.index(value)
        mod[item.identifier] = value
    mod.id_data.update_tag()
    return True


# --- what an object is made of ---------------------------------------------------------------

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


def make_instance(source):
    """New object showing the final geometry of ``source`` (DNMT Instance), with its place, parent,
    collections and display."""
    from . import bools

    obj = bpy.data.objects.new(source.name, bools.proxy_point_mesh())
    bools.link_like(obj, source)
    obj.parent = source.parent
    obj.parent_type = source.parent_type
    obj.parent_bone = source.parent_bone
    if source.parent_type in {'VERTEX', 'VERTEX_3'}:
        obj.parent_vertices = source.parent_vertices
    obj.matrix_parent_inverse = source.matrix_parent_inverse
    for name in ("rotation_mode", "location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale",
                 "delta_location", "delta_rotation_euler", "delta_rotation_quaternion", "delta_scale",
                 "display_type", "color", "hide_render", "visible_shadow"):
        setattr(obj, name, getattr(source, name))
    set_input(add_modifier(obj, INSTANCE), "Object", source)
    return obj


def _start_move(context):
    """Start Blender's Move (G) in the viewport, also when called from the N-panel."""
    area = context.area
    if bpy.app.background or area is None or area.type != 'VIEW_3D':
        return
    region = next((r for r in area.regions if r.type == 'WINDOW'), None)
    if region is not None:
        with context.temp_override(area=area, region=region):
            bpy.ops.transform.translate('INVOKE_DEFAULT')


class OBJECT_OT_dnmt_add_nodes(bpy.types.Operator):
    bl_idname = "object.dnmt_add_nodes"
    bl_label = "DNMT Nodes"
    bl_description = "Attach / Instance / Radial Array"
    bl_options = {'REGISTER', 'UNDO'}

    kind: bpy.props.EnumProperty(name="Modifier", items=KINDS, default='ATTACH')  # type: ignore
    new_modifier: bpy.props.BoolProperty(
        name="New Modifier", description="Do not fill the free slots of an existing modifier of this kind "
        "(Attach, Surface Insert, Support Boolean)", default=False)  # type: ignore
    as_utility: bpy.props.BoolProperty(
        name="Make Utilities", description="Attached objects: utility display, not rendered, parented to the active object",
        default=True)  # type: ignore
    array_selected: bpy.props.BoolProperty(
        name="Copies Join Active", description="A Radial Cutter (Join) on the active object per selected object: "
        "the copies are added to the active one. Off: every selected object gets its own array around the active one",
        default=False)  # type: ignore
    bisect: bpy.props.BoolProperty(
        name="Bisect", description="Radial Array: keep one wedge of the object (360 / Count) and close the circle "
        "with its copies, like Mirror's Bisect. Also in the modifier, Bisect panel", default=False)  # type: ignore

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.active_object is not None

    @classmethod
    def description(cls, context, properties):
        return dict((i[0], i[2]) for i in KINDS)[properties.kind]

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        if self.kind in ('ATTACH', 'INSERT', 'SUPPORT'):
            layout.prop(self, "new_modifier")
            layout.prop(self, "as_utility")
        elif self.kind == 'DISTRIBUTE' and len(context.selected_objects) > 1:
            layout.prop(self, "as_utility")
        elif self.kind == 'RADIAL':
            several = len(context.selected_objects) > 1
            if several:
                layout.prop(self, "array_selected")
            if several and self.array_selected:
                layout.prop(self, "as_utility")
            else:
                layout.prop(self, "bisect")

    def invoke(self, context, event):
        self.created = None
        result = self.execute(context)
        if self.created is not None:
            _start_move(context)                        # not in execute: F9 must not move again
        return result

    def execute(self, context):
        active = context.active_object
        others = sorted((o for o in context.selected_objects if o is not active and o.type in HOST_TYPES),
                        key=lambda o: o.name)
        if self.kind == 'ATTACH':
            return self.attach(active, others)
        if self.kind in ('INSERT', 'SUPPORT'):
            return self.slotted(active, others, GROUPS[self.kind])
        if self.kind == 'INSTANCE':
            if context.selected_objects == [active]:
                return self.instance_of(context, active)
            return self.instance(active, others)
        if self.kind == 'DISTRIBUTE':
            return self.distribute(active, others)
        return self.radial(active, others)

    def distribute(self, active, others):
        """Distribute on the active object; the first other object (by name) is its Proximity Object."""
        from . import bools, radial

        if self._not_host(active):
            return {'CANCELLED'}
        mod = add_modifier(active, DISTRIBUTE)
        shapes = [o for o in others if o.type in {'MESH', 'CURVE'}]
        if not shapes:
            self.report({'INFO'}, f"Distribute on {active.name}")
            return {'FINISHED'}
        near = shapes[0]
        if radial.used_by(near, active)[0] is not None or active in _closure(near):
            self.report({'WARNING'}, f"Distribute on {active.name}; {near.name} is made with {active.name} "
                                     "(dependency cycle): not used as Proximity Object")
            return {'FINISHED'}
        set_input(mod, "Proximity Object", near)
        set_input(mod, "Falloff", "Object")
        if self.as_utility:
            bools.apply_utility_display(near)
            bools.parent_keep(near, active)
        note = f"Distribute on {active.name}, Proximity Object {near.name}"
        if len(shapes) > 1:
            note += "; one Proximity Object only, not used: " + ", ".join(o.name for o in shapes[1:])
        self.report({'WARNING'} if len(shapes) > 1 else {'INFO'}, note)
        return {'FINISHED'}

    def _not_host(self, obj):
        if obj.type in HOST_TYPES:
            return False
        self.report({'WARNING'}, f"{obj.name} cannot take a modifier (mesh, curve or text)")
        return True

    def attach(self, host, others):
        from . import bools

        others = [o for o in others if o.type in bools.PROXY_TYPES]
        if self._not_host(host):
            return {'CANCELLED'}
        if not others:
            self.report({'WARNING'}, "Select the objects to attach, then the object they join")
            return {'CANCELLED'}
        from . import radial

        converted = []
        for obj in list(others):                # arrayed around this host: Radial Cutter, Join
            array = radial.around(obj, host)
            if array is not None and radial.cutter_of(host, obj) is None:
                radial.to_cutter(obj, array, host, 'JOIN')
                converted.append(obj)
                others.remove(obj)
        used, known = attach_objects(host, others, self.new_modifier) if others else ([], [])
        for obj in (*others, *converted):
            if self.as_utility and obj not in known:
                bools.apply_utility_display(obj)
                bools.parent_keep(obj, host)
        note = f"Attached {len(others) - len(known) + len(converted)} object(s)"
        if known:
            note += f"; {len(known)} attached already"
        if converted:
            note += f"; Radial Array of {', '.join(o.name for o in converted)} converted to Radial Cutter on {host.name}"
        self.report({'INFO'}, note)
        return {'FINISHED'}

    def slotted(self, host, others, group):
        """Surface Insert / Support Boolean: the selected meshes into the slots of the active one's modifier."""
        from . import bools

        others = [o for o in others if o.type == 'MESH']
        if host.type != 'MESH':
            self.report({'WARNING'}, f"{host.name} is not a mesh")
            return {'CANCELLED'}
        if not others:
            what = "inserts (meshes with an open edge)" if group == SURFACE_INSERT else "cutters (closed meshes)"
            self.report({'WARNING'}, f"Select the {what}, then the object they go into (active)")
            return {'CANCELLED'}
        loops = [o for o in others if host in _closure(o)]          # made with the host: dependency cycle
        others = [o for o in others if o not in loops]
        used, known = attach_objects(host, others, self.new_modifier, group) if others else ([], [])
        for obj in others:
            if self.as_utility and obj not in known:
                bools.apply_utility_display(obj)
                bools.parent_keep(obj, host)
        label = group.replace("DNMT ", "")
        note = f"{label}: {len(others) - len(known)} object(s) on {host.name}"
        if known:
            note += f"; {len(known)} there already"
        if loops:
            note += "; skipped (made with " + host.name + "): " + ", ".join(o.name for o in loops)
        self.report({'WARNING'} if loops else {'INFO'}, note)
        return {'FINISHED'} if used or known else {'CANCELLED'}

    def instance_of(self, context, source):
        """One object selected: a new object showing it, in its place, selected and active."""
        from . import bools

        if source.type not in bools.PROXY_TYPES:
            self.report({'WARNING'}, f"{source.name} has no geometry to instance")
            return {'CANCELLED'}
        self.created = make_instance(source)
        source.select_set(False)
        self.created.select_set(True)
        context.view_layer.objects.active = self.created
        self.report({'INFO'}, f"Instance of {source.name}: {self.created.name}")
        return {'FINISHED'}

    def instance(self, source, targets):
        if not targets:
            self.report({'WARNING'}, "Select the objects that get the instance, the original last (active)")
            return {'CANCELLED'}
        loops = [o for o in targets if o in _closure(source)]       # the original is made of them
        done = []
        for obj in targets:
            if obj in loops:
                continue
            set_input(add_modifier(obj, INSTANCE), "Object", source)
            done.append(obj)
        note = f"Instance of {source.name} on {len(done)} object(s)"
        if loops:
            note += "; skipped (the original uses them): " + ", ".join(o.name for o in loops)
        self.report({'WARNING'} if loops else {'INFO'}, note)
        return {'FINISHED'} if done else {'CANCELLED'}

    def radial(self, active, parts):
        from . import bools, radial

        if not parts:                                   # one object: around its own origin
            if self._not_host(active):
                return {'CANCELLED'}
            set_input(add_modifier(active, RADIAL), "Bisect", self.bisect)
            self._scale_note([active])
            return {'FINISHED'}
        if self.array_selected and self._not_host(active):
            return {'CANCELLED'}
        arrays, cutters, refused = [], [], []
        for part in parts:
            use, mod = radial.used_by(active, part)
            if use in radial.REFUSED:
                refused.append(part)
            elif self.array_selected or use in ('BOOLEAN', 'ATTACH'):
                cutters.append(self._cutter(active, part, use, mod))
            elif use == 'CUTTER':
                continue                                # copied around the active one already
            else:                                       # copies of itself around the active one
                array_mod = add_modifier(part, RADIAL)
                set_input(array_mod, "Center Object", active)
                set_input(array_mod, "Bisect", self.bisect)
                arrays.append(part)
        notes = []
        if cutters:
            notes.append(f"Radial Cutter on {active.name}: " + ", ".join(p.name for p in cutters))
        if arrays:
            notes.append(f"Radial Array around {active.name}: " + ", ".join(p.name for p in arrays))
        if refused:
            notes.append(radial.REFUSED_NOTE + ": " + ", ".join(p.name for p in refused))
        self.report({'WARNING'} if refused else {'INFO'}, "; ".join(notes) or "Nothing to do")
        self._scale_note([active] if cutters else arrays)
        return {'FINISHED'} if cutters or arrays else {'CANCELLED'}

    def _cutter(self, host, part, use, mod):
        """A Radial Cutter of ``part`` on ``host``, in place of how the host used it."""
        from . import bools, radial

        operation, solver, index = 'JOIN', 'EXACT', None
        if use == 'BOOLEAN':
            operation, solver = mod.operation, mod.solver
            index = host.modifiers.find(mod.name)
            host.modifiers.remove(mod)
        elif use == 'ATTACH':
            from .utility_tree import release, _remove_modifier
            index = host.modifiers.find(mod.name) + 1
            if not release(host, mod, part):
                index -= 1
                _remove_modifier(host, mod)
        else:
            solver = bools.default_solver()
        radial.add_cutter(host, part, operation, solver, index)
        if use is None and self.as_utility:
            bools.apply_utility_display(part)
            bools.parent_keep(part, host)
        return part

    def _scale_note(self, objects):
        for obj in objects:
            scale = obj.matrix_world.to_scale()
            if max(scale) - min(scale) > 1e-4 * max(abs(v) for v in scale):
                self.report({'WARNING'}, f"{obj.name} has a non-uniform scale: the circle is squashed until it is "
                                         "applied (Ctrl+A)")
                return


# --- instance back to the original -----------------------------------------------------------

def instance_source(obj):
    """(modifier, original) of the object's DNMT Instance (proxies too), (None, None) without one."""
    for mod in getattr(obj, "modifiers", ()):
        if is_group(mod, INSTANCE):
            source = input_value(mod, "Object")
            if source is not None:
                return mod, source
    return None, None


def _own_utilities(source):
    """Objects the modifiers of ``source`` use (and theirs, deeper) that are its descendants:
    they go with a copy. Utilities parented elsewhere are shared."""
    found, todo = [], [source]
    while todo:
        obj = todo.pop()
        for mod in getattr(obj, "modifiers", ()):
            for used in main_tools.modifier_objects(mod):
                if used is source or used in found:
                    continue
                parent = used.parent
                while parent is not None and parent is not source:
                    parent = parent.parent
                if parent is source:
                    found.append(used)
                    todo.append(used)
    return found


def _remap(obj, mapping):
    from .detach import _gn_object_inputs, _set_gn

    for mod in obj.modifiers:
        for prop in mod.bl_rna.properties:
            if prop.type == 'POINTER' and getattr(prop.fixed_type, "identifier", "") == 'Object':
                value = getattr(mod, prop.identifier, None)
                if value in mapping:
                    setattr(mod, prop.identifier, mapping[value])
        if mod.type == 'NODES':
            for identifier, value in _gn_object_inputs(mod):
                if value in mapping:
                    _set_gn(mod, identifier, mapping[value])


def _copy_modifiers(source, target, index):
    """Copies of the modifiers of ``source`` on ``target``, from ``index`` on in the stack."""
    names = []
    for mod in source.modifiers:
        before = set(m.name for m in target.modifiers)
        with bpy.context.temp_override(object=source, active_object=source,
                                       selected_objects=[target], selected_editable_objects=[target]):
            bpy.ops.object.modifier_copy_to_selected(modifier=mod.name)
        names += [m.name for m in target.modifiers if m.name not in before]
    for k, name in enumerate(names):
        target.modifiers.move(target.modifiers.find(name), index + k)


def _bake_instance(obj, mod, source):
    """The final geometry of a text / curve original becomes the mesh of ``obj``."""
    if obj.type != 'MESH':
        return False
    try:
        mesh = bpy.data.meshes.new_from_object(source.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    except RuntimeError:                                        # an empty, a light: no geometry
        return False
    mesh.name = obj.name
    old = obj.data
    obj.data = mesh
    obj.modifiers.remove(mod)
    if old.users == 0:
        bpy.data.meshes.remove(old)
    return True


def instance_to_original(obj, linked=False):
    """The instance becomes a copy of the original: its mesh, its modifiers in the place of the
    Instance modifier, and copies of the utilities parented under the original (they keep their
    place relative to this object). A text / curve original has no mesh to copy: its final geometry
    becomes the mesh. Returns the copied utilities, None without an instance (or when this object
    cannot hold the original's geometry: nothing is changed)."""
    from . import bools

    mod, source = instance_source(obj)
    if mod is None:
        return None
    if source.type != obj.type:
        return [] if _bake_instance(obj, mod, source) else None
    index = obj.modifiers.find(mod.name)
    obj.modifiers.remove(mod)
    old = obj.data
    if source.type == obj.type and source.data is not None:
        obj.data = source.data if linked else source.data.copy()
        if not linked:
            obj.data.name = bools.base_name(obj.name)
        if old is not None and old is not obj.data and old.users == 0:
            from .utility_tree import _data_collection
            getattr(bpy.data, _data_collection(old)).remove(old)
    for slot, own in zip(source.material_slots, obj.material_slots):
        if slot.link == 'OBJECT':
            own.link = 'OBJECT'
            own.material = slot.material
    _copy_modifiers(source, obj, index)

    utilities = _own_utilities(source)
    mapping = {source: obj}
    for util in utilities:
        copy = util.copy()
        if util.data is not None:
            copy.data = util.data.copy()
        bools.link_like(copy, util)
        try:
            copy.hide_set(util.hide_get())                      # the eye is not copied with the object
        except RuntimeError:                                    # not in the view layer
            pass
        mapping[util] = copy
    for util in utilities:
        copy = mapping[util]
        inverse = util.matrix_parent_inverse.copy()             # setting the parent resets it
        copy.parent = mapping.get(util.parent, util.parent)
        copy.matrix_parent_inverse = inverse
        _remap(copy, mapping)
    _remap(obj, mapping)
    obj.update_tag()
    return [mapping[u] for u in utilities]


class OBJECT_OT_dnmt_instance_to_original(bpy.types.Operator):
    bl_idname = "object.dnmt_instance_to_original"
    bl_label = "Make Instance Real"
    bl_description = ("Selected instances (boolean proxies too) become independent objects: their own mesh, modifiers "
                      "and utilities copied from the original, still editable (text / curve original: a plain mesh)")
    bl_options = {'REGISTER', 'UNDO'}

    linked: bpy.props.BoolProperty(
        name="Linked Mesh", description="Share the original's mesh (like Alt+D) instead of a copy", default=False)  # type: ignore

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and any(instance_source(o)[0] for o in context.selected_objects)

    def execute(self, context):
        done, copies = 0, 0
        for obj in list(context.selected_objects):
            made = instance_to_original(obj, self.linked)
            if made is not None:
                done += 1
                copies += len(made)
        if not done:
            self.report({'WARNING'}, "This object cannot hold the original's geometry")
            return {'CANCELLED'}
        self.report({'INFO'}, f"{done} instance(s) made real" + (f", {copies} utilities copied" if copies else ""))
        return {'FINISHED'}


class OBJECT_MT_dnmt_nodes(bpy.types.Menu):
    bl_idname = "OBJECT_MT_dnmt_nodes"
    bl_label = "DNMT Nodes"

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'INVOKE_REGION_WIN'     # Instance starts moving
        for ident, label, _desc, icon, _n in KINDS:
            layout.operator(OBJECT_OT_dnmt_add_nodes.bl_idname, text=label, icon=icon).kind = ident
        layout.operator(OBJECT_OT_dnmt_instance_to_original.bl_idname, icon='MESH_DATA')


PUBLIC = (ATTACH, INSTANCE, RADIAL, CUTTER, DISTRIBUTE, SURFACE_INSERT, SUPPORT_BOOLEAN, EDGE_MARKS)


def _settings(mod):
    """{input name: value} of a modifier (no geometry)."""
    return {item.name: input_value(mod, item.name) for item in mod.node_group.interface.items_tree
            if getattr(item, "in_out", None) == 'INPUT' and item.socket_type != 'NodeSocketGeometry'}


def update_groups():
    """Replace this file's DNMT groups with the add-on's: modifiers keep their settings by input
    name (new inputs get their defaults). Hand edits of these groups in the file are lost.
    Returns the names of the updated groups."""
    old = {name: bpy.data.node_groups[name] for name in PUBLIC if name in bpy.data.node_groups}
    if not old:
        return []
    users = [(obj, mod, mod.node_group.name, _settings(mod)) for obj in bpy.data.objects for mod in obj.modifiers
             if mod.type == 'NODES' and mod.node_group is not None and mod.node_group.name in old]
    stale = [g for g in bpy.data.node_groups if g.name in old or g.name.rsplit(".", 1)[0] in INTERNAL]
    for group in stale:
        group.name = group.name + " (old)"
    fresh = {}
    for name in old:
        fresh[name] = _append(name)
        fresh[name].is_modifier = True
    for obj, mod, name, values in users:
        mod.node_group = fresh[name]                    # through RNA: the modifier gets the new inputs
    for name, group in old.items():
        group.user_remap(fresh[name])                   # anything else that used it
    for obj, mod, name, values in users:
        lost = []
        for key, value in values.items():
            if value is not None and _item(mod, key) is not None:
                try:
                    set_input(mod, key, value)
                except (TypeError, ValueError, AttributeError):
                    pass                                # the input changed its type: default
            elif isinstance(value, bpy.types.Object) and name in SLOTTED:
                lost.append(value)                      # a slot the new group has no more (8 -> 5)
        if lost:
            attach_objects(obj, lost, group=name)
        obj.update_tag()
    removed = True
    while removed:                                      # the old outer groups first, then what they used
        removed = False
        for group in [g for g in stale if g.name in bpy.data.node_groups]:
            if group.users == 0 or (group.users == 1 and group.use_fake_user):
                stale.remove(group)
                bpy.data.node_groups.remove(group)
                removed = True
    return list(old)


class OBJECT_OT_dnmt_update_nodes(bpy.types.Operator):
    bl_idname = "object.dnmt_update_nodes"
    bl_label = "Update DNMT Nodes"
    bl_description = ("Replace this file's DNMT node groups with the add-on's current ones; modifiers keep their "
                      "settings. Hand edits of these groups in this file are lost")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        done = update_groups()
        self.report({'INFO'}, ("Updated: " + ", ".join(done)) if done else "No DNMT nodes in this file")
        return {'FINISHED'}


classes = (OBJECT_OT_dnmt_add_nodes, OBJECT_OT_dnmt_instance_to_original, OBJECT_OT_dnmt_update_nodes,
           OBJECT_MT_dnmt_nodes)
MENUS = ("OBJECT_MT_modifier_add",)      # Add Modifier (the rest: N-panel and the pie)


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
