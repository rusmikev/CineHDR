# video_widget_lifecycle.py
#
# Copyright 2026 rusmikev / Diego Povliuk
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Display, monitor, realize, and context-restore helpers for MpvVideoWidget."""

import logging
import os
from typing import Any, Callable, Mapping, Optional

from . import gl_bindings
from .gl_bindings import (
    DRM_FORMAT_ABGR8888,
    DRM_FORMAT_ABGR16161616F,
    DRM_FORMAT_MOD_INVALID,
    DRM_FORMAT_MOD_LINEAR,
    GL_RENDERER,
    GL_SHADING_LANGUAGE_VERSION,
    GL_VENDOR,
    GL_VERSION,
)
from .gl_renderer import GbmDmabufAllocator

logger = logging.getLogger(__name__)


def is_cross_gpu_dri_prime(env: Optional[Mapping[str, str]] = None) -> bool:
    """Return True when DRI_PRIME selects a secondary GPU render node."""
    mapping = os.environ if env is None else env
    dri_prime = mapping.get("DRI_PRIME", "").strip()
    return bool(dri_prime and dri_prime != "0")


def collect_dmabuf_modifiers(
    display: Any, *, cross_gpu: bool
) -> dict[int, tuple[int, ...]]:
    """Select explicit DMA-BUF modifiers supported by display and GPU topology."""
    if cross_gpu:
        return {
            DRM_FORMAT_ABGR8888: (DRM_FORMAT_MOD_LINEAR,),
            DRM_FORMAT_ABGR16161616F: (DRM_FORMAT_MOD_LINEAR,),
        }

    modifiers: dict[int, list[int]] = {
        DRM_FORMAT_ABGR8888: [],
        DRM_FORMAT_ABGR16161616F: [],
    }
    try:
        formats = display.get_dmabuf_formats() if display and hasattr(display, "get_dmabuf_formats") else None
        if formats is not None:
            for idx in range(formats.get_n_formats()):
                fourcc, mod = formats.get_format(idx)
                if fourcc in modifiers and mod != DRM_FORMAT_MOD_INVALID and mod not in modifiers[fourcc]:
                    modifiers[fourcc].append(int(mod))
    except Exception as exc:
        logger.debug("Could not inspect Gdk.Display DMA-BUF formats: %s", exc)

    for fourcc, mods in modifiers.items():
        if DRM_FORMAT_MOD_LINEAR not in mods:
            mods.append(DRM_FORMAT_MOD_LINEAR)
    return {fourcc: tuple(mods) for fourcc, mods in modifiers.items()}


def init_dmabuf_allocator(widget: Any, *, env: Optional[Mapping[str, str]] = None) -> bool:
    """Initialize explicit-modifier GBM DMA-BUF allocator once per realization."""
    widget._cross_gpu_active = is_cross_gpu_dri_prime(env)
    pool = getattr(widget, "fbo_pool", None)
    if pool is None:
        return False
    existing = getattr(pool, "dmabuf_allocator", None)
    if existing is not None:
        existing.close()
        pool.dmabuf_allocator = None

    try:
        from gi.repository import Gdk
    except ImportError:
        return False

    if not hasattr(Gdk, "DmabufTextureBuilder") or not gl_bindings.dmabuf_export_available():
        return False

    egl_display = (
        gl_bindings.eglGetCurrentDisplay() if gl_bindings.eglGetCurrentDisplay else None
    )
    render_node = gl_bindings.query_current_egl_render_node()
    if not egl_display or not render_node:
        return False

    display = widget.get_display() if hasattr(widget, "get_display") else None
    modifiers = collect_dmabuf_modifiers(display, cross_gpu=widget._cross_gpu_active)
    allocator = GbmDmabufAllocator.open(render_node, egl_display, modifiers)
    if allocator is None:
        return False

    pool.dmabuf_allocator = allocator
    logger.info(
        "Initialized explicit-modifier GBM DMA-BUF allocator on %s (cross_gpu=%s)",
        render_node,
        widget._cross_gpu_active,
    )
    return True


def _is_offload_enabled(offload: Any) -> bool:
    if offload is None or not hasattr(offload, "get_enabled"):
        return False
    state = offload.get_enabled()
    try:
        from gi.repository import Gtk

        if hasattr(Gtk, "GraphicsOffloadEnabled"):
            return state == Gtk.GraphicsOffloadEnabled.ENABLED
    except ImportError:
        pass
    return str(state).endswith("ENABLED")


def disable_graphics_offload_fail_closed(widget: Any, reason: str) -> None:
    """Disable GraphicsOffload when cross-GPU explicit DMA-BUF export is unavailable."""
    widget._prefer_dmabuf = False
    window = getattr(widget, "_window", None)
    offload = getattr(window, "offload", None) if window else None
    if offload is None or not hasattr(offload, "set_enabled"):
        return
    try:
        from gi.repository import Gtk

        disabled_val = getattr(
            getattr(Gtk, "GraphicsOffloadEnabled", None), "DISABLED", 1
        )
    except ImportError:
        disabled_val = 1
    if _is_offload_enabled(offload):
        logger.warning("%s", reason)
        offload.set_enabled(disabled_val)


def sync_graphics_offload_policy(
    widget: Any, *, env: Optional[Mapping[str, str]] = None
) -> bool:
    """Align DMA-BUF FBO preference with Gtk.GraphicsOffload and cross-GPU safety."""
    if env is not None:
        widget._cross_gpu_active = is_cross_gpu_dri_prime(env)
    cross_gpu = bool(getattr(widget, "_cross_gpu_active", False))
    window = getattr(widget, "_window", None)
    offload = getattr(window, "offload", None) if window else None
    offload_enabled = _is_offload_enabled(offload)
    allocator = getattr(getattr(widget, "fbo_pool", None), "dmabuf_allocator", None)

    if offload_enabled and allocator is not None:
        widget._prefer_dmabuf = True
        return True

    widget._prefer_dmabuf = False
    if offload_enabled and cross_gpu and allocator is None and getattr(widget, "mpv_ctx", None) is not None:
        disable_graphics_offload_fail_closed(
            widget,
            "Disabling Graphics Offload because explicit-modifier DMA-BUF export "
            "is unavailable under cross-GPU DRI_PRIME",
        )
    return False


def _on_offload_enabled_changed(widget: Any) -> None:
    prev = bool(getattr(widget, "_prefer_dmabuf", False))
    curr = sync_graphics_offload_policy(widget)
    if curr != prev and getattr(widget, "mpv_ctx", None) is not None:
        widget._schedule_render(force_redraw=True)


def connect_offload_signal(widget: Any) -> None:
    """Watch window.offload::enabled changes while integrated with a window."""
    disconnect_offload_signal(widget)
    window = getattr(widget, "_window", None)
    offload = getattr(window, "offload", None) if window else None
    if offload is None or not hasattr(offload, "connect"):
        return
    try:
        widget._offload_signal_id = offload.connect(
            "notify::enabled", lambda *_args: _on_offload_enabled_changed(widget)
        )
        widget._connected_offload = offload
    except Exception:
        widget._offload_signal_id = None
        widget._connected_offload = None


def disconnect_offload_signal(widget: Any) -> None:
    """Disconnect window.offload::enabled handler if connected."""
    offload = getattr(widget, "_connected_offload", None)
    sig_id = getattr(widget, "_offload_signal_id", None)
    if offload is not None and sig_id:
        try:
            offload.disconnect(sig_id)
        except Exception:
            pass
    widget._connected_offload = None
    widget._offload_signal_id = None


def update_cached_hdr_support(widget: Any, check_hdr_support_fn: Callable[..., bool]) -> None:
    """Refresh the widget's cached HDR support state without blocking probes."""
    from .hdr_detection import invalidate_hdr_support_cache

    invalidate_hdr_support_cache(invalidate_compositor=False)
    old_support = getattr(widget, "_cached_hdr_support", None)
    widget._cached_hdr_support = check_hdr_support_fn(allow_probe=False)
    widget._cached_hdr_support_valid = True
    widget._push_output_hint()
    widget._update_cached_scale_and_limits()
    if hasattr(widget, "hdr_controller"):
        widget.hdr_controller.request_monitor_probe()
        if old_support is not None and old_support != widget._cached_hdr_support:
            widget.hdr_controller.apply_hdr_settings()
            widget.queue_draw()


