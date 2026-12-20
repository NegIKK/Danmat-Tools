# overlay_text.py
# Blender 5.0.1
import blf
from mathutils import Vector
from ...core.config_visual import OverlayConfig
# ------------------------------------------------------------
# НАСТРОЙКИ ОТРИСОВКИ (можно менять снаружи)
# ------------------------------------------------------------

# FONT_ID = 0
# FONT_SIZE_HEADER = 16
# FONT_SIZE_DESCRIPTION = 12
# FONT_SIZE = 14

# LINE_HEIGHT = 20
# DESCRIPTION_OFFSET = 10

# COLOR_HEADER = (0.9, 0.9, 0.9, 0.9)
# COLOR_ACTIVE = (0.3, 1.0, 0.3, 1.0)
# COLOR_TEXT = (0.8, 0.8, 0.8, 0.8)

# OFFSET = Vector((20, -20))

# ------------------------------------------------------------
# ВНУТРЕННЕЕ СОСТОЯНИЕ OVERLAY
# ------------------------------------------------------------

_state = {
    "position": Vector((0, 0)),   # позиция якоря (обычно мышь)
    "offset": Vector((0, 0)),  # смещение от позиции якоря
    "header": "",
    "description": "",
    "lines": [],                  # список строк
    "active_index": None,         # индекс активной строки
    "rows": [],                   # дерево (Manage Utilities): см. set_rows
    "hints": [],                  # [(клавиша, действие)] - сетка подсказок под заголовком
    "hint_columns": 3,
    "visible": True,
}


# ------------------------------------------------------------
# API — ЭТИ ФУНКЦИИ ТЫ БУДЕШЬ ВЫЗЫВАТЬ ИЗ АДДОНА
# ------------------------------------------------------------

def set_header(text):
    _state["header"] = text

def set_description(text):
    if isinstance(text, str):
        _state["description"] = [text]
    elif text is None:
        _state["description"] = []
    else:
        _state["description"] = list(text)


def set_lines(lines):
    """
    lines: list[str]
    """
    _state["lines"] = list(lines)


def set_rows(rows):
    """
    rows: list[dict] - дерево вместо lines:
      depth (int), text (str), prefix (str, перед text при вводе), icon (имя иконки Blender | None),
      dim (bool), active (bool), current (bool - строка текущего уровня),
      marker (None | 'children' | 'open'), flags (список ролей hud_glyphs), cursor (int | None - ввод),
      gap (bool - больший отступ перед строкой: начало утилит следующего хоста)
    """
    _state["rows"] = [dict(r) for r in rows]


def set_hints(pairs, columns=3):
    """pairs: [(key, label)] - shortcuts drawn as a grid, keys in their own colour."""
    _state["hints"] = [(str(k), str(v)) for k, v in pairs]
    _state["hint_columns"] = max(1, int(columns))


def font_id():
    """blf font of the HUD text (prefs: HUD Font), Blender's own when not set / missing."""
    from . import hud_assets

    return hud_assets.text_font_id()


def line_height(size):
    return max(size + 2, round(size * OverlayConfig.LINE_SPACING))


GROUP_GAP = 0.7          # extra space before a row with ``gap`` (lines of the list)


def row_offsets(rows, line_h):
    """Distance from the first row's baseline down to every row's baseline."""
    out, y = [], 0.0
    for i, row in enumerate(rows):
        if i and row.get("gap"):
            y += line_h * GROUP_GAP
        out.append(y)
        y += line_h
    return out


def _line_parts(item):
    """A list line: plain text, or (label, value) - the values form a column."""
    if isinstance(item, (tuple, list)):
        return str(item[0]), str(item[1]) if len(item) > 1 else ""
    return str(item), ""


def _value_column(fid):
    """x offset of the value column of the lines (0 when no line has a value)."""
    parts = [_line_parts(t) for t in _state["lines"]]
    if not any(v for _l, v in parts):
        return 0.0
    blf.size(fid, OverlayConfig.FONT_SIZE_MAIN)
    return max(blf.dimensions(fid, l)[0] for l, _v in parts) + OverlayConfig.FONT_SIZE_MAIN * 1.5


def _hint_rows():
    hints, columns = _state["hints"], _state["hint_columns"]
    return [hints[i:i + columns] for i in range(0, len(hints), columns)]


