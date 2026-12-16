import ctypes
from dataclasses import dataclass
import logging
import os
import re
from typing import Mapping, MutableMapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

INTENT_PERCEPTUAL = 0
FEAT_PARAMETRIC = 1
FEAT_SET_PRIMARIES = 2
PRIM_SRGB = 1
PRIM_BT2020 = 6
TF_GAMMA22 = 2
TF_EXT_LINEAR = 5
TF_SRGB = 9
TF_PQ = 11
TF_COMPOUND_POWER_2_4 = 14

@dataclass(frozen=True)
class CmCaps:
    intents: frozenset
    features: frozenset
    tfs: frozenset
    primaries: frozenset

# GDK_DEBUG parsing mirrors gdk_parse_debug_var() (gdk/gdk.c): tokens are split
# on any of ":;, \t", matched case-insensitively, and "all" *inverts* the set,
# so "all:color-mgmt" means every flag EXCEPT color-mgmt.
_GDK_DEBUG_SEPARATORS = re.compile(r"[:;, \t]")
_GDK_COLOR_MGMT = "color-mgmt"

COLOR_MGMT_OPT_IN_ENV = "CINEHDR_EXPERIMENTAL_COLOR_MGMT"
COLOR_MGMT_OPT_IN_FLAG = "--experimental-color-mgmt"
COLOR_MGMT_OPT_OUT_ENV = "CINEHDR_NO_COLOR_MGMT"

# apply_color_mgmt_opt_in() results
OPT_IN_NOT_REQUESTED = "not-requested"
OPT_IN_ALREADY_ENABLED = "already-enabled"
OPT_IN_APPLIED = "applied"
OPT_IN_TOO_LATE = "too-late"


def _gdk_debug_tokens(value: str) -> list:
    return [t for t in _GDK_DEBUG_SEPARATORS.split(value or "") if t]


def gdk_debug_enables_color_mgmt(value: str) -> bool:
    """True if GDK would enable color management for this GDK_DEBUG value."""
    tokens = {t.lower() for t in _gdk_debug_tokens(value)}
    return (_GDK_COLOR_MGMT in tokens) != ("all" in tokens)


def gdk_debug_excludes_color_mgmt(value: str) -> bool:
    """True if GDK_DEBUG explicitly subtracts color-mgmt using all:color-mgmt."""
    tokens = {t.lower() for t in _gdk_debug_tokens(value)}
    return "all" in tokens and _GDK_COLOR_MGMT in tokens


def gtk_cm_opted_in(env=os.environ) -> bool:
    # Only truthful if GDK_DEBUG has not been changed after Gtk.init():
    # GDK reads it exactly once (gdk_pre_parse). apply_color_mgmt_opt_in()
    # guarantees that for CineHDR's own opt-in.
    return gdk_debug_enables_color_mgmt(env.get("GDK_DEBUG", ""))


def with_color_mgmt(gdk_debug: str) -> str:
    """Return a GDK_DEBUG value that enables color-mgmt, keeping other flags."""
    if gdk_debug_enables_color_mgmt(gdk_debug):
        return gdk_debug
    tokens = _gdk_debug_tokens(gdk_debug)
    if any(t.lower() == "all" for t in tokens):
        # "all" already includes color-mgmt; listing it would subtract it.
        tokens = [t for t in tokens if t.lower() != _GDK_COLOR_MGMT]
    else:
        tokens.append(_GDK_COLOR_MGMT)
    return ":".join(tokens)


def color_mgmt_opt_in_requested(env: Mapping[str, str], argv: Sequence[str]) -> bool:
    return env.get(COLOR_MGMT_OPT_IN_ENV) == "1" or COLOR_MGMT_OPT_IN_FLAG in argv


def color_mgmt_opt_out_requested(env: Mapping[str, str]) -> bool:
    return env.get(COLOR_MGMT_OPT_OUT_ENV) == "1"


