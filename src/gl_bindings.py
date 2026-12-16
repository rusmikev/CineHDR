# gl_bindings.py
#
# Copyright 2026 rusmikev / Diego Povliuk
# SPDX-License-Identifier: GPL-3.0-or-later

import ctypes
import logging

logger = logging.getLogger(__name__)
_gl_error_count = 0

# Load OpenGL libraries and helper
libgl = None
libegl = None
egl_get_proc_address = None

try:
    libegl = ctypes.CDLL("libEGL.so.1")
    egl_get_proc_address = libegl.eglGetProcAddress
    egl_get_proc_address.restype = ctypes.c_void_p
    egl_get_proc_address.argtypes = [ctypes.c_char_p]
except Exception as e:
    logger.warning(f"Could not load libEGL.so.1: {e}")

try:
    libgl = ctypes.CDLL("libGL.so.1")
except Exception as e:
    logger.warning(f"Could not load libGL.so.1: {e}")


def get_proc_address(name):
    if not egl_get_proc_address:
        return None
    if isinstance(name, str):
        name = name.encode("utf-8")
    return egl_get_proc_address(name)


def get_gl_func(name, restype, argtypes):
    if egl_get_proc_address:
        try:
            addr = egl_get_proc_address(name.encode("utf-8"))
            if addr:
                prototype = ctypes.CFUNCTYPE(restype, *argtypes)
                return prototype(addr)
        except Exception:
            pass
    if libgl:
        try:
            func = getattr(libgl, name)
            func.restype = restype
            func.argtypes = argtypes
            return func
        except AttributeError:
            return None
    return None


# OpenGL Constants
GL_NO_ERROR = 0
GL_FRAMEBUFFER = 0x8D40
GL_COLOR_ATTACHMENT0 = 0x8CE0
GL_TEXTURE_2D = 0xDE1
GL_TEXTURE_MIN_FILTER = 0x2801
GL_TEXTURE_MAG_FILTER = 0x2800
GL_LINEAR = 0x2601
GL_RGBA = 0x1908
GL_FLOAT = 0x1406
GL_RGBA16F = 0x881A
GL_RGBA8 = 0x8058
GL_UNSIGNED_BYTE = 0x1401
GL_FRAMEBUFFER_COMPLETE = 0x8CD5
GL_VENDOR = 0x1F00
GL_RENDERER = 0x1F01
GL_VERSION = 0x1F02
GL_SHADING_LANGUAGE_VERSION = 0x8B8C

