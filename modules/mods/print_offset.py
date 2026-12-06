"""3D print offset: a Solidify modifier named ``print-offset`` on any objects.

The value lives in the modifiers themselves (thickness). The scene keeps:
- a global value; changing it writes it at once to every modifier in scope
  (selected objects, or all objects of the scene with the modifier);
- value groups (objects sharing a value) rebuilt after every depsgraph update,
  each with an editable value and an optional name; names are kept by value.
"""

import bpy
from bpy.app.handlers import persistent

from . import pure

MOD_NAME = "print-offset"
DEFAULT_OFFSET = 0.0001          # 0.1 mm in metres (scene unit scale 1)

# Solidify settings besides the thickness. Replace here when the final ones arrive.
SOLIDIFY_SETTINGS = {
    "offset": 1.0,
    "use_even_offset": True,
    "use_quality_normals": True,
    "use_rim": True,
    "use_rim_only": True,
}

_state = {"syncing": False}


# Modifier helpers -------------------------------------------------------------------
def get_mod(obj):
    mod = obj.modifiers.get(MOD_NAME) if hasattr(obj, "modifiers") else None
    return mod if mod is not None and mod.type == "SOLIDIFY" else None


def ensure_mod(obj, value):
    mod = get_mod(obj)
    if mod is None:
        mod = obj.modifiers.new(MOD_NAME, "SOLIDIFY")
        mod.show_expanded = False
        try:
            mod.use_pin_to_last = True
        except Exception:
            pass
    for key, setting in SOLIDIFY_SETTINGS.items():
        if getattr(mod, key) != setting:
            setattr(mod, key, setting)
    if mod.thickness != value:
        mod.thickness = value
    return mod


def settings(scene):
    return scene.dnmt_mods


def scope_objects(scene, view_layer=None):
    """Objects with the modifier that the global value and groups work on."""
    s = settings(scene)
    objects = [o for o in scene.objects if get_mod(o) is not None]
    if s.print_scope == "SELECTED":
        objects = [o for o in objects if _selected(o, view_layer)]
    return objects


def _selected(obj, view_layer):
    try:
        return obj.select_get(view_layer=view_layer) if view_layer is not None else obj.select_get()
    except Exception:
        return False


def groups(scene, view_layer=None):
    """[(value, [objects])] in scope, sorted by value."""
    objects = scope_objects(scene, view_layer)
    by_name = {o.name: o for o in objects}
    grouped = pure.group_values((o.name, get_mod(o).thickness) for o in objects)
    return [(value, [by_name[n] for n in names]) for value, names in grouped]


def set_value(objects, value, only_value=None):
    """Write ``value`` to the modifiers of ``objects`` (only those currently at
    ``only_value`` when given). Returns how many changed."""
    count = 0
    for obj in objects:
        mod = get_mod(obj)
        if mod is None:
            continue
        if only_value is not None and not pure.same_value(mod.thickness, only_value):
            continue
        if mod.thickness != value:
            mod.thickness = value
            count += 1
    return count


# Group names ---------------------------------------------------------------------------
def name_for(scene, value):
    for item in settings(scene).print_names:
        if pure.same_value(item.value, value):
            return item.name
    return ""


def store_name(scene, value, name):
    names = settings(scene).print_names
    for index, item in enumerate(names):
        if pure.same_value(item.value, value):
            if name:
                item.name = name
            else:
                names.remove(index)
            return
    if name:
        item = names.add()
        item.value = value
        item.name = name


def move_name(scene, old, new):
    """A group changed its value: its name follows (an existing name at ``new`` wins)."""
    old_name = name_for(scene, old)
    if not old_name:
        return
    store_name(scene, old, "")
    if not name_for(scene, new):
        store_name(scene, new, old_name)


# Sync of the panel rows -------------------------------------------------------------
def sync(scene, view_layer=None):
    """Rebuild the group rows when the groups changed. Cheap when nothing did."""
    s = settings(scene)
    current = groups(scene, view_layer)
    wanted = [(pure.value_key(v), len(objs), name_for(scene, v)) for v, objs in current]
    have = [(pure.value_key(i.value), i.count, i.name) for i in s.print_groups]
    if wanted == have:
        return False
    expanded = {pure.value_key(i.value) for i in s.print_groups if i.expanded}
    _state["syncing"] = True
    try:
        s.print_groups.clear()
        for value, count, name in wanted:
            item = s.print_groups.add()
            item.value = value
            item.previous = value
            item.count = count
            item.name = name
            item.expanded = value in expanded
    finally:
        _state["syncing"] = False
    return True


@persistent
def _on_depsgraph(scene, depsgraph=None):
    if _state["syncing"]:
        return
    try:
        sync(scene, bpy.context.view_layer)
    except Exception:
        pass


@persistent
def _on_load(*_args):
    for scene in bpy.data.scenes:
        try:
            sync(scene)
        except Exception:
            pass


# Property callbacks (used by props.py) --------------------------------------------------
def on_global_changed(s, context):
    if _state["syncing"]:
        return
    scene = context.scene
    set_value(scope_objects(scene, context.view_layer), s.print_offset)


def on_group_value_changed(item, context):
    if _state["syncing"]:
        return
    scene = context.scene
    old, new = item.previous, item.value
    if pure.same_value(old, new):
        return
    set_value(scope_objects(scene, context.view_layer), new, only_value=old)
    move_name(scene, old, new)
    _state["syncing"] = True
    try:
        item.previous = new
    finally:
        _state["syncing"] = False