def _hint_widths(fid):
    size = OverlayConfig.FONT_SIZE_DESCRIPTION
    blf.size(fid, size)
    gap = size * 0.45
    widths = [0.0] * _state["hint_columns"]
    for row in _hint_rows():
        for c, (key, label) in enumerate(row):
            widths[c] = max(widths[c], blf.dimensions(fid, key)[0] + gap + blf.dimensions(fid, label)[0])
    return widths


def _content_box(fid, base_x, base_y, top_y):
    """(x0, y0, x1, y1) around everything drawn: header, description, hints, rows / lines."""
    right = base_x
    blf.size(fid, OverlayConfig.FONT_SIZE_HEADER)
    right = max(right, base_x + blf.dimensions(fid, str(_state["header"]))[0])
    blf.size(fid, OverlayConfig.FONT_SIZE_DESCRIPTION)
    for text in _state["description"]:
        right = max(right, base_x + blf.dimensions(fid, str(text))[0])
    widths = _hint_widths(fid)
    if _hint_rows():
        right = max(right, base_x + sum(widths) + OverlayConfig.FONT_SIZE_DESCRIPTION * 1.6 * (len(widths) - 1))
    size = OverlayConfig.FONT_SIZE_MAIN
    line_h = line_height(size)
    blf.size(fid, size)
    count = len(_state["rows"]) or len(_state["lines"])
    slot = size * 0.9
    for row in _state["rows"]:
        text = row.get("prefix", "") + row.get("text", "")
        x_end = base_x + row.get("depth", 0) * TREE_INDENT + 2 * slot + 6 + blf.dimensions(fid, text)[0]
        right = max(right, x_end + len(row.get("flags", ())) * (slot + 2) + 8)
    column = _value_column(fid)
    blf.size(fid, size)
    for item in _state["lines"]:
        label, value = _line_parts(item)
        right = max(right, base_x + (column + blf.dimensions(fid, value)[0] if value else blf.dimensions(fid, label)[0]))
    last = row_offsets(_state["rows"], line_h)[-1] if _state["rows"] else max(count - 1, 0) * line_h
    bottom = base_y - last - size * 0.27 if count else base_y - OverlayConfig.FONT_SIZE_DESCRIPTION * 0.27
    top = top_y + (OverlayConfig.FONT_SIZE_HEADER * 0.8 if _state["header"] else OverlayConfig.FONT_SIZE_DESCRIPTION * 0.78)
    return base_x, bottom, right, top


_SHADER = {}


def gradient_rect(x0, y0, x1, y1, color, fade):
    """Rectangle whose alpha goes from ``color`` at the left to ``color`` * (1 - fade) at the
    right: one quad with vertex colours (as cheap as a flat panel)."""
    import gpu
    from gpu_extras.batch import batch_for_shader

    shader = _SHADER.get("smooth")
    if shader is None:
        shader = _SHADER["smooth"] = gpu.shader.from_builtin('SMOOTH_COLOR')
    left = tuple(color)
    right = (color[0], color[1], color[2], color[3] * (1.0 - max(0.0, min(1.0, fade))))
    batch = batch_for_shader(shader, 'TRIS', {"pos": [(x0, y0), (x1, y0), (x1, y1), (x0, y1)],
                                              "color": [left, right, right, left]},
                             indices=[(0, 1, 2), (0, 2, 3)])
    gpu.state.blend_set('ALPHA')
    shader.bind()
    batch.draw(shader)
    gpu.state.blend_set('NONE')


def _draw_background(box):
    color = getattr(OverlayConfig, "COLOR_BACKGROUND", (0, 0, 0, 0))
    if color[3] <= 0.001:
        return
    from ..dnmt_draw import prims

    pad = OverlayConfig.BACKGROUND_PADDING
    x0, y0, x1, y1 = box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad
    fade = getattr(OverlayConfig, "BACKGROUND_FADE", 0.0)
    if fade > 0.001:
        gradient_rect(x0, y0, x1, y1, color, fade)
        return
    batches = prims.Batches()
    batches.add(tuple(color), prims.round_rect(((x0 + x1) * 0.5, (y0 + y1) * 0.5), x1 - x0, y1 - y0,
                                               getattr(OverlayConfig, "BACKGROUND_CORNER", pad * 0.6)))
    batches.draw()


