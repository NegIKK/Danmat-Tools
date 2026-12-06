"""Bake group browser: scroll through _low/_high groups one at a time.

Group = objects of the whole view layer whose names end in _low / _high
        (Blender's .001 duplicates allowed), grouped by main_tools.get_base_name;
        high and low poly may live in completely different collections.
Set   = the collection holding the low poly of the active (or last selected)
        object's group: only groups with a low poly in it are browsed (their high
        poly can be anywhere). No low poly, or it lies straight in the scene
        collection -> every group with a suffix is browsed.

Modal keys:
    Wheel      next / previous group (isolated, camera frames it)
    V          LP display: Normal -> Translucent -> Wire -> Hidden
    A          add mode: group and every _low object hidden, the rest shown; select and press
               Enter / Space to add them as <Group>_high, Esc to go back
    LMB        leave, selecting the current group
    Esc / RMB  leave
Everything the modal changed for display (visibility, selection, camera,
LP display, shading colour) is restored on exit; renames from add mode stay
and are undone with Ctrl+Z.
"""

import bpy
from mathutils import Vector

from ...libs import main_tools
from ...libs.hud import screen_overlay

LP_MODES = ("NORMAL", "TRANSLUCENT", "WIRE", "HIDDEN")
LP_LABELS = {"NORMAL": "Normal", "TRANSLUCENT": "Translucent", "WIRE": "Wire", "HIDDEN": "Hidden"}
TRANSLUCENT_ALPHA = 0.3
LIST_WINDOW = 7   # groups shown above / below the current one in the HUD


# --- naming ---------------------------------------------------------------------------

_SEPARATORS = "._-,;:'/"


def name_role(name):
    """'LOW', 'HIGH' or None from an object name (Blender .001 suffixes ignored)."""
    parts, current = [], ""
    for ch in name:
        if ch in _SEPARATORS:
            parts.append(current)
            current = ""
        else:
            current += ch
    parts.append(current)
    while len(parts) > 1 and parts[-1].isdigit():
        parts.pop()
    last = parts[-1].lower() if parts else ""
    return {"low": "LOW", "high": "HIGH"}.get(last) if len(parts) > 1 else None


# --- sets and groups ------------------------------------------------------------------

class Group:
    def __init__(self, name):
        self.name = name
        self.lows = []
        self.highs = []

    @property
    def objects(self):
        return self.lows + self.highs

    @property
    def complete(self):
        return bool(self.lows) and bool(self.highs)

    def label(self):
        mark = "" if self.complete else "   (!)"
        return f"{self.name}    lp {len(self.lows)} / hp {len(self.highs)}{mark}"


def collect_groups(objects):
    groups = {}
    for obj in objects:
        role = name_role(obj.name)
        if role is None:
            continue
        key = main_tools.get_base_name(obj.name)
        group = groups.get(key)
        if group is None:
            group = groups[key] = Group(key)
        (group.lows if role == "LOW" else group.highs).append(obj)
    result = sorted(groups.values(), key=lambda g: g.name.lower())
    for group in result:
        group.lows.sort(key=lambda o: o.name)
        group.highs.sort(key=lambda o: o.name)
    return result


def lp_collection(group, scene):
    """Collection of the group's low poly; None when there is none or it is the scene collection."""
    for obj in group.lows:
        for coll in obj.users_collection:
            if coll != scene.collection:
                return coll
    return None


def groups_of_set(objects, set_collection):
    """Groups of ``objects``; with a set collection only those with a low poly in it
    (their other low poly elsewhere - e.g. a .001 copy in another set - are left out)."""
    groups = collect_groups(objects)
    if set_collection is None:
        return groups
    members = set(set_collection.all_objects)
    result = []
    for group in groups:
        lows = [obj for obj in group.lows if obj in members]
        if lows:
            group.lows = lows
            result.append(group)
    return result