def update_cached_scale_and_limits(widget: Any) -> None:
    """Cache current monitor scale factor and physical pixel bounds."""
    scale = (
        float(widget.props.scale_factor)
        if hasattr(widget, "props") and hasattr(widget.props, "scale_factor")
        else 1.0
    )
    max_w = 0
    max_h = 0
    try:
        native = widget.get_native()
        surface = native.get_surface() if native and hasattr(native, "get_surface") else None
        display = widget.get_display()
        if surface and display and hasattr(display, "get_monitor_at_surface"):
            monitor = display.get_monitor_at_surface(surface)
            if monitor:
                if hasattr(monitor, "get_scale"):
                    scale = float(monitor.get_scale())
                elif hasattr(monitor, "get_scale_factor"):
                    scale = float(monitor.get_scale_factor())
                geom = monitor.get_geometry()
                if geom and geom.width > 0 and geom.height > 0:
                    max_w = int(round(geom.width * scale))
                    max_h = int(round(geom.height * scale))
    except Exception:
        pass
    widget._cached_scale = scale
    widget._cached_max_width = max_w
    widget._cached_max_height = max_h


def handle_hdr_controller_change(widget: Any, check_hdr_support_fn: Callable[..., bool]) -> None:
    """Consume a completed controller probe and schedule redraw if epoch changed."""
    from .hdr_detection import invalidate_support_decision

    invalidate_support_decision()
    widget._cached_hdr_support = check_hdr_support_fn(allow_probe=False)
    widget._cached_hdr_support_valid = True

    controller = getattr(widget, "hdr_controller", None)
    if controller:
        if getattr(controller, "is_publication_suppressed", False):
            widget.queue_draw()
            return
        committed = getattr(controller, "committed_output_state", None)
        if committed is not None:
            if getattr(widget, "_committed_render_epoch", None) != committed.epoch:
                widget._schedule_render(force_redraw=True)
    widget.queue_draw()


