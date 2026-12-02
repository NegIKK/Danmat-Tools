from multiprocessing import context
import bpy
import bmesh
import time
# import mathutils

# from bpy_extras import view3d_utils
from mathutils import Vector, Matrix

from . import main_tools
from .modules import bridge
from . import dev_tools
from . import screen_overlay
from . import axis_pick
from .dnmt_draw import meshview
from .preferences import get_prefs

from bpy.props import EnumProperty, BoolProperty

class UV_OT_DebugTestA(bpy.types.Operator):
    bl_idname = "uv.debug_test_a"
    bl_label = "Select non-aligned Edges"
    bl_description = "Description that shows in blender tooltips"
    bl_options = {'UNDO'}

    def execute(self, context):

        return {'FINISHED'}

# BOOL
class OBJECT_OT_ToggleUtilsVisibility(bpy.types.Operator):
    """Tooltip"""
    bl_label = "Toggle Utils"
    bl_idname = "object.bool_hide"
    bl_options = {'UNDO'}
   
    def execute(self, context):
        exclude_mirror = getattr(bpy.context.scene.danmat_tools_props, 'exclude_mirror', False)

        for obj in bpy.context.selected_objects:
            main_tools.toggle_utility_visibilty(obj, exclude_mirror)

        return {'FINISHED'}
    
    
class OBJECT_OT_BoolSetChildren(bpy.types.Operator):
    """Делает бъекты булевых операций дочерними главному, отправляет в отдельную коллекцию и скрывает"""
    bl_label = "Contain and Hide"
    bl_idname = "object.bool_set_children"
    bl_options = {'UNDO'}
   
    def execute(self, context):
        
        obj = bpy.context.object
        main_tools.show_utility_objects(obj)
        main_tools.set_utility_as_child(obj)
        main_tools.to_collection(obj)
        main_tools.hide_utility_objects(obj)

        return {'FINISHED'}
    

class OBJECT_OT_SelectUnusedUtility(bpy.types.Operator):
    """Делает бъекты булевых операций дочерними главному, отправляет в отдельную коллекцию и скрывает"""
    bl_label = "Select Unused Utility"
    bl_idname = "object.select_unused_utility"
    bl_options = {'UNDO'}

    def execute(self, context):

        main_tools.select_unused_children_utility()

        return {'FINISHED'}


class OBJECT_OT_DebugModifiers(bpy.types.Operator):
    """Отладка: вывести информацию об объектах в модификаторах"""
    bl_label = "Debug Modifiers"
    bl_idname = "object.debug_modifiers"
    bl_options = {'UNDO'}

    def execute(self, context):
        obj = bpy.context.object
        if obj:
            main_tools.debug_modifier_objects(obj)
        return {'FINISHED'}

#region Rename
class OBJECT_OT_RenameSimple(bpy.types.Operator):
    """Set suffixes. Active object - Lowpoly, Other Selected objects - Highpoly
    ALT - rename and isolate renamed objects"""
    bl_label = "Rename"
    bl_idname = "object.rename_simple"
    bl_options = {'UNDO'}
   
    def invoke(self, context, event):

        active_object = bpy.context.active_object
        objects = bpy.context.selected_objects

        scene = bpy.context.scene

        separator = getattr(scene.danmat_tools_props, 'digits_separator')
        wire_after_rename = getattr(scene.danmat_tools_props, 'wire_after_rename')
        hide_after_rename = getattr(scene.danmat_tools_props, 'hide_after_rename')
        
        if len(objects) <= 1:
            self.report({'WARNING'}, "Nothing to rename")
            
            return {'CANCELLED'}
        
        main_tools.rename()
        main_tools.swap_num_separator(objects, separator)

        if wire_after_rename:
            active_object.display_type = 'WIRE'

        if hide_after_rename:
            for obj in objects:
                obj.hide_set(True)

        # if getattr(scene.danmat_tools_props, 'use_alt_separator') == True:
            

        if event.alt:
            main_tools.set_wire_mode()
            bpy.ops.view3d.localview()

        # if event.alt:

        self.report({'INFO'}, "Bake Group Renamed")

        return {'FINISHED'}

