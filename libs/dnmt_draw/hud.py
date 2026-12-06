"""Parameter HUD for modal operators (POST_PIXEL).

A small panel next to the cursor: a title with an accent swatch, rows of
parameters (key, label, value), toggles, actions and a footer hint line.
The active row is highlighted, a value being typed is shown in its own colour.
Idea taken from the ND add-on overlay, the look is ours. Colours come from
``style`` (COLOR_HUD_*) so an add-on can override them from its preferences.

Usage from a modal operator::

    hud = Hud("Bevel", accent=(1, .5, .2, 1))
    hud.anchor = (event.mouse_region_x, event.mouse_region_y)
    # every redraw
    hud.clear()
    hud.param("Width", "2 mm", key="Move", active=True, typed="2.5")
    hud.toggle("Harden normals", True, key="H")
    hud.action("Delete", key="X")
    hud.footer = "LMB confirm  ·  RMB cancel"
    hud.draw(context)          # inside a POST_PIXEL handler

Original in DaSerbia/dimensions/dnmt_draw; other add-ons get a copy by sync.
"""

from . import prims, style

PARAM = "param"
TOGGLE = "toggle"
ACTION = "action"
SEPARATOR = "sep"


class Row:
    __slots__ = ("kind", "label", "value", "key", "active", "typed", "enabled")

    def __init__(self, kind, label="", value="", key="", active=False, typed=None, enabled=True):
        self.kind = kind
        self.label = label
        self.value = value
        self.key = key
        self.active = active
        self.typed = typed
        self.enabled = enabled