def browse_set(scene, objects, anchor):
    """(set collection or None, groups) for browsing from ``anchor``."""
    groups = collect_groups(objects)
    group = next((g for g in groups if anchor in g.objects), None)
    if group is not None and anchor in group.lows:
        group.lows = [anchor]          # the anchor's own low poly decides the set
    set_collection = lp_collection(group, scene) if group is not None else None
    return set_collection, groups_of_set(objects, set_collection)


def group_index_of(groups, obj):
    for index, group in enumerate(groups):
        if obj in group.objects:
            return index
    return 0


def add_highs(group, objects, set_collection=None, separator="."):
    """Rename ``objects`` to <group>_high and move them next to the group's high poly.

    Without high poly in the group the objects stay in their collections.
    """
    target = None
    for ref in group.highs:
        if ref.users_collection:
            target = ref.users_collection[0]
            break
    added = []
    for obj in objects:
        if obj in group.objects:
            continue
        obj.name = f"{group.name}_high"
        if separator and separator != ".":
            obj.name = obj.name.replace(".", separator)
        if target is None:
            added.append(obj)
            continue
        for coll in list(obj.users_collection):
            if coll != target:
                coll.objects.unlink(obj)
        if target not in obj.users_collection:
            target.objects.link(obj)
        added.append(obj)
    return added


# --- reversible display state ----------------------------------------------------------

class DisplayState:
    """Remembers what the modal changes and puts it back.

    Keyed by object references, not names: add mode renames objects.
    """

    def __init__(self, context):
        self.view_layer = context.view_layer
        self.hidden = {obj: obj.hide_get() for obj in context.view_layer.objects}
        self.selected = [obj for obj in context.view_layer.objects if obj.select_get()]
        self.active = context.view_layer.objects.active
        self.objects = {}            # obj -> (display_type, color)
        space = context.space_data
        self.shading = getattr(space, "shading", None)
        self.color_type = getattr(self.shading, "color_type", None)
        rv3d = getattr(context, "region_data", None)
        self.view = None
        if rv3d is not None:
            self.view = (rv3d.view_location.copy(), rv3d.view_rotation.copy(), rv3d.view_distance, rv3d.view_perspective)
        self.rv3d = rv3d

    def remember(self, obj):
        if obj not in self.objects:
            self.objects[obj] = (obj.display_type, tuple(obj.color))

    def originally_visible(self, obj):
        return not self.hidden.get(obj, True)

    def restore_object(self, obj):
        saved = self.objects.get(obj)
        if saved is not None:
            obj.display_type, obj.color = saved[0], saved[1]

    def restore(self, keep_selection=None):
        in_layer = set(self.view_layer.objects)
        for obj, saved in self.objects.items():
            if obj in in_layer:
                obj.display_type, obj.color = saved
        for obj in in_layer:
            hidden = self.hidden.get(obj)
            if hidden is not None and obj.hide_get() != hidden:
                obj.hide_set(hidden)
        if self.shading is not None and self.color_type is not None:
            try:
                self.shading.color_type = self.color_type
            except Exception:
                pass
        if self.rv3d is not None and self.view is not None:
            location, rotation, distance, perspective = self.view
            self.rv3d.view_location = location
            self.rv3d.view_rotation = rotation
            self.rv3d.view_distance = distance
            self.rv3d.view_perspective = perspective

        for obj in in_layer:
            obj.select_set(False)
        if keep_selection is not None:
            chosen = [obj for obj in keep_selection if obj in in_layer and not obj.hide_get()]
            active = chosen[0] if chosen else None
        else:
            chosen = [obj for obj in self.selected if obj in in_layer]
            active = self.active if self.active in in_layer else None
        for obj in chosen:
            obj.select_set(True)
        if active is not None:
            self.view_layer.objects.active = active


# --- operator ---------------------------------------------------------------------------

