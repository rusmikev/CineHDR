# render_backend.py
#
# Copyright 2026 rusmikev / Diego Povliuk
# SPDX-License-Identifier: GPL-3.0-or-later

"""Process-level libmpv render-backend selection for CineHDR.

``CINEHDR_RENDER_BACKEND`` remains a development override. It accepts
``legacy``, ``gpu-next``, or ``auto`` and takes priority over the persistent
``render-backend`` preference.

The selector only falls back while constructing a render context.  Once a
context exists, its renderer is immutable for that CineHDR run.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
import ctypes
import ctypes.util
from dataclasses import dataclass
from enum import Enum
import hashlib
import os
from typing import Any, TypeVar

from .utils import mpv_prop


RENDER_BACKEND_ENV = "CINEHDR_RENDER_BACKEND"
MPV_RENDER_API_TYPE_OPENGL = "opengl"
MPV_RENDER_PARAM_RENDERER_ID = 23
MPV_RENDER_RENDERER_GPU = "gpu"
MPV_RENDER_RENDERER_GPU_NEXT = "gpu-next"
MPV_RENDERER_MIN_CLIENT_API = (2, 7)


class RenderBackend(str, Enum):
    LEGACY = "legacy"
    GPU_NEXT = "gpu-next"
    AUTO = "auto"


class RenderBackendConfigurationError(ValueError):
    """The development backend selector was set to an unsupported value."""


class RenderBackendUnavailableError(RuntimeError):
    """The explicitly requested experimental renderer could not be created."""


@dataclass(frozen=True)
class RenderBackendState:
    requested: RenderBackend
    active: str
    fallback_reason: str | None = None


class RenderSelectionSource(str, Enum):
    SETTINGS = "gsettings"
    ENVIRONMENT = "environment"


@dataclass(frozen=True)
class ProcessRenderSelection:
    """Immutable renderer choice captured once when the process starts."""

    configured: RenderBackend
    requested: RenderBackend
    source: RenderSelectionSource
    allow_creation_fallback: bool


@dataclass(frozen=True)
class RenderTargetSpec:
    """Format parameters split as required by python-mpv's Render API."""

    internal_format: int
    depth: int


@dataclass(frozen=True)
class MediaFrameEvidence:
    """Path-safe evidence that a loaded video frame reached the render call."""

    path_token: str
    source_width: int
    source_height: int
    time_pos: float


@dataclass(frozen=True)
class DolbyVisionRenderCapability:
    """Version-qualified knowledge about the experimental RPU render path.

    ``rpu_path_available`` means source review covers this exact dependency
    stack and the corresponding backend is running. It deliberately does not
    mean that CineHDR has completed its pixel/color validation gate.
    """

    rpu_path_available: bool
    reason: str


PINNED_DOVI_MPV_REVISION = "g9880c3f7a"
PINNED_DOVI_LIBPLACEBO_VERSION = "7.387.0"
PINNED_DOVI_FFMPEG_VERSION = "8.1.4"


T = TypeVar("T")


def requested_backend(environ: Mapping[str, str] | None = None) -> RenderBackend:
    """Return the requested backend, defaulting to official gpu-next."""
    source = os.environ if environ is None else environ
    value = source.get(RENDER_BACKEND_ENV, RenderBackend.GPU_NEXT.value).strip().lower()
    try:
        return RenderBackend(value)
    except ValueError as error:
        supported = ", ".join(backend.value for backend in RenderBackend)
        raise RenderBackendConfigurationError(
            f"{RENDER_BACKEND_ENV} must be one of: {supported}; got {value!r}"
        ) from error


def select_process_backend(
    configured: str,
    environ: Mapping[str, str] | None = None,
) -> ProcessRenderSelection:
    """Resolve the immutable process selection from preference and override.

    A saved GPU Next preference is allowed one legacy fallback during initial
    context creation so an unpatched installation remains usable. An explicit
    ``gpu-next`` environment override is strict; development ``auto`` retains
    its creation-only fallback behavior.
    """
    try:
        configured_backend = RenderBackend(configured.strip().lower())
    except ValueError as error:
        raise RenderBackendConfigurationError(
            f"render-backend must be legacy or gpu-next; got {configured!r}"
        ) from error
    if configured_backend is RenderBackend.AUTO:
        raise RenderBackendConfigurationError(
            "render-backend cannot persist the development-only auto mode"
        )

    source = os.environ if environ is None else environ
    if RENDER_BACKEND_ENV in source:
        requested = requested_backend(source)
        return ProcessRenderSelection(
            configured=configured_backend,
            requested=requested,
            source=RenderSelectionSource.ENVIRONMENT,
            allow_creation_fallback=requested is RenderBackend.AUTO,
        )

    return ProcessRenderSelection(
        configured=configured_backend,
        requested=configured_backend,
        source=RenderSelectionSource.SETTINGS,
        allow_creation_fallback=configured_backend is RenderBackend.GPU_NEXT,
    )