def push_output_hint(widget: Any) -> None:
    """Forward the active monitor connector name to HdrController."""
    if not hasattr(widget, "hdr_controller"):
        return
    connector = None
    try:
        native = widget.get_native()
        surface = native.get_surface() if native and hasattr(native, "get_surface") else None
        display = widget.get_display()
        if surface and display and hasattr(display, "get_monitor_at_surface"):
            monitor = display.get_monitor_at_surface(surface)
            if monitor and hasattr(monitor, "get_connector"):
                connector = monitor.get_connector()
    except Exception:
        connector = None
    try:
        widget.hdr_controller.set_output_hint(connector)
    except Exception:
        pass


def reset_render_session_state(widget: Any) -> None:
    """Clear facts owned by any previous GL context before touching a new one."""
    widget.render_backend_active = None
    widget.render_backend_fallback_reason = None
    widget.render_session_status = "not-initialized"
    widget.render_failure_reason = None
    widget.render_runtime = {}
    widget.render_target_format = None
    widget.render_target_depth = None
    widget.render_color_state = None
    widget._render_restart_required_reason = None


def reset_realized_frame_flags(widget: Any) -> None:
    """Reset per-realization frame tracking flags after make_current succeeds."""
    widget._shutting_down = False
    widget._render_failed = False
    widget._first_frame_logged = False
    widget._first_media_frame_logged = False
    widget._first_media_frame_exported = False
    widget._exported_media_generation = None
    widget._committed_render_epoch = None