class Hud:
    def __init__(self, title, accent=None):
        self.title = title
        self.accent = accent
        self.tags = []
        self.rows = []
        self.footer = ""
        self.anchor = (0.0, 0.0)          # region pixels, usually the start mouse position
        self.offset = (24.0, -18.0)       # from the anchor to the top-left corner

    # building ------------------------------------------------------------------
    def clear(self):
        self.rows = []
        self.tags = []

    def param(self, label, value, key="", active=False, typed=None):
        """A value row. ``typed`` (str or None) is the text being typed for it."""
        self.rows.append(Row(PARAM, label, value, key, active, typed))

    def toggle(self, label, state, key="", enabled=True):
        self.rows.append(Row(TOGGLE, label, "on" if state else "off", key, bool(state), None, enabled))

    def choice(self, label, value, key=""):
        """A value cycled by a key (no highlight)."""
        self.rows.append(Row(TOGGLE, label, value, key, False))

    def action(self, label, key=""):
        self.rows.append(Row(ACTION, label, "", key))

    def separator(self):
        self.rows.append(Row(SEPARATOR))

    # layout ---------------------------------------------------------------------
    def layout(self, measure, scale=1.0, region_size=None):
        """Place everything. ``measure(text, size) -> (w, h)``.

        Returns a dict with the box (x, y, w, h; y is the top edge) and a list of
        drawn items (kind, text, x, y, size, colour). Pure: no GPU, testable.
        """
        s = scale
        pad = style.HUD_PADDING * s
        row_h = style.HUD_ROW_HEIGHT * s
        sep_h = style.HUD_SEPARATOR_HEIGHT * s
        title_size = style.HUD_TITLE_SIZE
        text_size = style.HUD_TEXT_SIZE
        small_size = style.HUD_SMALL_SIZE
        gap = style.HUD_COLUMN_GAP * s
        swatch = style.HUD_SWATCH * s

        key_w = 0.0
        label_w = 0.0
        value_w = 0.0
        for row in self.rows:
            if row.kind == SEPARATOR:
                continue
            if row.key:
                key_w = max(key_w, measure(row.key, small_size)[0])
            label_w = max(label_w, measure(row.label, text_size)[0])
            value_text = _value_text(row)
            if value_text:
                value_w = max(value_w, measure(value_text, text_size)[0])

        title_w = measure(self.title, title_size)[0] + (swatch + gap * 0.6 if self.accent else 0.0)
        tags_text = "  ".join(self.tags)
        tags_w = measure(tags_text, small_size)[0] if tags_text else 0.0
        footer_w = measure(self.footer, small_size)[0] if self.footer else 0.0

        table_w = (key_w + gap if key_w else 0.0) + label_w + (gap + value_w if value_w else 0.0)
        inner_w = max(table_w, title_w + (gap + tags_w if tags_w else 0.0), footer_w)
        width = inner_w + pad * 2.0

        height = pad + row_h * 1.15
        for row in self.rows:
            height += sep_h if row.kind == SEPARATOR else row_h
        if self.footer:
            height += row_h * 0.9
        height += pad * 0.6

        x = self.anchor[0] + self.offset[0] * s
        top = self.anchor[1] + self.offset[1] * s
        if region_size is not None:
            rw, rh = region_size
            x = max(4.0, min(x, rw - width - 4.0))
            top = min(rh - 4.0, max(top, height + 4.0))

        items = []
        cursor = top - pad
        baseline = cursor - row_h * 0.75
        tx = x + pad
        if self.accent:
            items.append(("swatch", "", tx, baseline + swatch * 0.1, swatch, tuple(self.accent)))
            tx += swatch + gap * 0.6
        items.append(("text", self.title, tx, baseline, title_size, style.COLOR_HUD_TITLE))
        if tags_text:
            items.append(("text", tags_text, x + width - pad - tags_w, baseline, small_size, style.COLOR_HUD_TAG))
        cursor -= row_h * 1.15

        label_x = x + pad + (key_w + gap if key_w else 0.0)
        value_right = x + width - pad
        for row in self.rows:
            if row.kind == SEPARATOR:
                items.append(("line", "", x + pad, cursor - sep_h * 0.5, inner_w, style.COLOR_HUD_SEPARATOR))
                cursor -= sep_h
                continue
            baseline = cursor - row_h * 0.7
            if row.kind == PARAM and row.active:
                items.append(("bar", "", x + pad * 0.4, cursor, width - pad * 0.8, style.COLOR_HUD_ROW_ACTIVE, row_h))
            dim = not row.enabled
            if row.key:
                items.append(("text", row.key, x + pad, baseline, small_size, style.COLOR_HUD_KEY))
            label_color = style.COLOR_HUD_DIM if dim else (style.COLOR_HUD_TEXT if row.kind != ACTION else style.COLOR_HUD_DIM)
            if row.kind == PARAM and row.active:
                label_color = style.COLOR_HUD_ACTIVE
            items.append(("text", row.label, label_x, baseline, text_size, label_color))
            value_text = _value_text(row)
            if value_text:
                if row.typed is not None:
                    color = style.COLOR_HUD_TYPED
                elif row.kind == TOGGLE:
                    color = style.COLOR_HUD_ON if row.active else style.COLOR_HUD_DIM
                elif row.active:
                    color = style.COLOR_HUD_ACTIVE
                else:
                    color = style.COLOR_HUD_VALUE
                w = measure(value_text, text_size)[0]
                items.append(("text", value_text, value_right - w, baseline, text_size, color))
            cursor -= row_h

        if self.footer:
            items.append(("text", self.footer, x + pad, cursor - row_h * 0.6, small_size, style.COLOR_HUD_KEY))
        return {"box": (x, top, width, height), "items": items}

    # drawing --------------------------------------------------------------------
    def draw(self, context):
        try:
            import blf
            import bpy

            if bpy.app.background:
                return
        except Exception:
            return
        scale = style.ui_scale()
        font = style.HUD_FONT_ID      # an add-on may load its own font (blf id)

        def measure(text, size):
            if not text:
                return (0.0, 0.0)
            try:
                blf.size(font, size * scale)
                return blf.dimensions(font, text)
            except Exception:
                return (len(text) * size * 0.6 * scale, size * scale)

        region = getattr(context, "region", None)
        size = (region.width, region.height) if region is not None else None
        placed = self.layout(measure, scale, size)
        x, top, width, height = placed["box"]

        batches = prims.Batches()
        radius = style.HUD_CORNER * scale
        batches.add(style.COLOR_HUD_BACKGROUND, prims.round_rect((x + width * 0.5, top - height * 0.5), width, height, radius))
        for item in placed["items"]:
            kind = item[0]
            if kind == "bar":
                _, _, bx, btop, bw, color, bh = item
                batches.add(color, prims.round_rect((bx + bw * 0.5, btop - bh * 0.5), bw, bh * 0.92, radius * 0.6))
            elif kind == "line":
                _, _, lx, ly, lw, color = item
                from mathutils import Vector

                batches.line(color, Vector((lx, ly)), Vector((lx + lw, ly)), 1.0)
            elif kind == "swatch":
                _, _, sx, sy, ss, color = item
                batches.add(color, prims.round_rect((sx + ss * 0.5, sy + ss * 0.4), ss, ss, ss * 0.3))
        batches.draw()

        for item in placed["items"]:
            if item[0] != "text":
                continue
            _, text, tx, ty, tsize, color = item
            try:
                blf.size(font, tsize * scale)
                blf.color(font, *color)
                blf.position(font, tx, ty, 0)
                blf.draw(font, text)
            except Exception:
                pass


def _value_text(row):
    if row.kind == PARAM and row.typed is not None:
        return row.typed + "_"
    return row.value
