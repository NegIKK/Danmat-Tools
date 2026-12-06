#!/usr/bin/env python3
"""Build the HUD assets in assets/:

- modifier_icons.json + modifier_icons.bin: Blender's modifier icons (SVG from the Blender
  sources, GPL like the add-on) rasterised to SIZE px, RGBA rows top-down, zlib-compressed;
- dnmt_symbols.ttf: Symbols Nerd Font Mono (MIT) cut down to the glyphs of hud_glyphs.py;
- hud_*.ttf: compact text fonts for the HUD (SIL OFL, Google Fonts), variable ones pinned to
  Medium, cut down to Latin + Cyrillic + the HUD's punctuation (--text-fonts DIR, the
  google/fonts "ofl/<family>/" files flattened as "<family>__<file>").

    tools/build_hud_assets.py --blender <blender> [--svg-dir DIR] [--font FILE.ttf]

Needs ImageMagick (``magick``, with librsvg) and fontTools (PYTHONPATH is fine).
Without --svg-dir / --font the sources are downloaded into a temp folder.
"""

import argparse
import json
import pathlib
import runpy
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
import zlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
SIZE = 32
SVG_URL = "https://projects.blender.org/blender/blender/raw/branch/main/release/datafiles/icons_svg/{}.svg"
FONT_URL = "https://github.com/ryanoasis/nerd-fonts/releases/latest/download/NerdFontsSymbolsOnly.zip"
FONT_NAME = "SymbolsNerdFontMono-Regular.ttf"

LIST_ICONS = """
import bpy, json
items = bpy.types.Modifier.bl_rna.properties['type'].enum_items
print("ICONS" + json.dumps({i.identifier: i.icon for i in items}))
"""


def modifier_icons(blender):
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(LIST_ICONS)
    out = subprocess.run([blender, "-b", "--factory-startup", "--python", f.name],
                         capture_output=True, text=True, check=True).stdout
    line = next(l for l in out.splitlines() if l.startswith("ICONS"))
    return json.loads(line[5:])


def rasterise(svg):
    # render big, then shrink: smoother edges at icon size
    return subprocess.run(["magick", "-background", "none", "-density", "12", str(svg),
                           "-resize", f"{SIZE}x{SIZE}!", "-depth", "8", "RGBA:-"],
                          capture_output=True, check=True).stdout


def build_icons(blender, svg_dir, tmp):
    by_type = modifier_icons(blender)
    names = sorted(set(by_type.values()))
    pixels, index = bytearray(), {}
    for name in names:
        svg = (svg_dir or tmp) / (name.lower() + ".svg")
        if not svg.exists():
            try:
                urllib.request.urlretrieve(SVG_URL.format(name.lower()), svg)
            except Exception as exc:
                print("skip", name, exc)
                continue
        raw = rasterise(svg)
        if len(raw) != SIZE * SIZE * 4:
            print("skip", name, "bad size")
            continue
        index[name] = len(index)
        pixels += raw
    (ASSETS / "modifier_icons.bin").write_bytes(zlib.compress(bytes(pixels), 9))
    (ASSETS / "modifier_icons.json").write_text(json.dumps(
        {"size": SIZE, "icons": index, "types": by_type}, indent=1, sort_keys=True))
    print(f"icons: {len(index)} of {len(names)}")


def build_font(font, tmp):
    from fontTools import subset

    if font is None:
        archive = tmp / "symbols.zip"
        urllib.request.urlretrieve(FONT_URL, archive)
        with zipfile.ZipFile(archive) as z:
            z.extract(FONT_NAME, tmp)
            (ASSETS / "LICENSE-nerd-fonts.txt").write_bytes(z.read("LICENSE"))
        font = tmp / FONT_NAME
    glyphs = runpy.run_path(str(ROOT / "libs" / "hud" / "hud_glyphs.py"))
    options = subset.Options()
    options.layout_features = []
    options.name_IDs = ["*"]
    subsetter = subset.Subsetter(options)
    face = subset.load_font(str(font), options)
    subsetter.populate(unicodes=glyphs["all_code_points"]())
    subsetter.subset(face)
    subset.save_font(face, str(ASSETS / "dnmt_symbols.ttf"), options)
    print("font:", (ASSETS / "dnmt_symbols.ttf").stat().st_size, "bytes")


# id -> (google/fonts family folder, file name, output)
TEXT_FONTS = {
    'INTER_TIGHT': ("intertight", "InterTight[wght].ttf", "hud_inter_tight.ttf"),
    'ROBOTO_CONDENSED': ("robotocondensed", "RobotoCondensed[wght].ttf", "hud_roboto_condensed.ttf"),
    'PLEX_CONDENSED': ("ibmplexsanscondensed", "IBMPlexSansCondensed-Medium.ttf", "hud_plex_condensed.ttf"),
    'BARLOW_SEMI': ("barlowsemicondensed", "BarlowSemiCondensed-Medium.ttf", "hud_barlow_semi.ttf"),
    'JETBRAINS_MONO': ("jetbrainsmono", "JetBrainsMono[wght].ttf", "hud_jetbrains_mono.ttf"),
}
TEXT_RANGES = [(0x20, 0x7E), (0xA0, 0xFF), (0x400, 0x45F), (0x2010, 0x2044), (0x2190, 0x21FF), (0x25A0, 0x25FF)]


def build_text_fonts(directory):
    from fontTools import subset
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer

    unicodes = [cp for lo, hi in TEXT_RANGES for cp in range(lo, hi + 1)]
    licences = []
    for key, (family, name, out) in TEXT_FONTS.items():
        source = directory / f"{family}__{name}"
        if not source.exists():
            print("skip", key)
            continue
        font = TTFont(str(source))
        options = subset.Options()
        options.name_IDs = ["*"]
        options.layout_features = ["kern"]
        subsetter = subset.Subsetter(options)
        subsetter.populate(unicodes=unicodes)
        subsetter.subset(font)                  # cut first: pinning the weight is slow on big fonts
        if "fvar" in font:
            font = instancer.instantiateVariableFont(font, {"wght": 500})
        font.save(str(ASSETS / out))
        licence = directory / f"{family}__OFL.txt"
        if licence.exists():
            licences.append(f"==== {out} ({family}) ====\n" + licence.read_text())
        print("text font:", out, (ASSETS / out).stat().st_size, "bytes")
    if licences:
        (ASSETS / "LICENSE-hud-fonts-OFL.txt").write_text("\n".join(licences))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--blender", required=True)
    parser.add_argument("--svg-dir", type=pathlib.Path)
    parser.add_argument("--font", type=pathlib.Path)
    parser.add_argument("--text-fonts", type=pathlib.Path)
    parser.add_argument("--only", choices=("icons", "font", "text"))
    args = parser.parse_args()
    ASSETS.mkdir(exist_ok=True)
    tmp = pathlib.Path(tempfile.mkdtemp())
    if args.only in (None, "icons"):
        build_icons(args.blender, args.svg_dir, tmp)
    if args.only in (None, "font"):
        build_font(args.font, tmp)
    if args.only in (None, "text") and args.text_fonts:
        build_text_fonts(args.text_fonts)


if __name__ == "__main__":
    sys.exit(main())