def renderer_preference_requires_restart(
    selection: ProcessRenderSelection, configured: str
) -> bool:
    """Whether a changed saved choice needs a restart to take effect.

    A development environment override is process-external and continues to
    win after a restart.  In that case the saved preference is merely waiting
    for the override to be removed, not for CineHDR to restart.
    """
    if selection.source is RenderSelectionSource.ENVIRONMENT:
        return False
    try:
        next_backend = RenderBackend(configured.strip().lower())
    except ValueError:
        return True
    return next_backend is not selection.configured


def create_render_context(
    requested: RenderBackend,
    create: Callable[[str], T],
    *,
    allow_gpu_next_fallback: bool = False,
) -> tuple[T, RenderBackendState]:
    """Create a context using the requested libmpv renderer ('gpu' or 'gpu-next').

    Development ``auto`` always has a legacy fallback. A saved ``gpu-next``
    preference may opt into the same one-time fallback via
    ``allow_gpu_next_fallback``; an explicit environment ``gpu-next`` request
    remains strict. This function must only be called for initial context
    construction, never from the frame-rendering path.
    """
    if requested is RenderBackend.LEGACY:
        return (
            create(MPV_RENDER_RENDERER_GPU),
            RenderBackendState(requested, MPV_RENDER_API_TYPE_OPENGL),
        )

    if requested is RenderBackend.GPU_NEXT:
        try:
            context = create(MPV_RENDER_RENDERER_GPU_NEXT)
        except Exception as error:
            if allow_gpu_next_fallback:
                reason = f"gpu-next context creation failed: {error}"
                try:
                    context = create(MPV_RENDER_RENDERER_GPU)
                except Exception as legacy_error:
                    raise RenderBackendUnavailableError(
                        "gpu-next preference could not create gpu-next or "
                        f"legacy gpu render contexts; {reason}; legacy "
                        f"failure: {legacy_error}"
                    ) from legacy_error
                return context, RenderBackendState(
                    requested, MPV_RENDER_API_TYPE_OPENGL, fallback_reason=reason
                )
            raise RenderBackendUnavailableError(
                "gpu-next was explicitly requested, but libmpv could not create "
                f"a gpu-next render context: {error}"
            ) from error
        return context, RenderBackendState(requested, MPV_RENDER_RENDERER_GPU_NEXT)

    try:
        context = create(MPV_RENDER_RENDERER_GPU_NEXT)
    except Exception as next_error:
        reason = f"gpu-next context creation failed: {next_error}"
        try:
            context = create(MPV_RENDER_RENDERER_GPU)
        except Exception as legacy_error:
            raise RenderBackendUnavailableError(
                "auto backend could not create gpu-next or legacy gpu "
                f"render contexts; {reason}; legacy failure: {legacy_error}"
            ) from legacy_error
        return context, RenderBackendState(
            requested, MPV_RENDER_API_TYPE_OPENGL, fallback_reason=reason
        )
    return context, RenderBackendState(requested, MPV_RENDER_RENDERER_GPU_NEXT)


def render_target_spec(
    use_float: bool, *, rgba16f: int, rgba8: int
) -> RenderTargetSpec:
    """Map CineHDR's target allocation to libmpv's FBO format and depth."""
    if use_float:
        return RenderTargetSpec(internal_format=rgba16f, depth=16)
    return RenderTargetSpec(internal_format=rgba8, depth=8)


def should_render_frame(update_flags: object, *, force_redraw: bool) -> bool:
    """Allow an explicit target-size redraw without inventing a new frame.

    libmpv's Render API redraws the previous frame when no new frame is
    available. CineHDR needs that path when a paused GTK surface changes size;
    otherwise the old GDK texture is merely scaled and the FBO is never
    reconfigured for the new target.
    """
    return bool(update_flags) or force_redraw