#region BakeGroupSelect
class OBJECT_OT_BakeGroupSelect(bpy.types.Operator):
    """Select all objects in bake group
    ALT - select and isolate objects"""
    bl_label = "Select Bake Group"
    bl_idname = "object.bake_group_select"
    bl_options = {'UNDO'}
   
    def invoke(self, context, event):

        active_object = bpy.context.active_object
        objects = bpy.context.selected_objects
        scene = bpy.context.scene

        for obj in objects:
            main_tools.select_bake_group(obj)

        if event.alt:
            bpy.ops.view3d.localview()

        return {'FINISHED'}   

#region ManageUtils
class VIEW3D_OT_OverlayManageUtils(bpy.types.Operator):
    bl_idname = "object.overlay_manage_utils"
    bl_label = "Manage Utilities"
    bl_description = ("Scroll active object utilities and manage.\n"
                      "R - rename (booleans get U_ / D_ / I_ and the modifier is renamed too), "
                      "T - boolean solver")
    bl_options = {'REGISTER', 'UNDO'}

    FADE_SECONDS = 0.15

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.active_object is not None

    def invoke(self, context, event):
        obj = context.active_object
        exclude_mirror = getattr(context.scene.danmat_tools_props, 'exclude_mirror', False)
        self._exclude_mirror = exclude_mirror
        self._initial_active = obj
        self._rename = None          # text being typed after R, None = not renaming
        self._edited = False         # renames / solver changes -> finish with an undo step
        self._items = sorted(main_tools.get_modifier_objects(obj, exclude_mirror), key=lambda o: o.name)
        if not self._items:
            self.report({'WARNING'}, "No Utilities")
            return {'CANCELLED'}

        prefs = get_prefs()
        self._mode = prefs.utility_preview_mode if prefs else 'SILHOUETTE'
        self._previews = {}
        self._fade = None
        if prefs is not None and prefs.utility_fade:
            # (distance field of the edited object, falloff, minimum opacity)
            field = meshview.SurfaceDistance(obj, context.evaluated_depsgraph_get())
            self._fade = (field, prefs.utility_fade_distance * max(field.size, 1e-6), prefs.utility_fade_min)
        self._area = context.area
        self._fade_start = 0.0
        self._timer = None
        self._active_index = 0
        self.active_obj = None

        bpy.ops.object.select_all(action='DESELECT')

        screen_overlay.clear()
        screen_overlay.show()
        screen_overlay.set_header("Scroll utilities")
        self._refresh_lines()
        screen_overlay.set_position(event.mouse_region_x, event.mouse_region_y)
        self._update_description()

        self._draw_handler = bpy.types.SpaceView3D.draw_handler_add(
            screen_overlay.draw, (), 'WINDOW', 'POST_PIXEL'
        )
        self._view_handler = bpy.types.SpaceView3D.draw_handler_add(
            self._draw_preview, (), 'WINDOW', 'POST_VIEW'
        )
        self._set_index(context, 0)

        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    # -- state ---------------------------------------------------------------------
    def _mods(self, obj):
        return main_tools.modifiers_using(self._initial_active, obj, self._exclude_mirror)

    def _refresh_lines(self):
        """Names with modifier icons; utilities whose modifiers are all off are dimmed."""
        from .utility_icons import icon_kind

        icons, dimmed = [], []
        for item in self._items:
            mods = self._mods(item)
            icons.append([(icon_kind(mod), mod.show_viewport) for mod in mods[:3]])
            dimmed.append(bool(mods) and not any(mod.show_viewport for mod in mods))
        screen_overlay.set_lines([o.name for o in self._items])
        screen_overlay.set_line_icons(icons, dimmed)

    def _update_description(self):
        if self._rename is not None:
            prefix = main_tools.boolean_prefix(self._mods(self.active_obj)) if self.active_obj else ""
            screen_overlay.set_header(f"Rename: {prefix}{self._rename}|")
            screen_overlay.set_description(["Type the name   Enter / LMB - apply", "Esc / RMB - back   Ctrl+Backspace - clear"])
            return
        screen_overlay.set_header("Scroll utilities")
        lines = [
            "Wheel - Navigation   LMB - Confirm",
            f"V - Preview: {meshview.MODE_LABELS[self._mode]}   R - Rename",
        ]
        booleans = [mod for mod in self._mods(self.active_obj) if mod.type == 'BOOLEAN'] if self.active_obj else []
        if booleans:
            lines.append(f"T - Solver: {booleans[0].solver.title()}")
        screen_overlay.set_description(lines)

    def _preview(self, context, obj):
        preview = self._previews.get(obj.name)
        if preview is None:
            preview = meshview.MeshPreview(obj, context.evaluated_depsgraph_get())
            # distance fade only for boolean cutters: they sit in / on the object
            if self._fade is not None and any(mod.type == 'BOOLEAN' for mod in self._mods(obj)):
                field, falloff, floor = self._fade
                preview.set_fade(field.distances(preview.coords), falloff, floor)
            self._previews[obj.name] = preview
        return preview

    def _set_index(self, context, index):
        select_utility = getattr(context.scene.danmat_tools_props, 'set_selected_util_obj_active', False)
        self._active_index = index
        main_tools.select_object_by_index(self, context, index, self._initial_active, select_utility)
        self.active_obj = self._items[index]
        main_tools.set_active_modifier_for_object(self._initial_active, self.active_obj)
        self._preview(context, self.active_obj)
        screen_overlay.set_active(index)
        self._update_description()
        self._start_fade()

    def _start_fade(self):
        self._fade_start = time.monotonic()
        if self._timer is None:
            self._timer = self._fade_tick
            bpy.app.timers.register(self._timer, first_interval=0.0)

    def _fade_tick(self):
        if self._area is not None:
            try:
                self._area.tag_redraw()
            except Exception:
                pass
        if time.monotonic() - self._fade_start > self.FADE_SECONDS:
            self._timer = None
            return None
        return 1.0 / 60.0

    def _draw_preview(self):
        context = bpy.context
        if context.area != self._area or self.active_obj is None:
            return
        preview = self._previews.get(self.active_obj.name)
        if preview is None:
            return
        alpha = min(1.0, (time.monotonic() - self._fade_start) / self.FADE_SECONDS)
        preview.draw(context, self._mode, alpha=0.25 + 0.75 * alpha)

    # -- modal -----------------------------------------------------------------------
    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            screen_overlay.set_position(event.mouse_region_x, event.mouse_region_y)
            context.area.tag_redraw()

        if self._rename is not None:
            return self._modal_rename(context, event)

        if event.type == 'R' and event.value == 'PRESS' and not (event.ctrl or event.alt or event.shift):
            name = self.active_obj.name
            if any(mod.type == 'BOOLEAN' for mod in self._mods(self.active_obj)):
                name = main_tools.strip_boolean_prefix(name)
            self._rename = name
            self._update_description()
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        if event.type == 'T' and event.value == 'PRESS' and not (event.ctrl or event.alt or event.shift):
            solver = main_tools.cycle_boolean_solver(self._mods(self.active_obj))
            if solver is None:
                self.report({'INFO'}, "Not a boolean cutter")
            else:
                self._edited = True
                self._update_description()
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and event.value == 'PRESS' and not (event.ctrl or event.alt):
            direction = -1 if event.type == 'WHEELUPMOUSE' else 1
            self._set_index(context, main_tools.cycle_index(self._active_index, direction, len(self._items)))
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        if event.type == 'V' and event.value == 'PRESS':
            self._mode = meshview.next_mode(self._mode)
            self._update_description()
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            main_tools.hide_other_objects(self, self._active_index)
            self.active_obj.hide_set(False)
            self.active_obj.select_set(True)
            self.finish(context, cancelled=False)
            return {'FINISHED'}

        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            main_tools.hide_other_objects(self, self._active_index, hide_all=True)
            self.finish(context, cancelled=True)
            # renames / solver changes stay: keep them in one undo step
            return {'FINISHED'} if self._edited else {'CANCELLED'}

        return {'PASS_THROUGH'}

    def _modal_rename(self, context, event):
        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE', 'TIMER'} or event.type.startswith('NDOF') or event.type == 'MIDDLEMOUSE':
            return {'PASS_THROUGH'}
        if event.value != 'PRESS':
            return {'RUNNING_MODAL'}
        if event.type in {'RET', 'NUMPAD_ENTER', 'LEFTMOUSE'}:
            old = self.active_obj.name
            new = main_tools.rename_utility(self._initial_active, self.active_obj, self._rename, self._exclude_mirror)
            if new is not None and new != old:
                self._edited = True
                cached = self._previews.pop(old, None)
                if cached is not None:
                    self._previews[new] = cached
                self._refresh_lines()
            self._rename = None
        elif event.type in {'ESC', 'RIGHTMOUSE'}:
            self._rename = None
        elif event.type == 'BACK_SPACE':
            self._rename = "" if event.ctrl else self._rename[:-1]
        elif event.type == 'V' and event.ctrl:
            self._rename += context.window_manager.clipboard.splitlines()[0] if context.window_manager.clipboard else ""
        else:
            text = getattr(event, "unicode", "")
            if text and text.isprintable() and not event.ctrl and not event.alt:
                self._rename += text
        self._update_description()
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def finish(self, context, cancelled=False):
        for name in ("_draw_handler", "_view_handler"):
            handler = getattr(self, name, None)
            if handler is not None:
                bpy.types.SpaceView3D.draw_handler_remove(handler, 'WINDOW')
                setattr(self, name, None)
        if self._timer is not None and bpy.app.timers.is_registered(self._timer):
            bpy.app.timers.unregister(self._timer)
        self._timer = None
        self._previews.clear()
        screen_overlay.clear()

        if cancelled and self._initial_active:
            bpy.ops.object.select_all(action='DESELECT')
            self._initial_active.select_set(True)
            context.view_layer.objects.active = self._initial_active

        if context.area:
            context.area.tag_redraw()


