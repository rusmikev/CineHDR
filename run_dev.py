#!/usr/bin/env python3
import os
import sys
import subprocess
import gi

import logging

_log_file = os.environ.get("CINEHDR_LOG_FILE")
if _log_file:
    # Write to file when the test runner requests it.
    # --filesystem=host gives Flatpak write access to /tmp.
    # This bypasses Flatpak fd-forwarding so the runner always gets the logs.
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(_log_file, mode="w", encoding="utf-8"),
            logging.StreamHandler(),
        ],
        force=True,
    )
else:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

# Insert the script directory at the beginning of the python path
root_dir = os.path.abspath(os.path.dirname(__file__))
sys.path.insert(0, root_dir)

# Must precede every Gtk/Adw/Gdk import: PyGObject initializes GTK on import
# and GDK reads GDK_DEBUG/DRI_PRIME during setup (see src/gtk_cm_policy.py).
from src.gtk_cm_policy import (
    apply_color_mgmt_opt_in,
    apply_dri_prime_policy,
    apply_gsk_renderer_policy,
)

apply_color_mgmt_opt_in(
    os.environ, sys.argv, gtk_initialized="gi.repository.Gtk" in sys.modules
)
apply_dri_prime_policy(os.environ)
apply_gsk_renderer_policy(os.environ)

# Keep the development build current before loading its resources. Meson is
# incremental, so this is cheap when nothing changed and prevents a running
# test build from silently using stale Blueprint-generated UI files.
build_dir = os.path.join(root_dir, "build")
gresource_path = os.path.join(build_dir, "src", "cinehdr.gresource")
data_dir = os.path.join(root_dir, "data")
schema_build_dir = os.path.join(build_dir, "data")

import shutil

if shutil.which("meson"):
    try:
        if not os.path.exists(os.path.join(build_dir, "build.ninja")):
            subprocess.run(["meson", "setup", "build"], cwd=root_dir, check=True)
        subprocess.run(["meson", "compile", "-C", "build"], cwd=root_dir, check=True)
    except Exception:
        pass
else:
    # Fallback when meson is not available in Flatpak runtime
    os.makedirs(os.path.join(build_dir, "src"), exist_ok=True)
    for blp in ["src/hdr_diagnostics.blp", "src/hdr_menu.blp", "src/history.blp", "src/options.blp", "src/playlist.blp", "src/preferences.blp", "src/shortcuts-dialog.blp", "src/window.blp"]:
        blp_path = os.path.join(root_dir, blp)
        if os.path.exists(blp_path):
            ui_out = os.path.join(build_dir, "src", os.path.basename(blp).replace(".blp", ".ui"))
            try:
                subprocess.run(["blueprint-compiler", "compile", blp_path, "--output", ui_out], check=False)
            except Exception:
                pass
    if os.path.exists(os.path.join(root_dir, "src", "cinehdr.gresource.xml")):
        try:
            subprocess.run(["glib-compile-resources", "src/cinehdr.gresource.xml", "--sourcedir=build/src", "--sourcedir=src", f"--target={gresource_path}"], cwd=root_dir, check=False)
        except Exception:
            pass

# Compile the development GSettings schema into the build tree.  Pointing
# GSETTINGS_SCHEMA_DIR at the source XML is not enough: Gio only reads the
# compiled gschemas.compiled file.
os.makedirs(schema_build_dir, exist_ok=True)
try:
    subprocess.run(
        ["glib-compile-schemas", "--targetdir", schema_build_dir, data_dir],
        cwd=root_dir,
        check=True,
    )
except Exception:
    pass

# Point GSettings and XDG_DATA_DIRS to local project data.
os.environ['GSETTINGS_SCHEMA_DIR'] = schema_build_dir
xdg_data = os.environ.get('XDG_DATA_DIRS', '/usr/local/share:/usr/share')
os.environ['XDG_DATA_DIRS'] = f"{data_dir}:{xdg_data}"

# Set up local translations
locale_dir = os.path.join(build_dir, "po")
try:
    import locale
    import gettext
    locale.setlocale(locale.LC_ALL, '')
    locale.bindtextdomain('cine', locale_dir)
    locale.textdomain('cine')
    gettext.bindtextdomain('cine', locale_dir)
    gettext.textdomain('cine')
except Exception as e:
    print(f"Cannot set locale/translations: {e}")

gi.require_version('Gio', '2.0')
gi.require_version('GLib', '2.0')
from gi.repository import Gio, GLib

try:
    resource = Gio.Resource.load(gresource_path)
    resource._register()
except Exception as e:
    print(f"Failed to load gresource: {e}")
    sys.exit(1)

from gettext import gettext as _
GLib.set_prgname('cinehdr')
GLib.set_application_name(_('CineHDR'))

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Gdk
from src import main

app = main.CineApplication()
def _on_startup(application):
    display = Gdk.Display.get_default()
    if display:
        icon_theme = Gtk.IconTheme.get_for_display(display)
        icons_path = os.path.join(root_dir, "data", "icons")
        if os.path.exists(icons_path):
            icon_theme.add_search_path(icons_path)
app.connect('startup', _on_startup)
sys.exit(app.run(sys.argv))