def on_group_name_changed(item, context):
    if _state["syncing"]:
        return
    store_name(context.scene, item.value, item.name.strip())


# Operators ------------------------------------------------------------------------------
def _mesh_like(obj):
    return obj.type in {"MESH", "CURVE", "SURFACE", "FONT"} and hasattr(obj, "modifiers")


class DNMTMODS_OT_print_add(bpy.types.Operator):
    bl_idname = "dnmt_mods.print_add"
    bl_label = "Add / Update"
    bl_description = "Add the print-offset Solidify to the selected objects (or reset it to the global value)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return any(_mesh_like(o) for o in context.selected_objects)

    def execute(self, context):
        value = settings(context.scene).print_offset
        count = 0
        for obj in context.selected_objects:
            if _mesh_like(obj):
                ensure_mod(obj, value)
                count += 1
        sync(context.scene, context.view_layer)
        self.report({"INFO"}, f"print-offset on {count} object(s)")
        return {"FINISHED"}


class DNMTMODS_OT_print_remove(bpy.types.Operator):
    bl_idname = "dnmt_mods.print_remove"
    bl_label = "Remove"
    bl_description = "Remove print-offset from the selected objects"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return any(get_mod(o) is not None for o in context.selected_objects)

    def execute(self, context):
        count = 0
        for obj in context.selected_objects:
            mod = get_mod(obj)
            if mod is not None:
                obj.modifiers.remove(mod)
                count += 1
        sync(context.scene, context.view_layer)
        self.report({"INFO"}, f"print-offset removed from {count} object(s)")
        return {"FINISHED"}


class DNMTMODS_OT_print_select(bpy.types.Operator):
    bl_idname = "dnmt_mods.print_select"
    bl_label = "Select Group"
    bl_description = "Select the objects of this value group (Shift: add to selection)"
    bl_options = {"REGISTER", "UNDO"}

    value: bpy.props.FloatProperty(options={"HIDDEN"})
    extend: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})

    def invoke(self, context, event):
        self.extend = event.shift
        return self.execute(context)

    def execute(self, context):
        if context.mode != "OBJECT":
            self.report({"WARNING"}, "Selection works in Object Mode")
            return {"CANCELLED"}
        members = [o for v, objs in groups(context.scene, context.view_layer) if pure.same_value(v, self.value) for o in objs]
        if not self.extend:
            for obj in context.selected_objects:
                obj.select_set(False)
        for obj in members:
            obj.select_set(True)
        if members:
            context.view_layer.objects.active = members[0]
        return {"FINISHED"}


class DNMTMODS_OT_print_merge(bpy.types.Operator):
    bl_idname = "dnmt_mods.print_merge"
    bl_label = "Merge Into"
    bl_description = "Give this group the value of another group"
    bl_options = {"REGISTER", "UNDO"}

    value: bpy.props.FloatProperty(options={"HIDDEN"})
    target: bpy.props.FloatProperty(options={"HIDDEN", "SKIP_SAVE"}, default=-1.0)

    def invoke(self, context, event):
        if self.target >= 0.0:
            return self.execute(context)
        source = self.value
        scene = context.scene
        others = [v for v, _objs in groups(scene, context.view_layer) if not pure.same_value(v, source)]
        if not others:
            return {"CANCELLED"}
        unit = scene.unit_settings

        def draw(menu, _context):
            layout = menu.layout
            layout.operator_context = "EXEC_DEFAULT"
            for value in others:
                label = pure.format_length(value, unit.system, unit.length_unit, unit.scale_length, 4)
                name = name_for(scene, value)
                op = layout.operator(DNMTMODS_OT_print_merge.bl_idname, text=f"{name}  ({label})" if name else label)
                op.value = source
                op.target = value

        context.window_manager.popup_menu(draw, title="Merge into", icon="AUTOMERGE_OFF")
        return {"CANCELLED"}

    def execute(self, context):
        if self.target < 0.0:
            return {"CANCELLED"}
        scene = context.scene
        count = set_value(scope_objects(scene, context.view_layer), self.target, only_value=self.value)
        if not name_for(scene, self.target):
            move_name(scene, self.value, self.target)
        else:
            store_name(scene, self.value, "")
        sync(scene, context.view_layer)
        self.report({"INFO"}, f"{count} object(s) merged")
        return {"FINISHED"}


class DNMTMODS_OT_print_apply_global(bpy.types.Operator):
    bl_idname = "dnmt_mods.print_apply_global"
    bl_label = "Apply Global"
    bl_description = "Write the global value to every print-offset in scope (all groups become one)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        set_value(scope_objects(scene, context.view_layer), settings(scene).print_offset)
        sync(scene, context.view_layer)
        return {"FINISHED"}


CLASSES = (
    DNMTMODS_OT_print_add,
    DNMTMODS_OT_print_remove,
    DNMTMODS_OT_print_select,
    DNMTMODS_OT_print_merge,
    DNMTMODS_OT_print_apply_global,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    bpy.app.handlers.load_post.append(_on_load)
    bpy.app.handlers.undo_post.append(_on_load)
    bpy.app.handlers.redo_post.append(_on_load)


def unregister():
    for handlers, function in (
        (bpy.app.handlers.depsgraph_update_post, _on_depsgraph),
        (bpy.app.handlers.load_post, _on_load),
        (bpy.app.handlers.undo_post, _on_load),
        (bpy.app.handlers.redo_post, _on_load),
    ):
        if function in handlers:
            handlers.remove(function)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