def _draw_separator(fid, base_x, base_y, desc_h):
    """Thin line between the hints and the list (as in the bevel HUD)."""
    from ..dnmt_draw import prims

    color = getattr(OverlayConfig, "COLOR_SEPARATOR", (1, 1, 1, 0.08))
    if color[3] <= 0.001:
        return
    box = _content_box(fid, base_x, base_y, base_y)
    y = base_y + OverlayConfig.FONT_SIZE_MAIN * 1.05 + OverlayConfig.FONT_SIZE_DESCRIPTION * 0.2
    batches = prims.Batches()
    batches.line(color, Vector((box[0], y)), Vector((box[2], y)), 1.0)
    batches.draw()


def _draw_hints(fid, x, y, line_h):
    """Grid of shortcuts: columns as wide as their widest cell; returns the y below it."""
    rows = _hint_rows()
    if not rows:
        return y
    size = OverlayConfig.FONT_SIZE_DESCRIPTION
    gap, pad = size * 0.45, size * 1.6
    widths = _hint_widths(fid)
    blf.size(fid, size)
    for row in rows:
        cx = x
        for c, (key, label) in enumerate(row):
            draw_text_with_outline(fid, key, cx, y, OverlayConfig.COLOR_KEY, OverlayConfig.COLOR_OUTLINE)
            kx = cx + blf.dimensions(fid, key)[0] + gap
            draw_text_with_outline(fid, label, kx, y, OverlayConfig.COLOR_DESCRIPTION, OverlayConfig.COLOR_OUTLINE)
            cx += widths[c] + pad
        y -= line_h
    return y


def _header_gap():
    """Header baseline -> first small line (description / hints) baseline."""
    small = OverlayConfig.FONT_SIZE_DESCRIPTION
    if not (_state["description"] or _state["hints"]):
        small = line_height(OverlayConfig.FONT_SIZE_MAIN) + OverlayConfig.FONT_SIZE_MAIN * 0.2
    return (OverlayConfig.FONT_SIZE_HEADER * 0.33 + small) if _state["header"] else 0.0


def header_baseline(base_y):
    """Baseline of the header; ``base_y`` is the first list row (the anchor at the mouse)."""
    small_rows = len(_state["description"]) + len(_hint_rows())
    has_list = bool(_state["rows"] or _state["lines"])
    if small_rows:
        last_small = base_y + ((OverlayConfig.FONT_SIZE_DESCRIPTION * 0.4 + OverlayConfig.FONT_SIZE_MAIN * 1.3)
                               if has_list else 0.0)
        first_small = last_small + (small_rows - 1) * line_height(OverlayConfig.FONT_SIZE_DESCRIPTION)
        return first_small + _header_gap()
    return base_y + _header_gap()


def set_active(index):
    """
    index: int | None
    """
    _state["active_index"] = index


def set_position(x, y):
    """
    Экранные координаты (px)
    """
    _state["position"] = Vector((x, y))

def set_offset(x, y):
    """
    Смещение от позиции якоря (px)
    """
    _state["offset"] = Vector((x, y))


def show():
    _state["visible"] = True


def hide():
    _state["visible"] = False


def clear():
    """Полный сброс содержимого"""
    _state["header"] = ""
    _state["description"] = []
    _state["lines"].clear()
    _state["active_index"] = None
    _state["rows"] = []
    _state["hints"] = []
    # _state["direction_info"] = ""



# ------------------------------------------------------------
# ФУНКЦИЯ ОТРИСОВКИ (передаётся в draw_handler_add)
# ------------------------------------------------------------