# OpenGL Bindings
glGenFramebuffers = get_gl_func(
    "glGenFramebuffers", None, [ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
)
glDeleteFramebuffers = get_gl_func(
    "glDeleteFramebuffers", None, [ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
)
glBindFramebuffer = get_gl_func(
    "glBindFramebuffer", None, [ctypes.c_uint, ctypes.c_uint]
)
glFramebufferTexture2D = get_gl_func(
    "glFramebufferTexture2D",
    None,
    [ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_int],
)
glGenTextures = get_gl_func(
    "glGenTextures", None, [ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
)
glDeleteTextures = get_gl_func(
    "glDeleteTextures", None, [ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
)
glBindTexture = get_gl_func(
    "glBindTexture", None, [ctypes.c_uint, ctypes.c_uint]
)
glTexImage2D = get_gl_func(
    "glTexImage2D",
    None,
    [
        ctypes.c_uint,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_void_p,
    ],
)
glTexParameteri = get_gl_func(
    "glTexParameteri", None, [ctypes.c_uint, ctypes.c_uint, ctypes.c_int]
)
glCheckFramebufferStatus = get_gl_func(
    "glCheckFramebufferStatus", ctypes.c_uint, [ctypes.c_uint]
)
glGetError = get_gl_func(
    "glGetError", ctypes.c_uint, []
)
glGetString = get_gl_func(
    "glGetString", ctypes.c_char_p, [ctypes.c_uint]
)
glFenceSync = get_gl_func(
    "glFenceSync", ctypes.c_void_p, [ctypes.c_uint, ctypes.c_uint]
)
glDeleteSync = get_gl_func(
    "glDeleteSync", None, [ctypes.c_void_p]
)
glClientWaitSync = get_gl_func(
    "glClientWaitSync", ctypes.c_uint, [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint64]
)
glFlush = get_gl_func("glFlush", None, [])
glReadPixels = get_gl_func(
    "glReadPixels",
    None,
    [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_void_p,
    ],
)

# Sync Constants
GL_SYNC_GPU_COMMANDS_COMPLETE = 0x9117
GL_SYNC_FLUSH_COMMANDS_BIT = 0x00000001
GL_TIMEOUT_IGNORED = 0xFFFFFFFFFFFFFFFF  # valid for glWaitSync only, NOT glClientWaitSync

# glClientWaitSync return values
GL_ALREADY_SIGNALED = 0x911A
GL_TIMEOUT_EXPIRED = 0x911B
GL_CONDITION_SATISFIED = 0x911C
GL_WAIT_FAILED = 0x911D

# DRM / GBM / EGL DMA-BUF constants (drm_fourcc.h, egl.h, eglext.h)
DRM_FORMAT_ABGR8888 = int.from_bytes(b"AB24", "little")
DRM_FORMAT_ABGR16161616F = int.from_bytes(b"AB4H", "little")
DRM_FORMAT_MOD_LINEAR = 0
DRM_FORMAT_MOD_INVALID = 0x00FFFFFFFFFFFFFF

EGL_NONE = 0x3038
EGL_WIDTH = 0x3057
EGL_HEIGHT = 0x3056
EGL_DEVICE_EXT = 0x322C
EGL_DRM_RENDER_NODE_FILE_EXT = 0x3377
EGL_LINUX_DMA_BUF_EXT = 0x3270
EGL_LINUX_DRM_FOURCC_EXT = 0x3271

# (FD, OFFSET, PITCH, MODIFIER_LO, MODIFIER_HI) for EGL_EXT_image_dma_buf_import_modifiers
EGL_DMA_BUF_PLANE_ATTRS = (
    (0x3272, 0x3273, 0x3274, 0x3443, 0x3444),
    (0x3275, 0x3276, 0x3277, 0x3445, 0x3446),
    (0x3278, 0x3279, 0x327A, 0x3447, 0x3448),
    (0x3440, 0x3441, 0x3442, 0x3449, 0x344A),
)

eglGetCurrentDisplay = None
if libegl is not None:
    try:
        eglGetCurrentDisplay = libegl.eglGetCurrentDisplay
        eglGetCurrentDisplay.restype = ctypes.c_void_p
        eglGetCurrentDisplay.argtypes = []
    except AttributeError:
        eglGetCurrentDisplay = None

eglQueryDisplayAttribEXT = get_gl_func(
    "eglQueryDisplayAttribEXT",
    ctypes.c_uint,
    [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)],
)
eglQueryDeviceStringEXT = get_gl_func(
    "eglQueryDeviceStringEXT",
    ctypes.c_char_p,
    [ctypes.c_void_p, ctypes.c_int],
)
eglCreateImageKHR = get_gl_func(
    "eglCreateImageKHR",
    ctypes.c_void_p,
    [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_int),
    ],
)
eglDestroyImageKHR = get_gl_func(
    "eglDestroyImageKHR", ctypes.c_uint, [ctypes.c_void_p, ctypes.c_void_p]
)
glEGLImageTargetTexture2DOES = get_gl_func(
    "glEGLImageTargetTexture2DOES", None, [ctypes.c_uint, ctypes.c_void_p]
)

libgbm = None
try:
    libgbm = ctypes.CDLL("libgbm.so.1")
except OSError as e:
    logger.warning(f"Could not load libgbm.so.1: {e}")


def _get_gbm_func(name, restype, argtypes):
    if libgbm is None:
        return None
    try:
        func = getattr(libgbm, name)
        func.restype = restype
        func.argtypes = argtypes
        return func
    except AttributeError:
        return None


gbm_create_device = _get_gbm_func("gbm_create_device", ctypes.c_void_p, [ctypes.c_int])
gbm_device_destroy = _get_gbm_func("gbm_device_destroy", None, [ctypes.c_void_p])
gbm_bo_create_with_modifiers = _get_gbm_func(
    "gbm_bo_create_with_modifiers",
    ctypes.c_void_p,
    [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint64),
        ctypes.c_uint,
    ],
)
gbm_bo_get_plane_count = _get_gbm_func(
    "gbm_bo_get_plane_count", ctypes.c_int, [ctypes.c_void_p]
)
gbm_bo_get_fd_for_plane = _get_gbm_func(
    "gbm_bo_get_fd_for_plane", ctypes.c_int, [ctypes.c_void_p, ctypes.c_int]
)
gbm_bo_get_fd = _get_gbm_func("gbm_bo_get_fd", ctypes.c_int, [ctypes.c_void_p])
gbm_bo_get_stride_for_plane = _get_gbm_func(
    "gbm_bo_get_stride_for_plane", ctypes.c_uint32, [ctypes.c_void_p, ctypes.c_int]
)
gbm_bo_get_stride = _get_gbm_func(
    "gbm_bo_get_stride", ctypes.c_uint32, [ctypes.c_void_p]
)
gbm_bo_get_offset = _get_gbm_func(
    "gbm_bo_get_offset", ctypes.c_uint32, [ctypes.c_void_p, ctypes.c_int]
)
gbm_bo_get_modifier = _get_gbm_func(
    "gbm_bo_get_modifier", ctypes.c_uint64, [ctypes.c_void_p]
)
gbm_bo_destroy = _get_gbm_func("gbm_bo_destroy", None, [ctypes.c_void_p])


def dmabuf_export_available() -> bool:
    """Return True when GBM/EGL DMA-BUF FBO allocation symbols are available."""
    return all(
        (
            libgbm is not None,
            gbm_create_device is not None,
            gbm_device_destroy is not None,
            gbm_bo_create_with_modifiers is not None,
            gbm_bo_get_offset is not None,
            gbm_bo_get_modifier is not None,
            gbm_bo_destroy is not None,
            (gbm_bo_get_fd_for_plane is not None or gbm_bo_get_fd is not None),
            (gbm_bo_get_stride_for_plane is not None or gbm_bo_get_stride is not None),
            eglGetCurrentDisplay is not None,
            eglQueryDisplayAttribEXT is not None,
            eglQueryDeviceStringEXT is not None,
            eglCreateImageKHR is not None,
            eglDestroyImageKHR is not None,
            glEGLImageTargetTexture2DOES is not None,
        )
    )


def query_current_egl_render_node() -> str | None:
    """Return the DRM render node path (e.g. /dev/dri/renderD128) for current EGL display."""
    if not (
        eglGetCurrentDisplay and eglQueryDisplayAttribEXT and eglQueryDeviceStringEXT
    ):
        return None
    edpy = eglGetCurrentDisplay()
    if not edpy:
        return None
    dev_ptr = ctypes.c_void_p(0)
    if not eglQueryDisplayAttribEXT(edpy, EGL_DEVICE_EXT, ctypes.byref(dev_ptr)):
        return None
    if not dev_ptr.value:
        return None
    raw = eglQueryDeviceStringEXT(dev_ptr, EGL_DRM_RENDER_NODE_FILE_EXT)
    if not raw:
        return None
    if isinstance(raw, bytes):
        path = raw.decode("utf-8", errors="replace").strip()
    else:
        path = str(raw).strip()
    return path or None


def check_gl_error(step=""):
    global _gl_error_count
    if not glGetError:
        return
    err = glGetError()
    if err != GL_NO_ERROR:
        _gl_error_count += 1
        logger.error(f"OpenGL error at {step}: 0x{err:04x}")


def get_gl_error_count():
    """Return errors observed by CineHDR's explicit OpenGL checks."""
    return _gl_error_count


def get_gl_string(name):
    """Read one string from the current OpenGL context."""
    if not glGetString:
        return "unavailable"
    try:
        value = glGetString(name)
    except Exception:
        logger.exception("Could not read OpenGL string 0x%04x", name)
        return "unavailable"
    if not value:
        return "unavailable"
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)
