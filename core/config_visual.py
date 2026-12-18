# Единый конфигурационный файл визуальных стилей и дефолтов
import mathutils

def hex_to_rgba(hex_str, default_alpha=1.0):
    """
    Конвертирует HEX-строку ("#RRGGBB" или "#RRGGBBAA") в кортеж float (0.0 - 1.0) для Blender API.
    """
    hex_str = hex_str.lstrip('#')
    
    # 6 символов: RRGGBB
    if len(hex_str) == 6:
        r, g, b = (int(hex_str[i:i+2], 16) / 255.0 for i in (0, 2, 4))
        return (r, g, b, default_alpha)
    
    # 8 символов: RRGGBBAA
    elif len(hex_str) == 8:
        r, g, b, a = (int(hex_str[i:i+2], 16) / 255.0 for i in (0, 2, 4, 6))
        return (r, g, b, a)
        
    return (1.0, 1.0, 1.0, default_alpha)

# ============================================================
# 2D SCREEN OVERLAY STYLES
# ============================================================
class OverlayConfig:
    # Шрифты и размеры (px): крупный заголовок, мелкая сетка клавиш, список посередине
    FONT_ID = 0
    FONT_SIZE_HEADER = 52
    FONT_SIZE_DESCRIPTION = 12
    FONT_SIZE_MAIN = 22
    # the parameter HUD of dnmt_draw (bevels) keeps its compact sizes: title, text, small
    PANEL_HUD_SIZES = (16, 14, 12)

    # Верстка
    LINE_HEIGHT = 20
    LINE_SPACING = 1.2            # line height = font size * this (compact HUD fonts stay readable)
    DESCRIPTION_OFFSET = 10
    MOUSE_OFFSET = mathutils.Vector((20.0, -20.0))

    # Цветовая палитра (R, G, B, A): почти монохром, зелёный только у активной строки
    COLOR_HEADER_HEX = "#F2F2F2"
    COLOR_DESCRIPTION_HEX = "#A6A6A6"
    COLOR_TEXT_HEX = "#CFCFCF"
    COLOR_ACTIVE_HEX = "#61F88E"
    COLOR_OUTLINE_HEX = "#222E25"
    COLOR_INFO_HEX = "#9BCEAA"
    COLOR_KEY_HEX = "#E8E8E8"     # shortcut keys in the hint grid

    COLOR_HEADER = hex_to_rgba(COLOR_HEADER_HEX)
    COLOR_DESCRIPTION = hex_to_rgba(COLOR_DESCRIPTION_HEX)
    COLOR_TEXT = hex_to_rgba(COLOR_TEXT_HEX)
    COLOR_ACTIVE = hex_to_rgba(COLOR_ACTIVE_HEX)
    COLOR_OUTLINE = hex_to_rgba(COLOR_OUTLINE_HEX, 0.0)   # alpha 0: no outline (one draw per text)
    COLOR_INFO = hex_to_rgba(COLOR_INFO_HEX)
    COLOR_KEY = hex_to_rgba(COLOR_KEY_HEX)
    COLOR_BACKGROUND = (0.0, 0.0, 0.0, 0.55)      # behind the HUD, at its left edge; alpha 0 = none
    BACKGROUND_FADE = 1.0                         # 0 = flat panel, 1 = fades out to the right edge
    BACKGROUND_PADDING = 12                       # = dnmt_draw.style.HUD_PADDING: one look for all HUDs
    BACKGROUND_CORNER = 0                         # flat panel only (the gradient is square)
    COLOR_ROW_ACTIVE = (1.0, 1.0, 1.0, 0.08)      # bar behind the active row, fades like the background
    COLOR_SEPARATOR = (1.0, 1.0, 1.0, 0.0)        # line between the hints and the list; alpha 0 = none

    OUTLINE_WIDTH = 1


# ============================================================
# 3D VIEWPORT DRAWING STYLES
# ============================================================
class Draw3DConfig:
    # Базовые параметры линий
    DEFAULT_LINE_WIDTH = 1.5
    ACTIVE_LINE_WIDTH = 4.0
    AXIS_LINE_WIDTH = 2.0

    AXIS_ACTIVE_LINE_LENGTH = 0.4
    AXIS_LINE_LENGTH = 0.3

    # Стандартные цвета осей (RGB + Alpha)
    COLOR_X_AXIS = (1.0, 0.2, 0.2, 1.0)
    COLOR_Y_AXIS = (0.2, 1.0, 0.2, 1.0)
    COLOR_Z_AXIS = (0.2, 0.4, 1.0, 1.0)

    # Состояния подсветок и направлений
    COLOR_DEFAULT_LINE = (1.0, 1.0, 1.0, 0.8)
    COLOR_ACTIVE_LINE = (0.3, 1.0, 0.3, 1.0)
    COLOR_INACTIVE_LINE = (0.5, 0.5, 0.5, 0.4)
    COLOR_HIGHLIGHT = (1.0, 0.8, 0.2, 1.0)

    # Вспомогательная палитра для кастомных векторов
    COLOR_RAYCAST = (1.0, 0.0, 0.5, 0.8)
    COLOR_NORMAL = (0.0, 0.8, 1.0, 0.9)


# Быстрые пресеты для подсистем (при необходимости)
AXIS_COLORS = {
    'X': Draw3DConfig.COLOR_X_AXIS,
    'Y': Draw3DConfig.COLOR_Y_AXIS,
    'Z': Draw3DConfig.COLOR_Z_AXIS,
}