class MESH_OT_AlignGeo(bpy.types.Operator):
    """Align selected geometry to extreme bound along axis"""
    bl_idname = "mesh.align_geo"
    bl_label = "Align Geometry"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if context.mode == 'EDIT_MESH' and context.active_object:
            return True
        return False

    def invoke(self, context, event):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        selected = [v.co for v in bm.verts if v.select]
        if not selected:
            self.report({'WARNING'}, "No vertices selected")
            return {'CANCELLED'}
        centre = obj.matrix_world @ (sum(selected, Vector()) / len(selected))

        self.orientations = self.get_available_orientations(context)
        current_name = context.scene.transform_orientation_slots[0].type
        try:
            self.orientation_idx = self.orientations.index(current_name)
        except ValueError:
            self.orientation_idx = 0
        self.space_name = self.orientations[self.orientation_idx]
        self.mx = dev_tools.get_orientation_matrix(context, self.space_name)

        self.pick = axis_pick.AxisPick(
            context, event, centre, self.mx, "Align", self._subtitle(), use_wheel=True
        )
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _subtitle(self):
        return f"{self.space_name.title()}  (wheel: orientation)"

    def modal(self, context, event):
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and event.value == 'PRESS' and not event.ctrl:
            step = 1 if event.type == 'WHEELUPMOUSE' else -1
            self.orientation_idx = (self.orientation_idx + step) % len(self.orientations)
            self.space_name = self.orientations[self.orientation_idx]
            self.mx = dev_tools.get_orientation_matrix(context, self.space_name)
            self.pick.set_matrix(context, self.mx, self._subtitle())
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        result = self.pick.handle(context, event)
        if result == axis_pick.PASS:
            return {'PASS_THROUGH'}
        if result == axis_pick.CANCEL:
            self.pick.finish()
            return {'CANCELLED'}
        if result == axis_pick.APPLY:
            self.pick.finish()
            _axis_idx, dir_sign, world_vec = dev_tools.get_selected_axis_data(
                self.mx, self.pick.axis, self.pick.direction
            )
            dev_tools.align_selected_geometry(context, world_vec)
            self.report({'INFO'}, f"Aligned to {self.space_name} {dir_sign:+d}{self.pick.axis}")
            return {'FINISHED'}
        return {'RUNNING_MODAL'}

    def get_available_orientations(self, context):
        orientations = ['GLOBAL', 'LOCAL', 'CURSOR']
        slot = context.scene.transform_orientation_slots[0]
        if slot.custom_orientation and slot.custom_orientation.name not in orientations:
            orientations.append(slot.custom_orientation.name)
        return orientations


