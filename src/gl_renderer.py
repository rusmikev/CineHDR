# gl_renderer.py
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

"""
OpenGL Framebuffer and Texture resource management for HDR video rendering.

This module provides RAII-style management of OpenGL Framebuffer Objects (FBOs)
and 16-bit floating-point RGBA textures (GL_RGBA16F) used by libmpv to render frames
before wrapping them into Gdk.GLTexture for GTK 4 presentation.
"""

import ctypes
from dataclasses import dataclass
import logging
import os
from typing import Any, Optional

from . import gl_bindings
from .gl_bindings import (
    DRM_FORMAT_ABGR8888,
    DRM_FORMAT_ABGR16161616F,
    EGL_DMA_BUF_PLANE_ATTRS,
    EGL_HEIGHT,
    EGL_LINUX_DMA_BUF_EXT,
    EGL_LINUX_DRM_FOURCC_EXT,
    EGL_NONE,
    EGL_WIDTH,
    GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D,
    GL_TEXTURE_MIN_FILTER, GL_TEXTURE_MAG_FILTER, GL_LINEAR,
    GL_RGBA, GL_FLOAT, GL_RGBA16F, GL_RGBA8, GL_UNSIGNED_BYTE, GL_FRAMEBUFFER_COMPLETE,
    glGenFramebuffers, glDeleteFramebuffers, glBindFramebuffer,
    glFramebufferTexture2D, glGenTextures, glDeleteTextures,
    glBindTexture, glTexImage2D, glTexParameteri, glCheckFramebufferStatus,
    check_gl_error
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DmabufExportInfo:
    """DMA-BUF descriptor for a framebuffer texture owned by GLFramebufferResource."""

    fourcc: int
    modifier: int
    fds: tuple[int, ...]
    strides: tuple[int, ...]
    offsets: tuple[int, ...]


class GbmDmabufAllocator:
    """Owns the DRM render-node file descriptor and GBM device for FBO allocation."""

    def __init__(
        self,
        drm_fd: int,
        gbm_dev: Any,
        egl_display: Any,
        modifiers_by_fourcc: dict[int, tuple[int, ...]],
    ):
        self.drm_fd = drm_fd
        self.gbm_dev = gbm_dev
        self.egl_display = egl_display
        self.modifiers_by_fourcc = modifiers_by_fourcc

    @classmethod
    def open(
        cls,
        render_node: str,
        egl_display: Any,
        modifiers_by_fourcc: dict[int, tuple[int, ...]],
    ) -> Optional["GbmDmabufAllocator"]:
        """Open a DRM render node and create a GBM device, returning None on failure."""
        if not render_node or not egl_display or not gl_bindings.gbm_create_device:
            return None
        try:
            drm_fd = os.open(render_node, os.O_RDWR | os.O_CLOEXEC)
        except OSError as exc:
            logger.warning("Could not open DRM render node %s: %s", render_node, exc)
            return None
        gbm_dev = gl_bindings.gbm_create_device(drm_fd)
        if not gbm_dev:
            logger.warning("gbm_create_device failed for %s", render_node)
            try:
                os.close(drm_fd)
            except OSError:
                pass
            return None
        return cls(drm_fd, gbm_dev, egl_display, dict(modifiers_by_fourcc))

    def close(self) -> None:
        """Destroy the GBM device and close the DRM file descriptor."""
        if self.gbm_dev and gl_bindings.gbm_device_destroy:
            try:
                gl_bindings.gbm_device_destroy(self.gbm_dev)
            except Exception as exc:
                logger.debug("gbm_device_destroy failed during cleanup: %s", exc)
            self.gbm_dev = None
        if self.drm_fd >= 0:
            try:
                os.close(self.drm_fd)
            except OSError:
                pass
            self.drm_fd = -1


class GLFramebufferResource:
    """
    RAII wrapper for OpenGL Framebuffer Object (FBO) and Texture (16-bit Float or 8-bit Int).

    Manages the lifecycle of GPU textures and framebuffers to prevent VRAM leaks.
    Optimizes resizing by reusing existing OpenGL texture/FBO handles when possible,
    only issuing glTexImage2D to reallocate GPU storage without handle regeneration.
    """
    def __init__(self, width: int = 0, height: int = 0):
        self.texture_id = ctypes.c_uint(0)
        self.fbo_id = ctypes.c_uint(0)
        self.width = width
        self.height = height
        self.is_float = True
        self._initialized = False
        self.dmabuf: Optional[DmabufExportInfo] = None
        self._gbm_bo: Any = None
        self._egl_image: Any = None
        self._egl_display: Any = None

    def _ensure_dmabuf(
        self, w: int, h: int, is_float: bool, allocator: GbmDmabufAllocator
    ) -> bool:
        """Allocate a GBM DMA-BUF BO with explicit modifier and bind it as an FBO."""
        if not allocator.gbm_dev or not allocator.egl_display:
            return False
        if not gl_bindings.dmabuf_export_available():
            return False

        fourcc = DRM_FORMAT_ABGR16161616F if is_float else DRM_FORMAT_ABGR8888
        modifiers = allocator.modifiers_by_fourcc.get(fourcc, ())
        if not modifiers:
            return False

        mod_array = (ctypes.c_uint64 * len(modifiers))(*modifiers)
        bo = gl_bindings.gbm_bo_create_with_modifiers(
            allocator.gbm_dev, w, h, fourcc, mod_array, len(modifiers)
        )
        if not bo:
            logger.debug(
                "gbm_bo_create_with_modifiers failed for %dx%d fourcc=0x%x",
                w,
                h,
                fourcc,
            )
            return False

        fds: list[int] = []
        strides: list[int] = []
        offsets: list[int] = []
        img = None
        try:
            plane_count = (
                gl_bindings.gbm_bo_get_plane_count(bo)
                if gl_bindings.gbm_bo_get_plane_count
                else 1
            )
            if plane_count <= 0 or plane_count > len(EGL_DMA_BUF_PLANE_ATTRS):
                raise RuntimeError(f"Unsupported GBM plane count: {plane_count}")
            modifier = int(gl_bindings.gbm_bo_get_modifier(bo))

            attrs_list = [EGL_WIDTH, w, EGL_HEIGHT, h, EGL_LINUX_DRM_FOURCC_EXT, fourcc]
            for plane in range(plane_count):
                if gl_bindings.gbm_bo_get_fd_for_plane:
                    fd = int(gl_bindings.gbm_bo_get_fd_for_plane(bo, plane))
                elif plane == 0 and gl_bindings.gbm_bo_get_fd:
                    fd = int(gl_bindings.gbm_bo_get_fd(bo))
                else:
                    raise RuntimeError("Missing GBM plane fd accessor")
                if fd < 0:
                    raise RuntimeError(f"Invalid DMA-BUF fd {fd} for plane {plane}")
                fds.append(fd)

                if gl_bindings.gbm_bo_get_stride_for_plane:
                    stride = int(gl_bindings.gbm_bo_get_stride_for_plane(bo, plane))
                else:
                    stride = int(gl_bindings.gbm_bo_get_stride(bo))
                offset = int(gl_bindings.gbm_bo_get_offset(bo, plane))
                strides.append(stride)
                offsets.append(offset)

                k_fd, k_off, k_pitch, k_lo, k_hi = EGL_DMA_BUF_PLANE_ATTRS[plane]
                attrs_list.extend(
                    (
                        k_fd,
                        fd,
                        k_off,
                        offset,
                        k_pitch,
                        stride,
                        k_lo,
                        modifier & 0xFFFFFFFF,
                        k_hi,
                        (modifier >> 32) & 0xFFFFFFFF,
                    )
                )
            attrs_list.append(EGL_NONE)
            attrs = (ctypes.c_int * len(attrs_list))(*attrs_list)

            img = gl_bindings.eglCreateImageKHR(
                allocator.egl_display, None, EGL_LINUX_DMA_BUF_EXT, None, attrs
            )
            if not img:
                raise RuntimeError("eglCreateImageKHR failed for GBM DMA-BUF")

            glGenTextures(1, ctypes.byref(self.texture_id))
            check_gl_error("glGenTextures dmabuf")
            glBindTexture(GL_TEXTURE_2D, self.texture_id.value)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
            gl_bindings.glEGLImageTargetTexture2DOES(GL_TEXTURE_2D, img)
            check_gl_error("glEGLImageTargetTexture2DOES")

            glGenFramebuffers(1, ctypes.byref(self.fbo_id))
            check_gl_error("glGenFramebuffers dmabuf")
            glBindFramebuffer(GL_FRAMEBUFFER, self.fbo_id.value)
            glFramebufferTexture2D(
                GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D,
                self.texture_id.value, 0,
            )
            check_gl_error("glFramebufferTexture2D dmabuf")

            status = glCheckFramebufferStatus(GL_FRAMEBUFFER)
            if status != GL_FRAMEBUFFER_COMPLETE:
                raise RuntimeError(f"DMA-BUF framebuffer incomplete: {hex(status)}")

            glBindFramebuffer(GL_FRAMEBUFFER, 0)
            glBindTexture(GL_TEXTURE_2D, 0)
        except Exception as exc:
            logger.warning("DMA-BUF FBO creation failed (%dx%d): %s", w, h, exc)
            glBindFramebuffer(GL_FRAMEBUFFER, 0)
            glBindTexture(GL_TEXTURE_2D, 0)
            self._gbm_bo = bo
            self._egl_image = img
            self._egl_display = allocator.egl_display
            self.dmabuf = DmabufExportInfo(
                fourcc=fourcc,
                modifier=0,
                fds=tuple(fds),
                strides=tuple(strides),
                offsets=tuple(offsets),
            )
            self.release()
            return False

        self._gbm_bo = bo
        self._egl_image = img
        self._egl_display = allocator.egl_display
        self.dmabuf = DmabufExportInfo(
            fourcc=fourcc,
            modifier=modifier,
            fds=tuple(fds),
            strides=tuple(strides),
            offsets=tuple(offsets),
        )
        self._initialized = True
        self.is_float = is_float
        self.width = w
        self.height = h
        return True

    def ensure(
        self,
        w: int,
        h: int,
        is_float: bool = True,
        allocator: Optional[GbmDmabufAllocator] = None,
    ):
        """
        Ensure FBO and texture exist and match dimensions w x h and format.

        When ``allocator`` is provided, allocates an explicit-modifier GBM DMA-BUF
        FBO for zero-copy Wayland offload, falling back to ``glTexImage2D`` on
        failure. Standard GL textures reuse existing handles across resizes.
        """
        if w <= 0 or h <= 0:
            return

        if allocator is not None:
            if (
                self._initialized
                and self.dmabuf is not None
                and self.width == w
                and self.height == h
                and self.is_float == is_float
                and self.texture_id.value != 0
                and self.fbo_id.value != 0
            ):
                return
            self.release()
            if self._ensure_dmabuf(w, h, is_float, allocator):
                return
        elif self.dmabuf is not None:
            # Transitioning from DMA-BUF back to a standard GL texture.
            self.release()

        internal_format = GL_RGBA16F if is_float else GL_RGBA8
        data_type = GL_FLOAT if is_float else GL_UNSIGNED_BYTE

        if not self._initialized or self.texture_id.value == 0 or self.fbo_id.value == 0:
            glGenTextures(1, ctypes.byref(self.texture_id))
            check_gl_error("glGenTextures")
            glGenFramebuffers(1, ctypes.byref(self.fbo_id))
            check_gl_error("glGenFramebuffers")
            self._initialized = True
            self.is_float = is_float

            glBindTexture(GL_TEXTURE_2D, self.texture_id.value)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
            check_gl_error("glTexParameteri")

            glTexImage2D(
                GL_TEXTURE_2D, 0, internal_format, w, h, 0,
                GL_RGBA, data_type, None
            )
            check_gl_error("glTexImage2D initial")

            glBindFramebuffer(GL_FRAMEBUFFER, self.fbo_id.value)
            glFramebufferTexture2D(
                GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D,
                self.texture_id.value, 0
            )
            check_gl_error("glFramebufferTexture2D")

            status = glCheckFramebufferStatus(GL_FRAMEBUFFER)
            if status != GL_FRAMEBUFFER_COMPLETE:
                logger.error(f"Error: Framebuffer is not complete: {hex(status)}")
                glBindFramebuffer(GL_FRAMEBUFFER, 0)
                glBindTexture(GL_TEXTURE_2D, 0)
                self.release()
                return

            glBindFramebuffer(GL_FRAMEBUFFER, 0)
            glBindTexture(GL_TEXTURE_2D, 0)
            self.width = w
            self.height = h
        elif self.width != w or self.height != h or self.is_float != is_float:
            # Resize or reformat existing texture without deleting/re-creating IDs!
            self.is_float = is_float
            glBindTexture(GL_TEXTURE_2D, self.texture_id.value)
            glTexImage2D(
                GL_TEXTURE_2D, 0, internal_format, w, h, 0,
                GL_RGBA, data_type, None
            )
            check_gl_error("glTexImage2D resize/reformat")
            glBindTexture(GL_TEXTURE_2D, 0)
            self.width = w
            self.height = h

    def release(self):
        """Free OpenGL, EGL, and GBM resources cleanly."""
        if self.fbo_id and self.fbo_id.value != 0:
            glDeleteFramebuffers(1, ctypes.byref(self.fbo_id))
            self.fbo_id = ctypes.c_uint(0)
        if self.texture_id and self.texture_id.value != 0:
            glDeleteTextures(1, ctypes.byref(self.texture_id))
            self.texture_id = ctypes.c_uint(0)
        if self._egl_image and self._egl_display and gl_bindings.eglDestroyImageKHR:
            try:
                gl_bindings.eglDestroyImageKHR(self._egl_display, self._egl_image)
            except Exception as exc:
                logger.debug("eglDestroyImageKHR failed during release: %s", exc)
        self._egl_image = None
        self._egl_display = None
        if self.dmabuf is not None:
            for fd in self.dmabuf.fds:
                if fd >= 0:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            self.dmabuf = None
        if self._gbm_bo and gl_bindings.gbm_bo_destroy:
            try:
                gl_bindings.gbm_bo_destroy(self._gbm_bo)
            except Exception as exc:
                logger.debug("gbm_bo_destroy failed during release: %s", exc)
        self._gbm_bo = None
        self._initialized = False
        self.width = 0
        self.height = 0


class FramebufferSlot:
    """A single slot in the OpenGL framebuffer ring pool."""
    def __init__(self, index: int):
        self.index = index
        self.resource = GLFramebufferResource()
        self.in_use = False
        self.fence = None


class GLFramebufferPool:
    """
    Ring buffer pool of OpenGL Framebuffer resources with GL fence synchronization.

    Prevents GTK compositor / GPU rendering race conditions (tearing/stuttering) by ensuring
    libmpv only renders into buffers that are not currently being sampled by GTK.
    """
    def __init__(self, size: int = 5):
        self.size = size
        self.slots = [FramebufferSlot(i) for i in range(size)]
        self.dropped_frames = 0
        self.allocation_failures = 0
        self.dmabuf_allocator: Optional[GbmDmabufAllocator] = None

    def acquire(
        self, w: int, h: int, is_float: bool = True, *, use_dmabuf: bool = False
    ) -> FramebufferSlot | None:
        """Acquire an available buffer slot from the ring pool."""
        from .gl_bindings import glDeleteSync
        allocator = self.dmabuf_allocator if use_dmabuf else None
        for slot in self.slots:
            if not slot.in_use:
                slot.in_use = True
                if slot.fence and glDeleteSync:
                    try:
                        glDeleteSync(slot.fence)
                    except Exception:
                        pass
                    slot.fence = None
                slot.resource.ensure(w, h, is_float=is_float, allocator=allocator)
                if not slot.resource._initialized or slot.resource.fbo_id.value == 0:
                    self.allocation_failures += 1
                    slot.in_use = False
                    return None
                return slot

        # Pool exhausted: all buffers are currently held by GTK compositor
        self.dropped_frames += 1
        return None

    def release_buffer(self, slot: FramebufferSlot):
        """Release a buffer slot back to the pool."""
        slot.in_use = False

    def release_all(self):
        """Free all OpenGL resources and sync objects across all slots."""
        from .gl_bindings import glDeleteSync
        for slot in self.slots:
            if slot.fence and glDeleteSync:
                try:
                    glDeleteSync(slot.fence)
                except Exception:
                    pass
                slot.fence = None
            slot.resource.release()
            slot.in_use = False
        if self.dmabuf_allocator is not None:
            self.dmabuf_allocator.close()
            self.dmabuf_allocator = None

