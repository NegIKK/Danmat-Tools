"""The transform orientation of the scene as a matrix (Mirror, mesh tools)."""

import mathutils


def get_current_transform_matrix_and_info(context, orientation_name=None):
    """
    Возвращает:
        mx (Matrix 4x4): Мировая матрица ориентации
        space_name (str): Имя ориентации (Global, Local, Custom и т.д.)
    """
    scene = context.scene
    slot = scene.transform_orientation_slots[0]

    # Проверка, принято ли имя ориентации в параметре
    if orientation_name is None:
        orient_type = slot.type
        
        if slot.custom_orientation:
            orientation_name = slot.custom_orientation.name
        else:
            orientation_name = orient_type
    else:
        orient_type = orientation_name

    # 1. Custom / Temp ориентации
    if slot.custom_orientation:
        try:
            custom_name = slot.custom_orientation.name
            matrix_3x3 = slot.custom_orientation.matrix
            return matrix_3x3.to_4x4(), f"Custom ({custom_name})"
        except Exception:
            pass

    # 2. Встроенные ориентации Blender
    if orient_type == 'GLOBAL':
        return mathutils.Matrix.Identity(4), "Global"

    elif orient_type == 'LOCAL':
        obj = context.active_object
        mx = obj.matrix_world.copy() if obj else mathutils.Matrix.Identity(4)
        return mx, "Local"

    elif orient_type == 'PARENT':
        obj = context.active_object
        if obj and obj.parent:
            return obj.parent.matrix_world.copy(), "Parent"
        mx = obj.matrix_world.copy() if obj else mathutils.Matrix.Identity(4)
        return mx, "Parent"

    elif orient_type == 'CURSOR':
        return scene.cursor.matrix.copy(), "3D Cursor"

    elif orient_type == 'VIEW':
        rv3d = context.space_data.region_3d if (context.space_data and context.space_data.type == 'VIEW_3D') else None
        if rv3d:
            return rv3d.view_rotation.to_matrix().to_4x4(), "View"

    elif orient_type in {'NORMAL', 'GIMBAL'}:
        obj = context.active_object
        if obj:
            if obj.mode == 'EDIT':
                try:
                    import bmesh
                    bm = bmesh.from_edit_mesh(obj.data)
                    selected_verts = [v for v in bm.verts if v.select]
                    if selected_verts:
                        avg_norm = sum((v.normal for v in selected_verts), mathutils.Vector())
                        if avg_norm.length > 0:
                            avg_norm.normalize()
                            quat = avg_norm.to_track_quat('Z', 'Y')
                            mx = obj.matrix_world.to_quaternion().to_matrix().to_4x4() @ quat.to_matrix().to_4x4()
                            return mx, f"{orient_type.capitalize()} (Selection)"
                except Exception:
                    pass
            return obj.matrix_world.copy(), orient_type.capitalize()

    return mathutils.Matrix.Identity(4), "Global"