def media_frame_evidence(player: object) -> MediaFrameEvidence | None:
    """Return evidence only while mpv exposes a loaded, timed video stream.

    A successful Render API call can draw an initial empty frame before media
    decoding starts.  The smoke validator therefore needs a second marker that
    is emitted only when the active mpv path, video dimensions, and time
    position are all available.  The path itself is never logged; its canonical
    string is represented by a SHA-256 token for comparison by the launcher.
    """

    path = mpv_prop(player, "path")
    video_params = mpv_prop(player, "video-params")
    time_pos = mpv_prop(player, "time-pos")

    if not isinstance(path, str) or not path.strip():
        return None
    if not isinstance(video_params, Mapping):
        return None
    try:
        width = int(video_params.get("w", video_params.get("dw", 0)))
        height = int(video_params.get("h", video_params.get("dh", 0)))
        position = float(time_pos)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0 or position < 0:
        return None

    canonical_path = os.path.realpath(os.path.abspath(path))
    return MediaFrameEvidence(
        path_token=hashlib.sha256(os.fsencode(canonical_path)).hexdigest(),
        source_width=width,
        source_height=height,
        time_pos=position,
    )


def target_configuration_requires_redraw(
    previous: tuple[int, int, int],
    current: tuple[int, int, int],
    *,
    has_texture: bool,
) -> bool:
    """Redraw an existing frame when logical size or scale factor changes."""
    return has_texture and previous != current and current[0] > 0 and current[1] > 0


def dolby_vision_render_capability(
    active_api: str | None,
    session_status: str,
    runtime: Mapping[str, object] | None,
) -> DolbyVisionRenderCapability:
    """Return conservative, version-qualified Dolby Vision path knowledge.

    The accepted architecture review covers only the pinned official stack. A
    ``gpu-next`` renderer name from another build is insufficient evidence
    until pixel/color validation covers that stack.
    """
    if active_api != MPV_RENDER_RENDERER_GPU_NEXT:
        return DolbyVisionRenderCapability(False, "inactive-backend")
    if session_status != "active":
        return DolbyVisionRenderCapability(False, "renderer-not-active")

    values = runtime or {}
    mpv_version = str(values.get("mpv_version", ""))
    libplacebo_version = (
        str(values.get("libplacebo_version", "")).strip().split(" ", 1)[0].removeprefix("v")
    )
    ffmpeg_version = str(values.get("ffmpeg_version", "")).removeprefix("n")
    if PINNED_DOVI_MPV_REVISION not in mpv_version:
        return DolbyVisionRenderCapability(False, "unvalidated-mpv-build")
    if libplacebo_version != PINNED_DOVI_LIBPLACEBO_VERSION:
        return DolbyVisionRenderCapability(False, "unvalidated-libplacebo-build")
    if ffmpeg_version != PINNED_DOVI_FFMPEG_VERSION:
        return DolbyVisionRenderCapability(False, "unvalidated-ffmpeg-build")
    return DolbyVisionRenderCapability(True, "pinned-source-reviewed-path")


def mpv_client_api_version(mpv_module: object) -> tuple[int, int] | None:
    """Return libmpv's (major, minor) client API version from python-mpv."""
    raw = getattr(mpv_module, "MPV_VERSION", None)
    if (
        isinstance(raw, tuple)
        and len(raw) == 2
        and isinstance(raw[0], int)
        and isinstance(raw[1], int)
    ):
        return (raw[0], raw[1])
    return None


def supports_mpv_renderer_param(mpv_module: object) -> bool:
    """Whether loaded libmpv supports MPV_RENDER_PARAM_RENDERER (API >= 2.7)."""
    version = mpv_client_api_version(mpv_module)
    return version is not None and version >= MPV_RENDERER_MIN_CLIENT_API


