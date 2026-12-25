"""Mirror Object: Bisect & Mirror along an axis picked with a mouse flick (Object Mode)."""

import bpy

from ...libs import orientation
from ...libs.hud import axis_pick

MODIFIER_NAME = "Interactive_Symmetry"

class VIEW3D_OT_SymmetryByAxisModal(bpy.types.Operator):
    """Interactive Bisect & Mirror along flicked axis.
Shift on an existing Mirror: add the axis, or remove it when already on"""
    bl_idname = "object.symmetry_by_axis_modal"
    bl_label = "Mirror Object"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.selected_objects

    @staticmethod
    def _find_mirror(obj):
        """Our modifier, else the last Mirror on the stack, else None."""
        mod = obj.modifiers.get(MODIFIER_NAME)
        if mod is not None and mod.type == 'MIRROR':
            return mod
        mirrors = [m for m in obj.modifiers if m.type == 'MIRROR']
        return mirrors[-1] if mirrors else None

    @staticmethod
    def _snapshot(mod):
        return (tuple(mod.use_axis), tuple(mod.use_bisect_axis), tuple(mod.use_bisect_flip_axis))

    def invoke(self, context, event):
        self.mx, self.space_name = orientation.get_current_transform_matrix_and_info(context)
        obj = context.active_object or context.selected_objects[0]

        # obj -> (modifier, created by us, state before the modal)
        self._mirrors = {}
        for o in context.selected_objects:
            if o.type != 'MESH':
                continue
            mod = self._find_mirror(o)
            created = mod is None
            if created:
                mod = o.modifiers.new(name=MODIFIER_NAME, type='MIRROR')
                mod.show_expanded = False
            self._mirrors[o] = (mod, created, self._snapshot(mod))
        self._shift = bool(event.shift)

        self.pick = axis_pick.AxisPick(
            context, event, obj.matrix_world.translation, self.mx, "Symmetry", self.space_name
        )
        self._sync_axis()
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    @property
    def _any_existing(self):
        return any(not created for _mod, created, _state in self._mirrors.values())

    def _sync_axis(self):
        self.selected_axis_name = self.pick.axis
        self.selected_direction = self.pick.direction
        self._apply_symmetry_modifier()
        self._update_hud()

    def _update_hud(self):
        title = "Symmetry"
        if self._shift and self._any_existing:
            idx = {'X': 0, 'Y': 1, 'Z': 2}[self.selected_axis_name]
            on = any(state[0][idx] for _m, created, state in self._mirrors.values() if not created)
            title = "Symmetry (remove)" if on else "Symmetry (add)"
        hint = "   Shift: add / remove axis" if self._any_existing else ""
        self.pick.set_title(title, f"{self.space_name}{hint}")

    def _apply_symmetry_modifier(self):
        """Ось, Bisect и Flip. Shift на существующем Mirror: добавить ось / убрать включённую."""
        idx = {'X': 0, 'Y': 1, 'Z': 2}[self.selected_axis_name]
        is_flip = (self.selected_direction == 'NEGATIVE')

        for obj, (mod, created, state) in self._mirrors.items():
            if self._shift and not created:
                use_axes, use_bisect, use_flip = (list(v) for v in state)
                if use_axes[idx]:
                    use_axes[idx] = use_bisect[idx] = use_flip[idx] = False
                else:
                    use_axes[idx] = use_bisect[idx] = True
                    use_flip[idx] = is_flip
            else:
                use_axes = [False, False, False]
                use_bisect = [False, False, False]
                use_flip = [False, False, False]
                use_axes[idx] = True
                use_bisect[idx] = True
                use_flip[idx] = is_flip

            mod.use_axis = use_axes
            mod.use_bisect_axis = use_bisect
            mod.use_bisect_flip_axis = use_flip

    def modal(self, context, event):
        if event.type in {'LEFT_SHIFT', 'RIGHT_SHIFT'} or bool(event.shift) != self._shift:
            self._shift = event.value == 'PRESS' if event.type in {'LEFT_SHIFT', 'RIGHT_SHIFT'} else bool(event.shift)
            self._sync_axis()
            if event.type in {'LEFT_SHIFT', 'RIGHT_SHIFT'}:
                return {'RUNNING_MODAL'}

        result = self.pick.handle(context, event)
        if result == axis_pick.PASS:
            return {'PASS_THROUGH'}
        if result == axis_pick.CHANGED:
            self._sync_axis()
        elif result == axis_pick.APPLY:
            self._sync_axis()
            self._finish(context, cancelled=False)
            return {'FINISHED'}
        elif result == axis_pick.CANCEL:
            self._finish(context, cancelled=True)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def _flash_mirrored(self, context):
        """Blink the mirrored half of every object that has the picked axis on."""
        from ...libs.hud import flash

        idx = {'X': 0, 'Y': 1, 'Z': 2}[self.selected_axis_name]
        try:
            depsgraph = bpy.context.evaluated_depsgraph_get()
            for obj, (mod, _created, _state) in self._mirrors.items():
                if not mod.use_axis[idx]:
                    continue                       # Shift removed the axis: nothing mirrored
                coords, tris = flash.mesh_triangles(obj.evaluated_get(depsgraph).data)
                space = mod.mirror_object.matrix_world if mod.mirror_object is not None else None
                size = max(obj.dimensions) or 1.0
                # bisect keeps the positive side and mirrors it to the negative one (Flip: the reverse)
                flash.flash(flash.side_points(coords, obj.matrix_world, idx,
                                              positive=bool(mod.use_bisect_flip_axis[idx]), space=space))
        except Exception as exc:          # a blink must never break the operator
            print("DNMTools flash:", exc)

    def _finish(self, context, cancelled=False):
        self.pick.finish()
        if not cancelled:
            self._flash_mirrored(context)
        if cancelled:
            # созданный модалкой модификатор удаляем, существовавший возвращаем как был
            for obj, (mod, created, state) in self._mirrors.items():
                if created:
                    obj.modifiers.remove(mod)
                else:
                    mod.use_axis, mod.use_bisect_axis, mod.use_bisect_flip_axis = state

        context.area.tag_redraw()


def register():
    bpy.utils.register_class(VIEW3D_OT_SymmetryByAxisModal)


def unregister():
    bpy.utils.unregister_class(VIEW3D_OT_SymmetryByAxisModal)