class MESH_OT_Symmetrize(bpy.types.Operator):
    bl_idname = "mesh.mesh_symmetrize"
    bl_label = "Symmetrize Mesh"
    bl_description = "Description that shows in blender tooltips"
    bl_options = {"REGISTER", "UNDO"}

    # Свойства для всплывающего окна (Adjust Last Operation / Redo)
    remove_redundant_center: bpy.props.BoolProperty(
        name="Remove Center Edges",
        description="Dissolve flat edges along the symmetry axis",
        default=True
    )
    redundant_threshold: bpy.props.FloatProperty(
        name="Threshold",
        description="Merge threshold for vertices at center plane",
        default=0.0001,
        precision=5,
        min=0.0
    )
    axis_name: bpy.props.EnumProperty(
        name="Axis",
        items=[('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")],
        default='X',
    )
    direction_name: bpy.props.EnumProperty(
        name="Source Side",
        description="Side that is copied onto the other one",
        items=[('POSITIVE', "+", ""), ('NEGATIVE', "-", "")],
        default='POSITIVE',
    )

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and context.active_object is not None

    def invoke(self, context, event):
        obj = context.active_object
        self.mx = dev_tools.get_orientation_matrix(context, orientation_name='LOCAL')
        self.pick = axis_pick.AxisPick(
            context, event, obj.matrix_world.translation, self.mx, "Symmetrize", "Local  (flick toward the side to replace)"
        )
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        self.symmetrize_mesh(
            context.active_object,
            axis=self.axis_name,
            direction=self.direction_name,
            redundant_threshold=self.redundant_threshold,
            remove_redundant_center=self.remove_redundant_center,
        )
        return {'FINISHED'}

    def modal(self, context, event):
        result = self.pick.handle(context, event)
        if result == axis_pick.PASS:
            return {'PASS_THROUGH'}
        if result == axis_pick.CANCEL:
            self.pick.finish()
            return {'CANCELLED'}
        if result == axis_pick.APPLY:
            self.pick.finish()
            # Blender's symmetrize copies the given side onto the other one;
            # the flicked side is replaced by the opposite one (as before).
            self.axis_name = self.pick.axis
            self.direction_name = 'NEGATIVE' if self.pick.direction == 'POSITIVE' else 'POSITIVE'
            return self.execute(context)
        return {'RUNNING_MODAL'}

    def symmetrize_mesh(self, obj, axis='X', direction='POSITIVE', redundant_threshold=0.05, 
                    remove_redundant_center=True, threshold=0.0001, 
                    uv_offset=Vector((1, 0)), debug=False):
        """
        Отражает меш в локальных координатах и обрабатывает UV/стыки.
        """
        axis_map = {'X': 0, 'Y': 1, 'Z': 2}
        axis_idx = axis_map.get(axis, 0)

        # 1. Запуск стандартного оператора симметрии
        # Формат direction для ops: 'POSITIVE_X', 'NEGATIVE_Y' и т.д.
        direction_full = f"{direction}_{axis}"
        
        bpy.ops.mesh.reveal()
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.mesh.symmetrize(direction=direction_full, threshold=threshold)
        bpy.ops.mesh.select_all(action='DESELECT')

        # 2. Быстрая работа с BMesh прямо в Edit Mode
        bm = bmesh.from_edit_mesh(obj.data)
        bm.verts.ensure_lookup_table()
        bm.faces.ensure_lookup_table()

        # 3. Компактная сортировка вершин по сторонам
        original, mirror, center = [], [], []

        for v in bm.verts:
            val = v.co[axis_idx]
            
            # Сварка с центром при выходе за threshold
            if -threshold < val < threshold:
                v.co[axis_idx] = 0.0
                val = 0.0

            if val == 0.0:
                center.append(v.index)
            elif (direction == 'POSITIVE' and val > 0) or (direction == 'NEGATIVE' and val < 0):
                original.append(v.index)
            else:
                mirror.append(v.index)

        # 4. Смещение UV для зеркальных граней
        is_uv_offset = bool(obj.data.uv_layers and (uv_offset.x or uv_offset.y))
        if is_uv_offset and mirror:
            mirrored_set = set(mirror)
            mirrored_faces = [f for f in bm.faces if any(v.index in mirrored_set for v in f.verts)]
            
            uv_layer = bm.loops.layers.uv.verify()
            for f in mirrored_faces:
                for loop in f.loops:
                    loop[uv_layer].uv += uv_offset

        # 5. Растворение лишних центральных рёбер
        if remove_redundant_center and center:
            bm.normal_update()
            center_set = set(center)
            
            redundant_edges = [
                e for e in bm.edges 
                if e.is_manifold 
                and all(v.index in center_set for v in e.verts) 
                and round(e.calc_face_angle(), 5) <= redundant_threshold
            ]
            
            if redundant_edges:
                bmesh.ops.dissolve_edges(bm, edges=redundant_edges, use_verts=True, use_face_split=False)
                center = [] # Сбрасываем список центральных, так как геометрия изменилась

        # Запекаем изменения bmesh обратно в Edit Mesh
        bmesh.update_edit_mesh(obj.data)

        return {'original': original, 'mirror': mirror, 'center': center}


class MESH_OT_CustomBridge(bpy.types.Operator):
    bl_idname = "mesh.custom_bridge"
    bl_label = "Custom Bridge"
    bl_options = {"REGISTER", 'UNDO'}

    reverse: bpy.props.BoolProperty(
        name="Reverse",
        description="Reverse bridge",
        default=False
    )
    twist: bpy.props.IntProperty(
        name="Twist",
        default=0
    )

    # def draw(self, context):
    #     """
    #     Метод вызывается Blender'ом для Redo-панели (Adjust Last Operation).
    #     """
    #     layout = self.layout
        
    #     # Проперти action_mode сохраняется между кадрами Redo

    #     box = layout.box()
    #     box.label(text="Bridge Settings:")
    #     box.prop(self, "reverse")
    #     box.prop(self, "twist")

    def execute(self, context):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)

        bridge.make_bridge(context, obj, bm, self.reverse, self.twist)

        bmesh.update_edit_mesh(obj.data)
        return {'FINISHED'}


class MESH_OT_SmartEdge(bpy.types.Operator):
    bl_idname = "mesh.smart_edge"
    bl_label = "Smart Edge"
    bl_description = "Description that shows in blender tooltips"
    bl_options = {"REGISTER", 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH'

    def invoke(self, context, event):
        obj = context.active_object

        res = self.smart_edge_contextual_action(context)
        bmesh.update_edit_mesh(obj.data)
                
        return {'FINISHED'}
    
    def smart_edge_contextual_action(self, context):
        """
        Главная диспетчерская функция, воспроизводящая «умное» поведение 
        по кнопке 2 в зависимости от текущего режима выделения.
        """
        obj = context.active_object
        if not obj or obj.type != 'MESH' or obj.mode != 'EDIT':
            return False

        bm = bmesh.from_edit_mesh(obj.data)
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()

        mode = tuple(context.scene.tool_settings.mesh_select_mode)

        # 1. VERTEX MODE (True, False, False)
        if mode == (True, False, False):
            verts = [v for v in bm.verts if v.select]
            if len(verts) <= 1:
                bpy.ops.mesh.knife_tool('INVOKE_DEFAULT')
                return True
            else:
                if self.star_connect(bm):
                    bmesh.update_edit_mesh(obj.data)
                    return True
                try:
                    bpy.ops.mesh.vert_connect_path()
                    return True
                except RuntimeError:
                    if len(verts) == 2:
                        try:
                            bpy.ops.mesh.edge_face_add()
                            return True
                        except RuntimeError:
                            pass
                    return False

        # 2. EDGE MODE (False, True, False)
        elif mode == (False, True, False):
            edges = [e for e in bm.edges if e.select]
            
            # 0 эджей -> Интерактивный лупкат
            if len(edges) == 0:
                bpy.ops.mesh.loopcut_slide('INVOKE_DEFAULT')
                return True

            # Эджи на границе меша (бордеры) -> Заполнение (Grid Fill / Bridge)
            if all(not e.is_manifold for e in edges):
                try:
                    bpy.ops.mesh.fill_grid()
                except RuntimeError:
                    try:
                        bpy.ops.mesh.bridge_edge_loops()
                    except RuntimeError:
                        return False
                return True

            # ВНУТРЕННИЕ ЭДЖИ: Разделяем Bridge и Rotate через количество лупов
            loops = bridge.get_input(bm, edges)

            # Если есть 2+ раздельные цепочки/эджа -> соединяем внутренними ребрами (Bridge)
            if len(loops) >= 2:
                try:
                    return bpy.ops.mesh.custom_bridge('INVOKE_DEFAULT')
                except Exception:
                    pass

            # Если это 1 эдж или 1 связная цепочка (до 3 эджей) -> вращаем ребро
            if len(edges) < 4:
                try:
                    bpy.ops.mesh.edge_rotate(use_ccw=False)
                    return True
                except RuntimeError:
                    return False

            # Выделено много эджей (>= 4) -> выделяем внутренний полигон
            elif len(edges) >= 4:
                bpy.ops.mesh.loop_to_region()
                bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type='FACE')
                return True
        
        elif mode == (False, False, True): # FACE MODE
            bpy.ops.mesh.region_to_loop()

        return False
    
    def star_connect(self, bm):
        """
        Соединяет активную вершину со всеми остальными выделенными в пределах одной грани.
        """
        verts = [v for v in bm.verts if v.select]
        history = list(bm.select_history)
        last = history[-1] if history and isinstance(history[-1], bmesh.types.BMVert) else None

        if not last or len(verts) < 3:
            return False

        faces = [f for v in verts for f in v.link_faces]
        common = next((f for f in faces if all(v in f.verts for v in verts)), None)

        if common:
            verts.remove(last)
            for v in verts:
                bmesh.ops.connect_verts(bm, verts=[last, v])
            return True

        return False


class VIEW3D_OT_Focus(bpy.types.Operator):
    """Deep Isolation mode / Step Back"""
    bl_idname = "view3d.focus"
    bl_label = "Focus / Unfocus"
    bl_options = {'REGISTER', 'UNDO'}

    # 1. Объявляем свойства оператора (появятся в нижнем левом окне)
    exclude_modifiers: bpy.props.BoolProperty(
        name="Hide Mirror & Array",
        description="Hide Mirror and Array modifiers when entering Focus mode",
        default=True
    ) # type: ignore

    # 2. Отрисовка интерфейса нижнего левого окна
    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        col = layout.column(align=True)
        col.prop(self, "exclude_modifiers")

    def execute(self, context):
        view = context.space_data
        if view.type != 'VIEW_3D':
            self.report({'WARNING'}, "3D Viewport only")
            return {'CANCELLED'}

        props = context.scene.danmat_tools_props
        history = props.focus_history

        selected_objs = context.selected_objects
        visible_objs = context.visible_objects

        # 1. Шаг углубления в изоляцию объектов
        if selected_objs and (not view.local_view or visible_objs != selected_objs):
            if not view.local_view and history:
                main_tools.clear_focus_history(history)
            
            # Передаем значение свойства self.exclude_modifiers из этого оператора
            main_tools.focus_step(context, view, selected_objs, history, self.exclude_modifiers)

        # 2. Шаг назад из изоляции объектов
        elif view.local_view:
            if history:
                main_tools.unfocus_step(context, view, history)
            else:
                bpy.ops.view3d.localview(frame_selected=False)

        return {'FINISHED'}


class VIEW3D_OT_MainPieMenu(bpy.types.Operator):
    bl_idname = "view3d.main_pie_menu"
    bl_label = "Danmat Tools Pie Menu"
    bl_description = "Description that shows in blender tooltips"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        if context.mode == 'OBJECT' and context.active_object:
            return True
        return False

    def execute(self, context):
        if context.mode != 'OBJECT':
            self.report({'WARNING'}, "Object mode only")
            return {'CANCELLED'}

        bpy.ops.wm.call_menu_pie(name="VIEW3D_MT_main_pie_menu")
        return {"FINISHED"}


classes_to_register = [
    # UV_OT_DebugTestA,
    OBJECT_OT_ToggleUtilsVisibility,
    OBJECT_OT_BoolSetChildren,
    OBJECT_OT_DebugModifiers,
    OBJECT_OT_RenameSimple,
    OBJECT_OT_BakeGroupSelect,
    VIEW3D_OT_OverlayManageUtils,
    MESH_OT_AlignGeo,
    MESH_OT_Symmetrize,
    MESH_OT_CustomBridge,
    MESH_OT_SmartEdge,
    VIEW3D_OT_Focus,
    VIEW3D_OT_MainPieMenu,
    # VIEW3D_OT_ToggleFlippedFaces,
]

def register():
    for cls in classes_to_register:
        bpy.utils.register_class(cls)

def unregister():
    for cls in reversed(classes_to_register):
        bpy.utils.unregister_class(cls)