def install_python_mpv_renderer_compat(mpv_module: object) -> bool:
    """Register MPV_RENDER_PARAM_RENDERER (23, char*) on python-mpv 1.0.8.

    libmpv client API 2.7 (mpv 0.42+ gpu-next) selects between ``"gpu"`` and
    ``"gpu-next"`` via ``MPV_RENDER_PARAM_RENDERER = 23`` while keeping
    ``MPV_RENDER_PARAM_API_TYPE = "opengl"``.  python-mpv 1.0.8 predates
    type 23 and its generic ``str`` branch drops the temporary UTF-8 buffer
    immediately after casting to ``c_void_p``; pin a ``create_string_buffer``
    on ``self`` so the C string outlives ``mpv_render_context_create()``.
    """
    render_param = getattr(mpv_module, "MpvRenderParam", None)
    if render_param is None:
        raise RuntimeError("python-mpv does not expose MpvRenderParam")

    marker = "_cinehdr_renderer_str_compat"
    if getattr(render_param, marker, False):
        return False

    types_map = getattr(render_param, "TYPES", None)
    if not isinstance(types_map, dict):
        raise RuntimeError("Unsupported python-mpv render-parameter TYPES table")

    existing = types_map.get("renderer")
    if existing is not None and existing != (MPV_RENDER_PARAM_RENDERER_ID, str):
        raise RuntimeError(
            f"Unexpected python-mpv renderer render-parameter layout: {existing!r}"
        )
    types_map["renderer"] = (MPV_RENDER_PARAM_RENDERER_ID, str)

    original_init = render_param.__init__

    def compatible_init(self, name, value=None):
        if name == "renderer" and isinstance(value, str):
            encoded = ctypes.create_string_buffer(value.encode("utf-8"))
            self.type_id = MPV_RENDER_PARAM_RENDERER_ID
            self.value = value
            self._encoded_buffer = encoded
            self.data = ctypes.cast(encoded, ctypes.c_void_p)
            return
        original_init(self, name, value)

    render_param.__init__ = compatible_init
    setattr(render_param, marker, True)
    return True


def create_mpv_opengl_context(
    mpv_module: Any,
    player: Any,
    renderer: str,
    *,
    proc_address_fn: Any,
    display_param: Mapping[str, Any],
) -> Any:
    """Construct an OpenGL MpvRenderContext for 'gpu' or 'gpu-next'.

    libmpv < 2.7 ignores unknown render parameter IDs without failing, so
    requesting ``gpu-next`` on an older libmpv must fail explicitly rather than
    silently creating the legacy ``gpu`` renderer.  Conversely, libmpv >= 2.7
    defaults to ``gpu-next`` when ``MPV_RENDER_PARAM_RENDERER`` is omitted, so
    ``gpu`` must be passed explicitly whenever ``legacy`` is requested.
    """
    if renderer not in (MPV_RENDER_RENDERER_GPU, MPV_RENDER_RENDERER_GPU_NEXT):
        raise ValueError(f"Unsupported libmpv renderer: {renderer!r}")

    extra_params: dict[str, Any] = dict(display_param)
    if supports_mpv_renderer_param(mpv_module):
        install_python_mpv_renderer_compat(mpv_module)
        extra_params["renderer"] = renderer
    elif renderer == MPV_RENDER_RENDERER_GPU_NEXT:
        version = mpv_client_api_version(mpv_module)
        version_str = (
            f"{version[0]}.{version[1]}" if version is not None else "unknown"
        )
        raise RuntimeError(
            f"libmpv client API {version_str} (< 2.7) does not support "
            "MPV_RENDER_PARAM_RENDERER='gpu-next'"
        )

    return mpv_module.MpvRenderContext(
        player,
        MPV_RENDER_API_TYPE_OPENGL,
        opengl_init_params={"get_proc_address": proc_address_fn},
        **extra_params,
    )


def install_python_mpv_depth_compat(mpv_module) -> bool:
    """Work around python-mpv 1.0.8's broken integer render parameters.

    ``MPV_RENDER_PARAM_DEPTH`` is an ``int *`` in libmpv.  python-mpv 1.0.8
    declares that correctly, but then tries to construct every non-special
    parameter with ``cons(**value)``.  Passing an integer therefore fails
    before libmpv sees the frame.  Keep the workaround narrow and remove it
    when the installed binding can construct ``MpvRenderParam("depth", 8)``.
    """
    render_param = getattr(mpv_module, "MpvRenderParam", None)
    if render_param is None:
        raise RuntimeError("python-mpv does not expose MpvRenderParam")

    marker = "_cinehdr_depth_int_compat"
    if getattr(render_param, marker, False):
        return False

    try:
        render_param("depth", 8)
    except TypeError:
        depth_type = getattr(render_param, "TYPES", {}).get("depth")
        if depth_type != (5, int):
            raise RuntimeError(
                "Unsupported python-mpv depth render-parameter layout"
            )

        original_init = render_param.__init__

        def compatible_init(self, name, value=None):
            if name == "depth" and isinstance(value, int):
                self.type_id = 5
                self.value = ctypes.c_int(value)
                self.data = ctypes.cast(
                    ctypes.pointer(self.value), ctypes.c_void_p
                )
                return
            original_init(self, name, value)

        render_param.__init__ = compatible_init
        setattr(render_param, marker, True)
        return True

    return False