def apply_color_mgmt_opt_in(
    env: MutableMapping[str, str],
    argv: Sequence[str],
    gtk_initialized: bool,
    default_enabled: bool = False,
) -> str:
    """Translate CineHDR's opt-in into GDK_DEBUG=color-mgmt.

    Must run before Gtk is initialized. PyGObject calls Gtk.init_check() when
    gi.repository.Gtk is imported, and GDK reads GDK_DEBUG only then. If GTK
    is already initialized the environment is left untouched, so that
    gtk_cm_opted_in() keeps describing what GTK actually does instead of
    letting the HDR gate believe in color management GTK never enabled.

    When default_enabled is True (used in the installed Flatpak launcher),
    color-mgmt is enabled by default unless opt-out (CINEHDR_NO_COLOR_MGMT=1)
    is set or GDK_DEBUG explicitly disables it (e.g. all:color-mgmt).

    Must not import gi: launchers call it before any GTK import.
    """
    current = env.get("GDK_DEBUG", "")
    if gdk_debug_enables_color_mgmt(current):
        return OPT_IN_ALREADY_ENABLED

    if color_mgmt_opt_out_requested(env):
        return OPT_IN_NOT_REQUESTED

    explicit = color_mgmt_opt_in_requested(env, argv)
    if not explicit and not default_enabled:
        return OPT_IN_NOT_REQUESTED

    if not explicit and gdk_debug_excludes_color_mgmt(current):
        return OPT_IN_NOT_REQUESTED

    if gtk_initialized:
        return OPT_IN_TOO_LATE

    env["GDK_DEBUG"] = with_color_mgmt(current)
    return OPT_IN_APPLIED


def get_gtk_version() -> Optional[Tuple[int, int]]:
    """Read GTK major and minor version without importing or initializing Gtk."""
    try:
        lib = ctypes.CDLL("libgtk-4.so.1")
        return (int(lib.gtk_get_major_version()), int(lib.gtk_get_minor_version()))
    except (OSError, AttributeError) as exc:
        logger.warning("Failed to detect GTK version from libgtk-4.so.1: %s", exc)
        return None


def _read_sysfs_text(path: str) -> Optional[str]:
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return None


def _pci_slot_from_uevent(uevent_text: Optional[str]) -> Optional[str]:
    if not uevent_text:
        return None
    for line in uevent_text.splitlines():
        if line.startswith("PCI_SLOT_NAME="):
            slot = line.split("=", 1)[1].strip()
            return slot or None
    return None


def _count_connected_drm_outputs(drm_root: str, card_name: str) -> int:
    prefix = f"{card_name}-"
    connected = 0
    try:
        entries = sorted(os.listdir(drm_root))
    except OSError:
        return 0
    for entry in entries:
        if not entry.startswith(prefix):
            continue
        status = _read_sysfs_text(os.path.join(drm_root, entry, "status"))
        if status == "connected":
            connected += 1
    return connected


def apply_dri_prime_policy(
    env: MutableMapping[str, str], drm_root: str = "/sys/class/drm"
) -> Optional[str]:
    """Select the display-driving GPU in hybrid desktops when boot_vga is unattached.

    On hybrid desktops where a low-power iGPU holds ``boot_vga=1`` with zero
    connected outputs while a discrete GPU drives the monitor, Mesa EGL selects
    the ``boot_vga`` render node unless ``DRI_PRIME`` is set. Laptops whose
    internal panel is attached to ``boot_vga=1`` are left untouched so they do
    not incur unnecessary discrete GPU power draw.
    """
    if "DRI_PRIME" in env:
        return env["DRI_PRIME"]

    try:
        entries = sorted(os.listdir(drm_root))
    except OSError:
        return None

    cards = [
        entry
        for entry in entries
        if re.fullmatch(r"card[0-9]+", entry)
        and os.path.isdir(os.path.join(drm_root, entry))
    ]
    if len(cards) < 2:
        return None

    boot_vga_cards: list[int] = []
    connected_secondary_cards: list[tuple[int, str, str]] = []
    for card in cards:
        dev_dir = os.path.join(drm_root, card, "device")
        boot_vga = _read_sysfs_text(os.path.join(dev_dir, "boot_vga"))
        connected = _count_connected_drm_outputs(drm_root, card)
        if boot_vga == "1":
            boot_vga_cards.append(connected)
            continue
        slot = _pci_slot_from_uevent(_read_sysfs_text(os.path.join(dev_dir, "uevent")))
        if connected > 0 and slot:
            connected_secondary_cards.append((connected, card, slot))

    if not boot_vga_cards or any(connected > 0 for connected in boot_vga_cards):
        return None
    if not connected_secondary_cards:
        return None

    # Prefer the secondary GPU with the most connected outputs (tie-break by card name).
    _best_connected, _best_card, best_slot = sorted(
        connected_secondary_cards, key=lambda item: (-item[0], item[1])
    )[0]
    selector = f"pci-{best_slot.replace(':', '_').replace('.', '_')}"
    env["DRI_PRIME"] = selector
    return selector


