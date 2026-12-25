"""Add-on settings that survive disabling the add-on.

Blender drops the preferences of an add-on when it is disabled. Every change is also written to
a JSON file in Blender's config folder (one second after the last change, and on disable); when the
add-on is enabled with fresh preferences the values come back from it. While Blender has its own
stored values they win, the file is only a backup. Only values that were set are stored, so
untouched ones follow new defaults.
"""

import json
import os

import bpy

FILE_NAME = "dnmtools_settings.json"
PATH_VARIABLE = "DNMTOOLS_SETTINGS"          # another file (tests)
MARKER = "settings_restored"                 # set in the preferences once they are not fresh
SKIP = {"bl_idname", "rna_type", "name", MARKER, "show_theme"}
SAVE_DELAY = 1.0

_loading = False


def path():
    """The settings file; None when it must not be touched (factory startup, background)."""
    override = os.environ.get(PATH_VARIABLE)
    if override:
        return override
    if bpy.app.background or getattr(bpy.app, "factory_startup", False):
        return None
    folder = bpy.utils.user_resource('CONFIG')
    return os.path.join(folder, FILE_NAME) if folder else None


def _names(prefs):
    return [p.identifier for p in prefs.bl_rna.properties if not p.is_readonly and p.identifier not in SKIP]


def collect(prefs):
    values = {}
    for name in _names(prefs):
        if prefs.is_property_set(name):
            value = getattr(prefs, name)
            values[name] = value if isinstance(value, (bool, int, float, str)) else list(value)
    return values


def save(prefs):
    """Write the settings; True when written."""
    target = path()
    if prefs is None or target is None:
        return False
    temporary = target + ".tmp"
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(temporary, "w", encoding="utf-8") as file:
            json.dump({"settings": collect(prefs)}, file, indent=1, ensure_ascii=False)
        os.replace(temporary, target)           # a crash while writing keeps the old file
    except OSError as error:
        print(f"DNMTools: settings not saved: {error}")
        return False
    return True


def restore(prefs):
    """Fresh preferences (just enabled) get the values of the file. True when something was read."""
    global _loading

    if prefs is None or prefs.is_property_set(MARKER):
        return False
    # preferences of an earlier add-on version have values but no marker: they win too
    fresh = not collect(prefs)
    setattr(prefs, MARKER, True)
    source = path()
    if not fresh or source is None or not os.path.isfile(source):
        return False
    try:
        with open(source, encoding="utf-8") as file:
            values = json.load(file)["settings"]
        items = list(values.items())
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"DNMTools: settings file not read: {error}")
        return False
    known = set(_names(prefs))
    _loading = True                             # the panels are not registered yet: no callbacks
    try:
        for name, value in items:
            if name not in known:
                continue
            try:
                setattr(prefs, name, value)
            except (TypeError, ValueError):     # an option this version does not have
                pass
    finally:
        _loading = False
    return True


def _save_later():
    from .preferences import get_prefs

    save(get_prefs())
    return None


def schedule_save():
    if path() is None:
        return
    if bpy.app.timers.is_registered(_save_later):
        bpy.app.timers.unregister(_save_later)
    bpy.app.timers.register(_save_later, first_interval=SAVE_DELAY)


def cancel_save():
    if bpy.app.timers.is_registered(_save_later):
        bpy.app.timers.unregister(_save_later)


def _wrapped(update):
    def changed(self, context):
        if _loading:
            return
        if update is not None:
            update(self, context)
        schedule_save()

    return changed


def watch(annotations):
    """Every property definition of the preferences also saves the file when it changes."""
    for name, prop in annotations.items():
        if name not in SKIP:
            prop.keywords["update"] = _wrapped(prop.keywords.get("update"))