def install_python_mpv_update_cb_compat(mpv_module: object) -> bool:
    """Keep python-mpv's RenderUpdateFn closure alive until C detaches it.

    python-mpv 1.0.8 assigns ``self._update_fn_wrapper = RenderUpdateFn(...)``
    before calling ``mpv_render_context_set_update_callback()``, which drops
    the previous ctypes callback while libmpv's ``vo`` thread may still invoke
    it under ``ctx->update_lock``. Setting ``update_cb = None`` also registers a
    new Python no-op lambda instead of a ``NULL`` C pointer. Keep the old
    wrapper referenced until ``mpv_render_context_set_update_callback()`` has
    returned, and pass ``NULL`` when detaching.
    """
    ctx_cls = getattr(mpv_module, "MpvRenderContext", None)
    render_update_fn = getattr(mpv_module, "RenderUpdateFn", None)
    backend = getattr(mpv_module, "backend", None)
    if ctx_cls is None or render_update_fn is None or backend is None:
        return False

    marker = "_cinehdr_update_cb_compat"
    if getattr(ctx_cls, marker, False):
        return False

    try:
        c_set_update_cb = backend.mpv_render_context_set_update_callback
    except AttributeError:
        return False

    ctx_type = getattr(mpv_module, "MpvRenderCtxHandle", ctypes.c_void_p)
    c_set_update_cb.argtypes = [ctx_type, render_update_fn, ctypes.c_void_p]
    c_set_update_cb.restype = None

    original_setattr = ctx_cls.__setattr__

    def compatible_setattr(self, name: str, value: Any) -> None:
        if name == "update_cb":
            # Read __dict__ directly because MpvRenderContext.__getattr__ raises
            # ValueError instead of AttributeError for missing attributes.
            old_wrapper = self.__dict__.get("_update_fn_wrapper")
            handle = self.handle
            if value is None:
                c_set_update_cb(handle, render_update_fn(0), None)
                object.__setattr__(self, "_update_cb", None)
                object.__setattr__(self, "_update_fn_wrapper", None)
            else:
                new_wrapper = render_update_fn(lambda _userdata: value())
                c_set_update_cb(handle, new_wrapper, None)
                object.__setattr__(self, "_update_cb", value)
                object.__setattr__(self, "_update_fn_wrapper", new_wrapper)
            del old_wrapper
            return
        original_setattr(self, name, value)

    ctx_cls.__setattr__ = compatible_setattr
    setattr(ctx_cls, marker, True)
    return True


def mapped_library_path(
    library_name: str, *, maps_path: str = "/proc/self/maps"
) -> str | None:
    """Return the real path of a loaded Linux shared library, if available."""
    try:
        with open(maps_path, encoding="utf-8") as maps_file:
            for line in maps_file:
                fields = line.rstrip().split(maxsplit=5)
                if len(fields) != 6:
                    continue
                candidate = fields[5]
                if f"/{library_name}.so" in candidate:
                    return os.path.realpath(candidate)
    except OSError:
        pass
    return None


def render_runtime_diagnostics(mpv_module, player) -> dict[str, str]:
    """Collect dependency identity used by the active render process."""
    backend = getattr(mpv_module, "backend", None)
    libmpv_fallback = getattr(backend, "_name", "unknown")
    diagnostics = {
        "libmpv_path": mapped_library_path("libmpv") or str(libmpv_fallback),
        "mpv_version": "unknown",
        "ffmpeg_version": "unknown",
        "libplacebo_version": "unknown",
        "mpv_configuration": "unknown",
    }

    for property_name, field_name in (
        ("mpv-version", "mpv_version"),
        ("ffmpeg-version", "ffmpeg_version"),
        ("mpv-configuration", "mpv_configuration"),
    ):
        value = mpv_prop(player, property_name)
        if value is not None:
            diagnostics[field_name] = str(value)

    try:
        placebo_name = ctypes.util.find_library("placebo")
        if placebo_name:
            placebo = ctypes.CDLL(placebo_name)
            placebo.pl_version.restype = ctypes.c_char_p
            version = placebo.pl_version()
            if version:
                diagnostics["libplacebo_version"] = version.decode(
                    "utf-8", errors="replace"
                )
    except (AttributeError, OSError):
        pass

    return diagnostics
