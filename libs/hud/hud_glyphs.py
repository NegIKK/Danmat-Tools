"""Glyph sets of the HUD (Nerd Fonts Symbols, bundled subset in assets/).

Each set maps a role to a code point. Prefs choose the set (``hud_glyph_set``) for testing.
``tools/build_hud_assets.py`` subsets the font to the code points listed here, so a new
glyph needs a rebuild of the assets.
"""

ROLES = ("children", "open", "hidden", "proxy", "print", "warning", "keep")

GLYPH_SETS = {
    # id: (label, {role: code point})
    'CODICONS': ("Codicons", {
        "children": 0xEAB6, "open": 0xEAB4, "hidden": 0xEAE7, "proxy": 0xEB15, "print": 0xEBD2, "warning": 0xEA6C}),
    'MATERIAL': ("Material Design", {
        "children": 0xF0142, "open": 0xF0140, "hidden": 0xF0209, "proxy": 0xF0339, "print": 0xF0E5B, "warning": 0xF0026}),
    'FONTAWESOME': ("Font Awesome", {
        "children": 0xF0DA, "open": 0xF0D7, "hidden": 0xF070, "proxy": 0xF0C1, "print": 0xF02F, "warning": 0xF071}),
    'OCTICONS': ("Octicons", {
        "children": 0xF44A, "open": 0xF44B, "hidden": 0xF4C5, "proxy": 0xF44C, "print": 0xF51E, "warning": 0xF421}),
}

# Plain characters of Blender's own font, used when the symbol font is missing.
FALLBACK = {"children": "▸", "open": "▾", "hidden": "-", "proxy": "~", "print": "+", "warning": "!",
            "keep": "\u25cf"}       # keep: no symbol-font glyph yet (needs tools/build_hud_assets.py)


def all_code_points():
    return sorted({cp for _label, table in GLYPH_SETS.values() for cp in table.values()})


def enum_items():
    return [(key, label, f"{label} glyphs from Nerd Fonts") for key, (label, _t) in GLYPH_SETS.items()]


def glyph(set_id, role):
    """(text, from_symbol_font)"""
    table = GLYPH_SETS.get(set_id, GLYPH_SETS['MATERIAL'])[1]
    cp = table.get(role)
    return (chr(cp), True) if cp is not None else (FALLBACK.get(role, "?"), False)