def apply_gsk_renderer_policy(env: MutableMapping[str, str]) -> Optional[str]:
    """Configure modern OpenGL renderer if not explicitly overridden by user.

    Per GTK 4.18 NEWS (GTK 4.17.4 dropped the old GL renderer, leaving the
    unified NGL renderer as the modern GL backend; see also GTK 4.19.1 NEWS),
    in GTK >= 4.18 'gl' refers to the new NGL renderer supporting
    Gdk.ColorState and 16-bit float textures, whereas in GTK < 4.18 'ngl' is
    the modern renderer and 'gl' selects the legacy 8-bit renderer. GTK 4.16+
    on Wayland (and GTK 4.22+) defaults to 'vulkan', which cannot sample
    OpenGL textures from GLArea without cross-API synchronization penalties
    and 4K stutter. Setting GSK_RENDERER ensures GTK uses its OpenGL renderer
    sharing the GPU context with GLArea. If GTK version detection fails,
    GSK_RENDERER is left unset so GTK chooses its default.
    """
    if "GSK_RENDERER" in env:
        return env["GSK_RENDERER"]
    version = get_gtk_version()
    if version is None:
        return None
    if env.get("NIRI_SOCKET"):
        env["GSK_RENDERER"] = "gl"
        return "gl"
    renderer = "gl" if version >= (4, 18) else "ngl"
    env["GSK_RENDERER"] = renderer
    return renderer

# Keep the "GTK cannot create sRGB image description: missing TF srgb" prefix verbatim:
# tests, docs and the KDE fallback evidence match on it. The tail explains the cause.
REASON_MISSING_TF_SRGB = (
    "GTK cannot create sRGB image description: missing TF srgb "
    "(the compositor no longer advertises the deprecated sRGB transfer function; "
    "GTK needs a fix, see GNOME/gtk#7921)"
)


def gtk_color_managed(caps: Optional[CmCaps], env=os.environ) -> Tuple[bool, str]:
    """(bool, reason): whether GTK will manage colors."""
    if not gtk_cm_opted_in(env):
        return False, "GTK: color management disabled without GDK_DEBUG=color-mgmt"
    if caps is None:
        return False, "color management capabilities unavailable or unknown"
    if INTENT_PERCEPTUAL not in caps.intents:
        return False, "missing perceptual render intent"
    if FEAT_PARAMETRIC not in caps.features:
        return False, "GTK cannot create sRGB image description: missing parametric feature"
    if TF_SRGB not in caps.tfs:
        return False, REASON_MISSING_TF_SRGB
    if not (PRIM_SRGB in caps.primaries or FEAT_SET_PRIMARIES in caps.features):
        return False, "GTK cannot create sRGB image description: missing sRGB primaries"
    return True, "ok"

def gtk_can_tag_hdr(caps: Optional[CmCaps], tf: int = TF_PQ) -> bool:
    return caps is not None and (PRIM_BT2020 in caps.primaries or FEAT_SET_PRIMARIES in caps.features) and tf in caps.tfs