def draw():
    if not _state["visible"]:
        return

    lines = _state["lines"]
    # Убираем или меняем проверку "if not lines: return"

    fid = font_id()
    desc_h = line_height(OverlayConfig.FONT_SIZE_DESCRIPTION)
    if _state["offset"] == Vector((0, 0)):
        base_x, base_y = _state["position"] + OverlayConfig.MOUSE_OFFSET
    else:
        base_x, base_y = _state["position"] + _state["offset"]
        
    # --- Header ---
    blf.size(fid, OverlayConfig.FONT_SIZE_HEADER)
    y = header_baseline(base_y)

    if _state["header"] or _state["rows"] or _state["lines"]:
        _draw_background(_content_box(fid, base_x, base_y, y))

    if _state["header"]:
        blf.size(fid, OverlayConfig.FONT_SIZE_HEADER)        # the box measured other sizes
        draw_text_with_outline(fid, str(_state["header"]), base_x, y,
                               OverlayConfig.COLOR_HEADER, OverlayConfig.COLOR_OUTLINE, outline_width=2)
    y = header_baseline(base_y) - _header_gap()

    # --- Description, then the shortcut grid ---
    blf.size(fid, OverlayConfig.FONT_SIZE_DESCRIPTION)
    for description in _state["description"]:
        draw_text_with_outline(fid, str(description), base_x, y,
                               OverlayConfig.COLOR_DESCRIPTION, OverlayConfig.COLOR_OUTLINE)
        y -= desc_h
    y = _draw_hints(fid, base_x, y, desc_h)
    if (_state["hints"] or _state["description"]) and (_state["rows"] or lines):
        _draw_separator(fid, base_x, base_y, desc_h)

    if _state["rows"]:
        _draw_rows(_state["rows"], base_x, base_y)
        return

    # --- Lines ---
    column = _value_column(fid)
    blf.size(fid, OverlayConfig.FONT_SIZE_MAIN)
    line_h = line_height(OverlayConfig.FONT_SIZE_MAIN)
    for i, item in enumerate(lines):
        label, value = _line_parts(item)
        color = OverlayConfig.COLOR_ACTIVE if i == _state["active_index"] else OverlayConfig.COLOR_TEXT
        y = base_y - i * line_h
        if i == _state["active_index"] and value:
            _draw_active_bar(fid, base_x, base_y, y, line_h)
        draw_text_with_outline(fid, label, base_x, y, color, OverlayConfig.COLOR_OUTLINE)
        if value:
            draw_text_with_outline(fid, value, base_x + column, y, color, OverlayConfig.COLOR_OUTLINE)

    # --- Direction Info ---
    # if _state["direction_info"]:
    #     blf.size(font_id, OverlayConfig.FONT_SIZE_DESCRIPTION)
    #     draw_text_with_outline(
    #         font_id, 
    #         f"3D Dir: {_state['direction_info']}", 
    #         base_x, 
    #         base_y - len(lines) * OverlayConfig.LINE_HEIGHT - 5, 
    #         OverlayConfig.COLOR_ACTIVE
    #     )

TREE_INDENT = 20
OTHER_LEVEL_ALPHA = 0.55


def _draw_active_bar(fid, base_x, base_y, y, line_h, right_edge=None):
    """Band behind the active row, as wide as the HUD."""
    from ..dnmt_draw import prims

    size = OverlayConfig.FONT_SIZE_MAIN
    bar = getattr(OverlayConfig, "COLOR_ROW_ACTIVE", (1, 1, 1, 0.07))
    if right_edge is None:
        right_edge = _content_box(fid, base_x, base_y, base_y)[2]
    bar_y = y + size * 0.32
    fade = getattr(OverlayConfig, "BACKGROUND_FADE", 0.0)
    if fade > 0.001:
        gradient_rect(base_x - OverlayConfig.BACKGROUND_PADDING, bar_y - line_h * 0.46,
                      right_edge + OverlayConfig.BACKGROUND_PADDING, bar_y + line_h * 0.46, bar, fade)
        return
    batches = prims.Batches()
    batches.add(bar, prims.round_rect(((base_x - 4 + right_edge + 4) * 0.5, bar_y),
                                      right_edge - base_x + 8, line_h * 0.92, 4.0))
    batches.draw()


def _fade(color, factor):
    return (color[0], color[1], color[2], color[3] * factor)


