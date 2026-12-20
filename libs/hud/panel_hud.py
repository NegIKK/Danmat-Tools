"""The parameter HUD of a modal (``dnmt_draw.hud.Hud``) drawn in the DNMTools HUD look.

dnmt_draw keeps the data (title, tags, params, toggles, actions, footer) and stays a shared
copy; here it is laid out like the list HUD of Manage Utilities (``screen_overlay``): big
header, the tags under it, the shortcut grid, then the parameters as a list with a value
column and the active one highlighted.
"""

from . import screen_overlay

FOOTER_SPLIT = "  \u00b7  "


def _footer_pairs(footer):
    """'LMB / Enter confirm  ·  Shift fine' -> [('LMB / Enter', 'confirm'), ('Shift', 'fine')]"""
    pairs = []
    for part in (footer or "").split(FOOTER_SPLIT):
        part = part.strip()
        if not part:
            continue
        key, _sep, action = part.rpartition(" ")
        pairs.append((key, action) if key else (part, ""))
    return pairs


def content(hud):
    """(header, description, hints, lines, active index) of ``hud``; pure, testable."""
    from ..dnmt_draw import hud as dhud

    lines, hints, active = [], [], None
    for row in hud.rows:
        if row.kind == dhud.PARAM:
            if row.active:
                active = len(lines)
            value = row.typed + "_" if row.typed is not None else row.value
            lines.append((row.label, value))
            if row.key:
                hints.append((row.key, row.label.lower()))
    for row in hud.rows:
        if row.kind == dhud.TOGGLE:
            hints.append((row.key, f"{row.label.lower()}: {row.value}"))
        elif row.kind == dhud.ACTION:
            hints.append((row.key, row.label.lower()))
    hints += _footer_pairs(hud.footer)
    description = ["  \u00b7  ".join(hud.tags)] if hud.tags else []
    return hud.title, description, hints, lines, active


def show(hud):
    """Put ``hud`` into the screen overlay at its anchor (call every redraw, then ``draw``)."""
    header, description, hints, lines, active = content(hud)
    screen_overlay.clear()
    screen_overlay.show()
    screen_overlay.set_position(*hud.anchor)
    screen_overlay.set_header(header)
    screen_overlay.set_description(description)
    screen_overlay.set_hints(hints, columns=3)
    screen_overlay.set_lines(lines)
    screen_overlay.set_active(active)


def draw(hud):
    show(hud)
    screen_overlay.draw()
