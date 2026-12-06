"""View operators: Focus (isolate step by step, with history)."""

import bpy
from bpy.props import BoolProperty

from ...libs import main_tools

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


classes_to_register = [
    VIEW3D_OT_Focus,
]


def register():
    for cls in classes_to_register:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes_to_register):
        bpy.utils.unregister_class(cls)