def _draw_rows(rows, base_x, base_y):
    """Tree of utilities: guides, open / children marker, Blender modifier icon, name, flags."""
    from . import hud_assets
    from ..dnmt_draw import prims

    fid = font_id()
    size = OverlayConfig.FONT_SIZE_MAIN
    line_h = line_height(size)
    slot = size * 0.9
    guides = prims.Batches()
    icons, texts, glyphs, carets = [], [], [], []
    right_edge = None

    offsets = row_offsets(rows, line_h)

    def center_y(i):
        return base_y - offsets[i] + size * 0.35

    for i, row in enumerate(rows):
        depth = row.get("depth", 0)
        x0 = base_x + depth * TREE_INDENT
        y = base_y - offsets[i]
        color = OverlayConfig.COLOR_ACTIVE if row.get("active") else OverlayConfig.COLOR_TEXT
        if not row.get("current", True):
            color = _fade(color, OTHER_LEVEL_ALPHA)
        if row.get("dim"):
            color = _fade(color, hud_assets.DIM_ALPHA)

        if depth > 0:
            gx = base_x + (depth - 1) * TREE_INDENT + slot * 0.5
            j = i - 1
            while j > 0 and rows[j].get("depth", 0) > depth:
                j -= 1
            guide = _fade(OverlayConfig.COLOR_TEXT, 0.45)
            top = center_y(j) - (slot * 0.5 if rows[j].get("depth", 0) < depth else 0)
            guides.line(guide, Vector((gx, top)), Vector((gx, center_y(i))), 1.0)
            guides.line(guide, Vector((gx, center_y(i))), Vector((x0 - 2, center_y(i))), 1.0)

        if row.get("active") and row.get("current", True):
            bar = getattr(OverlayConfig, "COLOR_ROW_ACTIVE", (1, 1, 1, 0.07))
            if right_edge is None:
                right_edge = _content_box(fid, base_x, base_y, base_y)[2]
            bar_y = y + size * 0.32
            fade = getattr(OverlayConfig, "BACKGROUND_FADE", 0.0)
            if fade > 0.001:
                gradient_rect(base_x - OverlayConfig.BACKGROUND_PADDING, bar_y - line_h * 0.46,
                              right_edge + OverlayConfig.BACKGROUND_PADDING, bar_y + line_h * 0.46, bar, fade)
            else:
                guides.add(bar, prims.round_rect(((base_x - 4 + right_edge + 4) * 0.5, bar_y),
                                                 right_edge - base_x + 8, line_h * 0.92, 4.0))
        if row.get("marker"):
            glyphs.append((row["marker"], x0, y, color))
        if row.get("icon"):
            icons.append((row["icon"], x0 + slot + 2, y - size * 0.12, color))
        text_x = x0 + 2 * slot + 6
        text = row.get("prefix", "") + row.get("text", "")
        texts.append((text, text_x, y, color))
        blf.size(fid, size)
        x_end = text_x + blf.dimensions(fid, text)[0]
        if row.get("cursor") is not None:
            before = row.get("prefix", "") + row.get("text", "")[:row["cursor"]]
            cx = text_x + blf.dimensions(fid, before)[0] + 1
            carets.append((cx, y - size * 0.2, y + size * 0.9))
            guides.line(_fade(color, 0.5), Vector((text_x, y - size * 0.3)), Vector((x_end, y - size * 0.3)), 1.0)
        fx = x_end + 8
        for flag in row.get("flags", ()):
            glyphs.append((flag, fx, y, color))
            fx += slot + 2

    for cx, y0, y1 in carets:
        guides.line(OverlayConfig.COLOR_ACTIVE, Vector((cx, y0)), Vector((cx, y1)), 1.5)
    guides.draw()
    hud_assets.draw_icons(icons, slot)
    for text, x, y, color in texts:
        blf.size(fid, size)
        outline = _fade(OverlayConfig.COLOR_OUTLINE, color[3])
        draw_text_with_outline(fid, text, x, y, color, outline)
    for role, x, y, color in glyphs:
        text, glyph_font = hud_assets.glyph(role)
        blf.size(glyph_font, slot)
        draw_text_with_outline(glyph_font, text, x, y, color, _fade(OverlayConfig.COLOR_OUTLINE, color[3]))


def update_modal_overlay(mouse_2d, header=None, description=None, lines=None, active_index=0):
    """
    Универсальное обновление позиционирования и контента оверлея.
    Принимает 2D-координаты мыши и опциональные текстовые блоки.
    """
    # 1. Двигаем оверлей за мышью
    set_position(mouse_2d.x, mouse_2d.y)

    # 2. Обновляем заголовок, если передан
    if header is not None:
        set_header(header)

    # 3. Обновляем дополнительную инфу/режим, если передано
    if description is not None:
        set_description(description)

    # 4. Обновляем список пунктов, если передан
    if lines is not None:
        set_lines(lines)

    # 5. Подсвечиваем активный элемент списка, если указан индекс
    if active_index is not None:
        set_active(active_index)


# Вспомогательнфая функция для обводки тектса

def draw_text_with_outline(font_id, text, x, y, color, outline_color=(0, 0, 0, 1), outline_width=1):
    # Обводка (рисуем текст вокруг основного положения); alpha 0 - без обводки, один вызов
    for dx in ((-outline_width, 0, outline_width) if outline_color[3] > 0.001 else ()):
        for dy in (-outline_width, 0, outline_width):
            if dx == 0 and dy == 0:
                continue
            blf.color(font_id, *outline_color)
            blf.position(font_id, x + dx, y + dy, 0)
            blf.draw(font_id, text)
    # Основной текст
    blf.color(font_id, *color)
    blf.position(font_id, x, y, 0)
    blf.draw(font_id, text)