def connect_realize_signals(widget: Any) -> None:
    """Connect monitor-list and surface-monitor signals for HDR cache updates."""
    display = widget.get_display()
    if display and hasattr(display, "get_monitors"):
        monitors = display.get_monitors()
        if monitors and hasattr(monitors, "connect"):
            try:
                widget._monitor_signal_id = monitors.connect(
                    "items-changed", widget._update_cached_hdr_support
                )
                widget._connected_monitors = monitors
            except Exception:
                pass

    try:
        native = widget.get_native()
        if native and hasattr(native, "get_surface"):
            surface = native.get_surface()
            if surface and hasattr(surface, "connect"):
                widget._connected_surface = surface
                for signal_name in ("enter-monitor", "leave-monitor"):
                    widget._surface_signal_ids.append(
                        surface.connect(signal_name, widget._update_cached_hdr_support)
                    )
    except Exception:
        pass


def record_realized_runtime(
    widget: Any,
    mpv_mod: Any,
    backend_state: Any,
    *,
    render_runtime_diagnostics_fn: Callable[..., dict[str, str]],
    get_gl_string_fn: Callable[[int], str],
) -> None:
    """Record active backend state, GL runtime strings, and fallback notice."""
    widget.render_backend_fallback_reason = backend_state.fallback_reason
    widget.render_session_status = (
        "startup-fallback" if backend_state.fallback_reason else "active"
    )
    logging.info(
        "libmpv render backend requested=%s active=%s fallback_reason=%s",
        backend_state.requested.value,
        backend_state.active,
        backend_state.fallback_reason or "none",
    )
    runtime = render_runtime_diagnostics_fn(mpv_mod, widget.mpv)
    runtime.update(
        {
            "gl_vendor": get_gl_string_fn(GL_VENDOR),
            "gl_renderer": get_gl_string_fn(GL_RENDERER),
            "gl_version": get_gl_string_fn(GL_VERSION),
            "glsl_version": get_gl_string_fn(GL_SHADING_LANGUAGE_VERSION),
        }
    )
    widget.render_runtime = runtime
    logging.info(
        "Render runtime libmpv=%s mpv=%s libplacebo=%s ffmpeg=%s "
        "configuration=%s OpenGL=%s / %s / %s",
        runtime["libmpv_path"],
        runtime["mpv_version"],
        runtime["libplacebo_version"],
        runtime["ffmpeg_version"],
        runtime["mpv_configuration"],
        runtime["gl_vendor"],
        runtime["gl_renderer"],
        runtime["gl_version"],
    )
    if backend_state.fallback_reason and widget._window:
        app = getattr(widget._window, "app", None)
        notify = getattr(app, "notify_render_fallback_once", None)
        if notify:
            notify(widget._window, backend_state.fallback_reason)


def capture_video_selection_for_context_restore(
    widget: Any, mpv_prop_fn: Callable[..., Any]
) -> None:
    """Remember the active video selection before libmpv tears its VO down."""
    widget._video_selection_for_context_restore = None
    try:
        current_video = getattr(widget.mpv, "vid", None)
        if current_video in (False, None, "no", "auto") or (
            isinstance(current_video, (int, str)) and str(current_video).isdigit() is False
        ):
            return
        configured_val = mpv_prop_fn(widget.mpv, "options/vid", "")
        configured_video = (
            str(configured_val).strip().lower() if configured_val is not None else ""
        )
        widget._video_selection_for_context_restore = (
            "auto" if configured_video in ("auto", "-1") else str(int(current_video))
        )
    except Exception:
        logging.exception("Failed to capture the video track before context recreation")


def handle_first_frame_confirmed(widget: Any, idle_add_once_fn: Callable[..., Any]) -> None:
    """Schedule window first-video-frame callback when a frame is confirmed."""
    window = getattr(widget, "_window", None)
    if window and hasattr(window, "on_first_video_frame"):
        try:
            idle_add_once_fn(window.on_first_video_frame)
        except Exception:
            logging.exception("Failed to schedule first video frame notification")