def frame_objects(context, objects):
    """Centre the view on ``objects`` (keeps the view direction)."""
    rv3d = getattr(context, "region_data", None)
    if rv3d is None or not objects:
        return
    points = []
    for obj in objects:
        try:
            points.extend(obj.matrix_world @ Vector(corner) for corner in obj.bound_box)
        except Exception:
            points.append(obj.matrix_world.translation.copy())
    if not points:
        return
    lo = Vector((min(p.x for p in points), min(p.y for p in points), min(p.z for p in points)))
    hi = Vector((max(p.x for p in points), max(p.y for p in points), max(p.z for p in points)))
    centre = (lo + hi) * 0.5
    radius = max((hi - lo).length * 0.5, 1e-3)
    if rv3d.view_perspective == 'CAMERA':
        return
    try:
        wm = rv3d.window_matrix
        half = min(1.0 / abs(wm[0][0]), 1.0 / abs(wm[1][1]))
    except Exception:
        half = 0.36
    rv3d.view_location = centre
    if rv3d.is_perspective:
        # half = tan(half field of view)
        rv3d.view_distance = radius / max(1e-3, half) * 1.15
    else:
        # half = half the visible size in world units; it scales with view_distance
        rv3d.view_distance = rv3d.view_distance * radius * 1.15 / max(1e-6, half)


