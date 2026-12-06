"""Shared look of DNMT overlays: sizes in pixels (before UI scale) and colours."""

import bpy

# Axis gizmo -------------------------------------------------------------------
AXIS_PIXELS = 70.0          # length of a half axis seen side-on
AXIS_ACTIVE_SCALE = 1.18    # the picked half axis is a bit longer
AXIS_WIDTH = 2.0
AXIS_ACTIVE_WIDTH = 4.0
AXIS_NEGATIVE_ALPHA = 0.35
AXIS_MIN_SCREEN = 0.18      # axes shorter than this share of AXIS_PIXELS (pointing
                            # at the viewer) cannot be picked
FLICK_RADIUS = 90.0         # leaving this circle applies the action
FLICK_DEADZONE = 6.0        # mouse moves shorter than this keep the last pick
FLICK_RING_WIDTH = 1.5
COLOR_FLICK_RING = (1.0, 1.0, 1.0, 0.22)
COLOR_FLICK_VECTOR = (1.0, 1.0, 1.0, 0.35)
COLOR_CENTRE = (1.0, 1.0, 1.0, 0.9)

# {"X": rgba, ...} set by an add-on's theme settings; None = Blender theme colours
AXIS_COLOR_OVERRIDE = None
COLOR_FRAME_TEXT_OVERRIDE = None

_AXIS_FALLBACK = {
    "X": (1.0, 0.21, 0.32, 1.0),
    "Y": (0.54, 0.86, 0.0, 1.0),
    "Z": (0.17, 0.56, 1.0, 1.0),
}

# Viewport frame (focus / isolation) ------------------------------------------------
FRAME_WIDTH = 2.0
COLOR_FRAME = (1.0, 1.0, 1.0, 0.25)
COLOR_FRAME_TEXT = (1.0, 1.0, 1.0, 0.8)

# Mesh previews (POST_VIEW) ------------------------------------------------------
COLOR_PREVIEW_WIRE = (0.38, 0.97, 0.56, 0.9)
COLOR_PREVIEW_FACE = (0.38, 0.97, 0.56, 0.12)
PREVIEW_OCCLUDED_ALPHA = 0.3   # wire behind other geometry is drawn this much dimmer
PREVIEW_WIDTH = 1.5
PREVIEW_POINT_SIZE = 5.0      # lattice points
PATTERN_SPACING = 8.0        # px between hatch lines / dots of a patterned fill
PREVIEW_EDGE_LIMIT = 200000    # above this the preview falls back to the bounding box

# Parameter HUD of modal operators (hud.py) ----------------------------------------
# Sizes are pixels before UI scale; an add-on may overwrite the colours from prefs.
HUD_FONT_ID = 0               # blf font of the HUD text (0 = Blender's)
HUD_PADDING = 10.0
HUD_ROW_HEIGHT = 20.0
HUD_SEPARATOR_HEIGHT = 8.0
HUD_COLUMN_GAP = 14.0
HUD_CORNER = 6.0
HUD_SWATCH = 10.0
HUD_TITLE_SIZE = 13.0
HUD_TEXT_SIZE = 12.0
HUD_SMALL_SIZE = 10.0
COLOR_HUD_BACKGROUND = (0.08, 0.08, 0.09, 0.82)
COLOR_HUD_ROW_ACTIVE = (1.0, 1.0, 1.0, 0.07)
COLOR_HUD_SEPARATOR = (1.0, 1.0, 1.0, 0.08)
COLOR_HUD_TITLE = (1.0, 1.0, 1.0, 0.95)
COLOR_HUD_TAG = (1.0, 0.78, 0.35, 0.9)
COLOR_HUD_TEXT = (0.85, 0.85, 0.87, 0.9)
COLOR_HUD_VALUE = (0.85, 0.85, 0.87, 0.75)
COLOR_HUD_DIM = (0.85, 0.85, 0.87, 0.4)
COLOR_HUD_KEY = (0.85, 0.85, 0.87, 0.45)
COLOR_HUD_ACTIVE = (0.45, 0.82, 1.0, 1.0)
COLOR_HUD_TYPED = (1.0, 0.78, 0.35, 1.0)
COLOR_HUD_ON = (0.55, 0.9, 0.5, 0.95)


def axis_color(name):
    """Axis colour: add-on override, else the user's Blender theme, else defaults."""
    if AXIS_COLOR_OVERRIDE and name.upper() in AXIS_COLOR_OVERRIDE:
        return tuple(AXIS_COLOR_OVERRIDE[name.upper()])
    try:
        ui = bpy.context.preferences.themes[0].user_interface
        color = getattr(ui, "axis_" + name.lower())
        return (color[0], color[1], color[2], 1.0)
    except Exception:
        return _AXIS_FALLBACK.get(name.upper(), (1.0, 1.0, 1.0, 1.0))


def ui_scale():
    """Interface scale; 1.0 when unknown (background Blender reports 0)."""
    try:
        scale = float(bpy.context.preferences.system.ui_scale)
    except Exception:
        return 1.0
    return scale if scale > 0.0 else 1.0
