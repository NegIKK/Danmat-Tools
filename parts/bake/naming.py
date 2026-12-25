"""Names of bake groups: <Group>_low / <Group>_high, Blender's .001 allowed."""

import bpy


def rename():
    # Active Object Cache
    active_object = bpy.context.view_layer.objects.active
    if not active_object:
        return
    
    base_name = active_object.name

    # Renaming active object
    if base_name.endswith("_low"):
        base_name = base_name.removesuffix("_low")
    active_object.name = base_name + "_low"

    # Renaming selected objects
    for obj in bpy.context.selected_objects:
        if obj == active_object:
            continue

        if base_name.endswith("_high"):
            base_name = base_name.removesuffix("_high")

        obj.name = base_name + "_high"


def swap_num_separator(objects_to_rename, separator):  
    for obj in objects_to_rename:
        obj.name = obj.name.replace(".", separator)
            

def set_wire_mode():
    activeObject = bpy.context.view_layer.objects.active
    activeObject.display_type = 'WIRE'


def select_bake_group(obj):
    # obj = bpy.context.object
    if not obj:
        return
    
    base_name = get_base_name(obj.name)

    for o in bpy.data.objects:
        if get_base_name(o.name) == base_name:
            o.select_set(True)

def get_base_name(name: str) -> str:
    """Удаление чисел и суффиксов для получения базового имени"""
    separatorList = "._-,;:'/"

    parts = []
    separators = []

    current = ""
    for ch in name:
        if ch in separatorList:
            parts.append(current)
            separators.append(ch)
            current = ""
        else:
            current += ch
    parts.append(current)

    # Сначала удаляем хвостовые цифры (дубликаты Blender .001, .002)
    while parts:
        last = parts[-1]
        if last.isdigit():
            parts.pop()
            if separators:
                separators.pop()
        else:
            break

    # Затем удаляем только low/high (цифры ПЕРЕД ними НЕ трогаем - это часть имени!)
    while parts:
        last = parts[-1].lower()
        
        if last in {"low", "high"}:
            parts.pop()
            if separators:
                separators.pop()
        else:
            break

    # Склеиваем обратно
    result = parts[0] if parts else ""
    for sep, part in zip(separators, parts[1:]):
        result += sep + part

    return result