class OBJECT_OT_BakeGroupsBrowse(bpy.types.Operator):
    """Scroll bake groups (_low / _high) one by one: those with low poly in the same
collection as the active object's group (high poly can be anywhere), else all.
V - LP display, A - add high poly to the group"""
    bl_idname = "object.bake_groups_browse"
    bl_label = "Browse Bake Groups"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.view_layer.objects.active is not None

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            self.report({'WARNING'}, "3D Viewport only")
            return {'CANCELLED'}
        anchor = context.view_layer.objects.active
        self.set_collection, self.groups = browse_set(context.scene, list(context.view_layer.objects), anchor)
        if not self.groups:
            self.report({'WARNING'}, "No _low / _high objects")
            return {'CANCELLED'}

        self.state = DisplayState(context)
        self.area = context.area
        self.index = group_index_of(self.groups, anchor)
        self.lp_mode = "NORMAL"
        self.adding = False
        self.mouse = (event.mouse_region_x, event.mouse_region_y)

        screen_overlay.clear()
        screen_overlay.show()
        screen_overlay.set_offset(0, 0)
        screen_overlay.set_position(*self.mouse)
        self._handle = bpy.types.SpaceView3D.draw_handler_add(screen_overlay.draw, (), 'WINDOW', 'POST_PIXEL')

        self.show_group(context, frame=True)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    # -- display -------------------------------------------------------------------
    @property
    def group(self):
        return self.groups[self.index]

    def apply_lp_mode(self, context):
        group = self.group
        for obj in group.lows:
            self.state.remember(obj)
            self.state.restore_object(obj)
            hidden = self.lp_mode == "HIDDEN"
            if obj.hide_get() != hidden:
                obj.hide_set(hidden)
            if self.lp_mode == "WIRE":
                obj.display_type = 'WIRE'
            elif self.lp_mode == "TRANSLUCENT":
                color = list(obj.color)
                color[3] = TRANSLUCENT_ALPHA
                obj.color = color
        shading = self.state.shading
        if shading is not None and self.state.color_type is not None:
            wanted = 'OBJECT' if self.lp_mode == "TRANSLUCENT" else self.state.color_type
            if shading.color_type != wanted:
                shading.color_type = wanted

    def show_group(self, context, frame=False, previous=None):
        if previous is not None:
            for obj in previous.lows:
                self.state.restore_object(obj)
        visible = set(self.group.objects)
        for obj in context.view_layer.objects:
            hide = obj not in visible
            if obj.hide_get() != hide:
                obj.hide_set(hide)
        self.apply_lp_mode(context)
        if frame:
            frame_objects(context, self.group.objects)
        self.update_hud()

    def show_add_mode(self, context):
        group = set(self.group.objects)
        for obj in context.view_layer.objects:
            # only high poly candidates: the group itself and anything named _low stays hidden
            hide = obj in group or not self.state.originally_visible(obj) or name_role(obj.name) == "LOW"
            if obj.hide_get() != hide:
                obj.hide_set(hide)
            obj.select_set(False)
        self.update_hud()

    def update_hud(self):
        if self.adding:
            screen_overlay.set_header(f"Add HP to {self.group.name}")
            screen_overlay.set_description(["Select objects (LMB, B, ...)", "Enter / Space - add   Esc - back"])
            screen_overlay.set_lines([])
            screen_overlay.set_active(None)
        else:
            title = self.set_collection.name if self.set_collection is not None else "all"
            screen_overlay.set_header(f"Bake Groups: {title}")
            screen_overlay.set_description([
                "Wheel - group   LMB - select   Esc - exit",
                f"V - LP: {LP_LABELS[self.lp_mode]}   A - add HP",
            ])
            first = max(0, self.index - LIST_WINDOW)
            last = min(len(self.groups), self.index + LIST_WINDOW + 1)
            lines = [g.label() for g in self.groups[first:last]]
            if first > 0:
                lines.insert(0, "...")
            if last < len(self.groups):
                lines.append("...")
            screen_overlay.set_lines(lines)
            screen_overlay.set_active(self.index - first + (1 if first > 0 else 0))
        if self.area:
            self.area.tag_redraw()

    # -- modal ---------------------------------------------------------------------
    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            screen_overlay.set_position(event.mouse_region_x, event.mouse_region_y)
            context.area.tag_redraw()
            return {'PASS_THROUGH'} if self.adding else {'RUNNING_MODAL'}

        if self.adding:
            return self.modal_add(context, event)

        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and event.value == 'PRESS' and not (event.ctrl or event.alt or event.shift):
            previous = self.group
            step = -1 if event.type == 'WHEELUPMOUSE' else 1
            self.index = (self.index + step) % len(self.groups)
            self.show_group(context, frame=True, previous=previous)
            return {'RUNNING_MODAL'}

        if event.type == 'V' and event.value == 'PRESS':
            self.lp_mode = LP_MODES[(LP_MODES.index(self.lp_mode) + 1) % len(LP_MODES)]
            self.apply_lp_mode(context)
            self.update_hud()
            return {'RUNNING_MODAL'}

        if event.type == 'A' and event.value == 'PRESS':
            self.adding = True
            self.show_add_mode(context)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.finish(context, select=self.group.objects)
            return {'FINISHED'}

        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self.finish(context)
            return {'FINISHED'}

        return {'PASS_THROUGH'}

    def modal_add(self, context, event):
        if event.type in {'RET', 'NUMPAD_ENTER', 'SPACE'} and event.value == 'PRESS':
            picked = [obj for obj in context.view_layer.objects if obj.select_get() and obj not in self.group.objects]
            separator = getattr(context.scene.danmat_tools_props, "digits_separator", ".")
            added = add_highs(self.group, picked, self.set_collection, separator)
            name = self.group.name
            self.groups = groups_of_set(list(context.view_layer.objects), self.set_collection)
            self.index = next((i for i, g in enumerate(self.groups) if g.name == name), 0)
            for obj in added:
                obj.select_set(False)
            self.adding = False
            self.show_group(context)
            self.report({'INFO'}, f"Added {len(added)} high poly to {name}")
            return {'RUNNING_MODAL'}
        if event.type == 'ESC' and event.value == 'PRESS':
            self.adding = False
            self.show_group(context)
            return {'RUNNING_MODAL'}
        return {'PASS_THROUGH'}

    def finish(self, context, select=None):
        if getattr(self, "_handle", None) is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._handle, 'WINDOW')
            self._handle = None
        screen_overlay.clear()
        self.state.restore(keep_selection=select)
        if self.area:
            self.area.tag_redraw()


classes = (OBJECT_OT_BakeGroupsBrowse,)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
