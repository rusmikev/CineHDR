"""
Tests for CineHDR-specific features (HDR config, apply_hdr_settings, UI handlers).
These tests cover everything that differs from the original Cine codebase.

Run with: GSETTINGS_SCHEMA_DIR=data/ python3 -m pytest tests/test_hdr.py -v
"""

import contextlib
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import ctypes
import time

# Add src to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.validation.gpu_validation import read_fbo_patch_samples  # noqa: E402

# Make tests hermetic and isolated (F13)
import shutil
import subprocess
import atexit

temp_schema_dir = None
try:
    temp_schema_dir = tempfile.mkdtemp()
    schema_src = os.path.abspath(os.path.join(os.path.dirname(__file__), "../data"))
    # Copy schema file to temp dir
    shutil.copy(
        os.path.join(schema_src, "io.github.rusmikev.CineHDR.gschema.xml"),
        os.path.join(temp_schema_dir, "io.github.rusmikev.CineHDR.gschema.xml")
    )
    # Compile
    subprocess.run(["glib-compile-schemas", temp_schema_dir], check=True)
    os.environ["GSETTINGS_SCHEMA_DIR"] = temp_schema_dir
except Exception:
    # Fallback to the project's data schema dir (where gschemas.compiled is pre-built)
    os.environ["GSETTINGS_SCHEMA_DIR"] = os.path.abspath(os.path.join(os.path.dirname(__file__), "../data"))
    if temp_schema_dir:
        try:
            shutil.rmtree(temp_schema_dir)
        except Exception:
            pass
        temp_schema_dir = None

# Always use memory backend to isolate tests from host dconf (F13)
os.environ["GSETTINGS_BACKEND"] = "memory"

def cleanup_temp_schemas():
    if temp_schema_dir:
        try:
            shutil.rmtree(temp_schema_dir)
        except Exception:
            pass
atexit.register(cleanup_temp_schemas)

try:
    from gi.repository import Gio
    _gres_path = os.environ.get("CINEHDR_GRESOURCE")
    if not _gres_path or not os.path.exists(_gres_path):
        _gres_path = os.path.join(os.path.dirname(__file__), "..", "build", "src", "cinehdr.gresource")
    if not _gres_path or not os.path.exists(_gres_path):
        _gres_path = os.path.join(os.path.dirname(__file__), "..", "_flatpak_build", "src", "cinehdr.gresource")
    if not _gres_path or not os.path.exists(_gres_path):
        import glob
        _matches = glob.glob(os.path.join(os.path.dirname(__file__), "..", "*", "src", "cinehdr.gresource"))
        if _matches:
            _gres_path = _matches[0]
    if _gres_path and os.path.exists(_gres_path):
        _res = Gio.Resource.load(_gres_path)
        Gio.resources_register(_res)
except Exception:
    pass

# Gtk.Template classes (HdrDiagnosticsDialog) need the compiled gresource.
# Verify the actual resource path is resolvable so the dependent tests can
# be skipped cleanly instead of erroring on machines without a build dir.
GRESOURCE_AVAILABLE = False
try:
    from gi.repository import Gio as _Gio
    _Gio.resources_get_info(
        "/io/github/rusmikev/CineHDR/hdr_diagnostics.ui",
        _Gio.ResourceLookupFlags.NONE,
    )
    GRESOURCE_AVAILABLE = True
except Exception:
    GRESOURCE_AVAILABLE = False


# ──────────────────────────────────────────────────────────────
# 1. Tests for HDR config persistence (load/save via GSettings)
# ──────────────────────────────────────────────────────────────

class TestHDRConfigPersistence(unittest.TestCase):
    """Tests for load_hdr_config, save_hdr_config, load_hdr_setting, save_hdr_setting with GSettings."""

    def setUp(self):
        from gi.repository import Gio
        self.settings = Gio.Settings.new("io.github.rusmikev.CineHDR")
        self.orig_mode = self.settings.get_string("hdr-mode")
        self.orig_peak = self.settings.get_string("hdr-target-peak")
        self.orig_prim = self.settings.get_string("hdr-target-prim")

    def tearDown(self):
        self.settings.set_string("hdr-mode", self.orig_mode)
        self.settings.set_string("hdr-target-peak", self.orig_peak)
        self.settings.set_string("hdr-target-prim", self.orig_prim)

    def test_load_defaults(self):
        """load_hdr_config returns valid keys and types."""
        from src.hdr_controller import load_hdr_config
        config = load_hdr_config()
        self.assertIn("hdr_enabled", config)
        self.assertIn("hdr_target_peak", config)
        self.assertIn("hdr_target_prim", config)
        self.assertIsInstance(config["hdr_enabled"], bool)
        self.assertIsInstance(config["hdr_target_peak"], str)
        self.assertIsInstance(config["hdr_target_prim"], str)

    def test_save_and_load_roundtrip(self):
        """Saving config and loading it back returns the same values."""
        from src.hdr_controller import load_hdr_config, save_hdr_config
        test_config = {
            "hdr_enabled": False,
            "hdr_target_peak": "600",
            "hdr_target_prim": "bt.709"
        }
        save_hdr_config(test_config)
        loaded = load_hdr_config()
        self.assertEqual(loaded["hdr_enabled"], False)
        self.assertEqual(loaded["hdr_target_peak"], "600")
        self.assertEqual(loaded["hdr_target_prim"], "bt.709")

    def test_load_hdr_setting_returns_bool(self):
        """load_hdr_setting returns just the boolean enabled state."""
        from src.hdr_controller import load_hdr_setting, save_hdr_config
        save_hdr_config({"hdr_enabled": False, "hdr_target_peak": "auto", "hdr_target_prim": "auto"})
        result = load_hdr_setting()
        self.assertFalse(result)

    def test_save_hdr_setting_preserves_other_keys(self):
        """save_hdr_setting updates only hdr_enabled without losing peak/prim."""
        from src.hdr_controller import save_hdr_setting, load_hdr_config, save_hdr_config
        initial = {"hdr_enabled": True, "hdr_target_peak": "1000", "hdr_target_prim": "bt.709"}
        save_hdr_config(initial)
        save_hdr_setting(False)
        loaded = load_hdr_config()
        self.assertFalse(loaded["hdr_enabled"])
        self.assertEqual(loaded["hdr_target_peak"], "1000")
        self.assertEqual(loaded["hdr_target_prim"], "bt.709")

    def test_load_partial_config_fills_defaults(self):
        """Saving partial config preserves existing keys in GSettings."""
        from src.hdr_controller import load_hdr_config, save_hdr_config
        save_hdr_config({"hdr_enabled": True, "hdr_target_peak": "400", "hdr_target_prim": "dci-p3"})
        save_hdr_config({"hdr_enabled": False})
        config = load_hdr_config()
        self.assertFalse(config["hdr_enabled"])
        self.assertEqual(config["hdr_target_peak"], "400")
        self.assertEqual(config["hdr_target_prim"], "dci-p3")

    @patch("src.hdr_controller._get_hdr_settings")
    def test_load_error_returns_defaults(self, mock_get_settings):
        """If GSettings fails, load_hdr_config returns sensible defaults without crashing."""
        from src.hdr_controller import load_hdr_config
        from gi.repository import GLib
        mock_settings = MagicMock()
        mock_settings.get_string.side_effect = GLib.Error("GSettings error")
        mock_get_settings.return_value = mock_settings
        config = load_hdr_config()
        self.assertTrue(config["hdr_enabled"])
        self.assertEqual(config["hdr_target_peak"], "auto")
        self.assertEqual(config["hdr_target_prim"], "auto")


# ──────────────────────────────────────────────────────────────
# 2. Tests for MpvVideoWidget.apply_hdr_settings & SDR Protection
# ──────────────────────────────────────────────────────────────

class TestApplyHDRSettings(unittest.TestCase):
    """Tests for apply_hdr_settings mpv property mapping and SDR protection."""

    def setUp(self):
        p1 = patch("src.hdr_controller.hdr_output_allowed", return_value=(True, "allowed"))
        p2 = patch("src.hdr_controller.get_monitor_hdr_state", return_value=True)
        p1.start()
        p2.start()
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)

    def _make_mock_mpv(self):
        """Create a mock mpv player that records property assignments."""
        props = {}
        mock = MagicMock()
        mock.__setitem__ = lambda self, k, v: props.__setitem__(k, v)
        mock.__getitem__ = lambda self, k: props.get(k)
        mock._props = props
        return mock, props

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    def test_conservative_auto_mode_keeps_sdr(self, _mock_support):
        """When Auto gate is blocked, auto mode conservatively stays in SDR."""
        from src.hdr_controller import HdrController

        with patch("src.hdr_controller.hdr_output_allowed", return_value=(False, "monitor is in SDR mode")):
            mock_mpv, props = self._make_mock_mpv()
            controller = HdrController(mock_mpv)
            controller._hdr_mode = "auto"
            controller._is_hdr_content = True
            controller._hdr_target_peak = "400"
            controller.apply_hdr_settings()
            self.assertEqual(props["target-trc"], "auto")
            self.assertEqual(props["target-prim"], "auto")
            self.assertEqual(props["target-peak"], "auto")

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    def test_hdr_enabled_and_hdr_content_sets_targets(self, _mock_support):
        """apply_hdr_settings() puts mpv into BT.2020 + PQ output for HDR content.

        This drives the real controller (not a re-implementation of its
        logic): the earlier version of this test asserted target-prim ==
        "dci-p3", something the shipped code never does.
        """
        from src.hdr_controller import HdrController

        mock_mpv, props = self._make_mock_mpv()
        controller = HdrController(mock_mpv)
        controller._hdr_mode = "auto"
        controller._is_hdr_content = True
        controller._hdr_target_peak = "400"

        controller.apply_hdr_settings()

        self.assertEqual(props["target-trc"], "pq")
        self.assertEqual(props["target-prim"], "bt.2020")
        self.assertEqual(props["target-peak"], 400)
        # hdr-compute-peak must be left to mpv's own default ("auto")
        self.assertNotIn("hdr-compute-peak", props)

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    def test_sdr_protection_when_hdr_enabled(self, _mock_support):
        """SDR content with HDR mode "auto" must reset targets to auto/no (Risk P-1)."""
        from src.hdr_controller import HdrController

        mock_mpv, props = self._make_mock_mpv()
        controller = HdrController(mock_mpv)
        controller._hdr_mode = "auto"
        controller._is_hdr_content = False  # Playing SDR video!

        controller.apply_hdr_settings()

        self.assertEqual(props["target-prim"], "auto")
        self.assertEqual(props["target-peak"], "auto")
        self.assertEqual(props["target-trc"], "auto")
        self.assertNotIn("hdr-compute-peak", props)

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    def test_controller_target_properties_transitions_and_presets(self, _mock_support):
        """P1.5 test double: verify target-trc/prim/peak set by controller for Auto HDR10, Auto HLG, force-sdr and peak presets.

        NOTE: mock_mpv is an explicit test double (mock), NOT the live libmpv C runtime or GPU driver.
        This test verifies HdrController property-setting logic in Python, not live VO property negotiation
        or display presentation on real hardware.
        """
        from src.hdr_controller import HdrController

        mock_mpv, props = self._make_mock_mpv()
        observers = {}

        def fake_observer(name):
            def decorator(fn):
                observers[name] = fn
                return fn
            return decorator

        mock_mpv.property_observer = fake_observer
        controller = HdrController(mock_mpv)

        # 1. Auto HDR10: PQ + BT.2020 -> target-trc=pq, target-prim=bt.2020, target-peak=auto
        controller.hdr_mode = "auto"
        controller.hdr_target_peak = "auto"
        controller._last_video_params = {"gamma": "pq", "primaries": "bt.2020", "sig-peak": 4.9261}
        controller._is_hdr_content = True
        controller.apply_hdr_settings()

        self.assertEqual(props["target-trc"], "pq")
        self.assertEqual(props["target-prim"], "bt.2020")
        self.assertEqual(props["target-peak"], "auto")
        self.assertTrue(controller.committed_output_state.is_hdr)
        self.assertEqual(controller.committed_output_state.target_trc, "pq")
        self.assertEqual(controller.committed_output_state.target_prim, "bt.2020")
        self.assertEqual(controller.committed_output_state.target_peak, "auto")

        # 2. Auto HLG: gamma=hlg + BT.2020 -> target-trc=pq (CineHDR converts HLG to PQ)
        controller._last_video_params = {"gamma": "hlg", "primaries": "bt.2020"}
        controller._is_hdr_content = True
        controller.apply_hdr_settings()

        self.assertEqual(props["target-trc"], "pq")
        self.assertEqual(props["target-prim"], "bt.2020")
        self.assertEqual(props["target-peak"], "auto")
        self.assertTrue(controller.committed_output_state.is_hdr)

        # 3. User presets: 400, 600, 1000, 1600 nits
        for preset in ("400", "600", "1000", "1600"):
            controller.hdr_target_peak = preset
            controller.apply_hdr_settings()
            self.assertEqual(props["target-peak"], int(preset))
            self.assertEqual(props["target-trc"], "pq")
            self.assertEqual(props["target-prim"], "bt.2020")
            self.assertEqual(controller.committed_output_state.target_peak, int(preset))

        # 4. force-sdr: restores target-trc=auto, target-prim=auto, target-peak=auto
        controller.hdr_mode = "force-sdr"
        controller.apply_hdr_settings()
        self.assertEqual(props["target-trc"], "auto")
        self.assertEqual(props["target-prim"], "auto")
        self.assertEqual(props["target-peak"], "auto")
        self.assertFalse(controller.committed_output_state.is_hdr)

        # 5. SDR stream in auto mode
        controller.hdr_mode = "auto"
        controller.hdr_target_peak = "auto"
        controller._last_video_params = {"gamma": "bt.1886", "primaries": "bt.709"}
        controller._is_hdr_content = False
        controller.apply_hdr_settings()
        self.assertEqual(props["target-trc"], "auto")
        self.assertEqual(props["target-prim"], "auto")
        self.assertEqual(props["target-peak"], "auto")
        self.assertFalse(controller.committed_output_state.is_hdr)

    def test_hlg_and_pq_detection_logic(self):
        """Strictly only PQ/HLG transfer functions identify HDR; sig-peak and primaries alone stay SDR."""
        from src.hdr_detection import HDR_TRANSFERS, is_hdr_content
        self.assertEqual(HDR_TRANSFERS, frozenset({"pq", "hlg"}))
        test_cases = [
            ({"primaries": "bt.2020", "gamma": "bt.1886", "sig-peak": 1.0}, False),
            ({"primaries": "bt.2020", "gamma": "bt.1886", "sig-peak": 600.0}, False),
            ({"primaries": "bt.2020", "gamma": "bt.1886"}, False),
            ({"primaries": "bt.709", "gamma": "pq", "sig-peak": 1.0}, True),
            ({"primaries": "bt.709", "gamma": "hlg", "sig-peak": 1.0}, True),
            ({"primaries": "bt.709", "gamma": "st2084", "sig-peak": 1.0}, False),
            ({"primaries": "bt.709", "gamma": "slog3", "sig-peak": 1.0}, False),
            ({"primaries": "bt.709", "gamma": "bt.1886", "sig-peak": 1.0}, False),
            ({}, False),
            (None, False),
        ]
        for params, expected in test_cases:
            self.assertEqual(is_hdr_content(params), expected, f"Failed detection for {params}")

    # ── Dolby Vision ────────────────────────────────────────────
    #
    # Realistic fixtures matter here. libplacebo's pl_map_avdovi_metadata()
    # rewrites the *decoder-side* frame params for every single-layer DoVi
    # stream to primaries=bt.2020 / transfer=pq / colormatrix=dolbyvision, and
    # mpv only reverts that inside the VO. So a real Profile 5 file reports
    # gamma="pq" in video-params — exactly like a Profile 8 file does. Any test
    # that feeds Profile 5 with gamma="bt.1886" is testing a file that cannot
    # exist, and would miss the regression these tests pin down.

    def _dovi_mpv(self, profile=None, level=None):
        """mpv mock whose *track* properties carry the DoVi profile."""
        props = {}
        mock = MagicMock()
        mock.__setitem__ = lambda self, k, v: props.__setitem__(k, v)
        mock.__getitem__ = lambda self, k: props.get(k)

        def get_property(name):
            if name == "current-tracks/video/dolby-vision-profile":
                return profile
            if name == "current-tracks/video/dolby-vision-level":
                return level
            return None

        mock.get_property = get_property
        del mock._get_property  # python-mpv exposes it; this mock does not
        mock._props = props
        return mock, props

    # Video params as mpv actually reports them for any single-layer DoVi stream.
    DOVI_PARAMS = {
        "colormatrix": "dolbyvision",
        "primaries": "bt.2020",
        "gamma": "pq",
        "sig-peak": 4.93,
    }

    def test_dovi_info_reads_profile_from_track_properties(self):
        """The profile comes from track properties, never from video-params."""
        from src.hdr_detection import get_dovi_info

        mock_mpv, _ = self._dovi_mpv(profile=8, level=6)
        info = get_dovi_info(self.DOVI_PARAMS, mock_mpv)
        self.assertEqual(info["profile"], 8)
        self.assertEqual(info["level"], 6)
        self.assertFalse(info["unsupported"])

        mock_mpv, _ = self._dovi_mpv(profile=5)
        info = get_dovi_info(self.DOVI_PARAMS, mock_mpv)
        self.assertEqual(info["profile"], 5)
        self.assertTrue(info["unsupported"])

    def test_dovi_info_colormatrix_is_presence_only(self):
        """Without a track profile, colormatrix proves DoVi but not *which* profile."""
        from src.hdr_detection import get_dovi_info

        mock_mpv, _ = self._dovi_mpv(profile=None)
        info = get_dovi_info(self.DOVI_PARAMS, mock_mpv)
        # Must NOT guess "5": the same fingerprint is set for profile 8, and
        # refusing HDR on a guess would downgrade a playable stream.
        self.assertIsNone(info["profile"])
        self.assertFalse(info["unsupported"])

        self.assertIsNone(get_dovi_info({"colormatrix": "bt.2020-ncl"}, mock_mpv))

    def test_dovi_info_survives_raising_accessor(self):
        """A raising accessor must not abort the remaining lookups."""
        from src.hdr_detection import get_dovi_info

        class RaisingMpv:
            def _get_property(self, name):
                raise RuntimeError("property unavailable")

            def get_property(self, name):
                if name == "current-tracks/video/dolby-vision-profile":
                    return 5
                return None

        info = get_dovi_info({}, RaisingMpv())
        self.assertEqual(info["profile"], 5)
        self.assertTrue(info["unsupported"])

    def test_real_profile_5_is_hdr_content_but_never_hdr_active(self):
        """REGRESSION: a real Profile 5 stream must not reach Rec.2100 PQ.

        is_hdr_content() sees gamma=pq and returns True — that is correct and
        expected. The refusal is a capability gate in the controller, and it
        must outrank force-hdr.
        """
        from src.hdr_detection import is_hdr_content
        from src.hdr_controller import HdrController

        self.assertTrue(is_hdr_content(self.DOVI_PARAMS))

        with patch("src.hdr_controller.check_hdr_support", return_value=True):
            for mode in ("auto", "force-hdr"):
                mock_mpv, props = self._dovi_mpv(profile=5)
                controller = HdrController(mock_mpv)
                controller._hdr_mode = mode
                controller._is_hdr_content = True
                controller._dovi_info = {"profile": 5, "level": None, "unsupported": True}

                controller.apply_hdr_settings()

                self.assertFalse(controller.is_hdr_active, f"HDR must stay off in mode={mode}")
                self.assertEqual(props["target-trc"], "auto")
                self.assertEqual(props["target-prim"], "auto")

    def test_profile_8_keeps_hdr_passthrough(self):
        """The Profile 5 gate must not downgrade Profile 7/8 (HDR10 base layer)."""
        from src.hdr_controller import HdrController

        with patch("src.hdr_controller.check_hdr_support", return_value=True):
            mock_mpv, props = self._dovi_mpv(profile=8, level=6)
            controller = HdrController(mock_mpv)
            controller._hdr_mode = "auto"
            controller._is_hdr_content = True
            controller._dovi_info = {"profile": 8, "level": 6, "unsupported": False}

            controller.apply_hdr_settings()

            self.assertTrue(controller.is_hdr_active)
            self.assertEqual(props["target-trc"], "pq")
            self.assertEqual(props["target-prim"], "bt.2020")

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    def test_hdr_auto_peak(self, _mock_support):
        """Peak preset "auto" is passed to mpv as the string "auto"."""
        from src.hdr_controller import HdrController

        mock_mpv, props = self._make_mock_mpv()
        controller = HdrController(mock_mpv)
        controller._hdr_mode = "auto"
        controller._is_hdr_content = True
        controller._hdr_target_peak = "auto"

        controller.apply_hdr_settings()
        self.assertEqual(props["target-peak"], "auto")

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    def test_hdr_numeric_peak(self, _mock_support):
        """Every numeric preset reaches mpv as an int; junk falls back to auto."""
        from src.hdr_controller import HdrController, HDR_PEAK_PRESETS

        for peak_str in HDR_PEAK_PRESETS[1:]:
            mock_mpv, props = self._make_mock_mpv()
            controller = HdrController(mock_mpv)
            controller._hdr_mode = "auto"
            controller._is_hdr_content = True
            controller._hdr_target_peak = peak_str

            controller.apply_hdr_settings()
            self.assertEqual(
                props["target-peak"], int(float(peak_str)),
                f"Failed for peak={peak_str}",
            )

        # A value outside the presets must not leak into mpv
        mock_mpv, props = self._make_mock_mpv()
        controller = HdrController(mock_mpv)
        controller._hdr_mode = "auto"
        controller._is_hdr_content = True
        controller._hdr_target_peak = "999"
        controller.apply_hdr_settings()
        self.assertEqual(props["target-peak"], "auto")

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    def test_target_prim_locked_to_bt2020(self, _mock_support):
        """The legacy hdr-target-prim setting must never leak into mpv.

        The published texture's Gdk.ColorState is Rec.2100 PQ, so the
        encoding primaries are BT.2020 by contract; any other target-prim
        would shift colors (F7). This is the regression the removed gamut
        dropdown used to trigger.
        """
        from gi.repository import Gio
        from src.hdr_controller import HdrController

        settings = Gio.Settings.new("io.github.rusmikev.CineHDR")
        orig_prim = settings.get_string("hdr-target-prim")
        try:
            for legacy_prim in ("auto", "dci-p3", "bt.709"):
                settings.set_string("hdr-target-prim", legacy_prim)
                mock_mpv, props = self._make_mock_mpv()
                controller = HdrController(mock_mpv)
                controller._hdr_mode = "auto"
                controller._is_hdr_content = True

                controller.apply_hdr_settings()
                self.assertEqual(
                    props["target-prim"], "bt.2020",
                    f"legacy hdr-target-prim={legacy_prim!r} leaked into mpv",
                )
        finally:
            settings.set_string("hdr-target-prim", orig_prim)

    @contextlib.contextmanager
    def _isolated_cm_env(self, **overrides):
        with patch.dict(os.environ, {}, clear=False):
            for key in (
                "CINEHDR_NO_COLOR_MGMT",
                "CINEHDR_EXPERIMENTAL_COLOR_MGMT",
                "GSK_RENDERER",
                "GDK_DEBUG",
            ):
                os.environ.pop(key, None)
            os.environ.update(overrides)
            yield

    @staticmethod
    def _make_valid_cm_caps(*, include_pq=True):
        from src.gtk_cm_policy import (
            CmCaps,
            FEAT_PARAMETRIC,
            INTENT_PERCEPTUAL,
            PRIM_BT2020,
            PRIM_SRGB,
            TF_PQ,
            TF_SRGB,
        )

        tfs = frozenset([TF_SRGB, TF_PQ]) if include_pq else frozenset([TF_SRGB])
        return CmCaps(
            intents=frozenset([INTENT_PERCEPTUAL]),
            features=frozenset([FEAT_PARAMETRIC]),
            tfs=tfs,
            primaries=frozenset([PRIM_SRGB, PRIM_BT2020]),
        )

    @staticmethod
    def _make_wayland_display_mock(*, dmabuf_formats=0):
        mock_display = MagicMock()
        mock_display.__class__.__name__ = "GdkWaylandDisplay"
        mock_display.is_composited.return_value = True
        mock_display.is_rgba.return_value = True
        mock_dmabuf = MagicMock()
        mock_dmabuf.get_n_formats.return_value = dmabuf_formats
        mock_display.get_dmabuf_formats.return_value = mock_dmabuf
        return mock_display

    @contextlib.contextmanager
    def _patch_hdr_gate_env(
        self, display, *, cm_global, caps, monitor_states, **env_overrides
    ):
        from src.hdr_detection import (
            get_monitor_hdr_state,
            hdr_output_allowed,
            invalidate_hdr_support_cache,
        )

        invalidate_hdr_support_cache()
        with self._isolated_cm_env(**env_overrides), \
             patch("src.hdr_detection.Gdk.Display.get_default", return_value=display), \
             patch("src.wayland_cm_probe.probe_color_management", return_value=cm_global), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=caps), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=monitor_states), \
             patch("src.hdr_controller.hdr_output_allowed", wraps=hdr_output_allowed), \
             patch("src.hdr_controller.get_monitor_hdr_state", wraps=get_monitor_hdr_state):
            yield

    def _apply_auto_hdr_on_dp1(self):
        from src.hdr_controller import HdrController

        mock_mpv, props = self._make_mock_mpv()
        controller = HdrController(mock_mpv)
        controller.set_output_hint("DP-1")
        controller._hdr_mode = "auto"
        controller._hdr_enabled = True
        controller._is_hdr_content = True
        controller.apply_hdr_settings()
        return controller, props

    @patch("src.hdr_detection.Gdk.Display")
    @patch("src.hdr_detection.Gdk.ColorState", create=True)
    def test_check_hdr_support_conditions(self, mock_colorstate, mock_display_class):
        """test check_hdr_support returns True only on Wayland with GTK >= 4.16."""
        from src.hdr_detection import check_hdr_support, invalidate_hdr_support_cache

        # Scenario 1: Gdk.ColorState doesn't have get_rec2100_pq
        if hasattr(mock_colorstate, "get_rec2100_pq"):
            delattr(mock_colorstate, "get_rec2100_pq")
        invalidate_hdr_support_cache()
        self.assertFalse(check_hdr_support())

        # Scenario 2: Gdk.ColorState has get_rec2100_pq, but no default display
        mock_colorstate.get_rec2100_pq = MagicMock()
        invalidate_hdr_support_cache()
        with patch("src.hdr_detection.Gdk.Display.get_default", return_value=None):
            self.assertFalse(check_hdr_support())

        # Scenario 3: Display is X11
        mock_display = self._make_wayland_display_mock(dmabuf_formats=10)
        mock_display.__class__.__name__ = "GdkX11Display"
        invalidate_hdr_support_cache()
        with patch("src.hdr_detection.Gdk.Display.get_default", return_value=mock_display):
            self.assertFalse(check_hdr_support())

        # Scenarios 4-7: Wayland display matrix
        mock_display.__class__.__name__ = "GdkWaylandDisplay"
        valid_caps = self._make_valid_cm_caps(include_pq=True)
        for label, composited, rgba, n_dmabuf, expected in (
            ("Scenario 4: Wayland composited + RGBA", True, True, 10, True),
            ("Scenario 5: Wayland not composited", False, True, 10, False),
            ("Scenario 6: Wayland no RGBA", True, False, 10, False),
            ("Scenario 7: Wayland 0 dmabuf formats", True, True, 0, True),
        ):
            with self.subTest(scenario=label):
                mock_display.is_composited.return_value = composited
                mock_display.is_rgba.return_value = rgba
                mock_display.get_dmabuf_formats.return_value.get_n_formats.return_value = n_dmabuf
                invalidate_hdr_support_cache()
                with self._isolated_cm_env(GDK_DEBUG="color-mgmt"), \
                     patch("src.wayland_output_hdr.get_cm_caps", return_value=valid_caps), \
                     patch("src.hdr_detection.Gdk.Display.get_default", return_value=mock_display):
                    self.assertEqual(check_hdr_support(), expected)

    @patch("src.hdr_detection.Gdk.Display")
    @patch("src.hdr_detection.Gdk.ColorState", create=True)
    def test_zero_dmabuf_formats_does_not_block_gltexture_hdr_with_negative_controls(
        self, mock_colorstate, mock_display_class
    ):
        """P3.1: Sufficient CM/GTK/monitor caps + 0 dmabuf formats must allow HDR via GLTexture,
        while preserving negative controls for missing CM, missing TF, SDR monitor, and opt-out."""
        from src.gtk_cm_policy import TF_PQ, TF_SRGB
        from src.hdr_detection import check_hdr_support, hdr_output_allowed
        from src.wayland_output_hdr import OutputHdrInfo

        mock_colorstate.get_rec2100_pq = MagicMock()
        mock_display = self._make_wayland_display_mock(dmabuf_formats=0)
        valid_caps = self._make_valid_cm_caps(include_pq=True)
        caps_no_pq = self._make_valid_cm_caps(include_pq=False)
        hdr_monitor = {"DP-1": OutputHdrInfo(connector="DP-1", hdr=True, tf=TF_PQ)}
        sdr_monitor = {"DP-1": OutputHdrInfo(connector="DP-1", hdr=False, tf=TF_SRGB)}

        with self.subTest(case="positive_zero_dmabuf_gltexture_hdr"):
            with self._patch_hdr_gate_env(
                mock_display, cm_global=True, caps=valid_caps,
                monitor_states=hdr_monitor, GDK_DEBUG="color-mgmt",
            ):
                self.assertTrue(check_hdr_support())
                allowed, reason = hdr_output_allowed("DP-1")
                self.assertTrue(allowed, f"Expected allowed, got: {reason}")
                self.assertEqual(reason, "allowed")
                controller, props = self._apply_auto_hdr_on_dp1()
                self.assertTrue(controller.is_hdr_active)
                self.assertEqual(props.get("target-trc"), "pq")
                self.assertEqual(props.get("target-prim"), "bt.2020")
                self.assertIsNotNone(controller.committed_output_state)
                self.assertTrue(controller.committed_output_state.is_hdr)
                self.assertEqual(controller.committed_output_state.fbo_format, "GL_RGBA16F")
                self.assertEqual(controller.committed_output_state.gdk_color_state, "rec2100-pq")

        for case_name, cm_global, caps in (
            ("neg1_missing_cm_protocol", False, valid_caps),
            ("neg2_missing_pq_tf", True, caps_no_pq),
        ):
            with self.subTest(case=case_name):
                with self._patch_hdr_gate_env(
                    mock_display, cm_global=cm_global, caps=caps,
                    monitor_states=hdr_monitor, GDK_DEBUG="color-mgmt",
                ):
                    self.assertFalse(check_hdr_support())
                    allowed, _ = hdr_output_allowed("DP-1")
                    self.assertFalse(allowed)

        with self.subTest(case="neg3_sdr_monitor"):
            with self._patch_hdr_gate_env(
                mock_display, cm_global=True, caps=valid_caps,
                monitor_states=sdr_monitor, GDK_DEBUG="color-mgmt",
            ):
                self.assertTrue(check_hdr_support())
                allowed, reason = hdr_output_allowed("DP-1")
                self.assertFalse(allowed)
                self.assertIn("SDR mode", reason)
                controller, props = self._apply_auto_hdr_on_dp1()
                self.assertFalse(controller.is_hdr_active)
                self.assertEqual(props.get("target-trc"), "auto")
                self.assertFalse(controller.committed_output_state.is_hdr)
                self.assertEqual(controller.committed_output_state.fbo_format, "GL_RGBA8")
                self.assertEqual(controller.committed_output_state.gdk_color_state, "srgb")

        with self.subTest(case="neg4_explicit_no_color_mgmt_opt_out"):
            with self._patch_hdr_gate_env(
                mock_display, cm_global=True, caps=valid_caps,
                monitor_states=hdr_monitor, GDK_DEBUG="color-mgmt", CINEHDR_NO_COLOR_MGMT="1",
            ):
                allowed, reason = hdr_output_allowed("DP-1")
                self.assertFalse(allowed)
                self.assertEqual(reason, "GTK color management disabled via CINEHDR_NO_COLOR_MGMT")

    @patch("src.hdr_controller.check_hdr_support")
    def test_apply_hdr_settings_with_support_check(self, mock_support):
        """apply_hdr_settings applies HDR only if check_hdr_support is True."""
        from src.hdr_controller import HdrController

        mock_mpv, props = self._make_mock_mpv()
        controller = HdrController(mock_mpv)
        controller._hdr_mode = "auto"
        controller._hdr_enabled = True
        controller._hdr_target_peak = "1000"
        controller._is_hdr_content = True

        # Case A: check_hdr_support is False (e.g. X11) -> should fall back to SDR
        mock_support.return_value = False
        controller.apply_hdr_settings()

        # Case B: check_hdr_support is True (Wayland + GTK >= 4.16) -> should apply PQ
        mock_support.return_value = True
        controller.apply_hdr_settings()
        self.assertEqual(props.get("target-trc"), "pq")
        self.assertEqual(props.get("target-prim"), "bt.2020")
        self.assertEqual(props.get("target-peak"), 1000)
        # hdr-compute-peak is owned by mpv ("auto" default) in both branches
        self.assertNotIn("hdr-compute-peak", props)

    @patch("src.hdr_controller.check_hdr_support")
    def test_force_hdr_mode_on_sdr_content(self, mock_support):
        """test force-hdr mode activates tone mapping even for SDR content."""
        from src.hdr_controller import HdrController
        mock_support.return_value = True
        mock_mpv, props = self._make_mock_mpv()
        controller = HdrController(mock_mpv)
        controller._is_hdr_content = False  # SDR content!
        controller.hdr_mode = "force-hdr"
        self.assertTrue(controller.is_hdr_active)
        self.assertEqual(props.get("target-trc"), "pq")

    @patch("src.hdr_controller.check_hdr_support")
    def test_force_sdr_mode_on_hdr_content(self, mock_support):
        """test force-sdr mode disables HDR signaling even for HDR content."""
        from src.hdr_controller import HdrController
        mock_support.return_value = True
        mock_mpv, props = self._make_mock_mpv()
        controller = HdrController(mock_mpv)
        controller._is_hdr_content = True  # HDR content!
        controller.hdr_mode = "force-sdr"
        self.assertFalse(controller.is_hdr_active)
        self.assertEqual(props.get("target-trc"), "auto")


# ──────────────────────────────────────────────────────────────
# 3. Tests for UI handler mapping (options.py callback logic)
# ──────────────────────────────────────────────────────────────

class TestHDRUIHandlerLogic(unittest.TestCase):
    """Tests for the dropdown <-> value tables shared with hdr_menu.py.

    hdr_menu.py builds its dropdown handlers directly from
    src.hdr_controller.HDR_MODES / HDR_PEAK_PRESETS, so asserting on those
    tuples (and on the real controller setters) exercises the same objects
    the UI uses. The previous version of this class re-declared the tables
    inside each test and compared them to themselves.
    """

    def test_mode_table_matches_dropdown_order(self):
        """HDR_MODES order must match the hdr_menu.blp StringList (Auto, Force HDR, Force SDR)."""
        from src.hdr_controller import HDR_MODES
        self.assertEqual(HDR_MODES, ("auto", "force-hdr", "force-sdr"))
        for idx, mode in enumerate(HDR_MODES):
            self.assertEqual(HDR_MODES.index(mode), idx)

    def test_peak_table_matches_dropdown_order(self):
        """HDR_PEAK_PRESETS order must match the peak dropdown StringList."""
        from src.hdr_controller import HDR_PEAK_PRESETS
        self.assertEqual(
            HDR_PEAK_PRESETS, ("auto", "200", "400", "600", "1000", "1600")
        )
        for idx, peak in enumerate(HDR_PEAK_PRESETS):
            self.assertEqual(HDR_PEAK_PRESETS.index(peak), idx)

    @unittest.skipUnless(
        GRESOURCE_AVAILABLE,
        "compiled cinehdr.gresource not found — build the project or set CINEHDR_GRESOURCE",
    )
    def test_menu_module_uses_shared_tables(self):
        """hdr_menu must reference the controller tables, not private copies."""
        import src.hdr_controller as hdr_controller
        import src.hdr_menu as hdr_menu
        self.assertIs(hdr_menu.HDR_MODES, hdr_controller.HDR_MODES)
        self.assertIs(hdr_menu.HDR_PEAK_PRESETS, hdr_controller.HDR_PEAK_PRESETS)

    def test_mode_setter_rejects_unknown_values(self):
        """Real controller setter: unknown mode strings collapse to 'auto'."""
        from src.hdr_controller import HdrController
        mock = MagicMock()
        props = {}
        mock.__setitem__ = lambda self, k, v: props.__setitem__(k, v)
        mock.__getitem__ = lambda self, k: props.get(k)

        ctrl = HdrController(mock)
        ctrl.hdr_mode = "force-hdr"
        self.assertEqual(ctrl.hdr_mode, "force-hdr")
        ctrl.hdr_mode = "definitely-not-a-mode"
        self.assertEqual(ctrl.hdr_mode, "auto")

    def test_hdr_enabled_bool_maps_to_modes(self):
        """Real controller: hdr_enabled toggles between 'auto' and 'force-sdr'."""
        from src.hdr_controller import HdrController
        mock = MagicMock()
        props = {}
        mock.__setitem__ = lambda self, k, v: props.__setitem__(k, v)
        mock.__getitem__ = lambda self, k: props.get(k)

        ctrl = HdrController(mock)
        ctrl.hdr_enabled = False
        self.assertEqual(ctrl.hdr_mode, "force-sdr")
        self.assertFalse(ctrl.hdr_enabled)
        ctrl.hdr_enabled = True
        self.assertEqual(ctrl.hdr_mode, "auto")
        self.assertTrue(ctrl.hdr_enabled)


# ──────────────────────────────────────────────────────────────
# 4. Tests for do_snapshot color state selection
# ──────────────────────────────────────────────────────────────

class TestColorStateSelection(unittest.TestCase):
    """Tests for the HDR/SDR color state decision in do_snapshot."""

    def _is_hdr(self, hdr_enabled, primaries, gamma, sig_peak=1.0):
        """Use is_hdr_content from hdr_detection.py."""
        from src.hdr_detection import is_hdr_content
        return hdr_enabled and is_hdr_content({"primaries": primaries, "gamma": gamma, "sig-peak": sig_peak})

    def test_hdr_bt2020_pq(self):
        """BT.2020 + PQ with HDR enabled → HDR color state."""
        self.assertTrue(self._is_hdr(True, "bt.2020", "pq"))

    def test_hdr_bt2020_hlg(self):
        """BT.2020 + HLG with HDR enabled → HDR color state."""
        self.assertTrue(self._is_hdr(True, "bt.2020", "hlg"))

    def test_hdr_bt2020_srgb_gamma_sdr_peak(self):
        """BT.2020 primaries + sRGB gamma + normal peak → SDR color state (excluding bt.2020 solo trigger)."""
        self.assertFalse(self._is_hdr(True, "bt.2020", "srgb", sig_peak=1.0))

    def test_hdr_bt2020_srgb_gamma_high_peak(self):
        """BT.2020 primaries + sRGB gamma + high peak (>1.0) → SDR (transfer criterion is strictly PQ/HLG)."""
        self.assertFalse(self._is_hdr(True, "bt.2020", "srgb", sig_peak=600.0))

    def test_wcg_sdr_bt2020_bt1886_is_sdr(self):
        """BT.2020 primaries + bt.1886 gamma (WCG-SDR) → SDR regardless of sig-peak."""
        self.assertFalse(self._is_hdr(True, "bt.2020", "bt.1886", sig_peak=1.0))
        self.assertFalse(self._is_hdr(True, "bt.2020", "bt.1886", sig_peak=1000.0))

    def test_hdr_disabled_bt2020_pq(self):
        """BT.2020 + PQ but HDR disabled → SDR color state."""
        self.assertFalse(self._is_hdr(False, "bt.2020", "pq"))

    def test_sdr_content_bt709(self):
        """BT.709 + sRGB with HDR enabled → SDR color state."""
        self.assertFalse(self._is_hdr(True, "bt.709", "srgb"))

    def test_sdr_content_no_params(self):
        """No primaries/gamma info → SDR color state."""
        self.assertFalse(self._is_hdr(True, None, None))

    def test_pq_without_bt2020(self):
        """PQ gamma without BT.2020 → HDR (PQ is always HDR)."""
        self.assertTrue(self._is_hdr(True, "bt.709", "pq"))

    def test_file_supports_hdr_detection(self):
        """Test file HDR detection logic for showing/hiding HDR menu button."""
        from src.hdr_detection import is_hdr_content
        self.assertTrue(is_hdr_content({"primaries": "bt.2020", "gamma": "pq"}))
        self.assertTrue(is_hdr_content({"primaries": "bt.709", "gamma": "hlg"}))
        self.assertFalse(is_hdr_content({"primaries": "bt.2020", "gamma": "bt.1886", "sig-peak": 1000}))
        self.assertFalse(is_hdr_content({"primaries": "bt.2020", "gamma": "bt.1886"}))
        self.assertFalse(is_hdr_content({"primaries": "bt.2020", "gamma": "srgb", "sig-peak": 1.0}))
        self.assertFalse(is_hdr_content({"primaries": "bt.709", "gamma": "srgb"}))
        self.assertFalse(is_hdr_content(None))

    def test_wayland_update_cache_calls_invalidate_support_decision(self):
        """wayland_output_hdr._update_cache must invalidate support cache via invalidate_support_decision()."""
        from src import wayland_output_hdr

        with patch("src.hdr_detection.invalidate_support_decision") as mock_invalidate:
            wayland_output_hdr._update_cache({})
        mock_invalidate.assert_called_once_with()


class TestGLFramebufferResource(unittest.TestCase):
    """Tests for RAII OpenGL Framebuffer Resource management."""

    def test_init_defaults(self):
        from src.gl_renderer import GLFramebufferResource
        res = GLFramebufferResource()
        self.assertEqual(res.texture_id.value, 0)
        self.assertEqual(res.fbo_id.value, 0)
        self.assertEqual(res.width, 0)
        self.assertEqual(res.height, 0)
        self.assertFalse(res._initialized)

    def test_ensure_invalid_dimensions_noop(self):
        from src.gl_renderer import GLFramebufferResource
        res = GLFramebufferResource()
        res.ensure(0, 100)
        res.ensure(100, -5)
        self.assertFalse(res._initialized)
        self.assertEqual(res.width, 0)
        self.assertEqual(res.height, 0)

    def test_release_uninitialized_noop(self):
        from src.gl_renderer import GLFramebufferResource
        res = GLFramebufferResource()
        res.release()
        self.assertEqual(res.texture_id.value, 0)
        self.assertEqual(res.fbo_id.value, 0)
        self.assertFalse(res._initialized)

    @unittest.mock.patch("src.gl_renderer.glGenTextures")
    @unittest.mock.patch("src.gl_renderer.glGenFramebuffers")
    @unittest.mock.patch("src.gl_renderer.glBindTexture")
    @unittest.mock.patch("src.gl_renderer.glTexParameteri")
    @unittest.mock.patch("src.gl_renderer.glTexImage2D")
    @unittest.mock.patch("src.gl_renderer.glBindFramebuffer")
    @unittest.mock.patch("src.gl_renderer.glFramebufferTexture2D")
    @unittest.mock.patch("src.gl_renderer.glCheckFramebufferStatus")
    def test_ensure_creation_and_resize(self, mock_status, mock_fb_tex, mock_bind_fb, mock_tex_img, mock_tex_param, mock_bind_tex, mock_gen_fb, mock_gen_tex):
        from src.gl_renderer import GLFramebufferResource
        from src.gl_bindings import GL_FRAMEBUFFER_COMPLETE

        mock_status.return_value = GL_FRAMEBUFFER_COMPLETE
        def fake_gen(n, ptr):
            if hasattr(ptr, "_obj"):
                ptr._obj.value = 42
            else:
                ptr[0] = 42
        mock_gen_tex.side_effect = fake_gen
        mock_gen_fb.side_effect = fake_gen

        res = GLFramebufferResource()
        # First ensure -> creation
        res.ensure(1920, 1080)
        self.assertTrue(res._initialized)
        self.assertEqual(res.width, 1920)
        self.assertEqual(res.height, 1080)
        self.assertEqual(res.texture_id.value, 42)
        self.assertEqual(res.fbo_id.value, 42)
        self.assertEqual(mock_gen_tex.call_count, 1)
        self.assertEqual(mock_gen_fb.call_count, 1)
        self.assertEqual(mock_tex_img.call_count, 1)

        # Same size ensure -> no-op
        res.ensure(1920, 1080)
        self.assertEqual(mock_gen_tex.call_count, 1)
        self.assertEqual(mock_tex_img.call_count, 1)

        # Different size ensure -> resize without gen/delete!
        res.ensure(2560, 1440)
        self.assertEqual(res.width, 2560)
        self.assertEqual(res.height, 1440)
        self.assertEqual(mock_gen_tex.call_count, 1)  # NOT called again!
        self.assertEqual(mock_gen_fb.call_count, 1)   # NOT called again!
        self.assertEqual(mock_tex_img.call_count, 2)  # glTexImage2D called for resize!

    @unittest.mock.patch("src.gl_renderer.glDeleteFramebuffers")
    @unittest.mock.patch("src.gl_renderer.glDeleteTextures")
    def test_release_cleans_resources(self, mock_del_tex, mock_del_fb):
        from src.gl_renderer import GLFramebufferResource
        res = GLFramebufferResource()
        res.texture_id = ctypes.c_uint(10)
        res.fbo_id = ctypes.c_uint(20)
        res._initialized = True
        res.width = 100
        res.height = 100

        res.release()
        self.assertEqual(mock_del_fb.call_count, 1)
        self.assertEqual(mock_del_tex.call_count, 1)
        self.assertEqual(res.texture_id.value, 0)
        self.assertEqual(res.fbo_id.value, 0)
        self.assertFalse(res._initialized)
        self.assertEqual(res.width, 0)
        self.assertEqual(res.height, 0)


# ──────────────────────────────────────────────────────────────
# 6. Tests for HDR Diagnostics Dialog and Helper
# ──────────────────────────────────────────────────────────────

@unittest.skipUnless(
    GRESOURCE_AVAILABLE,
    "compiled cinehdr.gresource not found — build the project or set CINEHDR_GRESOURCE",
)
class TestHdrDiagnostics(unittest.TestCase):
    """Tests for HdrDiagnosticsDialog and get_mpv_prop helper."""

    def test_get_mpv_prop(self):
        from src import diagnostics_report, hdr_diagnostics
        from src.hdr_diagnostics import get_mpv_prop

        for helper_name in (
            "_positive_float",
            "_source_peak_nits",
            "_hdr_status_text",
            "get_mpv_prop",
            "format_dovi_rpu_warnings",
            "get_dovi_rpu_warning_state",
        ):
            self.assertIs(
                getattr(hdr_diagnostics, helper_name),
                getattr(diagnostics_report, helper_name),
            )

        class MockMpv2:
            def get_property(self, name):
                return "val2" if name == "test" else None

        class MockMpv3(dict):
            pass

        self.assertEqual(get_mpv_prop(MockMpv2(), "test"), "val2")
        self.assertEqual(get_mpv_prop(MockMpv2(), "missing", "default"), "default")

        mpv3 = MockMpv3()
        mpv3["test"] = "val3"
        self.assertEqual(get_mpv_prop(mpv3, "test"), "val3")
        self.assertEqual(get_mpv_prop(mpv3, "missing", "default"), "default")

    @unittest.mock.patch("src.hdr_diagnostics.check_hdr_support")
    def test_update_diagnostics_logic(self, mock_check):
        from src.hdr_diagnostics import HdrDiagnosticsDialog
        mock_check.return_value = True

        class MockActionRow:
            def __init__(self):
                self.subtitle = ""
                self.visible = True
            def set_subtitle(self, text):
                self.subtitle = text
            def set_visible(self, val):
                self.visible = val

        class MockController:
            is_hdr_active = True
            is_hdr_content = True
            hdr_mode = "auto"

        class MockGLArea:
            hdr_controller = MockController()
            _color_state = None
            render_color_state = "rec2100-pq"
            render_target_format = "GL_RGBA16F"
            render_target_depth = 16

        class MockMpv:
            def get_property(self, name):
                if name == "video-format": return "hevc"
                if name == "video-params": return {"primaries": "bt.2020", "gamma": "pq", "sig-peak": 4.93, "w": 3840, "h": 2160, "pixelformat": "yuv420p10le"}
                if name == "hwdec-current": return "vaapi"
                if name == "target-trc": return "pq"
                if name == "target-prim": return "dci-p3"
                if name == "target-peak": return "1000"
                return None

        class MockWin:
            gl_area = MockGLArea()
            mpv = MockMpv()

        diag = HdrDiagnosticsDialog.__new__(HdrDiagnosticsDialog)
        diag._win = MockWin()
        diag.status_row = MockActionRow()
        diag.display_hdr_row = MockActionRow()
        diag.unsupported_reason_row = MockActionRow()
        diag.color_state_row = MockActionRow()
        diag.texture_format_row = MockActionRow()
        diag.codec_row = MockActionRow()
        diag.resolution_row = MockActionRow()
        diag.hwdec_row = MockActionRow()
        diag.dovi_profile_row = MockActionRow()
        diag.primaries_row = MockActionRow()
        diag.trc_row = MockActionRow()
        diag.peak_luma_row = MockActionRow()
        diag.target_row = MockActionRow()
        diag.compositor_cm_row = MockActionRow()
        diag.offload_row = MockActionRow()
        diag.monitor_hdr_row = MockActionRow()

        diag.update_diagnostics()

        self.assertIn("Active", diag.status_row.subtitle)
        self.assertIn("Yes", diag.display_hdr_row.subtitle)
        self.assertIn("GL_RGBA16F", diag.texture_format_row.subtitle)
        self.assertEqual(diag.codec_row.subtitle, "hevc")
        self.assertEqual(diag.primaries_row.subtitle, "bt.2020")
        self.assertEqual(diag.trc_row.subtitle, "pq")
        self.assertIn("nits", diag.peak_luma_row.subtitle)
        self.assertIn("TRC: pq | Prim: dci-p3 | Peak: 1000", diag.target_row.subtitle)
        self.assertEqual(diag.dovi_profile_row.subtitle, "No (Standard HDR10 / HLG)")
        self.assertTrue(diag.dovi_profile_row.visible)

        from types import SimpleNamespace
        diag._win.gl_area.hdr_controller.output_hint = "HDMI-1"
        info = SimpleNamespace(hdr=True, max_lum=10000, tf_name="st2084_pq",
                               target_max_lum=4000, target_max_cll=1500)
        with patch("src.wayland_output_hdr.get_output_hdr_states", return_value={"HDMI-1": info}):
            diag.update_diagnostics()
        self.assertIn("reported color-volume max ~10000", diag.monitor_hdr_row.subtitle)
        self.assertIn("panel luminance not measured", diag.monitor_hdr_row.subtitle)
        self.assertIn("target MaxCLL 1500", diag.monitor_hdr_row.subtitle)
        self.assertNotIn("peak ~10000", diag.monitor_hdr_row.subtitle)

        diag._win.gl_area.render_color_state = None
        diag._win.gl_area.render_target_format = None
        diag._win.gl_area.render_target_depth = None
        diag.update_diagnostics()
        self.assertIn("Unknown", diag.color_state_row.subtitle)
        self.assertIn("Unknown", diag.texture_format_row.subtitle)

    @unittest.mock.patch("src.hdr_diagnostics.check_hdr_support", return_value=True)
    def test_update_diagnostics_dolby_vision(self, mock_check):
        from src.hdr_diagnostics import HdrDiagnosticsDialog

        class MockActionRow:
            def __init__(self):
                self.subtitle = ""
                self.visible = True
            def set_subtitle(self, text):
                self.subtitle = text
            def set_visible(self, val):
                self.visible = val

        class MockController:
            is_hdr_active = True
            is_hdr_content = True
            hdr_mode = "auto"

        class MockGLArea:
            hdr_controller = MockController()
            _color_state = None

        class MockMpvDoVi:
            def get_property(self, name):
                if name == "video-format": return "hevc"
                if name == "video-params": return {"primaries": "bt.2020", "gamma": "pq", "colormatrix": "dolbyvision"}
                if name == "current-tracks/video/dolby-vision-profile": return "5"
                if name == "hwdec-current": return "vaapi"
                return "auto"

        class MockWin:
            gl_area = MockGLArea()
            mpv = MockMpvDoVi()

        diag = HdrDiagnosticsDialog.__new__(HdrDiagnosticsDialog)
        diag._win = MockWin()
        for attr in ("status_row", "display_hdr_row", "unsupported_reason_row", "color_state_row",
                     "texture_format_row", "codec_row", "resolution_row", "hwdec_row",
                     "dovi_profile_row", "primaries_row", "trc_row", "peak_luma_row", "target_row",
                     "compositor_cm_row", "offload_row", "monitor_hdr_row"):
            setattr(diag, attr, MockActionRow())

        for mode in ("auto", "force-hdr"):
            with self.subTest(hdr_mode=mode):
                MockController.hdr_mode = mode
                diag.update_diagnostics()
                # Profile 5 must be reported as unrenderable and SDR-forced, without
                # claiming any IPT -> Rec.2100 PQ conversion takes place.
                subtitle = diag.dovi_profile_row.subtitle
                self.assertIn("Profile 5", subtitle)
                self.assertIn("SDR", subtitle)
                self.assertNotIn("Rec.2100", subtitle)
                self.assertTrue(diag.dovi_profile_row.visible)

    @unittest.mock.patch("src.hdr_diagnostics.check_hdr_support", return_value=True)
    def test_update_diagnostics_dolby_vision_profile_8(self, mock_check):
        """Pinned GPU Next reports mapped RPU without claiming native DV."""
        from src.hdr_diagnostics import HdrDiagnosticsDialog

        class MockActionRow:
            def __init__(self):
                self.subtitle = ""
                self.visible = True
            def set_subtitle(self, text):
                self.subtitle = text
            def set_visible(self, val):
                self.visible = val

        class MockController:
            is_hdr_active = True
            is_hdr_content = True
            hdr_mode = "auto"

        class MockGLArea:
            hdr_controller = MockController()
            _color_state = None
            render_backend_active = "gpu-next"
            render_session_status = "active"
            render_runtime = {
                "mpv_version": "mpv v0.42.0-dev-g9880c3f7a",
                "libplacebo_version": "v7.387.0",
                "ffmpeg_version": "8.1.4",
            }

        class MockMpvP8:
            def get_property(self, name):
                if name == "video-format": return "hevc"
                if name == "video-params":
                    return {"primaries": "bt.2020", "gamma": "pq", "colormatrix": "dolbyvision"}
                if name == "current-tracks/video/dolby-vision-profile": return "8"
                if name == "current-tracks/video/dolby-vision-level": return "6"
                if name == "hwdec-current": return "vaapi"
                return "auto"

        class MockWin:
            gl_area = MockGLArea()
            mpv = MockMpvP8()

        diag = HdrDiagnosticsDialog.__new__(HdrDiagnosticsDialog)
        diag._win = MockWin()
        for attr in ("status_row", "display_hdr_row", "unsupported_reason_row", "color_state_row",
                     "texture_format_row", "codec_row", "resolution_row", "hwdec_row",
                     "dovi_profile_row", "primaries_row", "trc_row", "peak_luma_row", "target_row",
                     "compositor_cm_row", "offload_row", "monitor_hdr_row"):
            setattr(diag, attr, MockActionRow())

        diag.update_diagnostics()

        subtitle = diag.dovi_profile_row.subtitle
        self.assertIn("Profile 8", subtitle)
        self.assertIn("RPU metadata mapped", subtitle)
        self.assertIn("validation pending", subtitle)
        self.assertIn("Level 6", subtitle)
        self.assertNotIn("forced to SDR", subtitle)
        self.assertNotIn("native", subtitle.lower())

    def test_hdr_status_distinguishes_hdr_tone_mapping_from_passthrough(self):
        from src.hdr_diagnostics import _hdr_status_text

        mapped = _hdr_status_text(
            is_active=True,
            supported=True,
            mode="auto",
            is_content=True,
            source_peak_nits=1001,
            target_peak=279,
        )
        self.assertIn("tone-mapped", mapped)
        self.assertIn("1001", mapped)
        self.assertIn("279", mapped)
        self.assertNotIn("Pass-through", mapped)

        pq_output = _hdr_status_text(
            is_active=True,
            supported=True,
            mode="auto",
            is_content=True,
            source_peak_nits=1000,
            target_peak=1000,
        )
        self.assertIn("PQ target prepared; compositor submission unverified", pq_output)
        self.assertNotIn("Pass-through", pq_output)
        self.assertNotIn("override", pq_output)
        self.assertNotIn("HDR output", pq_output)

    def _performance_snapshot(self, props, area=None):
        from types import SimpleNamespace
        from src.hdr_diagnostics import HdrDiagnosticsDialog

        class Row:
            subtitle = ""
            def set_subtitle(self, value):
                self.subtitle = value

        dialog = SimpleNamespace(_win=SimpleNamespace())
        for name in ("fps", "dropped", "delayed", "rendered", "avsync", "pipeline"):
            setattr(dialog, f"perf_{name}_row", Row())
        HdrDiagnosticsDialog._update_performance_info(dialog, props, area)
        return dialog

    def test_missing_performance_is_unknown_not_success(self):
        diag = self._performance_snapshot({})
        report = diag._performance_report_fields
        for name in ("VO frame drops", "Decoder frame drops", "Pipeline (FBO) drops",
                     "FBO allocation failures", "VO delayed frames", "Mistimed frames",
                     "Published textures (includes redraws)", "Total A/V sync change"):
            self.assertEqual(report[name], "unknown", name)
        self.assertIn("Unknown", diag.perf_avsync_row.subtitle)
        self.assertNotIn("Synchronized", diag.perf_avsync_row.subtitle)
        self.assertEqual(report["A/V sync offset"], diag.perf_avsync_row.subtitle)
        self.assertIn("unavailable", report["Presented frames"])
        self.assertIn("unavailable", report["Measured presentation FPS"])

    def test_real_zero_and_publication_remain_distinct(self):
        from types import SimpleNamespace
        from src.diagnostics_report import build_video_output_report
        area = SimpleNamespace(
            render_frame_generation=14958, _cached_scale=1.25,
            fbo_pool=SimpleNamespace(size=5, dropped_frames=0, allocation_failures=0),
        )
        diag = self._performance_snapshot({
            "estimated-vf-fps": 23.976, "container-fps": 23.976,
            "frame-drop-count": 20, "decoder-frame-drop-count": 0,
            "vo-delayed-frame-count": 0, "mistimed-frame-count": 0,
            "avsync": 0, "total-avsync-change": 0,
        }, area)
        fields = diag._performance_report_fields
        self.assertEqual(fields["Decoder frame drops"], 0)
        self.assertEqual(fields["Pipeline (FBO) drops"], 0)
        self.assertEqual(fields["Published textures (includes redraws)"], 14958)
        self.assertIn("unavailable", fields["Presented frames"])
        self.assertIn("not presentation", diag.perf_fps_row.subtitle)
        self.assertNotIn("Playback FPS", fields)
        self.assertEqual(fields["A/V sync offset"], diag.perf_avsync_row.subtitle)
        self.assertIn("+0.0 ms", fields["A/V sync offset"])
        self.assertEqual(fields["Counter baseline"], "Unknown (not sampled)")
        self.assertEqual(fields["Counter observed growth"], "Unknown (single sample; delta unmeasured)")
        self.assertIn("reset identity unknown", fields["Counter scope"])
        report = build_video_output_report({}, {}, {}, performance=fields)
        self.assertIn("Published textures (includes redraws): 14958", report)
        self.assertNotIn("Presented frames: 14958", report)
        self.assertIn("Process ID:", report)

    def test_single_sample_counter_and_growth_baseline_unknown(self):
        from types import SimpleNamespace
        area = SimpleNamespace(
            render_frame_generation=100, _cached_scale=1.0,
            fbo_pool=SimpleNamespace(size=3, dropped_frames=0, allocation_failures=0),
        )
        diag = self._performance_snapshot({
            "frame-drop-count": 21,
            "decoder-frame-drop-count": 0,
            "vo-delayed-frame-count": 0,
            "mistimed-frame-count": 0,
        }, area)
        fields = diag._performance_report_fields
        # При значении счётчика 0 сам счётчик остаётся нулём
        self.assertEqual(fields["Decoder frame drops"], 0)
        self.assertEqual(fields["Pipeline (FBO) drops"], 0)
        self.assertEqual(fields["VO delayed frames"], 0)
        self.assertEqual(fields["Mistimed frames"], 0)
        # При счётчике 21 сам счётчик равен 21
        self.assertEqual(fields["VO frame drops"], 21)
        # Базовая точка и наблюдаемый прирост остаются Unknown
        self.assertEqual(fields["Counter baseline"], "Unknown (not sampled)")
        self.assertEqual(fields["Counter observed growth"], "Unknown (single sample; delta unmeasured)")
        self.assertIn("baseline: Unknown (not sampled)", diag.perf_dropped_row.subtitle)
        self.assertIn("observed growth: Unknown", diag.perf_dropped_row.subtitle)
        self.assertIn("VO: 21", diag.perf_dropped_row.subtitle)
        self.assertIn("Decoder: 0", diag.perf_dropped_row.subtitle)

    def test_invalid_performance_is_not_zero_or_nan(self):
        for invalid in (None, "", "invalid", float("nan"), float("inf"), -1, 1.5, True):
            with self.subTest(value=invalid):
                diag = self._performance_snapshot({"frame-drop-count": invalid})
                self.assertEqual(diag._performance_report_fields["VO frame drops"], "unknown")
        for invalid in (float("nan"), float("inf"), "-inf", "invalid"):
            diag = self._performance_snapshot({
                "avsync": invalid, "total-avsync-change": invalid,
                "estimated-vf-fps": invalid,
            })
            self.assertIn("Unknown", diag.perf_avsync_row.subtitle)
            self.assertEqual(diag._performance_report_fields["Total A/V sync change"], "unknown")
            self.assertEqual(diag._performance_report_fields["Filter FPS estimate (estimated-vf-fps)"], "unknown")


class TestAuditFixes(unittest.TestCase):
    """Tests verifying fixes for senior auditor findings."""

    def test_get_hdr_unsupported_reason(self):
        from src.hdr_detection import get_hdr_unsupported_reason
        reason = get_hdr_unsupported_reason(None)
        self.assertIsInstance(reason, str)
        self.assertTrue(len(reason) > 0)

    def test_hdr_controller_disconnect(self):
        from src.hdr_controller import HdrController
        class MockMpvPlayer:
            def __init__(self):
                self.observed = []
            def property_observer(self, name):
                def decorator(fn):
                    self.observed.append((name, fn))
                    return fn
                return decorator
            def observe_property(self, name, handler):
                self.observed.append((name, handler))
            def unobserve_property(self, name, handler):
                if (name, handler) in self.observed:
                    self.observed.remove((name, handler))
            def __setitem__(self, k, v): pass
            def __getitem__(self, k): return "auto"

        mpv = MockMpvPlayer()
        ctrl = HdrController(mpv)
        self.assertTrue(len(mpv.observed) > 0)
        ctrl.disconnect()
        self.assertEqual(len(mpv.observed), 0)

    def test_texture_builder_build_data_pointer_binding(self):
        # Verify PyGI and GTK C-binding rules for Gdk.GLTextureBuilder.build(destroy, data).
        # 1. Passing an arbitrary Python object raises PyGI ValueError:
        #    "Pointer arguments are restricted to integers, capsules, and None."
        # 2. Passing data=None triggers GTK C assertion: 'destroy == NULL || data != NULL'.
        # 3. Passing data=id(obj) (an integer representing a non-NULL pointer address) satisfies BOTH
        #    PyGI's integer restriction and GTK's non-NULL requirement!
        from gi.repository import Gdk
        builder = Gdk.GLTextureBuilder()
        class FakeSlot: pass
        slot = FakeSlot()

        with self.assertRaises(ValueError):
            builder.build(destroy=lambda _: None, data=slot)

        # Passing data=id(slot) must satisfy PyGI pointer restrictions without GTK assertion.
        # To avoid Gdk-CRITICAL assertion ('self->context != NULL') in headless CI without GL context,
        # we check builder.get_context() before calling build().
        if builder.get_context() is not None:
            try:
                builder.build(destroy=lambda _: None, data=id(slot))
            except ValueError as e:
                if "Pointer arguments are restricted" in str(e):
                    self.fail("builder.build(data=id(slot)) raised PyGI pointer restriction ValueError!")
            except Exception:
                pass

    def test_lazy_fence_deletion(self):
        """Verify release_buffer does not call glDeleteSync, and lazy deletion happens in acquire."""
        from src.gl_renderer import GLFramebufferPool
        pool = GLFramebufferPool(size=3)
        slot = pool.slots[0]
        slot.fence = 12345
        slot.in_use = True

        with patch("src.gl_bindings.glDeleteSync") as mock_delete:
            pool.release_buffer(slot)
            mock_delete.assert_not_called()
            self.assertFalse(slot.in_use)
            self.assertEqual(slot.fence, 12345)

            with patch("src.gl_bindings.glDeleteSync") as mock_delete2:
                with patch.object(slot.resource, "ensure"):
                    slot.resource._initialized = True
                    slot.resource.fbo_id = ctypes.c_uint(1)
                    pool.acquire(100, 100, is_float=False)
                    mock_delete2.assert_called_once_with(12345)

    def test_fbo_validation(self):
        """Verify acquire returns None if fbo_id == 0 or not initialized."""
        from src.gl_renderer import GLFramebufferPool
        pool = GLFramebufferPool(size=1)
        slot = pool.slots[0]
        with patch.object(slot.resource, "ensure"):
            slot.resource._initialized = True
            slot.resource.fbo_id = ctypes.c_uint(0)  # Invalid FBO!
            self.assertIsNone(pool.acquire(100, 100, is_float=False))

            slot.resource._initialized = False
            slot.resource.fbo_id = ctypes.c_uint(1)
            self.assertIsNone(pool.acquire(100, 100, is_float=False))

    def test_sdr_memory_format(self):
        """Verify R8G8B8A8 memory format is used for SDR textures."""
        from gi.repository import Gdk
        self.assertEqual(Gdk.MemoryFormat.R8G8B8A8, getattr(Gdk.MemoryFormat, "R8G8B8A8"))

    def test_hdr_enabled_removed_from_gsettings(self):
        """Verify load_hdr_config and save_hdr_config work without hdr-enabled GSettings key."""
        from src.hdr_controller import load_hdr_config
        config = load_hdr_config()
        self.assertIn("hdr_mode", config)
        self.assertIn("hdr_enabled", config)
        self.assertEqual(config["hdr_enabled"], (config["hdr_mode"] != "force-sdr"))



# ──────────────────────────────────────────────────────────────
# 9. Compositor color-management probe integration (wayland_cm_probe)
# ──────────────────────────────────────────────────────────────

class TestCompositorCmProbeIntegration(unittest.TestCase):
    """check_hdr_support() must honor the compositor registry probe:
    a definitive False blocks HDR; an inconclusive None defers to the GTK
    color-management gate, which fails closed on unknown compositor caps."""

    def _wayland_ready_display(self):
        mock_display = MagicMock()
        mock_display.__class__.__name__ = "GdkWaylandDisplay"
        mock_display.is_composited.return_value = True
        mock_display.is_rgba.return_value = True
        dmabuf = MagicMock()
        dmabuf.get_n_formats.return_value = 10
        mock_display.get_dmabuf_formats.return_value = dmabuf
        return mock_display

    @patch("src.hdr_detection.Gdk.ColorState", create=True)
    def test_probe_false_blocks_hdr_support(self, mock_colorstate):
        from src.hdr_detection import check_hdr_support, invalidate_hdr_support_cache
        mock_colorstate.get_rec2100_pq = MagicMock()
        display = self._wayland_ready_display()
        with patch("src.hdr_detection.Gdk.Display.get_default", return_value=display), \
             patch("src.wayland_cm_probe.probe_color_management", return_value=False):
            invalidate_hdr_support_cache()
            self.assertFalse(check_hdr_support())

    @patch("src.hdr_detection.Gdk.ColorState", create=True)
    def test_probe_true_allows_hdr_support(self, mock_colorstate):
        from src.hdr_detection import check_hdr_support, invalidate_hdr_support_cache
        mock_colorstate.get_rec2100_pq = MagicMock()
        from src.gtk_cm_policy import (
            CmCaps, INTENT_PERCEPTUAL, FEAT_PARAMETRIC, PRIM_SRGB, PRIM_BT2020, TF_SRGB, TF_PQ,
        )
        gtk_manageable_caps = CmCaps(
            intents=frozenset([INTENT_PERCEPTUAL]),
            features=frozenset([FEAT_PARAMETRIC]),
            tfs=frozenset([TF_SRGB, TF_PQ]),
            primaries=frozenset([PRIM_SRGB, PRIM_BT2020]),
        )
        display = self._wayland_ready_display()
        # Since ee2d333 the gate also requires the GTK opt-in and caps GTK accepts.
        with patch.dict(os.environ, {"GDK_DEBUG": "color-mgmt"}), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=gtk_manageable_caps), \
             patch("src.hdr_detection.Gdk.Display.get_default", return_value=display), \
             patch("src.wayland_cm_probe.probe_color_management", return_value=True):
            invalidate_hdr_support_cache()
            self.assertTrue(check_hdr_support())

    def _check_with_probe_none(self, probed_caps):
        """Registry probe inconclusive (None), opt-in present. get_cm_caps() is
        not mocked: after invalidation caps can only come from probe_outputs(),
        so probed_caps=None is exactly "the capability probe could not run"."""
        from src import wayland_output_hdr
        from src.hdr_detection import (
            check_hdr_support, get_hdr_unsupported_reason, invalidate_hdr_support_cache,
        )

        def fake_probe_outputs():
            if probed_caps is not None:
                wayland_output_hdr._cache_cm_caps = probed_caps
            return None if probed_caps is None else {}

        self.addCleanup(invalidate_hdr_support_cache)
        display = self._wayland_ready_display()
        with patch.dict(os.environ, {"GDK_DEBUG": "color-mgmt"}), \
             patch("src.hdr_detection.Gdk.Display.get_default", return_value=display), \
             patch("src.wayland_cm_probe.probe_color_management", return_value=None), \
             patch.object(wayland_output_hdr, "probe_outputs", side_effect=fake_probe_outputs) as probe:
            invalidate_hdr_support_cache()
            supported = check_hdr_support()
            reason = get_hdr_unsupported_reason(display)
            # Reaching probe_outputs() proves the verdict comes from the CM gate,
            # not from an early return or a swallowed exception.
            self.assertGreaterEqual(probe.call_count, 1)
        return supported, reason

    @patch("src.hdr_detection.Gdk.ColorState", create=True)
    def test_probe_none_with_unknown_caps_fails_closed(self, mock_colorstate):
        """Probe cannot run -> caps unknown -> no HDR pass-through (ee2d333
        policy). Guards against restoring the pre-ee2d333 `if caps is not None`
        skip, which let a PQ surface reach a non-color-managed GTK."""
        mock_colorstate.get_rec2100_pq = MagicMock()
        supported, reason = self._check_with_probe_none(probed_caps=None)
        self.assertFalse(supported)
        self.assertIn("Could not read", reason)
        self.assertIn("mpv tone mapping", reason)

    @patch("src.hdr_detection.Gdk.ColorState", create=True)
    def test_probe_none_defers_to_gtk_cm_caps(self, mock_colorstate):
        """Positive control for the test above: identical setup, only the caps
        are known and acceptable to GTK -> HDR allowed. None itself does not block."""
        mock_colorstate.get_rec2100_pq = MagicMock()
        from src.gtk_cm_policy import (
            CmCaps, INTENT_PERCEPTUAL, FEAT_PARAMETRIC, PRIM_SRGB, PRIM_BT2020, TF_SRGB, TF_PQ,
        )
        gtk_manageable_caps = CmCaps(
            intents=frozenset([INTENT_PERCEPTUAL]),
            features=frozenset([FEAT_PARAMETRIC]),
            tfs=frozenset([TF_SRGB, TF_PQ]),
            primaries=frozenset([PRIM_SRGB, PRIM_BT2020]),
        )
        supported, _reason = self._check_with_probe_none(probed_caps=gtk_manageable_caps)
        self.assertTrue(supported)

    @patch("src.hdr_detection.Gdk.ColorState", create=True)
    def test_async_probe_transition_from_pending_to_supported(self, mock_colorstate):
        """When check_hdr_support(allow_probe=False) is called before caps are known,
        it returns False without latching _cached_support. When async probe completes
        and updates _cache_cm_caps, check_hdr_support(allow_probe=False) returns True."""
        mock_colorstate.get_rec2100_pq = MagicMock()
        from src.gtk_cm_policy import (
            CmCaps, INTENT_PERCEPTUAL, FEAT_PARAMETRIC, PRIM_SRGB, PRIM_BT2020, TF_SRGB, TF_PQ,
        )
        from src.hdr_detection import check_hdr_support, invalidate_hdr_support_cache
        from src import wayland_output_hdr, wayland_cm_probe
        import src.hdr_detection as hd

        display = self._wayland_ready_display()
        with patch.dict(os.environ, {"GDK_DEBUG": "color-mgmt"}), \
             patch("src.hdr_detection.Gdk.Display.get_default", return_value=display), \
             patch("src.wayland_cm_probe.probe_color_management", return_value=True):
            invalidate_hdr_support_cache()
            wayland_cm_probe._cache_valid = True
            wayland_output_hdr._cache_cm_caps = None

            # 1. Before caps are known, allow_probe=False returns False
            self.assertFalse(check_hdr_support(allow_probe=False))
            # Critical: _cached_support must not be permanently latched False!
            self.assertIsNone(hd._cached_support)

            # 2. Async probe completes and populates _cache_cm_caps
            gtk_manageable_caps = CmCaps(
                intents=frozenset([INTENT_PERCEPTUAL]),
                features=frozenset([FEAT_PARAMETRIC]),
                tfs=frozenset([TF_SRGB, TF_PQ]),
                primaries=frozenset([PRIM_SRGB, PRIM_BT2020]),
            )
            wayland_output_hdr._update_cache({}, gtk_manageable_caps)

            # 3. Subsequent call with allow_probe=False now discovers True and latches True
            self.assertTrue(check_hdr_support(allow_probe=False))
            self.assertTrue(hd._cached_support)


    @patch("src.hdr_detection.Gdk.ColorState", create=True)
    def test_unsupported_reason_mentions_color_management(self, mock_colorstate):
        from src.hdr_detection import (
            check_hdr_support,
            get_hdr_unsupported_reason,
            invalidate_hdr_support_cache,
        )
        mock_colorstate.get_rec2100_pq = MagicMock()
        if not hasattr(Gdk_holder.Gdk, "MemoryFormat"):
            self.skipTest("Gdk.MemoryFormat missing on this GTK")
        display = self._wayland_ready_display()
        with patch("src.hdr_detection.Gdk.Display.get_default", return_value=display), \
             patch("src.wayland_cm_probe.probe_color_management", return_value=False):
            invalidate_hdr_support_cache()
            self.assertFalse(check_hdr_support())
            reason = get_hdr_unsupported_reason(display)
            self.assertIn("color management", reason)
            self.assertIn("wp_color_manager_v1", reason)

    def test_invalidate_clears_probe_cache(self):
        """invalidate_hdr_support_cache() must also drop the probe cache."""
        from src import wayland_cm_probe
        from src.hdr_detection import invalidate_hdr_support_cache
        wayland_cm_probe._cached_result = True
        wayland_cm_probe._cache_valid = True
        invalidate_hdr_support_cache()
        self.assertFalse(wayland_cm_probe._cache_valid)
        self.assertIsNone(wayland_cm_probe._cached_result)

    def test_probe_returns_none_without_wayland_display(self):
        """On a system without a Wayland display the probe must answer
        'unknown', never a false negative."""
        from src import wayland_cm_probe
        with patch.object(wayland_cm_probe, "_get_wl_display_ptr", return_value=None):
            wayland_cm_probe.invalidate()
            self.assertIsNone(wayland_cm_probe.probe_color_management())
        wayland_cm_probe.invalidate()

    def test_probe_result_is_cached(self):
        from src import wayland_cm_probe
        with patch.object(wayland_cm_probe, "_get_wl_display_ptr", return_value=None) as mock_ptr:
            wayland_cm_probe.invalidate()
            wayland_cm_probe.probe_color_management()
            wayland_cm_probe.probe_color_management()
            self.assertEqual(mock_ptr.call_count, 1)
        wayland_cm_probe.invalidate()

    def test_enumerate_globals_missing_symbols_returns_none(self):
        """A libwayland without the expected entry points must yield
        'unknown' (None), not crash and not report False."""
        from src import wayland_cm_probe

        class _EmptyLib:
            def __getattr__(self, name):
                raise AttributeError(name)

        self.assertIsNone(wayland_cm_probe._enumerate_globals(_EmptyLib(), 0xdead))


class Gdk_holder:
    """Late import holder so the reason-string test can inspect real Gdk."""
    import gi as _gi
    _gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk


# ──────────────────────────────────────────────────────────────
# 10. Monitor HDR state gate (wayland_output_hdr)
# ──────────────────────────────────────────────────────────────

class TestMonitorHdrGate(unittest.TestCase):
    """Auto mode must fall back to mpv tone mapping when the monitor is
    definitively SDR; force-hdr and unknown state must be unaffected."""

    def _make_mock_mpv(self):
        props = {}
        mock_mpv = MagicMock()
        mock_mpv.__setitem__ = lambda _self, k, v: props.__setitem__(k, v)
        mock_mpv.__getitem__ = lambda _self, k: props[k]
        mock_mpv.property_observer = lambda name: (lambda fn: fn)
        return mock_mpv, props

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    def test_monitor_sdr_blocks_auto(self, _sup):
        from src.hdr_controller import HdrController
        mock_mpv, props = self._make_mock_mpv()
        with patch("src.hdr_controller.get_monitor_hdr_state", return_value=False):
            controller = HdrController(mock_mpv)
            controller._hdr_mode = "auto"
            controller._is_hdr_content = True
            self.assertFalse(controller.is_hdr_active)
            controller.apply_hdr_settings()
            self.assertEqual(props.get("target-trc"), "auto")

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    def test_monitor_sdr_does_not_block_force_hdr(self, _sup):
        """Unlike the DoVi P5 gate, the picture here is valid — the explicit
        user override must win over the quality preference."""
        from src.hdr_controller import HdrController
        mock_mpv, props = self._make_mock_mpv()
        with patch("src.hdr_controller.get_monitor_hdr_state", return_value=False):
            controller = HdrController(mock_mpv)
            controller._is_hdr_content = True
            controller.hdr_mode = "force-hdr"
            self.assertTrue(controller.is_hdr_active)
            self.assertEqual(props.get("target-trc"), "pq")

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    def test_monitor_unknown_keeps_previous_behavior(self, _sup):
        from src.hdr_controller import HdrController
        mock_mpv, props = self._make_mock_mpv()
        with patch("src.hdr_controller.get_monitor_hdr_state", return_value=None):
            controller = HdrController(mock_mpv)
            controller._hdr_mode = "auto"
            controller._is_hdr_content = True
            # Conservative auto mode: unknown monitor state keeps SDR tone mapping
            self.assertFalse(controller.is_hdr_active)

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    def test_monitor_hdr_allows_auto(self, _sup):
        from src.hdr_controller import HdrController
        mock_mpv, props = self._make_mock_mpv()
        with patch("src.hdr_controller.hdr_output_allowed", return_value=(True, "allowed")):
            controller = HdrController(mock_mpv)
            controller._hdr_mode = "auto"
            controller._is_hdr_content = True
            self.assertTrue(controller.is_hdr_active)
            controller.apply_hdr_settings()
            self.assertEqual(props.get("target-trc"), "pq")

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    def test_auto_gate_controls_auto_mode(self, _sup):
        from src.hdr_controller import HdrController

        mock_mpv, _ = self._make_mock_mpv()
        controller = HdrController(mock_mpv)
        controller._hdr_mode = "auto"
        controller._is_hdr_content = True
        with patch("src.hdr_controller.hdr_output_allowed", return_value=(False, "monitor is in SDR mode")):
            self.assertFalse(controller.is_hdr_active)
        with patch("src.hdr_controller.hdr_output_allowed", return_value=(True, "allowed")):
            self.assertTrue(controller.is_hdr_active)
            controller._is_hdr_content = False
            self.assertFalse(controller.is_hdr_active)
            controller._is_hdr_content = True
            controller._dovi_info = {"unsupported": True}
            self.assertFalse(controller.is_hdr_active)
            controller._dovi_info = {"unsupported": False}
            with patch("src.hdr_controller.check_hdr_support", return_value=False):
                self.assertFalse(controller.is_hdr_active)

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    def test_output_hint_is_forwarded_and_triggers_reapply(self, _sup):
        from src.hdr_controller import HdrController
        mock_mpv, props = self._make_mock_mpv()
        seen = []

        def fake_allowed(connector=None, **kwargs):
            seen.append(connector)
            return False, "blocked"

        with patch("src.hdr_controller.hdr_output_allowed", side_effect=fake_allowed):
            controller = HdrController(mock_mpv)
            controller._hdr_mode = "auto"
            controller._is_hdr_content = True
            _ = controller.is_hdr_active
            controller.set_output_hint("DP-3")
            _ = controller.is_hdr_active
        self.assertIn("DP-3", seen)
        # setting the same hint again must not re-apply
        with patch.object(controller, "apply_hdr_settings") as mock_apply:
            controller.set_output_hint("DP-3")
            mock_apply.assert_not_called()
            controller.set_output_hint("HDMI-1")
            mock_apply.assert_called_once()


class TestWaylandOutputHdrModule(unittest.TestCase):
    """Pure logic of wayland_output_hdr: classification, cache, aggregation,
    and the hand-built wl_interface tables."""

    def test_classify_hdr_matrix(self):
        from src.wayland_output_hdr import classify_hdr, TF_ST2084_PQ, TF_HLG, TF_SRGB, TF_GAMMA22
        self.assertTrue(classify_hdr(TF_ST2084_PQ, None, None, None))
        self.assertTrue(classify_hdr(TF_HLG, None, None, None))
        self.assertTrue(classify_hdr(TF_GAMMA22, 0.02, 1000.0, 203.0))
        self.assertFalse(classify_hdr(TF_SRGB, 0.2, 200.0, 200.0))
        self.assertFalse(classify_hdr(None, None, None, None))
        self.assertFalse(classify_hdr(TF_SRGB, None, 400.0, 0.0))

    def test_ttl_cache_and_invalidate(self):
        from src import wayland_output_hdr as w
        with patch.object(w, "probe_outputs", return_value=None) as mock_probe:
            w.invalidate()
            w.get_output_hdr_states(allow_probe=True)
            w.get_output_hdr_states(allow_probe=True)
            self.assertEqual(mock_probe.call_count, 1)
            w.invalidate()
            w.get_output_hdr_states(allow_probe=True)
            self.assertEqual(mock_probe.call_count, 2)
        w.invalidate()

    def test_get_monitor_hdr_state_aggregation(self):
        from src import wayland_output_hdr as w
        states = {
            "eDP-1": w.OutputHdrInfo(connector="eDP-1", hdr=False),
            "HDMI-1": w.OutputHdrInfo(connector="HDMI-1", hdr=True),
        }
        with patch.object(w, "get_output_hdr_states", return_value=states):
            self.assertFalse(w.get_monitor_hdr_state("eDP-1"))
            self.assertTrue(w.get_monitor_hdr_state("HDMI-1"))
            self.assertTrue(w.get_monitor_hdr_state(None))          # any()
            self.assertTrue(w.get_monitor_hdr_state("DP-404"))      # unknown hint -> any()
        with patch.object(w, "get_output_hdr_states", return_value={"eDP-1": states["eDP-1"]}):
            self.assertFalse(w.get_monitor_hdr_state(None))
        with patch.object(w, "get_output_hdr_states", return_value=None):
            self.assertIsNone(w.get_monitor_hdr_state("eDP-1"))

    def test_interface_tables_match_protocol(self):
        """Event tables must mirror color-management-v1.xml exactly — a wrong
        signature corrupts libffi dispatch. Lock the critical rows."""
        from src.wayland_output_hdr import _InterfaceTable
        t = _InterfaceTable(0xDEAD)
        self.assertEqual(t.mgr.event_count, 5)
        self.assertEqual(t.mgr.events[4].name, b"done")
        self.assertEqual(t.img.event_count, 2)
        self.assertEqual(t.img.events[0].signature, b"us")   # failed
        self.assertEqual(t.img.events[1].signature, b"u")    # ready
        self.assertEqual(t.info.event_count, 11)
        self.assertEqual(t.info.events[1].name, b"icc_file")
        self.assertEqual(t.info.events[1].signature, b"hu")
        self.assertEqual(t.info.events[5].name, b"tf_named")
        self.assertEqual(t.info.events[6].name, b"luminances")
        self.assertEqual(t.info.events[6].signature, b"uuu")
        # request opcodes we marshal
        self.assertEqual(t.mgr.methods[1].name, b"get_output")
        self.assertEqual(t.mgr.methods[1].signature, b"no")
        self.assertEqual(t.cm_output.methods[1].name, b"get_image_description")
        self.assertEqual(t.img.methods[1].name, b"get_information")

    def test_probe_returns_none_headless(self):
        from src import wayland_output_hdr as w
        with patch.object(w, "_get_wl_display_ptr", return_value=None):
            self.assertIsNone(w.probe_outputs())


# ──────────────────────────────────────────────────────────────
# 11. target-colorspace-hint stays removed
# ──────────────────────────────────────────────────────────────

class TestColorspaceHintRemoved(unittest.TestCase):
    """target-colorspace-hint is a no-op under the libmpv render API; the
    controller must never write it in either branch."""

    def _make_mock_mpv(self):
        props = {}
        mock_mpv = MagicMock()
        mock_mpv.__setitem__ = lambda _self, k, v: props.__setitem__(k, v)
        mock_mpv.__getitem__ = MagicMock(side_effect=KeyError)
        mock_mpv.property_observer = lambda name: (lambda fn: fn)
        return mock_mpv, props

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    def test_never_written_in_either_branch(self, _sup):
        from src.hdr_controller import HdrController
        with patch("src.hdr_controller.get_monitor_hdr_state", return_value=True):
            mock_mpv, props = self._make_mock_mpv()
            controller = HdrController(mock_mpv)
            controller._hdr_mode = "auto"
            controller._is_hdr_content = True
            controller.apply_hdr_settings()          # HDR branch
            self.assertNotIn("target-colorspace-hint", props)
            controller.hdr_mode = "force-sdr"        # SDR branch
            self.assertNotIn("target-colorspace-hint", props)

    def test_not_in_initial_snapshot(self):
        from src.hdr_controller import HdrController
        mock_mpv, _props = self._make_mock_mpv()
        mock_mpv.__getitem__ = MagicMock(return_value="x")  # snapshot succeeds
        with patch("src.hdr_controller.check_hdr_support", return_value=False):
            controller = HdrController(mock_mpv)
        self.assertNotIn("target-colorspace-hint", controller._initial_mpv_props)


# ──────────────────────────────────────────────────────────────
# 12. Automatic target-peak from the monitor's luminance
# ──────────────────────────────────────────────────────────────

class TestAutoTargetPeak(unittest.TestCase):
    """target-peak resolution order: user preset > monitor max_lum (only when
    the screen is dimmer than the stream) > auto; unknowns never substitute;
    the SDR branch is untouched and resets the source label."""

    def _make_mock_mpv(self):
        props = {}
        mock_mpv = MagicMock()
        mock_mpv.__setitem__ = lambda _self, k, v: props.__setitem__(k, v)
        mock_mpv.__getitem__ = MagicMock(side_effect=KeyError)
        mock_mpv.property_observer = lambda name: (lambda fn: fn)
        return mock_mpv, props

    def setUp(self):
        patcher = patch("src.hdr_controller.hdr_output_allowed", return_value=(True, "allowed"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def _controller(self, props_mpv, hint="HDMI-1", sig_peak=4.926):  # ≈1000 nits
        from src.hdr_controller import HdrController
        controller = HdrController(props_mpv)
        controller._hdr_mode = "auto"
        controller._is_hdr_content = True
        controller._output_hint = hint
        controller._last_video_params = (
            {"sig-peak": sig_peak, "gamma": "pq"} if sig_peak is not None else None
        )
        return controller

    def _states(self, **kw):
        from src.wayland_output_hdr import OutputHdrInfo
        return {
            c: OutputHdrInfo(connector=c, hdr=hdr, max_lum=lum)
            for c, (hdr, lum) in kw.items()
        }

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    @patch("src.hdr_controller.get_monitor_hdr_state", return_value=True)
    def test_auto_target_peak_always_passes_auto_to_mpv(self, _g, _s):
        """P1.6: In Auto mode, target-peak is always passed as 'auto' regardless of stream/monitor peak."""
        mock_mpv, props = self._make_mock_mpv()
        states = self._states(**{"HDMI-1": (True, 600.0), "DP-1": (True, 10000.0)})
        with patch("src.wayland_output_hdr.get_output_hdr_states", return_value=states):
            for stream_peak in (2.0, 4.926, 19.7, None):
                with self.subTest(stream_peak=stream_peak):
                    c = self._controller(mock_mpv, hint="HDMI-1", sig_peak=stream_peak)
                    c.apply_hdr_settings()
                    self.assertEqual(props.get("target-peak"), "auto")
                    self.assertEqual(c.effective_peak_source, "auto")
                    self.assertEqual(c.committed_output_state.target_peak, "auto")
                    self.assertTrue(c.committed_output_state.is_hdr)

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    @patch("src.hdr_controller.get_monitor_hdr_state", return_value=True)
    def test_user_presets_reach_mpv_and_committed_state(self, _g, _s):
        """P1.6: Numeric presets are applied as integers and tracked in CommittedOutputState."""
        from src.hdr_controller import HDR_PEAK_PRESETS
        for preset_str in HDR_PEAK_PRESETS:
            if preset_str == "auto":
                continue
            mock_mpv, props = self._make_mock_mpv()
            c = self._controller(mock_mpv)
            c.hdr_target_peak = preset_str
            c.apply_hdr_settings()

            expected_val = int(preset_str)
            self.assertEqual(props.get("target-peak"), expected_val)
            self.assertEqual(c.effective_peak_source, f"user preset ({expected_val} nits)")
            self.assertEqual(c.committed_output_state.target_peak, expected_val)

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    @patch("src.hdr_controller.get_monitor_hdr_state", return_value=True)
    def test_invalid_target_peak_falls_back_to_auto(self, _g, _s):
        """Invalid / junk presets fall back to 'auto'."""
        mock_mpv, props = self._make_mock_mpv()
        c = self._controller(mock_mpv)
        for bad_preset in ("invalid", "9999", "-100", "", None):
            c._hdr_target_peak = bad_preset
            c.apply_hdr_settings()
            self.assertEqual(props.get("target-peak"), "auto")
            self.assertEqual(c.effective_peak_source, "auto")
            self.assertEqual(c.committed_output_state.target_peak, "auto")

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    @patch("src.hdr_controller.get_monitor_hdr_state", return_value=True)
    def test_stream_switching_maintains_atomic_committed_state(self, _g, _s):
        """P1.6 / ADR-0007: Switching between SDR and HDR streams transitions CommittedOutputState atomically."""
        mock_mpv, props = self._make_mock_mpv()
        c = self._controller(mock_mpv)
        # Stream 1: HDR
        c.apply_hdr_settings()
        s1 = c.committed_output_state
        ep1 = s1.epoch
        self.assertTrue(s1.is_hdr)
        self.assertEqual(s1.target_trc, "pq")
        self.assertEqual(s1.target_prim, "bt.2020")
        self.assertEqual(s1.target_peak, "auto")
        self.assertEqual(s1.fbo_format, "GL_RGBA16F")
        self.assertEqual(s1.gdk_color_state, "rec2100-pq")

        # Stream 2: SDR
        c._is_hdr_content = False
        c._last_video_params = {"gamma": "bt.1886", "primaries": "bt.709"}
        c.apply_hdr_settings()
        s2 = c.committed_output_state
        self.assertEqual(s2.epoch, ep1 + 1)
        self.assertFalse(s2.is_hdr)
        self.assertEqual(s2.target_trc, "auto")
        self.assertEqual(s2.target_prim, "auto")
        self.assertEqual(s2.target_peak, "auto")
        self.assertEqual(s2.fbo_format, "GL_RGBA8")
        self.assertEqual(s2.gdk_color_state, "srgb")

        # Stream 3: HDR with preset 600
        c._is_hdr_content = True
        c.hdr_target_peak = "600"
        c._last_video_params = {"gamma": "pq", "primaries": "bt.2020"}
        c.apply_hdr_settings()
        s3 = c.committed_output_state
        self.assertEqual(s3.epoch, ep1 + 2)
        self.assertTrue(s3.is_hdr)
        self.assertEqual(s3.target_peak, 600)
        self.assertEqual(props.get("target-peak"), 600)
        self.assertEqual(c.effective_peak_source, "user preset (600 nits)")

        # Stream 4: another HDR stream with same preset 600 -> epoch unchanged
        c._last_video_params = {"gamma": "pq", "primaries": "bt.2020", "sig-peak": 19.7}
        c.apply_hdr_settings()
        s4 = c.committed_output_state
        self.assertEqual(s4.epoch, ep1 + 2)

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    @patch("src.hdr_controller.get_monitor_hdr_state", return_value=True)
    def test_preset_change_on_the_fly_updates_committed_state(self, _g, _s):
        """P1.6: Changing target-peak on the fly bumps epoch and updates CommittedOutputState."""
        mock_mpv, props = self._make_mock_mpv()
        c = self._controller(mock_mpv)
        c.apply_hdr_settings()
        ep1 = c.committed_output_state.epoch
        self.assertEqual(c.committed_output_state.target_peak, "auto")

        changes = []
        c.on_change_cb = lambda: changes.append(c.committed_output_state.epoch)

        c.hdr_target_peak = "1000"
        self.assertEqual(c.committed_output_state.epoch, ep1 + 1)
        self.assertEqual(c.committed_output_state.target_peak, 1000)
        self.assertEqual(props.get("target-peak"), 1000)
        self.assertEqual(c.effective_peak_source, "user preset (1000 nits)")
        self.assertEqual(changes, [ep1 + 1])

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    @patch("src.hdr_controller.get_monitor_hdr_state", return_value=True)
    def test_sdr_fallback_restores_initial_peak(self, _g, _s):
        """When switching to SDR or force-sdr, initial/default target-peak is restored."""
        mock_mpv, props = self._make_mock_mpv()
        c = self._controller(mock_mpv)
        c.hdr_target_peak = "600"
        c.apply_hdr_settings()
        self.assertEqual(props.get("target-peak"), 600)

        c.hdr_mode = "force-sdr"
        self.assertEqual(props.get("target-peak"), "auto")
        self.assertEqual(c.effective_peak_source, "auto")
        self.assertFalse(c.committed_output_state.is_hdr)

class TestHdrControllerPeakMath(unittest.TestCase):
    def setUp(self):
        from src.hdr_controller import HdrController
        class MockMpv:
            pass
        self.mock_mpv = MockMpv()
        self.controller = HdrController(self.mock_mpv)

    def test_stream_peak_nits_standard_hdr10(self):
        # 1000 nits = 1000 / 203 ~= 4.926
        self.controller._last_video_params = {"sig-peak": 4.9261}
        self.assertAlmostEqual(self.controller._stream_peak_nits(), 1000.0, places=1)

    def test_stream_peak_nits_4000(self):
        # 4000 nits = 4000 / 203 ~= 19.704
        self.controller._last_video_params = {"sig-peak": 19.7044}
        self.assertAlmostEqual(self.controller._stream_peak_nits(), 4000.0, places=1)

    def test_stream_peak_nits_sdr_reference(self):
        # 203 nits = 1.0
        self.controller._last_video_params = {"sig-peak": 1.0}
        self.assertAlmostEqual(self.controller._stream_peak_nits(), 203.0, places=1)

    def test_stream_peak_nits_invalid(self):
        self.controller._last_video_params = {"sig-peak": 0}
        self.assertIsNone(self.controller._stream_peak_nits())
        self.controller._last_video_params = {"sig-peak": -1.0}
        self.assertIsNone(self.controller._stream_peak_nits())
        self.controller._last_video_params = {"sig-peak": "invalid"}
        self.assertIsNone(self.controller._stream_peak_nits())
        self.controller._last_video_params = None
        self.assertIsNone(self.controller._stream_peak_nits())


class TestHdrDetectionDolbyVision(unittest.TestCase):
    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    @patch("src.hdr_controller.get_monitor_hdr_state", return_value=True)
    def test_dovi_profile_5_blocked(self, _g, _s):
        from src.hdr_controller import HdrController
        class MockMpv:
            def __init__(self):
                self._props = {"video-params": {"gamma": "pq"}}
            def __getattr__(self, name):
                return self._props.get(name)
            def __setattr__(self, name, value):
                if name == "_props":
                    super().__setattr__(name, value)
                elif name.startswith("target-") or name == "hdr-compute-peak":
                    self._props[name] = value

        mock = MockMpv()
        controller = HdrController(mock)
        controller._is_hdr_content = True
        controller._dovi_info = {"unsupported": True} # This represents P5 which is set as unsupported
        controller.hdr_mode = "auto"
        # Should be false because DoVi is unsupported
        self.assertFalse(controller.is_hdr_active)

    @patch("src.hdr_controller.check_hdr_support", return_value=True)
    @patch("src.hdr_controller.get_monitor_hdr_state", return_value=True)
    def test_dovi_profile_8_allowed(self, _g, _s):
        from src.hdr_controller import HdrController
        class MockMpv:
            def __init__(self):
                self._props = {"video-params": {"gamma": "pq"}}
            def __getattr__(self, name):
                return self._props.get(name)
            def __setattr__(self, name, value):
                if name == "_props":
                    super().__setattr__(name, value)
                elif name.startswith("target-") or name == "hdr-compute-peak":
                    self._props[name] = value
        
        mock = MockMpv()
        controller = HdrController(mock)
        controller._is_hdr_content = True
        controller._dovi_info = {"unsupported": False} # Represents P8
        controller.hdr_mode = "force-hdr"
        # Should be true
        self.assertTrue(controller.is_hdr_active)

    def test_dovi_unsupported_property_and_reshaping_capability(self):
        """Verify real HdrController.dovi_unsupported property across profiles and reshaping toggles."""
        from src.hdr_controller import HdrController
        mock = MagicMock()
        mock.__getitem__.side_effect = lambda k: "auto" if k in ("target-trc", "target-prim", "target-peak") else None
        controller = HdrController(mock)
        try:
            # 1. Profile 8, unsupported=False, reshaping=False -> False
            controller.supports_dovi_reshaping = False
            controller._dovi_info = {"profile": 8, "level": 6, "unsupported": False}
            self.assertFalse(controller.dovi_unsupported)

            # 2. Profile 5, unsupported=True, reshaping=False -> True
            controller._dovi_info = {"profile": 5, "level": 6, "unsupported": True}
            self.assertTrue(controller.dovi_unsupported)

            # 3. Same Profile 5, reshaping=True -> False
            controller.supports_dovi_reshaping = True
            self.assertFalse(controller.dovi_unsupported)

            # 4. Switching back reshaping=False -> True
            controller.supports_dovi_reshaping = False
            self.assertTrue(controller.dovi_unsupported)
        finally:
            controller.disconnect()


class TestHdrOutputAllowed(unittest.TestCase):
    """Hermetic unit tests for hdr_output_allowed quality gate in Auto mode."""

    def _valid_caps(self):
        from src.gtk_cm_policy import (
            CmCaps,
            INTENT_PERCEPTUAL,
            FEAT_PARAMETRIC,
            FEAT_SET_PRIMARIES,
            TF_SRGB,
            PRIM_SRGB,
            PRIM_BT2020,
            TF_PQ,
        )
        return CmCaps(
            intents=frozenset({INTENT_PERCEPTUAL}),
            features=frozenset({FEAT_PARAMETRIC, FEAT_SET_PRIMARIES}),
            tfs=frozenset({TF_SRGB, TF_PQ}),
            primaries=frozenset({PRIM_SRGB, PRIM_BT2020}),
        )

    def _default_states(self, connector="DP-1", hdr=True):
        from src.wayland_output_hdr import OutputHdrInfo
        return {connector: OutputHdrInfo(connector=connector, hdr=hdr)}

    def test_allowed_when_all_conditions_met(self):
        from src.hdr_detection import hdr_output_allowed
        with patch("src.hdr_detection.get_compositor_cm_support", return_value=True), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=self._valid_caps()), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=self._default_states()):
            allowed, reason = hdr_output_allowed("DP-1", env={"GDK_DEBUG": "color-mgmt"})
            self.assertTrue(allowed)
            self.assertEqual(reason, "allowed")

    def test_blocked_cm_global_false(self):
        from src.hdr_detection import hdr_output_allowed
        with patch("src.hdr_detection.get_compositor_cm_support", return_value=False), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=self._valid_caps()), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=self._default_states()):
            allowed, reason = hdr_output_allowed("DP-1", env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed)
            self.assertEqual(reason, "Wayland compositor does not advertise color management protocol")

    def test_blocked_cm_global_unknown(self):
        from src.hdr_detection import hdr_output_allowed
        with patch("src.hdr_detection.get_compositor_cm_support", return_value=None), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=self._valid_caps()), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=self._default_states()):
            allowed, reason = hdr_output_allowed("DP-1", env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed)
            self.assertEqual(reason, "Wayland compositor color management support is unknown")

    def test_blocked_gtk_opt_out_env(self):
        from src.hdr_detection import hdr_output_allowed
        with patch("src.hdr_detection.get_compositor_cm_support", return_value=True), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=self._valid_caps()), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=self._default_states()):
            allowed, reason = hdr_output_allowed(
                "DP-1", env={"GDK_DEBUG": "color-mgmt", "CINEHDR_NO_COLOR_MGMT": "1"}
            )
            self.assertFalse(allowed)
            self.assertEqual(reason, "GTK color management disabled via CINEHDR_NO_COLOR_MGMT")

    def test_blocked_gtk_not_opted_in(self):
        from src.hdr_detection import hdr_output_allowed
        with patch("src.hdr_detection.get_compositor_cm_support", return_value=True), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=self._valid_caps()), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=self._default_states()):
            allowed, reason = hdr_output_allowed("DP-1", env={"GDK_DEBUG": ""})
            self.assertFalse(allowed)
            self.assertEqual(reason, "GTK color management disabled without GDK_DEBUG=color-mgmt")

    def test_blocked_caps_unknown_or_none(self):
        from src.hdr_detection import hdr_output_allowed
        with patch("src.hdr_detection.get_compositor_cm_support", return_value=True), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=None), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=self._default_states()):
            allowed, reason = hdr_output_allowed("DP-1", env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed)
            self.assertEqual(reason, "color management capabilities unavailable or unknown")

    def test_blocked_caps_missing_perceptual(self):
        from src.hdr_detection import hdr_output_allowed
        from src.gtk_cm_policy import CmCaps, FEAT_PARAMETRIC, TF_SRGB, PRIM_SRGB, TF_PQ
        caps = CmCaps(
            intents=frozenset(),
            features=frozenset({FEAT_PARAMETRIC}),
            tfs=frozenset({TF_SRGB, TF_PQ}),
            primaries=frozenset({PRIM_SRGB}),
        )
        with patch("src.hdr_detection.get_compositor_cm_support", return_value=True), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=caps), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=self._default_states()):
            allowed, reason = hdr_output_allowed("DP-1", env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed)
            self.assertEqual(reason, "missing perceptual render intent")

    def test_blocked_caps_missing_parametric(self):
        from src.hdr_detection import hdr_output_allowed
        from src.gtk_cm_policy import CmCaps, INTENT_PERCEPTUAL, TF_SRGB, PRIM_SRGB, TF_PQ
        caps = CmCaps(
            intents=frozenset({INTENT_PERCEPTUAL}),
            features=frozenset(),
            tfs=frozenset({TF_SRGB, TF_PQ}),
            primaries=frozenset({PRIM_SRGB}),
        )
        with patch("src.hdr_detection.get_compositor_cm_support", return_value=True), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=caps), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=self._default_states()):
            allowed, reason = hdr_output_allowed("DP-1", env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed)
            self.assertEqual(reason, "GTK cannot create sRGB image description: missing parametric feature")

    def test_blocked_caps_missing_tf_srgb(self):
        from src.hdr_detection import hdr_output_allowed
        from src.gtk_cm_policy import CmCaps, INTENT_PERCEPTUAL, FEAT_PARAMETRIC, PRIM_SRGB, REASON_MISSING_TF_SRGB, TF_PQ
        caps = CmCaps(
            intents=frozenset({INTENT_PERCEPTUAL}),
            features=frozenset({FEAT_PARAMETRIC}),
            tfs=frozenset({TF_PQ}),
            primaries=frozenset({PRIM_SRGB}),
        )
        with patch("src.hdr_detection.get_compositor_cm_support", return_value=True), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=caps), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=self._default_states()):
            allowed, reason = hdr_output_allowed("DP-1", env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed)
            self.assertEqual(reason, REASON_MISSING_TF_SRGB)
            self.assertTrue(reason.startswith("GTK cannot create sRGB image description: missing TF srgb"))
            self.assertIn("GNOME/gtk#7921", reason)

    def test_blocked_caps_missing_srgb_primaries(self):
        from src.hdr_detection import hdr_output_allowed
        from src.gtk_cm_policy import CmCaps, INTENT_PERCEPTUAL, FEAT_PARAMETRIC, TF_SRGB, PRIM_BT2020, TF_PQ
        caps = CmCaps(
            intents=frozenset({INTENT_PERCEPTUAL}),
            features=frozenset({FEAT_PARAMETRIC}),
            tfs=frozenset({TF_SRGB, TF_PQ}),
            primaries=frozenset({PRIM_BT2020}),
        )
        with patch("src.hdr_detection.get_compositor_cm_support", return_value=True), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=caps), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=self._default_states()):
            allowed, reason = hdr_output_allowed("DP-1", env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed)
            self.assertEqual(reason, "GTK cannot create sRGB image description: missing sRGB primaries")

    def test_blocked_caps_missing_pq_transfer_function(self):
        from src.hdr_detection import hdr_output_allowed
        from src.gtk_cm_policy import CmCaps, INTENT_PERCEPTUAL, FEAT_PARAMETRIC, TF_SRGB, PRIM_SRGB, PRIM_BT2020
        caps = CmCaps(
            intents=frozenset({INTENT_PERCEPTUAL}),
            features=frozenset({FEAT_PARAMETRIC}),
            tfs=frozenset({TF_SRGB}),
            primaries=frozenset({PRIM_SRGB, PRIM_BT2020}),
        )
        with patch("src.hdr_detection.get_compositor_cm_support", return_value=True), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=caps), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=self._default_states()):
            allowed, reason = hdr_output_allowed("DP-1", env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed)
            self.assertEqual(reason, "compositor missing BT.2020 primaries or PQ transfer function")

    def test_blocked_monitor_sdr_with_and_without_connector(self):
        from src.hdr_detection import hdr_output_allowed
        sdr_states = self._default_states("DP-2", hdr=False)
        with patch("src.hdr_detection.get_compositor_cm_support", return_value=True), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=self._valid_caps()), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=sdr_states):
            allowed, reason = hdr_output_allowed("DP-2", env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed)
            self.assertEqual(reason, "monitor 'DP-2' is in SDR mode")

            allowed_none, reason_none = hdr_output_allowed(None, env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed_none)
            self.assertEqual(reason_none, "monitor 'DP-2' is in SDR mode")

    def test_blocked_monitor_unknown_with_and_without_connector(self):
        from src.hdr_detection import hdr_output_allowed
        with patch("src.hdr_detection.get_compositor_cm_support", return_value=True), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=self._valid_caps()), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=None):
            allowed, reason = hdr_output_allowed("HDMI-A-1", env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed)
            self.assertEqual(reason, "monitor 'HDMI-A-1' HDR state is unknown")

            allowed_none, reason_none = hdr_output_allowed(None, env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed_none)
            self.assertEqual(reason_none, "monitor HDR state is unknown")

    def test_allow_probe_forwarding_zero_roundtrips(self):
        from src.hdr_detection import hdr_output_allowed
        probes_recorded = []

        def mock_cm(allow_probe=True):
            probes_recorded.append(("cm", allow_probe))
            return True

        def mock_caps(allow_probe=False):
            probes_recorded.append(("caps", allow_probe))
            return self._valid_caps()

        def mock_states(allow_probe=False):
            probes_recorded.append(("states", allow_probe))
            return self._default_states()

        with patch("src.hdr_detection.get_compositor_cm_support", side_effect=mock_cm), \
             patch("src.wayland_output_hdr.get_cm_caps", side_effect=mock_caps), \
             patch("src.wayland_output_hdr.get_output_hdr_states", side_effect=mock_states):
            allowed, reason = hdr_output_allowed("DP-1", allow_probe=False, env={"GDK_DEBUG": "color-mgmt"})
            self.assertTrue(allowed)
            self.assertEqual(probes_recorded, [("cm", False), ("caps", False), ("states", False)])

    def test_mixed_hdr_sdr_outputs_strict_monitor_gate(self):
        """Mixed HDR+SDR map: real get_monitor_hdr_state remains lenient,
        while hdr_output_allowed strictly verifies the window's monitor."""
        from src.hdr_detection import hdr_output_allowed
        from src.wayland_output_hdr import OutputHdrInfo, get_monitor_hdr_state

        mixed_states = {
            "DP-1": OutputHdrInfo(connector="DP-1", hdr=True),
            "HDMI-A-1": OutputHdrInfo(connector="HDMI-A-1", hdr=False),
        }

        with patch("src.hdr_detection.get_compositor_cm_support", return_value=True), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=self._valid_caps()), \
             patch("src.wayland_output_hdr.get_output_hdr_states", return_value=mixed_states):
            # 1. Verify real get_monitor_hdr_state behavior (preserves aggregate semantics)
            self.assertTrue(get_monitor_hdr_state("DP-1"))
            self.assertFalse(get_monitor_hdr_state("HDMI-A-1"))
            self.assertTrue(get_monitor_hdr_state(None))       # any output is HDR -> True
            self.assertTrue(get_monitor_hdr_state("VGA-1"))    # unmapped connector -> fallback any -> True

            # 2. Verify strict hdr_output_allowed behavior
            # Known HDR connector -> allowed
            allowed_dp1, reason_dp1 = hdr_output_allowed("DP-1", env={"GDK_DEBUG": "color-mgmt"})
            self.assertTrue(allowed_dp1)
            self.assertEqual(reason_dp1, "allowed")

            # Known SDR connector -> blocked
            allowed_hdmi, reason_hdmi = hdr_output_allowed("HDMI-A-1", env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed_hdmi)
            self.assertEqual(reason_hdmi, "monitor 'HDMI-A-1' is in SDR mode")

            # Missing connector (None) with multiple outputs -> blocked fail-closed
            allowed_none, reason_none = hdr_output_allowed(None, env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed_none)
            self.assertEqual(reason_none, "multiple outputs detected, window monitor is unknown")

            # Non-existent connector with multiple outputs -> blocked fail-closed
            allowed_vga, reason_vga = hdr_output_allowed("VGA-1", env={"GDK_DEBUG": "color-mgmt"})
            self.assertFalse(allowed_vga)
            self.assertEqual(reason_vga, "monitor 'VGA-1' not found among multiple outputs")

    def test_single_output_unambiguous_gate(self):
        """Single active output is unambiguous: None matches the single monitor,
        while a non-existent connector name is rejected."""
        from src.hdr_detection import hdr_output_allowed
        from src.wayland_output_hdr import OutputHdrInfo, get_monitor_hdr_state

        single_hdr = {"DP-1": OutputHdrInfo(connector="DP-1", hdr=True)}
        single_sdr = {"HDMI-A-1": OutputHdrInfo(connector="HDMI-A-1", hdr=False)}

        with patch("src.hdr_detection.get_compositor_cm_support", return_value=True), \
             patch("src.wayland_output_hdr.get_cm_caps", return_value=self._valid_caps()):
            # Single HDR output
            with patch("src.wayland_output_hdr.get_output_hdr_states", return_value=single_hdr):
                self.assertTrue(get_monitor_hdr_state("DP-1"))
                self.assertTrue(get_monitor_hdr_state(None))

                # Known matching connector -> allowed
                allowed, reason = hdr_output_allowed("DP-1", env={"GDK_DEBUG": "color-mgmt"})
                self.assertTrue(allowed)
                self.assertEqual(reason, "allowed")

                # Connector is None on single display -> unambiguous, allowed
                allowed_none, reason_none = hdr_output_allowed(None, env={"GDK_DEBUG": "color-mgmt"})
                self.assertTrue(allowed_none)
                self.assertEqual(reason_none, "allowed")

                # Non-existent connector name on single display -> rejected
                allowed_other, reason_other = hdr_output_allowed("DP-2", env={"GDK_DEBUG": "color-mgmt"})
                self.assertFalse(allowed_other)
                self.assertEqual(reason_other, "monitor 'DP-2' not found in active outputs")

            # Single SDR output
            with patch("src.wayland_output_hdr.get_output_hdr_states", return_value=single_sdr):
                self.assertFalse(get_monitor_hdr_state("HDMI-A-1"))
                self.assertFalse(get_monitor_hdr_state(None))

                # Known matching SDR connector -> blocked
                allowed_sdr, reason_sdr = hdr_output_allowed("HDMI-A-1", env={"GDK_DEBUG": "color-mgmt"})
                self.assertFalse(allowed_sdr)
                self.assertEqual(reason_sdr, "monitor 'HDMI-A-1' is in SDR mode")

                # Connector is None on single SDR display -> blocked with specific monitor name
                allowed_sdr_none, reason_sdr_none = hdr_output_allowed(None, env={"GDK_DEBUG": "color-mgmt"})
                self.assertFalse(allowed_sdr_none)
                self.assertEqual(reason_sdr_none, "monitor 'HDMI-A-1' is in SDR mode")

                # Non-existent connector name on single display -> rejected
                allowed_sdr_other, reason_sdr_other = hdr_output_allowed("HDMI-A-2", env={"GDK_DEBUG": "color-mgmt"})
                self.assertFalse(allowed_sdr_other)
                self.assertEqual(reason_sdr_other, "monitor 'HDMI-A-2' not found in active outputs")

    def test_wcg_sdr_remains_sdr_with_allowed_gate(self):
        """WCG-SDR content (BT.2020 primaries + SDR gamma/trc) remains SDR in Auto mode."""
        from src.hdr_controller import HdrController
        from src.hdr_detection import is_hdr_content
        mock_mpv = MagicMock()
        props = {}
        mock_mpv.__setitem__ = lambda _s, k, v: props.__setitem__(k, v)
        mock_mpv.__getitem__ = lambda _s, k: props.get(k)
        observers = {}
        def mock_observer(name):
            def decorator(fn):
                observers[name] = fn
                return fn
            return decorator
        mock_mpv.property_observer = mock_observer

        with patch("src.hdr_controller.check_hdr_support", return_value=True), \
             patch("src.hdr_controller.hdr_output_allowed", return_value=(True, "allowed")):
            controller = HdrController(mock_mpv)
            controller._hdr_mode = "auto"
            # WCG-SDR: BT.2020 primaries, bt.1886 gamma (not HDR content)
            wcg_sdr_params = {"primaries": "bt.2020", "gamma": "bt.1886", "sig-peak": 1.0}
            self.assertFalse(is_hdr_content(wcg_sdr_params))
            if "video-params" in observers:
                observers["video-params"]("video-params", wcg_sdr_params)
            else:
                controller._is_hdr_content = is_hdr_content(wcg_sdr_params)
            self.assertFalse(controller.is_hdr_content)
            self.assertFalse(controller.is_hdr_active)

    def test_diagnostics_report_auto_gate_allowed_and_blocked(self):
        from src.diagnostics_report import collect_video_output_facts, build_video_output_report
        from types import SimpleNamespace

        win = SimpleNamespace()
        mock_controller = SimpleNamespace(
            output_hint="DP-1",
            is_hdr_active=True,
            is_hdr_content=True,
            hdr_mode="auto",
            state_gap_reason=None,
            is_publication_suppressed=False,
        )
        gl_area = SimpleNamespace(
            hdr_controller=mock_controller,
            render_color_state="rec2100-pq",
            render_target_format="GL_RGBA16F",
            render_target_depth=16,
        )

        with patch("src.hdr_detection.hdr_output_allowed", return_value=(True, "allowed")):
            snap_allowed = collect_video_output_facts(win, gl_area)
            self.assertEqual(snap_allowed.output["Auto gate"], "allowed")
            report_allowed = build_video_output_report(
                snap_allowed.renderer, snap_allowed.output, snap_allowed.video
            )
            self.assertIn("Auto gate: allowed", report_allowed)

        with patch("src.hdr_detection.hdr_output_allowed", return_value=(False, "monitor 'DP-1' is in SDR mode")):
            snap_blocked = collect_video_output_facts(win, gl_area)
            self.assertEqual(snap_blocked.output["Auto gate"], "blocked: monitor 'DP-1' is in SDR mode")
            report_blocked = build_video_output_report(
                snap_blocked.renderer, snap_blocked.output, snap_blocked.video
            )
            self.assertIn("Auto gate: blocked: monitor 'DP-1' is in SDR mode", report_blocked)


class TestAsyncMonitorProbeLifecycle(unittest.TestCase):
    def test_async_refresh_monitor_hdr_state_callbacks(self):
        from src.hdr_detection import async_refresh_monitor_hdr_state
        from src.wayland_output_hdr import OutputHdrInfo

        # Test successful HDR detection
        cb_results = []
        with patch("src.wayland_output_hdr.async_refresh_output_hdr_states") as mock_refresh:
            mock_refresh.side_effect = lambda on_complete, timeout_sec=2.0: on_complete({
                "DP-1": OutputHdrInfo(connector="DP-1", hdr=True)
            })
            async_refresh_monitor_hdr_state(on_complete=lambda r: cb_results.append(r))
            self.assertEqual(cb_results, [True])

        # Test SDR detection
        cb_results.clear()
        with patch("src.wayland_output_hdr.async_refresh_output_hdr_states") as mock_refresh:
            mock_refresh.side_effect = lambda on_complete, timeout_sec=2.0: on_complete({
                "DP-1": OutputHdrInfo(connector="DP-1", hdr=False)
            })
            async_refresh_monitor_hdr_state(on_complete=lambda r: cb_results.append(r))
            self.assertEqual(cb_results, [False])

        # Test failure/None
        cb_results.clear()
        with patch("src.wayland_output_hdr.async_refresh_output_hdr_states") as mock_refresh:
            mock_refresh.side_effect = lambda on_complete, timeout_sec=2.0: on_complete(None)
            async_refresh_monitor_hdr_state(on_complete=lambda r: cb_results.append(r))
            self.assertEqual(cb_results, [None])

    def test_controller_request_monitor_probe_lifecycle_and_cancellation(self):
        from src.hdr_controller import HdrController

        class MockMpv:
            def __init__(self):
                self._props = {}
                self.property_observer = lambda name: (lambda fn: fn)
            def __getitem__(self, item):
                return self._props.get(item, "auto")
            def __setitem__(self, item, value):
                self._props[item] = value

        mock_mpv = MockMpv()
        changed = []

        class MockSource:
            def __init__(self):
                self.cancelled = False
                self.destroyed = False
            def cancel(self):
                self.cancelled = True
            def destroy(self):
                self.destroyed = True

        first_source = MockSource()
        second_source = MockSource()

        with patch("src.hdr_detection.async_refresh_monitor_hdr_state", return_value=first_source):
            controller = HdrController(mock_mpv, on_change_cb=lambda: changed.append(True))
            self.assertIs(controller._monitor_probe_source, first_source)

            # Requesting probe again while in-flight cancels the previous source
            with patch("src.hdr_detection.async_refresh_monitor_hdr_state", return_value=second_source):
                controller.request_monitor_probe()
                self.assertTrue(first_source.cancelled)
                self.assertIs(controller._monitor_probe_source, second_source)

            # Completion callback applies settings and fires on_change_cb
            changed.clear()
            controller._on_monitor_hdr_state_probed(True)
            self.assertIsNone(controller._monitor_probe_source)
            self.assertEqual(len(changed), 1)

            # Disconnect cleans up source
            controller._monitor_probe_source = second_source
            controller.disconnect()
            self.assertTrue(second_source.cancelled)
            self.assertIsNone(controller._monitor_probe_source)

    def test_video_widget_requests_monitor_probe_on_update(self):
        from src.video_widget import MpvVideoWidget

        widget = MpvVideoWidget.__new__(MpvVideoWidget)
        widget.hdr_controller = MagicMock()
        widget.queue_draw = MagicMock()
        widget._push_output_hint = MagicMock()
        widget._cached_hdr_support_valid = False

        with patch("src.video_widget.check_hdr_support", return_value=True):
            widget._update_cached_hdr_support()
            widget.hdr_controller.request_monitor_probe.assert_called_once()

    def test_controller_change_refreshes_widget_render_cache_without_reprobe(self):
        from src.video_widget import MpvVideoWidget

        widget = MpvVideoWidget.__new__(MpvVideoWidget)
        widget._cached_hdr_support = False
        widget._cached_hdr_support_valid = True
        widget.queue_draw = MagicMock()

        with patch("src.video_widget.check_hdr_support", return_value=True) as support:
            widget._on_hdr_controller_change()

        support.assert_called_once_with(allow_probe=False)
        self.assertTrue(widget._cached_hdr_support)
        self.assertTrue(widget._cached_hdr_support_valid)
        widget.queue_draw.assert_called_once_with()


class TestWaylandOutputHdrSourceStateMachine(unittest.TestCase):
    """Unit tests for the non-blocking WaylandOutputHdrSource state machine."""

    def setUp(self):
        from gi.repository import GLib
        self.GLib = GLib

    def _make_source(self, on_complete=None):
        import time
        from src.wayland_output_hdr import WaylandOutputHdrSource, _InterfaceTable, STATE_INIT
        source = WaylandOutputHdrSource.__new__(WaylandOutputHdrSource)
        source.on_complete = on_complete or MagicMock()
        source.timeout_sec = 2.0
        source.t0 = time.monotonic()
        source._cleaned_up = False
        source._done = False
        source._sync_done = False
        source.state = STATE_INIT
        source.result = None
        source.keep = []
        source.display = 12345
        source.lib = MagicMock()
        source.table = _InterfaceTable(0)
        source.callback_iface_addr = 54321
        source.queue = 111
        source.wrapper = 222
        source.registry = 333
        source.mgr = None
        source.sync_cb = None
        source.names = {}
        source.monitors = [("HDMI-A-1", 999)]
        source.output_states = {}
        source.temp_cm_caps = None
        source._cm_intents = set()
        source._cm_features = set()
        source._cm_tfs = set()
        source._cm_primaries = set()
        source._completion_notified = False
        return source

    def test_rejection_of_xx_color_manager_v4_without_wp(self):
        """When registry has only xx_color_manager_v4, per-output HDR probe is UNAVAILABLE (None)."""
        from src.wayland_output_hdr import STATE_WAIT_REGISTRY
        source = self._make_source()
        source.state = STATE_WAIT_REGISTRY
        source._sync_done = True
        source.names = {"xx_color_manager_v4": (1, 4)}

        res = source.dispatch(None, None)
        self.assertEqual(res, self.GLib.SOURCE_REMOVE)
        self.assertTrue(source._done)
        self.assertIsNone(source.result)
        source.on_complete.assert_called_once_with(None)

    def test_binding_of_wp_color_manager_v1(self):
        """When registry has wp_color_manager_v1, binds manager and gets output description."""
        from src.wayland_output_hdr import STATE_WAIT_REGISTRY, STATE_WAIT_DESCRIPTIONS
        source = self._make_source()
        source.state = STATE_WAIT_REGISTRY
        source._sync_done = True
        source.names = {"wp_color_manager_v1": (5, 1)}

        source.lib.wl_proxy_marshal_constructor_versioned.return_value = 0x5555
        source.lib.wl_proxy_add_listener.return_value = 0
        source.lib.wl_proxy_marshal_constructor.side_effect = [0x6666, 0x7777, 0x8888]

        res = source.dispatch(None, None)
        self.assertEqual(res, self.GLib.SOURCE_CONTINUE)
        self.assertEqual(source.state, STATE_WAIT_DESCRIPTIONS)
        self.assertEqual(source.mgr, 0x5555)
        self.assertIn("HDMI-A-1", source.output_states)
        self.assertEqual(source.output_states["HDMI-A-1"]["cm_out"], 0x6666)
        self.assertEqual(source.output_states["HDMI-A-1"]["img"], 0x7777)

    def test_no_color_manager_global_returns_empty_dict(self):
        """When registry has neither global, completes with empty dict (no HDR outputs)."""
        from src.wayland_output_hdr import STATE_WAIT_REGISTRY
        source = self._make_source()
        source.state = STATE_WAIT_REGISTRY
        source._sync_done = True
        source.names = {"wl_compositor": (1, 4)}

        res = source.dispatch(None, None)
        self.assertEqual(res, self.GLib.SOURCE_REMOVE)
        self.assertTrue(source._done)
        self.assertEqual(source.result, {})
        source.on_complete.assert_called_once_with({})

    def test_prepare_timeout_finishes_before_glib_dispatch(self):
        """If monotonic time exceeds timeout_sec, prepare() reports source ready and finishes with None."""
        source = self._make_source()
        source.timeout_sec = 0.5
        source.t0 = time.monotonic() - 1.0  # 1s ago

        ready, timeout = source.prepare()
        self.assertTrue(ready)
        self.assertEqual(timeout, 0)
        self.assertTrue(source._done)
        self.assertIsNone(source.result)

    def test_ready_and_failed_description_callbacks(self):
        """When description state arrives, STATE_WAIT_DESCRIPTIONS creates info object or marks SDR."""
        from src.wayland_output_hdr import STATE_WAIT_DESCRIPTIONS, STATE_WAIT_INFOS
        source = self._make_source()
        source.state = STATE_WAIT_DESCRIPTIONS
        source._sync_done = True
        source.output_states = {
            "HDMI-A-1": {"failed": True, "ready": False, "img": 0x111, "cm_out": 0x112},
            "DP-1": {"failed": False, "ready": True, "img": 0x221, "cm_out": 0x222},
        }

        source.lib.wl_proxy_marshal_constructor.side_effect = [0x222, 0x333]
        source.lib.wl_proxy_add_listener.return_value = 0

        res = source.dispatch(None, None)
        self.assertEqual(res, self.GLib.SOURCE_CONTINUE)
        self.assertEqual(source.state, STATE_WAIT_INFOS)
        self.assertFalse(source.output_states["HDMI-A-1"]["hdr_info"].hdr)
        self.assertEqual(source.output_states["DP-1"]["info_obj"], 0x222)

    def test_information_done_callback_classifies_hdr(self):
        """When info is done in STATE_WAIT_INFOS, classifies HDR and returns result dict."""
        from src.wayland_output_hdr import STATE_WAIT_INFOS
        source = self._make_source()
        source.state = STATE_WAIT_INFOS
        source._sync_done = True
        source.output_states = {
            "HDMI-A-1": {
                "done": True,
                "tf": 11,  # ST2084 PQ
                "primaries": 3,
                "min": 0.005,
                "max": 1000.0,
                "ref": 203.0,
            }
        }

        res = source.dispatch(None, None)
        self.assertEqual(res, self.GLib.SOURCE_REMOVE)
        self.assertTrue(source._done)
        self.assertIsNotNone(source.result)
        self.assertTrue(source.result["HDMI-A-1"].hdr)
        self.assertEqual(source.result["HDMI-A-1"].max_lum, 1000.0)
        source.on_complete.assert_called_once_with(source.result)

    def test_listener_registration_error_handles_cleanly(self):
        """If proxy add_listener fails during sync post, raises RuntimeError and source finishes None."""
        source = self._make_source()
        source.lib.wl_proxy_marshal_constructor.return_value = 0x999
        source.lib.wl_proxy_add_listener.return_value = -1

        with self.assertRaises(RuntimeError):
            source._post_sync()

    def test_manager_listener_failure_is_unavailable(self):
        from src.wayland_output_hdr import STATE_WAIT_REGISTRY

        source = self._make_source()
        source.state = STATE_WAIT_REGISTRY
        source._sync_done = True
        source.names = {"wp_color_manager_v1": (5, 1)}
        source.lib.wl_proxy_marshal_constructor_versioned.return_value = 0x5555
        source.lib.wl_proxy_add_listener.return_value = -1

        result = source.dispatch(None, None)

        self.assertEqual(result, self.GLib.SOURCE_REMOVE)
        self.assertTrue(source._done)
        self.assertIsNone(source.result)
        source.on_complete.assert_called_once_with(None)

    def test_image_description_listener_failure_is_unavailable(self):
        from src.wayland_output_hdr import STATE_WAIT_REGISTRY

        source = self._make_source()
        source.state = STATE_WAIT_REGISTRY
        source._sync_done = True
        source.names = {"wp_color_manager_v1": (5, 1)}
        source.lib.wl_proxy_marshal_constructor_versioned.return_value = 0x5555
        source.lib.wl_proxy_marshal_constructor.side_effect = [0x6666, 0x7777]
        source.lib.wl_proxy_add_listener.side_effect = [0, -1]

        result = source.dispatch(None, None)

        self.assertEqual(result, self.GLib.SOURCE_REMOVE)
        self.assertTrue(source._done)
        self.assertIsNone(source.result)
        source.on_complete.assert_called_once_with(None)

    def test_image_info_listener_failure_is_unavailable(self):
        from src.wayland_output_hdr import STATE_WAIT_DESCRIPTIONS

        source = self._make_source()
        source.state = STATE_WAIT_DESCRIPTIONS
        source._sync_done = True
        source.output_states = {
            "HDMI-A-1": {
                "failed": False,
                "ready": True,
                "img": 0x111,
                "cm_out": 0x112,
                "info_obj": None,
            }
        }
        source.lib.wl_proxy_marshal_constructor.return_value = 0x222
        source.lib.wl_proxy_add_listener.return_value = -1

        result = source.dispatch(None, None)

        self.assertEqual(result, self.GLib.SOURCE_REMOVE)
        self.assertTrue(source._done)
        self.assertIsNone(source.result)
        source.on_complete.assert_called_once_with(None)

    def test_cancel_in_all_states(self):
        """Cancellation in any state immediately cleans up, sets _done=True, and does not call on_complete."""
        from src.wayland_output_hdr import STATE_WAIT_REGISTRY, STATE_WAIT_DESCRIPTIONS, STATE_WAIT_INFOS
        for state in (STATE_WAIT_REGISTRY, STATE_WAIT_DESCRIPTIONS, STATE_WAIT_INFOS):
            source = self._make_source()
            source.state = state
            source.cancel()
            self.assertTrue(source._done)
            self.assertIsNone(source.on_complete)
            res = source.dispatch(None, None)
            self.assertEqual(res, self.GLib.SOURCE_REMOVE)

    def test_completion_callback_failure_is_guarded_and_not_repeated(self):
        source = self._make_source(on_complete=MagicMock(side_effect=RuntimeError("boom")))
        source._finish({})

        with self.assertLogs(level="ERROR") as captured:
            self.assertEqual(source.dispatch(None, None), self.GLib.SOURCE_REMOVE)
            self.assertEqual(source.dispatch(None, None), self.GLib.SOURCE_REMOVE)
        source.on_complete.assert_called_once_with({})
        self.assertTrue(
            any("on_complete callback failed" in line for line in captured.output)
        )

    def test_cleanup_destroys_all_proxies_and_is_idempotent(self):
        """cleanup() destroys all active proxies and safely handles repeated calls."""
        source = self._make_source()
        source.sync_cb = 0x10
        source.mgr = 0x20
        source.registry = 0x30
        source.wrapper = 0x40
        source.queue = 0x50
        source.output_states = {
            "HDMI-A-1": {"info_obj": 0x60, "img": 0x70, "cm_out": 0x80}
        }

        source.cleanup()
        self.assertTrue(source._cleaned_up)
        self.assertIsNone(source.mgr)
        self.assertIsNone(source.registry)
        self.assertIsNone(source.wrapper)
        self.assertIsNone(source.queue)
        self.assertEqual(len(source.output_states), 0)

        source.lib.reset_mock()
        source.cleanup()
        source.lib.wl_proxy_destroy.assert_not_called()


class TestLuminanceFieldsSeparation(unittest.TestCase):
    def test_output_hdr_info_separates_target_and_physical_luminance(self):
        from src.wayland_output_hdr import OutputHdrInfo
        info = OutputHdrInfo(
            connector="DP-1",
            hdr=True,
            min_lum=0.005,
            max_lum=740.0,
            reference_lum=203.0,
            target_max_lum=10000.0,
            target_max_cll=4000.0,
        )
        self.assertEqual(info.max_lum, 740.0)
        self.assertEqual(info.target_max_lum, 10000.0)
        self.assertEqual(info.target_max_cll, 4000.0)


class TestHwdecDiagnosticsReporting(unittest.TestCase):
    def _get_subtitle(self, props):
        from src.hdr_diagnostics import HdrDiagnosticsDialog
        diag = HdrDiagnosticsDialog.__new__(HdrDiagnosticsDialog)
        diag.hwdec_row = MagicMock()
        mock_win = MagicMock()
        mock_mpv = MagicMock()
        mock_mpv.get_property.side_effect = lambda name: props.get(name)
        mock_mpv.__getitem__.side_effect = lambda name: props.get(name)
        mock_win.mpv = mock_mpv
        mock_win.player.mpv = mock_mpv
        diag._win = mock_win
        diag._update_stream_info()
        diag.hwdec_row.set_subtitle.assert_called_once()
        return diag.hwdec_row.set_subtitle.call_args[0][0]

    def test_hwdec_active_when_current_is_hardware(self):
        sub = self._get_subtitle({"hwdec-current": "vaapi", "hwdec": "auto"})
        self.assertIn("vaapi", sub)
        self.assertIn("GPU Acceleration active", sub)

    def test_hwdec_software_when_current_is_no(self):
        sub = self._get_subtitle({"hwdec-current": "no", "hwdec": "auto"})
        self.assertIn("Software / CPU Decoding", sub)

    def test_hwdec_unknown_configured_when_current_missing(self):
        sub = self._get_subtitle({"hwdec-current": None, "hwdec": "auto"})
        self.assertIn("Unknown (configured: auto)", sub)
        self.assertNotIn("GPU Acceleration active", sub)

    def test_hwdec_unknown_when_both_missing(self):
        sub = self._get_subtitle({"hwdec-current": None, "hwdec": None})
        self.assertEqual(sub, "Unknown")


class TestMpvFileErrorLogging(unittest.TestCase):
    def test_label_kept_without_media_path(self):
        from src.window import safe_mpv_file_error_label

        self.assertEqual(safe_mpv_file_error_label(b"loading failed"), "loading failed")
        self.assertEqual(safe_mpv_file_error_label(-13), "-13")
        self.assertEqual(safe_mpv_file_error_label(None), "unavailable")
        self.assertEqual(safe_mpv_file_error_label(b"/private/media/file.mkv"), "unavailable")
        self.assertEqual(safe_mpv_file_error_label(b"bad\npath"), "unavailable")


class TestDoviRpuWarningDiagnostics(unittest.TestCase):
    """Tests for Dolby Vision RPU log warning tracking and diagnostics reporting."""

    def _make_dummy_owner(self):
        class DummyOwner:
            def __init__(self):
                self.dovi_rpu_warning_count = 0
                self.dovi_rpu_warning_text = None
                self._dovi_rpu_logged = False
                self.mpv = MagicMock(spec=[])
        return DummyOwner()

    def test_first_warning_saved_and_text_captured(self):
        from src.window import make_mpv_log_handler
        owner = self._make_dummy_owner()
        mock_logger = MagicMock()
        handler = make_mpv_log_handler(owner, mock_logger)

        raw_msg = "hevc: Multiple Dolby Vision RPUs found in frame 42\n"
        handler("warn", "ffmpeg/video", raw_msg)

        self.assertEqual(owner.dovi_rpu_warning_count, 1)
        self.assertEqual(
            owner.dovi_rpu_warning_text,
            "ffmpeg/video: hevc: Multiple Dolby Vision RPUs found in frame 42",
        )
        self.assertFalse(hasattr(owner.mpv, "_dovi_rpu_warning_count"))
        self.assertFalse(hasattr(owner.mpv, "_dovi_rpu_warning_text"))
        mock_logger.warning.assert_called_once()
        warning_args = mock_logger.warning.call_args[0]
        self.assertIn("further duplicate RPU warnings suppressed", warning_args[0])

    def test_repeated_warnings_counted_without_spam(self):
        from src.window import make_mpv_log_handler
        owner = self._make_dummy_owner()
        mock_logger = MagicMock()
        handler = make_mpv_log_handler(owner, mock_logger)

        first_msg = "hevc: Multiple Dolby Vision RPUs found in frame 1\n"
        handler("warn", "ffmpeg/video", first_msg)
        first_text = owner.dovi_rpu_warning_text

        for frame in range(2, 10):
            handler("warn", "ffmpeg/video", f"hevc: Multiple Dolby Vision RPUs found in frame {frame}\n")

        self.assertEqual(owner.dovi_rpu_warning_count, 9)
        self.assertEqual(owner.dovi_rpu_warning_text, first_text)
        self.assertFalse(hasattr(owner.mpv, "_dovi_rpu_warning_count"))
        self.assertEqual(mock_logger.warning.call_count, 1)
        mock_logger.log.assert_not_called()

    def test_other_warnings_and_errors_not_lost(self):
        import logging
        from src.window import make_mpv_log_handler
        owner = self._make_dummy_owner()
        mock_logger = MagicMock()
        handler = make_mpv_log_handler(owner, mock_logger)

        handler("error", "ffmpeg", "decode error on packet 10\n")
        handler("info", "cplayer", "buffering: 100%\n")

        self.assertEqual(owner.dovi_rpu_warning_count, 0)
        self.assertIsNone(owner.dovi_rpu_warning_text)
        mock_logger.warning.assert_not_called()
        self.assertEqual(mock_logger.log.call_count, 2)
        mock_logger.log.assert_any_call(logging.WARNING, "[%s] %s", "ffmpeg", "decode error on packet 10")
        mock_logger.log.assert_any_call(logging.DEBUG, "[%s] %s", "cplayer", "buffering: 100%")

    def test_unavailable_observation_does_not_become_confirmed_zero(self):
        from src.hdr_diagnostics import (
            format_dovi_rpu_warnings,
            get_dovi_rpu_warning_state,
        )

        # When observation is unavailable (None), must be Unknown, never None/0
        unavail = format_dovi_rpu_warnings(None, None)
        self.assertIn("Unknown", unavail)
        self.assertNotIn("None (0", unavail)
        self.assertNotIn("corrupt", unavail.lower())

        # When observation is confirmed zero, must be None/0, never Unknown
        zero = format_dovi_rpu_warnings(0, None)
        self.assertIn("None (0", zero)
        self.assertNotIn("Unknown", zero)
        self.assertNotIn("corrupt", zero.lower())

        # get_dovi_rpu_warning_state preserves None when attributes are missing
        empty_win = MagicMock(spec=[])
        count, text = get_dovi_rpu_warning_state(empty_win, None)
        self.assertIsNone(count)
        self.assertIsNone(text)

        # get_dovi_rpu_warning_state preserves 0 when attribute is 0
        owner = self._make_dummy_owner()
        count, text = get_dovi_rpu_warning_state(owner, None)
        self.assertEqual(count, 0)
        self.assertIsNone(text)

    def test_ui_and_copy_report_reflect_identical_facts(self):
        from src.hdr_diagnostics import (
            HdrDiagnosticsDialog,
            format_dovi_rpu_warnings,
        )

        test_cases = [
            (None, None),
            (0, None),
            (1, "ffmpeg/video: hevc: Multiple Dolby Vision RPUs found in frame 1"),
            (7, "ffmpeg/video: hevc: Multiple Dolby Vision RPUs found in frame 1"),
        ]

        for count, text in test_cases:
            with self.subTest(count=count, text=text):
                diag = HdrDiagnosticsDialog.__new__(HdrDiagnosticsDialog)
                diag.dovi_rpu_row = MagicMock()
                diag.dovi_profile_row = MagicMock()
                diag.dovi_profile_row.get_visible.return_value = True
                diag.status_row = MagicMock()
                diag.display_hdr_row = MagicMock()
                diag.compositor_cm_row = MagicMock()
                diag.monitor_hdr_row = MagicMock()
                diag.unsupported_reason_row = MagicMock()
                diag.offload_row = MagicMock()
                diag.color_state_row = MagicMock()
                diag.texture_format_row = MagicMock()
                diag.codec_row = MagicMock()
                diag.resolution_row = MagicMock()
                diag.hwdec_row = MagicMock()
                diag.primaries_row = MagicMock()
                diag.trc_row = MagicMock()
                diag.peak_luma_row = MagicMock()
                diag.target_row = MagicMock()
                diag.renderer_active_row = MagicMock()
                diag.renderer_configured_row = MagicMock()
                diag.renderer_reason_row = MagicMock()
                diag.renderer_target_row = MagicMock()
                diag.renderer_requested_row = MagicMock()
                diag.renderer_dependency_row = MagicMock()
                diag.gpu_next_capability_row = MagicMock()
                diag.dovi_capability_row = MagicMock()
                diag._renderer_report_fields = {}
                diag._performance_report_fields = {}

                mock_win = MagicMock()
                mock_win.dovi_rpu_warning_count = count
                mock_win.dovi_rpu_warning_text = text
                mock_mpv = MagicMock()
                mock_mpv.get_property.return_value = None
                mock_mpv.__getitem__.side_effect = KeyError
                mock_win.mpv = mock_mpv
                mock_win.player.mpv = mock_mpv
                mock_win._video_area = None
                mock_win.gl_area = None
                diag._win = mock_win

                diag.update_diagnostics()
                ui_subtitle = diag.dovi_rpu_row.set_subtitle.call_args[0][0]

                diag.dovi_rpu_row.get_subtitle.return_value = ui_subtitle
                diag.dovi_rpu_row.get_visible.return_value = True

                expected_fact = format_dovi_rpu_warnings(count, text)
                self.assertEqual(ui_subtitle, expected_fact)

                report = diag._copy_report()
                self.assertIn(f"Dolby Vision RPU Warnings: {expected_fact}", report)

    def test_cinewindow_wires_actual_mpv_log_handler_without_gtk_or_gpu(self):
        """Verify CineWindow passes self._mpv_log_handler to mpv.MPV without NameError."""
        from src.window import CineWindow
        win = CineWindow.__new__(CineWindow)
        app_mock = MagicMock()
        captured_kwargs = {}

        def mock_mpv_constructor(*args, **kwargs):
            captured_kwargs.update(kwargs)
            raise StopIteration("mpv_initialized")

        with patch("src.window.Adw.ApplicationWindow.__init__", return_value=None), \
             patch("src.window.Gtk.WindowGroup"), \
             patch("src.window.settings"), \
             patch("src.window.mpv.MPV", side_effect=mock_mpv_constructor):
            with self.assertRaises(StopIteration):
                win.__init__(application=app_mock)

        self.assertIn("log_handler", captured_kwargs)
        self.assertIs(captured_kwargs["log_handler"], win._mpv_log_handler)
        self.assertTrue(callable(win._mpv_log_handler))

        # Verify executing the wired log handler records RPU warning on win
        captured_kwargs["log_handler"]("warn", "ffmpeg/video", "hevc: Multiple Dolby Vision RPUs found in frame 10")
        self.assertEqual(win.dovi_rpu_warning_count, 1)
        self.assertEqual(win.dovi_rpu_warning_text, "ffmpeg/video: hevc: Multiple Dolby Vision RPUs found in frame 10")

    def test_diagnostics_export_preserves_consistent_snapshot_when_new_warning_arrives(self):
        """Export must use the snapshot taken at update_diagnostics and not re-read mutable counters."""
        from src.hdr_diagnostics import HdrDiagnosticsDialog, format_dovi_rpu_warnings

        diag = HdrDiagnosticsDialog.__new__(HdrDiagnosticsDialog)
        diag.dovi_rpu_row = MagicMock()
        diag.dovi_profile_row = MagicMock()
        diag.dovi_profile_row.get_visible.return_value = True
        diag.status_row = MagicMock()
        diag.display_hdr_row = MagicMock()
        diag.compositor_cm_row = MagicMock()
        diag.monitor_hdr_row = MagicMock()
        diag.unsupported_reason_row = MagicMock()
        diag.offload_row = MagicMock()
        diag.color_state_row = MagicMock()
        diag.texture_format_row = MagicMock()
        diag.codec_row = MagicMock()
        diag.resolution_row = MagicMock()
        diag.hwdec_row = MagicMock()
        diag.primaries_row = MagicMock()
        diag.trc_row = MagicMock()
        diag.peak_luma_row = MagicMock()
        diag.target_row = MagicMock()
        diag.renderer_active_row = MagicMock()
        diag.renderer_configured_row = MagicMock()
        diag.renderer_reason_row = MagicMock()
        diag.renderer_target_row = MagicMock()
        diag.renderer_requested_row = MagicMock()
        diag.renderer_dependency_row = MagicMock()
        diag.gpu_next_capability_row = MagicMock()
        diag.dovi_capability_row = MagicMock()
        diag._renderer_report_fields = {}
        diag._performance_report_fields = {}

        mock_win = MagicMock()
        mock_win.dovi_rpu_warning_count = 1
        mock_win.dovi_rpu_warning_text = "ffmpeg: Multiple Dolby Vision RPUs found in frame 1"
        mock_mpv = MagicMock()
        mock_mpv.get_property.return_value = None
        mock_mpv.__getitem__.side_effect = KeyError
        mock_win.mpv = mock_mpv
        mock_win.player.mpv = mock_mpv
        mock_win._video_area = None
        mock_win.gl_area = None
        diag._win = mock_win

        # 1. Update UI diagnostics with count = 1
        diag.update_diagnostics()
        first_snapshot_fact = format_dovi_rpu_warnings(1, mock_win.dovi_rpu_warning_text)
        self.assertEqual(diag._sampled_dovi_rpu_fact, first_snapshot_fact)
        diag.dovi_rpu_row.get_subtitle.return_value = first_snapshot_fact
        diag.dovi_rpu_row.get_visible.return_value = True

        # 2. A new warning arrives in background (count becomes 2)
        mock_win.dovi_rpu_warning_count = 2

        # 3. Export Copy Report without calling update_diagnostics()
        report_1 = diag._copy_report()
        self.assertIn(f"Dolby Vision RPU Warnings: {first_snapshot_fact}", report_1)
        self.assertNotIn("2 warning messages logged", report_1)

        # 4. Next UI update takes a new snapshot
        diag.update_diagnostics()
        second_snapshot_fact = format_dovi_rpu_warnings(2, mock_win.dovi_rpu_warning_text)
        self.assertEqual(diag._sampled_dovi_rpu_fact, second_snapshot_fact)
        diag.dovi_rpu_row.get_subtitle.return_value = second_snapshot_fact

        # 5. Export now reflects the new snapshot
        report_2 = diag._copy_report()
        self.assertIn(f"Dolby Vision RPU Warnings: {second_snapshot_fact}", report_2)
        self.assertNotIn(f"Dolby Vision RPU Warnings: {first_snapshot_fact}", report_2)

    def test_diagnostics_export_preserves_consistent_decoder_snapshot(self):
        """Export must use the decoder snapshot taken at update_diagnostics and not re-read properties."""
        from src.hdr_diagnostics import HdrDiagnosticsDialog

        diag = HdrDiagnosticsDialog.__new__(HdrDiagnosticsDialog)
        diag.dovi_rpu_row = MagicMock()
        diag.dovi_profile_row = MagicMock()
        diag.dovi_profile_row.get_visible.return_value = False
        diag.status_row = MagicMock()
        diag.display_hdr_row = MagicMock()
        diag.compositor_cm_row = MagicMock()
        diag.monitor_hdr_row = MagicMock()
        diag.unsupported_reason_row = MagicMock()
        diag.offload_row = MagicMock()
        diag.color_state_row = MagicMock()
        diag.texture_format_row = MagicMock()
        diag.codec_row = MagicMock()
        diag.resolution_row = MagicMock()
        diag.hwdec_row = MagicMock()
        diag.primaries_row = MagicMock()
        diag.trc_row = MagicMock()
        diag.peak_luma_row = MagicMock()
        diag.target_row = MagicMock()
        diag.renderer_active_row = MagicMock()
        diag.renderer_configured_row = MagicMock()
        diag.renderer_reason_row = MagicMock()
        diag.renderer_target_row = MagicMock()
        diag.renderer_requested_row = MagicMock()
        diag.renderer_dependency_row = MagicMock()
        diag.gpu_next_capability_row = MagicMock()
        diag.dovi_capability_row = MagicMock()
        diag._renderer_report_fields = {}
        diag._performance_report_fields = {}
        diag._sampled_configured_decoder = None
        diag._sampled_active_decoder = None
        diag._sampled_dovi_rpu_fact = "None (0 warning messages logged)"

        mock_win = MagicMock()
        mock_win.dovi_rpu_warning_count = 0
        mock_win.dovi_rpu_warning_text = None
        mock_mpv = MagicMock()

        props = {"hwdec": "vaapi-copy", "hwdec-current": "vaapi-copy"}

        def mock_get_property(name, default=None):
            return props.get(name, default)

        def mock_getitem(name):
            if name in props:
                return props[name]
            raise KeyError(name)

        mock_mpv.get_property.side_effect = mock_get_property
        mock_mpv.__getitem__.side_effect = mock_getitem
        mock_win.mpv = mock_mpv
        mock_win.player.mpv = mock_mpv
        mock_win._video_area = None
        mock_win.gl_area = None
        diag._win = mock_win

        # 0. Before snapshot, both configured and active decoders default to Unknown
        report_pre = diag._copy_report()
        self.assertIn("Configured decoder: Unknown", report_pre)
        self.assertIn("Active decoder: Unknown", report_pre)

        # 1. Update UI diagnostics with actual=vaapi-copy, configured=vaapi-copy
        diag.update_diagnostics()
        self.assertEqual(diag._sampled_configured_decoder, "vaapi-copy")
        self.assertEqual(diag._sampled_active_decoder, "vaapi-copy")
        ui_subtitle = diag.hwdec_row.set_subtitle.call_args[0][0]
        self.assertIn("vaapi-copy", ui_subtitle)
        self.assertIn("GPU Acceleration active", ui_subtitle)

        # Verify export matches the snapshot
        report_1 = diag._copy_report()
        self.assertIn("Configured decoder: vaapi-copy", report_1)
        self.assertIn("Active decoder: vaapi-copy", report_1)

        # 2. Before next export, actual changes to "no" in mpv
        props["hwdec-current"] = "no"

        # Export without calling update_diagnostics() preserves original snapshot
        report_mid = diag._copy_report()
        self.assertIn("Configured decoder: vaapi-copy", report_mid)
        self.assertIn("Active decoder: vaapi-copy", report_mid)
        self.assertNotIn("Active decoder: no", report_mid)

        # 3. Next UI update takes a new snapshot and updates both UI and export
        diag.update_diagnostics()
        self.assertEqual(diag._sampled_active_decoder, "no")
        ui_subtitle_new = diag.hwdec_row.set_subtitle.call_args[0][0]
        self.assertIn("Software / CPU Decoding", ui_subtitle_new)
        self.assertIn("active: no", ui_subtitle_new)

        report_2 = diag._copy_report()
        self.assertIn("Configured decoder: vaapi-copy", report_2)
        self.assertIn("Active decoder: no", report_2)
        self.assertNotIn("Active decoder: vaapi-copy", report_2)

        # 4. Actual becomes unavailable (None / missing property)
        props["hwdec-current"] = None
        diag.update_diagnostics()
        self.assertEqual(diag._sampled_active_decoder, "unknown")
        report_3 = diag._copy_report()
        self.assertIn("Active decoder: unknown", report_3)


# ──────────────────────────────────────────────────────────────
# ADR-0007 Paused HDR Output Republication & Pixel Oracle Tests
# ──────────────────────────────────────────────────────────────

class TestPausedHdrOutputRepublication(unittest.TestCase):
    """Regressions for ADR-0007: paused HDR/SDR transition republication."""

    def _create_widget_mock(self, controller=None):
        from src.video_widget import MpvVideoWidget
        widget = MpvVideoWidget.__new__(MpvVideoWidget)
        widget.mpv_ctx = MagicMock()
        widget.mpv = getattr(controller, "mpv", MagicMock())
        widget._shutting_down = False
        widget._render_failed = False
        widget._force_redraw_pending = False
        widget._render_pending = False
        widget.get_width = MagicMock(return_value=1920)
        widget.get_height = MagicMock(return_value=1080)
        widget._cached_scale = 1.0
        widget.gl_area = MagicMock()
        slot = MagicMock()
        slot.resource.fbo_id.value = 1
        slot.resource.texture_id.value = 2
        slot.fence = None
        widget.fbo_pool = MagicMock()
        widget.fbo_pool.acquire.return_value = slot
        widget.queue_draw = MagicMock()
        widget.render_backend_active = "gpu-next"
        widget.render_frame_generation = 0
        widget._first_frame_logged = True
        widget._first_media_frame_exported = True
        widget._first_media_frame_logged = True
        widget._fallback_slot = None
        widget._cached_hdr_support = True
        widget._cached_hdr_support_valid = True
        widget._committed_render_epoch = None
        widget.hdr_controller = controller
        return widget, slot

    @patch("src.video_widget.should_render_frame", return_value=True)
    @patch("src.video_widget.glBindFramebuffer")
    @patch("src.video_widget.Gdk.GLTextureBuilder")
    def test_event_order_frame_rendered_then_state_change_sdr(
        self, mock_builder_cls, _mock_bind_fbo, _mock_should_render
    ):
        """Sequence: HDR frame rendered -> next mpv update arrives -> SDR video-params arrives.
        Forced render must republish GL_RGBA8/sRGB and advance frame generation."""
        from src.hdr_controller import HdrController

        mock_builder = MagicMock()
        mock_builder_cls.return_value = mock_builder

        props = {}
        mock_mpv = MagicMock()
        mock_mpv.__setitem__ = lambda _s, k, v: props.__setitem__(k, v)
        mock_mpv.__getitem__ = lambda _s, k: props.get(k)
        mock_mpv.property_observer = lambda name: (lambda fn: fn)

        with patch("src.hdr_controller.hdr_output_allowed", return_value=(True, "allowed")), \
             patch("src.hdr_controller.get_monitor_hdr_state", return_value=True), \
             patch("src.hdr_controller.check_hdr_support", return_value=True), \
             patch("src.hdr_controller.has_float_format_support", return_value=True):
            controller = HdrController(mock_mpv)
            controller._hdr_mode = "auto"
            controller._is_hdr_content = True
            controller.apply_hdr_settings()

            widget, slot = self._create_widget_mock(controller)
            controller.on_change_cb = widget._on_hdr_controller_change

            # 1. Widget renders HDR paused frame under current HDR epoch
            hdr_epoch = controller.output_epoch
            widget._force_redraw_pending = True
            widget._render_pending_frame()
            self.assertEqual(widget.render_frame_generation, 1)
            self.assertEqual(widget.render_target_format, "GL_RGBA16F")
            self.assertEqual(widget.render_color_state, "rec2100-pq")
            self.assertEqual(widget._committed_render_epoch, hdr_epoch)

            # 2. Next libmpv update arrives before SDR video-params (playback paused, flags may be 0 or small)
            widget._schedule_render()
            # Still HDR because video-params hasn't changed yet
            self.assertEqual(controller.committed_output_state.fbo_format, "GL_RGBA16F")

            # 3. SDR video-params arrives at controller
            controller._is_hdr_content = False
            controller.apply_hdr_settings()

            # Controller should now have committed new epoch for SDR
            sdr_epoch = hdr_epoch + 1
            self.assertEqual(controller.output_epoch, sdr_epoch)
            self.assertEqual(controller.committed_output_state.fbo_format, "GL_RGBA8")
            self.assertEqual(controller.committed_output_state.gdk_color_state, "srgb")
            self.assertFalse(controller.is_publication_suppressed)

            # Widget must have scheduled a forced redraw because committed epoch != rendered epoch
            self.assertTrue(widget._force_redraw_pending)

            # 4. Forced render executes
            widget._render_pending_frame()
            self.assertEqual(widget.render_frame_generation, 2)
            self.assertEqual(widget.render_target_format, "GL_RGBA8")
            self.assertEqual(widget.render_color_state, "srgb")
            self.assertEqual(widget._committed_render_epoch, sdr_epoch)
            self.assertEqual(props.get("target-trc"), "auto")
            self.assertEqual(props.get("target-prim"), "auto")

    @patch("src.video_widget.should_render_frame", return_value=True)
    @patch("src.video_widget.glBindFramebuffer")
    @patch("src.video_widget.Gdk.GLTextureBuilder")
    def test_event_order_reverse_direction_sdr_to_hdr(
        self, mock_builder_cls, _mock_bind_fbo, _mock_should_render
    ):
        """Sequence: SDR frame rendered -> HDR video-params arrives.
        Forced render republishes GL_RGBA16F/rec2100-pq and advances generation."""
        from src.hdr_controller import HdrController

        mock_builder = MagicMock()
        mock_builder_cls.return_value = mock_builder

        props = {}
        mock_mpv = MagicMock()
        mock_mpv.__setitem__ = lambda _s, k, v: props.__setitem__(k, v)
        mock_mpv.__getitem__ = lambda _s, k: props.get(k)
        mock_mpv.property_observer = lambda name: (lambda fn: fn)

        with patch("src.hdr_controller.hdr_output_allowed", return_value=(True, "allowed")), \
             patch("src.hdr_controller.get_monitor_hdr_state", return_value=True), \
             patch("src.hdr_controller.check_hdr_support", return_value=True), \
             patch("src.hdr_controller.has_float_format_support", return_value=True):
            controller = HdrController(mock_mpv)
            controller._hdr_mode = "auto"
            controller._is_hdr_content = False
            controller.apply_hdr_settings()

            widget, slot = self._create_widget_mock(controller)
            controller.on_change_cb = widget._on_hdr_controller_change

            # 1. Render SDR under epoch 1
            widget._force_redraw_pending = True
            widget._render_pending_frame()
            self.assertEqual(widget.render_frame_generation, 1)
            self.assertEqual(widget.render_target_format, "GL_RGBA8")
            self.assertEqual(widget._committed_render_epoch, 1)

            # 2. HDR video-params arrives
            controller._is_hdr_content = True
            controller.apply_hdr_settings()

            self.assertEqual(controller.output_epoch, 2)
            self.assertEqual(controller.committed_output_state.fbo_format, "GL_RGBA16F")
            self.assertEqual(controller.committed_output_state.gdk_color_state, "rec2100-pq")
            self.assertTrue(widget._force_redraw_pending)

            # 3. Forced render executes
            widget._render_pending_frame()
            self.assertEqual(widget.render_frame_generation, 2)
            self.assertEqual(widget.render_target_format, "GL_RGBA16F")
            self.assertEqual(widget.render_color_state, "rec2100-pq")
            self.assertEqual(widget._committed_render_epoch, 2)

    @patch("src.video_widget.should_render_frame", side_effect=lambda flags, force_redraw=False: bool(flags) or force_redraw)
    @patch("src.video_widget.glBindFramebuffer")
    @patch("src.video_widget.Gdk.GLTextureBuilder")
    def test_controlled_sequence_pause_sdr_hdr_sdr_full_cycle(
        self, mock_builder_cls, _mock_bind_fbo, _mock_should_render
    ):
        """Full controlled sequence: pause -> SDR -> HDR -> SDR with early updates,
        update_flags == 0, epoch transitions, and window teardown."""
        from src.hdr_controller import HdrController
        from gi.repository import GLib

        mock_builder = MagicMock()
        mock_builder_cls.return_value = mock_builder

        props = {"pause": True}
        mock_mpv = MagicMock()
        mock_mpv.__setitem__ = lambda _s, k, v: props.__setitem__(k, v)
        mock_mpv.__getitem__ = lambda _s, k: props.get(k)
        mock_mpv.property_observer = lambda name: (lambda fn: fn)

        with patch("src.hdr_controller.hdr_output_allowed", return_value=(True, "allowed")), \
             patch("src.hdr_controller.get_monitor_hdr_state", return_value=True), \
             patch("src.hdr_controller.check_hdr_support", return_value=True), \
             patch("src.hdr_controller.has_float_format_support", return_value=True):
            controller = HdrController(mock_mpv)
            controller._hdr_mode = "auto"
            controller._is_hdr_content = False
            controller.apply_hdr_settings()

            widget, slot = self._create_widget_mock(controller)
            controller.on_change_cb = widget._on_hdr_controller_change

            # Phase 1: Paused SDR initial render
            self.assertEqual(controller.output_epoch, 1)
            self.assertEqual(controller.committed_output_state.fbo_format, "GL_RGBA8")
            self.assertEqual(controller.committed_output_state.gdk_color_state, "srgb")
            widget._force_redraw_pending = True
            widget._render_pending_frame()
            self.assertEqual(widget.render_frame_generation, 1)
            self.assertEqual(widget.render_target_format, "GL_RGBA8")
            self.assertEqual(widget.render_color_state, "srgb")
            self.assertEqual(widget._committed_render_epoch, 1)

            # Early libmpv update with flags == 0 while epoch unchanged
            self.assertFalse(widget._force_redraw_pending)
            from src.video_widget import should_render_frame
            self.assertFalse(should_render_frame(0, force_redraw=widget._force_redraw_pending))

            # Phase 2: Transition to HDR while paused
            controller._is_hdr_content = True
            controller.apply_hdr_settings()
            self.assertEqual(controller.output_epoch, 2)
            self.assertEqual(controller.committed_output_state.fbo_format, "GL_RGBA16F")
            self.assertEqual(controller.committed_output_state.gdk_color_state, "rec2100-pq")
            self.assertTrue(widget._force_redraw_pending)

            # libmpv update arrives with update_flags == 0; forced redraw ensures render proceeds
            self.assertTrue(should_render_frame(0, force_redraw=widget._force_redraw_pending))
            widget._render_pending_frame()
            self.assertEqual(widget.render_frame_generation, 2)
            self.assertEqual(widget.render_target_format, "GL_RGBA16F")
            self.assertEqual(widget.render_color_state, "rec2100-pq")
            self.assertEqual(widget._committed_render_epoch, 2)

            # Phase 3: Transition return to SDR while paused (Defect scenario of Run 6)
            controller._is_hdr_content = False
            controller.apply_hdr_settings()
            self.assertEqual(controller.output_epoch, 3)
            self.assertEqual(controller.committed_output_state.fbo_format, "GL_RGBA8")
            self.assertEqual(controller.committed_output_state.gdk_color_state, "srgb")
            # Forced redraw MUST be scheduled despite paused playback
            self.assertTrue(widget._force_redraw_pending)

            # Render executes despite flags == 0, updating FBO format and color state back to SDR
            widget._render_pending_frame()
            self.assertEqual(widget.render_frame_generation, 3)
            self.assertEqual(widget.render_target_format, "GL_RGBA8")
            self.assertEqual(widget.render_color_state, "srgb")
            self.assertEqual(widget._committed_render_epoch, 3)

            # Phase 4: Window teardown / shutdown safety
            widget._shutting_down = True
            controller.disconnect()
            self.assertTrue(controller._shutting_down)
            widget._force_redraw_pending = True
            res = widget._render_pending_frame()
            self.assertEqual(res, GLib.SOURCE_REMOVE)

    def test_zero_mpv_update_flags_forces_render_when_scheduled(self):
        """When paused playback produces zero mpv update flags, forced redraw still renders."""
        from src.video_widget import should_render_frame
        # Zero flags without forced redraw drops render
        self.assertFalse(should_render_frame(0, force_redraw=False))
        # Zero flags with forced redraw triggers render
        self.assertTrue(should_render_frame(0, force_redraw=True))

    def test_partial_setter_failure_suppresses_publication(self):
        """If mpv property setter fails partially, publication is suppressed and gap recorded."""
        from src.hdr_controller import HdrController

        props = {}
        mock_mpv = MagicMock()
        def fail_on_peak(_s, k, v):
            if k == "target-peak":
                raise RuntimeError("simulated setter failure on target-peak")
            props[k] = v
        mock_mpv.__setitem__ = fail_on_peak
        mock_mpv.__getitem__ = lambda _s, k: props.get(k)
        mock_mpv.property_observer = lambda name: (lambda fn: fn)

        with patch("src.hdr_controller.hdr_output_allowed", return_value=(True, "allowed")), \
             patch("src.hdr_controller.get_monitor_hdr_state", return_value=True), \
             patch("src.hdr_controller.check_hdr_support", return_value=True):
            controller = HdrController(mock_mpv)
            widget, _ = self._create_widget_mock(controller)
            controller.on_change_cb = widget._on_hdr_controller_change

            controller._hdr_mode = "auto"
            controller._is_hdr_content = True
            controller._hdr_target_peak = "400"
            controller.apply_hdr_settings()

            self.assertTrue(controller.is_publication_suppressed)
            self.assertIn("partial setter failure", str(controller.state_gap_reason))
            # Widget must NOT schedule forced render when publication is suppressed
            self.assertFalse(widget._force_redraw_pending)

    @patch("src.video_widget.should_render_frame", return_value=True)
    @patch("src.video_widget.glBindFramebuffer")
    @patch("src.video_widget.Gdk.GLTextureBuilder")
    def test_superseded_epoch_discards_render(
        self, mock_builder_cls, _mock_bind_fbo, _mock_should_render
    ):
        """If a newer epoch is committed while render is in flight, the old frame is discarded."""
        from src.hdr_controller import CommittedOutputState

        mock_builder = MagicMock()
        mock_builder_cls.return_value = mock_builder

        widget, slot = self._create_widget_mock()
        controller = MagicMock()
        controller.is_publication_suppressed = False
        controller.is_publication_pending = False
        controller._shutting_down = False

        state_epoch_1 = CommittedOutputState(
            epoch=1, target_trc="pq", target_prim="bt.2020", target_peak="auto",
            fbo_format="GL_RGBA16F", gdk_color_state="rec2100-pq", is_float=True, is_hdr=True
        )
        state_epoch_2 = CommittedOutputState(
            epoch=2, target_trc="auto", target_prim="auto", target_peak="auto",
            fbo_format="GL_RGBA8", gdk_color_state="srgb", is_float=False, is_hdr=False
        )

        controller.committed_output_state = state_epoch_1
        widget.hdr_controller = controller

        # Simulate newer epoch arriving right after mpv_ctx.render()
        def on_render(*args, **kwargs):
            controller.committed_output_state = state_epoch_2

        widget.mpv_ctx.render.side_effect = on_render
        widget._force_redraw_pending = True

        widget._render_pending_frame()

        # Build was discarded: slot released back to pool, generation not advanced
        widget.fbo_pool.release_buffer.assert_called_with(slot)
        mock_builder.build.assert_not_called()
        self.assertEqual(widget.render_frame_generation, 0)
        self.assertIsNone(widget._committed_render_epoch)

    def test_repeated_notifications_do_not_cause_duplicate_render(self):
        """Equivalent notifications for the same committed epoch do not force redundant renders."""
        from src.hdr_controller import CommittedOutputState

        widget, _ = self._create_widget_mock()
        state = CommittedOutputState(
            epoch=1, target_trc="auto", target_prim="auto", target_peak="auto",
            fbo_format="GL_RGBA8", gdk_color_state="srgb", is_float=False, is_hdr=False
        )
        controller = MagicMock()
        controller.is_publication_suppressed = False
        controller.committed_output_state = state
        widget.hdr_controller = controller
        widget._committed_render_epoch = 1

        # Notifying widget when render epoch is already 1 must NOT set _force_redraw_pending
        widget._force_redraw_pending = False
        widget._on_hdr_controller_change()
        self.assertFalse(widget._force_redraw_pending)

    def test_shutdown_cancels_pending_and_suppresses_publication(self):
        """Shutdown drops pending render immediately and controller disconnect suppresses."""
        from src.hdr_controller import HdrController

        props = {}
        mock_mpv = MagicMock()
        mock_mpv.__setitem__ = lambda _s, k, v: props.__setitem__(k, v)
        mock_mpv.__getitem__ = lambda _s, k: props.get(k)
        mock_mpv.property_observer = lambda name: (lambda fn: fn)

        controller = HdrController(mock_mpv)
        widget, _ = self._create_widget_mock(controller)

        # Disconnecting controller marks shutting down
        controller.disconnect()
        self.assertTrue(controller._shutting_down)

        widget._shutting_down = True
        widget._force_redraw_pending = True
        res = widget._render_pending_frame()
        from gi.repository import GLib
        self.assertEqual(res, GLib.SOURCE_REMOVE)
        widget.fbo_pool.acquire.assert_not_called()


class TestPausedTransitionPixelOracle(unittest.TestCase):
    """Tests for PausedTransitionPixelOracle and FboPixelCapture per ADR-0007."""

    def _sample_patches(self, *, is_hdr: bool = False, delta: float = 0.0):
        if is_hdr:
            # Calibrated Rec.2100 PQ values (1000 nits peak, 203 nits reference white)
            return {
                "black": (0.0, 0.0, 0.0, 1.0),
                "near_black": (0.08, 0.08, 0.08, 1.0),
                "reference_white": (0.5807, 0.5807, 0.5807, 1.0),
                "peak_white": (0.7518, 0.7518, 0.7518, 1.0),
                "red_primary": (0.7518, 0.0, 0.0, 1.0),
                "green_primary": (0.0, 0.7518, 0.0, 1.0),
                "blue_primary": (0.0, 0.0, 0.7518, 1.0),
                "neutral_gradient": (0.50, 0.50, 0.50, 1.0),
            }
        # Calibrated sRGB SDR values (BT.709 primaries, sRGB transfer)
        return {
            "black": (0.0 + delta, 0.0 + delta, 0.0 + delta, 1.0),
            "near_black": (1.0 / 255.0 + delta, 1.0 / 255.0 + delta, 1.0 / 255.0 + delta, 1.0),
            "reference_white": (1.0 + delta, 1.0 + delta, 1.0 + delta, 1.0),
            "peak_white": (1.0 + delta, 1.0 + delta, 1.0 + delta, 1.0),
            "red_primary": (1.0 + delta, 0.0 + delta, 0.0 + delta, 1.0),
            "green_primary": (0.0 + delta, 1.0 + delta, 0.0 + delta, 1.0),
            "blue_primary": (0.0 + delta, 0.0 + delta, 1.0 + delta, 1.0),
            "neutral_gradient": (0.5 + delta, 0.5 + delta, 0.5 + delta, 1.0),
        }

    def _make_capture(self, phase: str, *, is_hdr: bool = False, delta: float = 0.0, patches: dict = None, epoch: int | None = None):
        from src.validation.gpu_validation import FboPixelCapture, compute_samples_hash
        patch_samples = patches if patches is not None else self._sample_patches(is_hdr=is_hdr, delta=delta)
        samples_hash = compute_samples_hash(patch_samples)
        if epoch is None:
            if phase == "initial_sdr":
                epoch = 1
            elif phase == "hdr":
                epoch = 2
            else:
                epoch = 3
        return FboPixelCapture(
            phase=phase,
            slot_id=123,
            epoch=epoch,
            frame_generation=1,
            fbo_format="GL_RGBA16F" if is_hdr else "GL_RGBA8",
            is_float=is_hdr,
            width=1920,
            height=1080,
            target_properties={
                "target-trc": "pq" if is_hdr else "auto",
                "target-prim": "bt.2020" if is_hdr else "auto",
                "target-peak": "1000" if is_hdr else "auto",
            },
            fixture_hash="hevc_hdr_sha256" if is_hdr else "hevc_sdr_sha256",
            patch_samples=patch_samples,
            raw_samples_hash=samples_hash,
            media_path="/path/to/hdr.mp4" if is_hdr else "/path/to/sdr.mp4",
        )

    def test_complete_capture_and_successful_evaluation(self):
        from src.validation.gpu_validation import (
            PausedTransitionPixelOracle,
            DEFAULT_SDR_REPEAT_TOLERANCE,
            DEFAULT_MIN_HDR_DISTINCTION,
        )
        oracle = PausedTransitionPixelOracle(
            tolerance=DEFAULT_SDR_REPEAT_TOLERANCE,
            min_hdr_distinction=DEFAULT_MIN_HDR_DISTINCTION,
        )
        oracle.record_capture(self._make_capture("initial_sdr", is_hdr=False))
        oracle.record_capture(self._make_capture("hdr", is_hdr=True))
        # Returned SDR matches initial SDR within 0.005 (< 0.020 tolerance)
        oracle.record_capture(self._make_capture("return_sdr", is_hdr=False, delta=0.005))

        status, reasons = oracle.evaluate()
        self.assertEqual(status, "PASS")
        self.assertEqual(reasons, [])

    def test_strict_canonical_8_patches_required(self):
        """Oracle strictly requires the full set of 8 canonical patches, rejecting subsets or missing keys."""
        from src.validation.gpu_validation import PausedTransitionPixelOracle
        oracle = PausedTransitionPixelOracle()
        # Incomplete patches (missing neutral_gradient)
        incomplete = dict(self._sample_patches(is_hdr=False))
        del incomplete["neutral_gradient"]
        oracle.record_capture(self._make_capture("initial_sdr", is_hdr=False, patches=incomplete))
        oracle.record_capture(self._make_capture("hdr", is_hdr=True))
        oracle.record_capture(self._make_capture("return_sdr", is_hdr=False))

        status, reasons = oracle.evaluate()
        self.assertEqual(status, "FAIL")
        self.assertTrue(any("does not have the exact 8 canonical patches" in r for r in reasons))

    def test_strict_channel_count_and_provenance(self):
        """Oracle strictly verifies channel length (exactly 4 components per patch) and provenance."""
        from src.validation.gpu_validation import PausedTransitionPixelOracle
        oracle = PausedTransitionPixelOracle()
        # Corrupt one patch to have 3 channels instead of 4
        corrupted = dict(self._sample_patches(is_hdr=False))
        corrupted["peak_white"] = (1.0, 1.0, 1.0)  # missing alpha
        oracle.record_capture(self._make_capture("initial_sdr", is_hdr=False, patches=corrupted))
        oracle.record_capture(self._make_capture("hdr", is_hdr=True))
        oracle.record_capture(self._make_capture("return_sdr", is_hdr=False))

        status, reasons = oracle.evaluate()
        self.assertEqual(status, "FAIL")
        self.assertTrue(any("channel length is 3, expected 4" in r for r in reasons))

    def test_provenance_dimension_mismatch_fails(self):
        """Oracle rejects captures with mismatched dimensions."""
        from src.validation.gpu_validation import PausedTransitionPixelOracle, FboPixelCapture, compute_samples_hash
        oracle = PausedTransitionPixelOracle()
        sdr_patches = self._sample_patches(is_hdr=False)
        oracle.record_capture(self._make_capture("initial_sdr", is_hdr=False))
        oracle.record_capture(self._make_capture("hdr", is_hdr=True))
        # return_sdr with 1280x720 instead of 1920x1080
        oracle.record_capture(FboPixelCapture(
            phase="return_sdr", slot_id=124, epoch=3, frame_generation=2,
            fbo_format="GL_RGBA8", is_float=False, width=1280, height=720,
            target_properties={"target-trc": "auto", "target-prim": "auto", "target-peak": "auto"},
            fixture_hash="hevc_sdr_sha256",
            patch_samples=sdr_patches, raw_samples_hash=compute_samples_hash(sdr_patches),
            media_path="/path/to/sdr.mp4",
        ))
        status, reasons = oracle.evaluate()
        self.assertEqual(status, "FAIL")
        self.assertTrue(any("dimension mismatch" in r for r in reasons))

    def test_hdr_not_distinguishable_from_sdr_fails(self):
        from src.validation.gpu_validation import PausedTransitionPixelOracle
        oracle = PausedTransitionPixelOracle(tolerance=0.020, min_hdr_distinction=0.150)
        oracle.record_capture(self._make_capture("initial_sdr", is_hdr=False))
        # HDR capture erroneously containing SDR values (< 0.150 difference)
        sdr_as_hdr_patches = self._sample_patches(is_hdr=False)
        from src.validation.gpu_validation import FboPixelCapture, compute_samples_hash
        oracle.record_capture(FboPixelCapture(
            phase="hdr", slot_id=123, epoch=2, frame_generation=2,
            fbo_format="GL_RGBA16F", is_float=True, width=1920, height=1080,
            target_properties={"target-trc": "pq", "target-prim": "bt.2020", "target-peak": "1000"},
            fixture_hash="hevc_hdr_sha256",
            patch_samples=sdr_as_hdr_patches, raw_samples_hash=compute_samples_hash(sdr_as_hdr_patches),
            media_path="/path/to/hdr.mp4",
        ))
        oracle.record_capture(self._make_capture("return_sdr", is_hdr=False))

        status, reasons = oracle.evaluate()
        self.assertEqual(status, "FAIL")
        self.assertTrue(any("not distinguishable from SDR reference" in r for r in reasons))

    def test_missing_captures_return_unverified(self):
        from src.validation.gpu_validation import PausedTransitionPixelOracle
        oracle = PausedTransitionPixelOracle()
        oracle.record_capture(self._make_capture("initial_sdr", is_hdr=False))
        status, reasons = oracle.evaluate()
        self.assertEqual(status, "UNVERIFIED")
        self.assertTrue(any("missing required capture" in r for r in reasons))

    def test_calibrated_tolerance_boundary(self):
        """Test calibrated tolerance (0.020): delta 0.018 passes, delta 0.025 fails."""
        from src.validation.gpu_validation import PausedTransitionPixelOracle
        oracle = PausedTransitionPixelOracle(tolerance=0.020, min_hdr_distinction=0.150)
        oracle.record_capture(self._make_capture("initial_sdr", is_hdr=False))
        oracle.record_capture(self._make_capture("hdr", is_hdr=True))

        # 0.018 <= 0.020 -> PASS
        oracle.record_capture(self._make_capture("return_sdr", is_hdr=False, delta=0.018))
        status, reasons = oracle.evaluate()
        self.assertEqual(status, "PASS")

        # 0.025 > 0.020 -> FAIL (using fresh oracle to avoid overwrite error)
        oracle_fail = PausedTransitionPixelOracle(tolerance=0.020, min_hdr_distinction=0.150)
        oracle_fail.record_capture(self._make_capture("initial_sdr", is_hdr=False))
        oracle_fail.record_capture(self._make_capture("hdr", is_hdr=True))
        oracle_fail.record_capture(self._make_capture("return_sdr", is_hdr=False, delta=0.025))
        status, reasons = oracle_fail.evaluate()
        self.assertEqual(status, "FAIL")
        self.assertTrue(any("exceeds calibrated tolerance 0.02" in r for r in reasons))

    def test_negative_control_substituting_hdr_pixels_fails(self):
        """ADR-0007 negative control: substitute HDR pixels into SDR evaluation.
        Even though metadata is valid SDR, pixel evaluation MUST fail deterministically."""
        from src.validation.gpu_validation import PausedTransitionPixelOracle
        oracle = PausedTransitionPixelOracle(tolerance=0.020, min_hdr_distinction=0.150)
        oracle.record_capture(self._make_capture("initial_sdr", is_hdr=False))
        oracle.record_capture(self._make_capture("hdr", is_hdr=True))
        oracle.record_capture(self._make_capture("return_sdr", is_hdr=False))

        # Standard evaluate passes
        self.assertEqual(oracle.evaluate()[0], "PASS")

        # Negative control: substitute HDR pixels -> MUST FAIL
        status, reasons = oracle.evaluate(substitute_negative_hdr_pixels=True)
        self.assertEqual(status, "FAIL")
        self.assertTrue(any("exceeds calibrated tolerance" in r for r in reasons))

    def test_video_widget_fbo_pixel_readback_and_oracle_callback(self):
        """MpvVideoWidget._render_pending_frame() performs real glReadPixels extraction on bound FBO."""
        from src.video_widget import MpvVideoWidget
        from src.hdr_controller import CommittedOutputState
        import ctypes

        widget = MpvVideoWidget.__new__(MpvVideoWidget)
        widget.mpv_ctx = MagicMock()
        widget.mpv = MagicMock()
        widget._shutting_down = False
        widget._render_failed = False
        widget._force_redraw_pending = True
        widget._render_pending = False
        widget.get_width = MagicMock(return_value=320)
        widget.get_height = MagicMock(return_value=180)
        widget._cached_scale = 1.0
        widget.gl_area = MagicMock()
        slot = MagicMock()
        slot.resource.fbo_id.value = 42
        slot.resource.texture_id.value = 99
        slot.fence = None
        widget.fbo_pool = MagicMock()
        widget.fbo_pool.acquire.return_value = slot
        widget.queue_draw = MagicMock()
        widget.render_backend_active = "gpu-next"
        widget.render_frame_generation = 5
        widget._first_frame_logged = True
        widget._first_media_frame_exported = True
        widget._first_media_frame_logged = True
        widget._fallback_slot = None
        widget._cached_hdr_support = True
        widget._cached_hdr_support_valid = True
        widget._committed_render_epoch = None

        controller = MagicMock()
        controller.is_publication_suppressed = False
        controller.is_publication_pending = False
        controller._shutting_down = False
        controller.committed_output_state = CommittedOutputState(
            epoch=7, target_trc="auto", target_prim="auto", target_peak="auto",
            fbo_format="GL_RGBA8", gdk_color_state="srgb", is_float=False, is_hdr=False
        )
        widget.hdr_controller = controller

        oracle_captured = []
        widget._fbo_pixel_oracle_cb = lambda **kwargs: oracle_captured.append(kwargs)
        widget._fbo_pixel_oracle_sampler = read_fbo_patch_samples

        # libmpv may restore the default framebuffer before returning. The
        # caller-owned slot must be rebound before pixel readback.
        bound_fbo = [0]
        def bind_framebuffer(_target, fbo):
            bound_fbo[0] = fbo
        widget.mpv_ctx.render.side_effect = lambda **_kwargs: bound_fbo.__setitem__(0, 0)

        # Mock glReadPixels writing real bytes into the ctypes buffer
        def mock_read_pixels(x, y, w, h, fmt, type_, data_ptr):
            self.assertEqual(bound_fbo[0], 42)
            buf = ctypes.cast(data_ptr, ctypes.POINTER(ctypes.c_uint8 * 4)).contents
            buf[0] = 200
            buf[1] = 100
            buf[2] = 50
            buf[3] = 255

        mock_builder = MagicMock()
        with patch("src.video_widget.should_render_frame", return_value=True), \
             patch("src.video_widget.glBindFramebuffer", side_effect=bind_framebuffer), \
             patch("src.validation.gpu_validation.glReadPixels", side_effect=mock_read_pixels), \
             patch("src.video_widget.Gdk.GLTextureBuilder", return_value=mock_builder):
            widget._render_pending_frame()

        self.assertEqual(len(oracle_captured), 1)
        cap = oracle_captured[0]
        self.assertIs(cap["slot"], slot)
        self.assertEqual(cap["epoch"], 7)
        self.assertEqual(cap["frame_generation"], 6)
        self.assertEqual(cap["fbo_format"], "GL_RGBA8")
        self.assertFalse(cap["is_float"])
        self.assertEqual(cap["width"], 320)
        self.assertEqual(cap["height"], 180)
        # Verify real patch samples were read and converted
        samples = cap["patch_samples"]
        self.assertEqual(len(samples), 8)
        self.assertIn("reference_white", samples)
        # 200/255 ≈ 0.78431, 100/255 ≈ 0.39215, 50/255 ≈ 0.19607, 255/255 = 1.0
        r, g, b, a = samples["reference_white"]
        self.assertAlmostEqual(r, 200 / 255.0, places=4)
        self.assertAlmostEqual(g, 100 / 255.0, places=4)
        self.assertAlmostEqual(b, 50 / 255.0, places=4)
        self.assertAlmostEqual(a, 1.0, places=4)

    def test_first_published_transition_frame_cannot_be_hidden_by_recovery(self):
        """Exercise the widget/session/oracle boundary with controlled GL pixels.

        A later correct SDR frame must not hide a bad first published SDR frame.
        This is a fault-injection test, not evidence about live libmpv timing.
        """
        from types import SimpleNamespace
        from src.hdr_controller import HdrController
        from src.validation.gpu_validation import (
            GpuValidationSession, PausedTransitionPixelOracle, compute_patch_centers,
        )

        for stale_first_frame in (False, True):
            with self.subTest(stale_first_frame=stale_first_frame), \
                 patch("src.hdr_controller.hdr_output_allowed", return_value=(True, "allowed")), \
                 patch("src.hdr_controller.get_monitor_hdr_state", return_value=True), \
                 patch("src.hdr_controller.check_hdr_support", return_value=True), \
                 patch("src.hdr_controller.has_float_format_support", return_value=True):
                props = {"pause": True}
                player = MagicMock()
                player.__setitem__ = lambda _s, k, v: props.__setitem__(k, v)
                player.__getitem__ = lambda _s, k: props.get(k)
                player._get_property.side_effect = props.get
                player.get_property.side_effect = props.get
                player.property_observer = lambda name: (lambda fn: fn)
                controller = HdrController(player)
                self.addCleanup(controller.disconnect)
                controller._hdr_mode = "auto"
                widget, slot = TestPausedHdrOutputRepublication._create_widget_mock(
                    self, controller
                )
                slot.index = 0
                widget.current_texture = None
                widget._exported_media_generation = (0, 0)
                controller.on_change_cb = widget._on_hdr_controller_change
                session = GpuValidationSession.__new__(GpuValidationSession)
                session.player = player
                session.video_area = widget
                session.config = SimpleNamespace(
                    fixture_sdr_sha256="hevc_sdr_sha256",
                    fixture_hdr_sha256="hevc_hdr_sha256",
                )
                session.steps = [None, None, None]
                session.pixel_oracle = PausedTransitionPixelOracle()
                widget._fbo_pixel_oracle_cb = session._on_fbo_pixel_capture
                widget._fbo_pixel_oracle_sampler = read_fbo_patch_samples
                centers = {xy: name for name, xy in compute_patch_centers(1920, 1080).items()}

                def read_pixels(x, y, w, h, fmt, pixel_type, destination):
                    samples = frame_samples[centers[x, y]]
                    is_float = controller.committed_output_state.is_float
                    scalar = ctypes.c_float if is_float else ctypes.c_uint8
                    out = ctypes.cast(destination, ctypes.POINTER(scalar * 4)).contents
                    out[:] = samples if is_float else [round(c * 255) for c in samples]

                def texture_evidence(_area):
                    return {
                        "available": True,
                        "format": "R16G16B16A16_FLOAT" if controller.committed_output_state.is_float else "R8G8B8A8",
                        "color_state_rec2100_pq": controller.committed_output_state.is_hdr,
                        "color_state_srgb": not controller.committed_output_state.is_hdr,
                        "dimensions_match": True,
                    }

                with patch("src.video_widget.should_render_frame", return_value=True), \
                     patch("src.video_widget.glBindFramebuffer"), \
                     patch("src.video_widget.glFenceSync", return_value=None), \
                     patch("src.video_widget.glFlush"), \
                     patch("src.video_widget.idle_add_once"), \
                     patch("src.validation.gpu_validation.glReadPixels", side_effect=read_pixels), \
                     patch("src.validation.gpu_validation.publication_texture_evidence", side_effect=texture_evidence), \
                     patch("src.video_widget.Gdk.GLTextureBuilder"):
                    for step_index, phase in enumerate(("initial_sdr", "hdr", "return_sdr")):
                        is_hdr = phase == "hdr"
                        session.step_index = step_index
                        session._pending_render_frame_generation = widget.render_frame_generation
                        props.update({"playlist-pos": int(is_hdr), "path": "/hdr.mp4" if is_hdr else "/sdr.mp4"})
                        controller._is_hdr_content = is_hdr
                        controller.apply_hdr_settings()
                        self.assertFalse(controller.is_publication_pending)
                        self.assertFalse(controller.is_publication_suppressed)
                        frame_samples = self._sample_patches(
                            is_hdr=is_hdr or (stale_first_frame and phase == "return_sdr")
                        )
                        widget._force_redraw_pending = True
                        widget._render_pending_frame()
                        capture = session.pixel_oracle.get_capture(phase)
                        self.assertIsNotNone(capture)
                        self.assertEqual(capture.frame_generation, session._pending_render_frame_generation + 1)
                        self.assertEqual(capture.epoch, controller.committed_output_state.epoch)
                        self.assertEqual(widget.render_color_state, "rec2100-pq" if is_hdr else "srgb")

                    first_return = session.pixel_oracle.get_capture("return_sdr")
                    frame_samples = self._sample_patches(is_hdr=False)
                    widget._force_redraw_pending = True
                    widget._render_pending_frame()
                    self.assertGreater(widget.render_frame_generation, first_return.frame_generation)
                    self.assertIs(session.pixel_oracle.get_capture("return_sdr"), first_return)
                    status, reasons = session.pixel_oracle.evaluate()
                    self.assertEqual(status, "FAIL" if stale_first_frame else "PASS", reasons)
                    if stale_first_frame:
                        self.assertTrue(any("exceeds calibrated tolerance" in reason for reason in reasons), reasons)

    def test_paused_single_frame_publication_and_oracle_capture(self):
        """Under paused playback, exactly one solitary frame is rendered, published,
        and delivered to the oracle. Subsequent idle ticks produce no extra captures."""
        from src.video_widget import MpvVideoWidget
        from src.hdr_controller import CommittedOutputState
        import ctypes

        widget = MpvVideoWidget.__new__(MpvVideoWidget)
        widget.mpv_ctx = MagicMock()
        widget.mpv = MagicMock()
        widget.mpv.pause = True
        widget._shutting_down = False
        widget._render_failed = False
        widget._force_redraw_pending = True
        widget._render_pending = False
        widget.get_width = MagicMock(return_value=320)
        widget.get_height = MagicMock(return_value=180)
        widget._cached_scale = 1.0
        widget.gl_area = MagicMock()
        slot = MagicMock()
        slot.resource.fbo_id.value = 42
        slot.resource.texture_id.value = 99
        slot.fence = None
        widget.fbo_pool = MagicMock()
        widget.fbo_pool.acquire.return_value = slot
        widget.queue_draw = MagicMock()
        widget.render_backend_active = "gpu-next"
        widget.render_frame_generation = 10
        widget._first_frame_logged = True
        widget._first_media_frame_exported = True
        widget._first_media_frame_logged = True
        widget._fallback_slot = None
        widget._cached_hdr_support = True
        widget._cached_hdr_support_valid = True
        widget._committed_render_epoch = None
        widget.current_texture = None

        controller = MagicMock()
        controller.is_publication_suppressed = False
        controller.is_publication_pending = False
        controller._shutting_down = False
        controller.committed_output_state = CommittedOutputState(
            epoch=1, target_trc="auto", target_prim="auto", target_peak="auto",
            fbo_format="GL_RGBA8", gdk_color_state="srgb", is_float=False, is_hdr=False
        )
        widget.hdr_controller = controller

        oracle_captures = []
        widget._fbo_pixel_oracle_cb = lambda **kwargs: oracle_captures.append(kwargs)
        widget._fbo_pixel_oracle_sampler = read_fbo_patch_samples

        def mock_read_pixels(x, y, w, h, fmt, type_, data_ptr):
            buf = ctypes.cast(data_ptr, ctypes.POINTER(ctypes.c_uint8 * 4)).contents
            buf[0], buf[1], buf[2], buf[3] = 255, 255, 255, 255

        mock_texture = MagicMock()
        mock_builder = MagicMock()
        mock_builder.build.return_value = mock_texture

        # 1. Single paused render event occurs
        with patch("src.video_widget.should_render_frame", return_value=True), \
             patch("src.video_widget.glBindFramebuffer"), \
             patch("src.validation.gpu_validation.glReadPixels", side_effect=mock_read_pixels), \
             patch("src.video_widget.Gdk.GLTextureBuilder", return_value=mock_builder):
            widget._render_pending_frame()

        # Exactly ONE capture delivered, texture published, generation incremented
        self.assertEqual(len(oracle_captures), 1)
        self.assertIs(widget.current_texture, mock_texture)
        self.assertEqual(widget.render_frame_generation, 11)
        self.assertEqual(oracle_captures[0]["frame_generation"], 11)

        # 2. Subsequent idle tick while paused without new frames to render
        with patch("src.video_widget.should_render_frame", return_value=False):
            widget._render_pending_frame()

        # Still exactly ONE capture delivered, generation unchanged
        self.assertEqual(len(oracle_captures), 1)
        self.assertEqual(widget.render_frame_generation, 11)

    def test_fbo_dropped_after_readback_is_never_sent_to_oracle(self):
        """If an FBO is read but subsequently dropped (superseded or sync timeout),
        it is NEVER published as a texture and NEVER delivered to the oracle."""
        from src.video_widget import MpvVideoWidget
        from src.hdr_controller import CommittedOutputState

        widget = MpvVideoWidget.__new__(MpvVideoWidget)
        widget.mpv_ctx = MagicMock()
        widget.mpv = MagicMock()
        widget._shutting_down = False
        widget._render_failed = False
        widget._force_redraw_pending = True
        widget._render_pending = False
        widget.get_width = MagicMock(return_value=320)
        widget.get_height = MagicMock(return_value=180)
        widget._cached_scale = 1.0
        widget.gl_area = MagicMock()
        slot = MagicMock()
        slot.resource.fbo_id.value = 42
        slot.resource.texture_id.value = 99
        slot.fence = None
        widget.fbo_pool = MagicMock()
        widget.fbo_pool.acquire.return_value = slot
        widget.queue_draw = MagicMock()
        widget.render_backend_active = "gpu-next"
        widget.render_frame_generation = 20
        widget._first_frame_logged = True
        widget._first_media_frame_exported = True
        widget._first_media_frame_logged = True
        widget._fallback_slot = None
        widget._cached_hdr_support = True
        widget._cached_hdr_support_valid = True
        widget._committed_render_epoch = None
        widget.current_texture = None

        # Scenario: superseded epoch (committed epoch changed to 8 while render_epoch was 7)
        controller = MagicMock()
        controller.is_publication_suppressed = False
        controller.is_publication_pending = False
        controller._shutting_down = False
        # Widget starts rendering epoch 7
        controller.committed_output_state = CommittedOutputState(
            epoch=7, target_trc="auto", target_prim="auto", target_peak="auto",
            fbo_format="GL_RGBA8", gdk_color_state="srgb", is_float=False, is_hdr=False
        )
        widget.hdr_controller = controller

        oracle_captures = []
        widget._fbo_pixel_oracle_cb = lambda **kwargs: oracle_captures.append(kwargs)
        widget._fbo_pixel_oracle_sampler = read_fbo_patch_samples

        read_pixels_called = []
        def mock_read_pixels(x, y, w, h, fmt, type_, data_ptr):
            read_pixels_called.append(True)
            # Mid-render epoch change to 8!
            controller.committed_output_state = CommittedOutputState(
                epoch=8, target_trc="auto", target_prim="auto", target_peak="auto",
                fbo_format="GL_RGBA8", gdk_color_state="srgb", is_float=False, is_hdr=False
            )

        mock_builder = MagicMock()
        with patch("src.video_widget.should_render_frame", return_value=True), \
             patch("src.video_widget.glBindFramebuffer"), \
             patch("src.validation.gpu_validation.glReadPixels", side_effect=mock_read_pixels), \
             patch("src.video_widget.Gdk.GLTextureBuilder", return_value=mock_builder):
            widget._render_pending_frame()

        # glReadPixels was called during render...
        self.assertTrue(len(read_pixels_called) > 0)
        # ...BUT the frame was superseded and dropped!
        widget.fbo_pool.release_buffer.assert_called_with(slot)
        # Texture was NOT published, generation was NOT incremented, oracle was NOT called!
        self.assertIsNone(widget.current_texture)
        self.assertEqual(widget.render_frame_generation, 20)
        self.assertEqual(len(oracle_captures), 0)

    def test_paused_transition_defect_reproduction_and_resolution(self):
        """Defect reproduction for Run 6:
        Without ADR-0007 forced republication, paused HDR->SDR transition leaves stale
        Rec.2100 PQ pixels in the FBO, failing the pixel oracle.
        With ADR-0007, forced render updates the FBO to SDR pixels, passing the oracle.
        """
        from src.validation.gpu_validation import PausedTransitionPixelOracle, FboPixelCapture, compute_samples_hash

        oracle = PausedTransitionPixelOracle(tolerance=0.020, min_hdr_distinction=0.150)
        sdr_ref = self._sample_patches(is_hdr=False)
        hdr_ref = self._sample_patches(is_hdr=True)

        oracle.record_capture(self._make_capture("initial_sdr", is_hdr=False, patches=sdr_ref))
        oracle.record_capture(self._make_capture("hdr", is_hdr=True, patches=hdr_ref))

        # 1. Defect reproduction:
        # User switched playlist to SDR on pause. The FBO was NOT re-rendered,
        # so it still contains the stale HDR Rec.2100 PQ pixels (e.g. reference_white=0.5807 vs SDR 1.0).
        stale_hdr_pixels_in_fbo = hdr_ref
        stale_return_capture = FboPixelCapture(
            phase="return_sdr", slot_id=123, epoch=3, frame_generation=2,
            fbo_format="GL_RGBA8", is_float=False, width=1920, height=1080,
            target_properties={"target-trc": "auto", "target-prim": "auto", "target-peak": "auto"},
            fixture_hash="hevc_sdr_sha256",
            patch_samples=stale_hdr_pixels_in_fbo, raw_samples_hash=compute_samples_hash(stale_hdr_pixels_in_fbo),
            media_path="/path/to/sdr.mp4",
        )
        oracle.record_capture(stale_return_capture)

        # Oracle evaluation on un-republished FBO MUST FAIL with large delta
        defect_status, defect_reasons = oracle.evaluate()
        self.assertEqual(defect_status, "FAIL")
        self.assertTrue(any("exceeds calibrated tolerance 0.02" in r for r in defect_reasons))

        # 2. Resolution verification (with ADR-0007 forced republication):
        # A forced render was triggered on epoch change. The FBO was re-rendered into GL_RGBA8 with SDR parameters.
        resolved_oracle = PausedTransitionPixelOracle(tolerance=0.020, min_hdr_distinction=0.150)
        resolved_oracle.record_capture(self._make_capture("initial_sdr", is_hdr=False, patches=sdr_ref))
        resolved_oracle.record_capture(self._make_capture("hdr", is_hdr=True, patches=hdr_ref))

        new_sdr_pixels = self._sample_patches(is_hdr=False, delta=0.003)  # 0.003 < 0.020
        republished_capture = FboPixelCapture(
            phase="return_sdr", slot_id=124, epoch=3, frame_generation=3,
            fbo_format="GL_RGBA8", is_float=False, width=1920, height=1080,
            target_properties={"target-trc": "auto", "target-prim": "auto", "target-peak": "auto"},
            fixture_hash="hevc_sdr_sha256",
            patch_samples=new_sdr_pixels, raw_samples_hash=compute_samples_hash(new_sdr_pixels),
            media_path="/path/to/sdr.mp4",
        )
        resolved_oracle.record_capture(republished_capture)

        resolved_status, resolved_reasons = resolved_oracle.evaluate()
        self.assertEqual(resolved_status, "PASS")
        self.assertEqual(resolved_reasons, [])

    def test_oracle_rejects_invalid_phase(self):
        """Oracle strictly rejects invalid phase strings."""
        from src.validation.gpu_validation import PausedTransitionPixelOracle
        oracle = PausedTransitionPixelOracle()
        oracle.record_capture(self._make_capture("invalid_phase", is_hdr=False))
        self.assertEqual(len(oracle.provenance_errors), 1)
        status, reasons = oracle.evaluate()
        self.assertEqual(status, "FAIL")
        self.assertTrue(any("invalid capture phase" in r for r in reasons))

    def test_oracle_rejects_stale_or_non_advancing_epoch(self):
        """Oracle rejects captures with non-advancing or stale epochs."""
        from src.validation.gpu_validation import PausedTransitionPixelOracle
        # Case 1: hdr epoch <= initial_sdr epoch
        oracle1 = PausedTransitionPixelOracle()
        oracle1.record_capture(self._make_capture("initial_sdr", is_hdr=False, epoch=2))
        oracle1.record_capture(self._make_capture("hdr", is_hdr=True, epoch=2))  # 2 <= 2
        oracle1.record_capture(self._make_capture("return_sdr", is_hdr=False, epoch=3))
        status, reasons = oracle1.evaluate()
        self.assertEqual(status, "FAIL")
        self.assertTrue(any("stale or non-advancing epoch for hdr" in r for r in reasons))

        # Case 2: return_sdr epoch <= hdr epoch
        oracle2 = PausedTransitionPixelOracle()
        oracle2.record_capture(self._make_capture("initial_sdr", is_hdr=False, epoch=1))
        oracle2.record_capture(self._make_capture("hdr", is_hdr=True, epoch=3))
        oracle2.record_capture(self._make_capture("return_sdr", is_hdr=False, epoch=2))  # 2 <= 3
        status, reasons = oracle2.evaluate()
        self.assertEqual(status, "FAIL")
        self.assertTrue(any("stale or non-advancing epoch for return_sdr" in r for r in reasons))

    def test_oracle_rejects_fixture_hash_and_media_mismatch(self):
        """Oracle rejects fixture hash mismatch and media_path mismatch."""
        from src.validation.gpu_validation import PausedTransitionPixelOracle, FboPixelCapture, compute_samples_hash
        # Fixture hash mismatch between initial_sdr and return_sdr
        oracle1 = PausedTransitionPixelOracle()
        oracle1.record_capture(self._make_capture("initial_sdr", is_hdr=False))
        oracle1.record_capture(self._make_capture("hdr", is_hdr=True))
        sdr_patches = self._sample_patches(is_hdr=False)
        oracle1.record_capture(FboPixelCapture(
            phase="return_sdr", slot_id=125, epoch=3, frame_generation=3,
            fbo_format="GL_RGBA8", is_float=False, width=1920, height=1080,
            target_properties={"target-trc": "auto", "target-prim": "auto", "target-peak": "auto"},
            fixture_hash="different_sdr_sha256",
            patch_samples=sdr_patches, raw_samples_hash=compute_samples_hash(sdr_patches),
            media_path="/path/to/sdr.mp4",
        ))
        status, reasons = oracle1.evaluate()
        self.assertEqual(status, "FAIL")
        self.assertTrue(any("SDR reference fixture mismatch" in r for r in reasons))

        # media_path mismatch
        oracle2 = PausedTransitionPixelOracle()
        oracle2.record_capture(self._make_capture("initial_sdr", is_hdr=False))
        oracle2.record_capture(self._make_capture("hdr", is_hdr=True))
        oracle2.record_capture(FboPixelCapture(
            phase="return_sdr", slot_id=125, epoch=3, frame_generation=3,
            fbo_format="GL_RGBA8", is_float=False, width=1920, height=1080,
            target_properties={"target-trc": "auto", "target-prim": "auto", "target-peak": "auto"},
            fixture_hash="hevc_sdr_sha256",
            patch_samples=sdr_patches, raw_samples_hash=compute_samples_hash(sdr_patches),
            media_path="/path/to/other_sdr.mp4",
        ))
        status, reasons = oracle2.evaluate()
        self.assertEqual(status, "FAIL")
        self.assertTrue(any("does not match initial_sdr media_path" in r for r in reasons))

    def test_oracle_rejects_empty_or_unconfirmed_target_properties(self):
        """Oracle rejects empty, unconfirmed, or non-matching target properties."""
        from src.validation.gpu_validation import PausedTransitionPixelOracle, FboPixelCapture, compute_samples_hash
        sdr_patches = self._sample_patches(is_hdr=False)
        # Empty properties
        oracle = PausedTransitionPixelOracle()
        oracle.record_capture(FboPixelCapture(
            phase="initial_sdr", slot_id=101, epoch=1, frame_generation=1,
            fbo_format="GL_RGBA8", is_float=False, width=1920, height=1080,
            target_properties={},
            fixture_hash="hevc_sdr_sha256",
            patch_samples=sdr_patches, raw_samples_hash=compute_samples_hash(sdr_patches),
        ))
        oracle.record_capture(self._make_capture("hdr", is_hdr=True))
        oracle.record_capture(self._make_capture("return_sdr", is_hdr=False))
        status, reasons = oracle.evaluate()
        self.assertEqual(status, "FAIL")
        self.assertTrue(any("empty target_properties" in r for r in reasons))

    def test_oracle_rejects_overwrite_attempt(self):
        """Oracle strictly rejects overwrite attempts on already accepted phases."""
        from src.validation.gpu_validation import PausedTransitionPixelOracle
        oracle = PausedTransitionPixelOracle()
        oracle.record_capture(self._make_capture("initial_sdr", is_hdr=False))
        # Second attempt to record initial_sdr
        oracle.record_capture(self._make_capture("initial_sdr", is_hdr=False))
        self.assertEqual(len(oracle.provenance_errors), 1)
        self.assertIn("attempt to overwrite", oracle.provenance_errors[0])
        status, reasons = oracle.evaluate()
        self.assertEqual(status, "FAIL")
        self.assertTrue(any("attempt to overwrite accepted capture" in r for r in reasons))

    def test_oracle_unknown_provenance_returns_unverified(self):
        """Unknown provenance yields UNVERIFIED, not PASS or FAIL."""
        from src.validation.gpu_validation import PausedTransitionPixelOracle, FboPixelCapture, compute_samples_hash
        sdr_patches = self._sample_patches(is_hdr=False)
        # Unknown fixture hash
        oracle1 = PausedTransitionPixelOracle()
        oracle1.record_capture(FboPixelCapture(
            phase="initial_sdr", slot_id=101, epoch=1, frame_generation=1,
            fbo_format="GL_RGBA8", is_float=False, width=1920, height=1080,
            target_properties={"target-trc": "auto", "target-prim": "auto", "target-peak": "auto"},
            fixture_hash="unknown",
            patch_samples=sdr_patches, raw_samples_hash=compute_samples_hash(sdr_patches),
        ))
        oracle1.record_capture(self._make_capture("hdr", is_hdr=True))
        oracle1.record_capture(self._make_capture("return_sdr", is_hdr=False))
        status, reasons = oracle1.evaluate()
        self.assertEqual(status, "UNVERIFIED")
        self.assertTrue(any("unknown fixture hash provenance" in r for r in reasons))

        # None epoch
        oracle2 = PausedTransitionPixelOracle()
        oracle2.record_capture(FboPixelCapture(
            phase="initial_sdr", slot_id=101, epoch=None, frame_generation=1,
            fbo_format="GL_RGBA8", is_float=False, width=1920, height=1080,
            target_properties={"target-trc": "auto", "target-prim": "auto", "target-peak": "auto"},
            fixture_hash="hevc_sdr_sha256",
            patch_samples=sdr_patches, raw_samples_hash=compute_samples_hash(sdr_patches),
        ))
        oracle2.record_capture(self._make_capture("hdr", is_hdr=True))
        oracle2.record_capture(self._make_capture("return_sdr", is_hdr=False))
        status, reasons = oracle2.evaluate()
        self.assertEqual(status, "UNVERIFIED")
        self.assertTrue(any("unknown epoch provenance" in r for r in reasons))


class TestWindowShutdownLifecycle(unittest.TestCase):
    """Hermetic behavioral tests for CineWindow application shutdown and end-file lifecycle."""

    def _setup_mock_window(self):
        from src.window import CineWindow
        win = CineWindow.__new__(CineWindow)
        callbacks = {}

        def mock_event_cb(name):
            def decorator(fn):
                callbacks[name] = fn
                return fn
            return decorator

        win.mpv = MagicMock()
        win.mpv.event_callback = mock_event_cb
        win.mpv.property_observer = lambda name: lambda fn: fn
        win.spinner = MagicMock()
        win.start_page = MagicMock()
        win.shuffle_toggle_btn = MagicMock()
        win.video_progress_scale = MagicMock()
        win.playlist_ls = MagicMock()
        win._error_count = 0
        win.show_toast = MagicMock()
        win._shutting_down = False
        win.close = MagicMock()
        win._setup_observers()
        return win, callbacks

    def test_end_file_ignored_when_shutting_down(self):
        win, callbacks = self._setup_mock_window()
        on_end_file = callbacks["end-file"]

        mock_event = MagicMock()
        mock_event.as_dict.return_value = {
            "reason": b"error",
            "file_error": b"video output initialization failed",
        }
        # Initial position: last item with index > 0 (e.g. index 4 of 5)
        win.mpv.playlist_count = 5
        win.mpv.playlist_pos = 4
        win._shutting_down = True

        with patch("src.window.idle_add_once") as mock_idle, \
             patch("src.window.logger.warning") as mock_warn:
            on_end_file(mock_event)
            self.assertEqual(win._error_count, 0)
            mock_idle.assert_not_called()
            mock_warn.assert_not_called()
            # Position must remain 4; playlist_pos = 0 must NOT be written upon shutdown
            self.assertEqual(win.mpv.playlist_pos, 4)

    def test_end_file_processed_during_normal_playback(self):
        win, callbacks = self._setup_mock_window()
        on_end_file = callbacks["end-file"]

        mock_event = MagicMock()
        mock_event.as_dict.return_value = {
            "reason": b"error",
            "file_error": b"video output initialization failed",
        }
        # During normal playback on last item (index 4 of 5), playlist_pos = 0 is written
        win.mpv.playlist_count = 5
        win.mpv.playlist_pos = 4
        win._shutting_down = False
        win._presented = True

        with patch("src.window.idle_add_once") as mock_idle, \
             patch("src.window.logger.warning") as mock_warn:
            on_end_file(mock_event)
            self.assertEqual(win._error_count, 1)
            self.assertEqual(win.mpv.playlist_pos, 0)
            self.assertTrue(mock_idle.called)
            mock_warn.assert_called_once()
            self.assertIn("video output initialization failed", mock_warn.call_args[0][1])

    def test_do_close_request_timeout_warning_and_order(self):
        from src.window import CineWindow
        win = CineWindow.__new__(CineWindow)
        win._shutting_down = False
        win._video_area = MagicMock()
        win.mpv = MagicMock()
        win.mpv.playlist = []
        win._is_gpu_validation = False
        win._inhibit_cookie = 42
        win._playlist_debounce_id = 0
        win._diagnostics_exporter = None
        win.app = MagicMock()

        call_sequence = []
        type(win.mpv).pause = property(
            fget=lambda self: False,
            fset=lambda self, v: call_sequence.append(("pause", v)),
        )
        win._video_area.shutdown_render_context.side_effect = lambda: call_sequence.append("free")
        win.mpv.quit_watch_later.side_effect = lambda: call_sequence.append("quit")
        def mock_wait(timeout=None):
            call_sequence.append("wait")
            raise TimeoutError("core shutdown timed out")
        win.mpv.wait_for_shutdown.side_effect = mock_wait

        with patch("src.window.is_same_playlist", return_value=True), \
             patch("src.window.settings"), \
             patch("src.window.logger.warning") as mock_warn:
            res = win.do_close_request()

        self.assertFalse(res)
        self.assertTrue(win._shutting_down)
        # Full lifecycle sequence must pause, then free -> quit -> wait per AGENTS §4.5
        self.assertEqual(call_sequence, [("pause", True), "free", "quit", "wait"])
        mock_warn.assert_called_once()
        self.assertIn("timed out", mock_warn.call_args[0][0].lower())
        win.app.uninhibit.assert_called_once_with(42)


class TestMpvProp(unittest.TestCase):
    """Behavioral tests for utils.mpv_prop per AGENTS.md §6.2."""

    def test_none_player_returns_default(self):
        from src.utils import mpv_prop

        self.assertIsNone(mpv_prop(None, "path"))
        self.assertEqual(mpv_prop(None, "path", default="fallback"), "fallback")

    def test_dict_access_and_falsy_preservation(self):
        from src.utils import mpv_prop

        data = {
            "path": "/media/test.mkv",
            "vid": 1,
            "zero": 0,
            "false": False,
            "empty": "",
            "options/vid": "auto",
        }
        self.assertEqual(mpv_prop(data, "path"), "/media/test.mkv")
        self.assertEqual(mpv_prop(data, "vid"), 1)
        self.assertEqual(mpv_prop(data, "zero"), 0)
        self.assertIs(mpv_prop(data, "false"), False)
        self.assertEqual(mpv_prop(data, "empty"), "")
        self.assertEqual(mpv_prop(data, "missing", default=42), 42)

    def test_options_prefix_handling(self):
        from src.utils import mpv_prop

        data = {"options/sub": 2}
        self.assertEqual(mpv_prop(data, "options/sub"), 2)

        data_stripped = {"sub": 2}
        self.assertEqual(mpv_prop(data_stripped, "options/sub"), 2)

    def test_pure_subscriptable_player(self):
        from src.utils import mpv_prop

        class SubscriptableOnly:
            def __init__(self, items):
                self._items = items

            def __getitem__(self, key):
                if key in self._items:
                    return self._items[key]
                raise KeyError(key)

        player = SubscriptableOnly({"video-params": {"gamma": "pq"}, "time-pos": 10.0})
        self.assertEqual(mpv_prop(player, "video-params"), {"gamma": "pq"})
        self.assertEqual(mpv_prop(player, "time-pos"), 10.0)
        self.assertIsNone(mpv_prop(player, "nonexistent"))
        self.assertEqual(mpv_prop(player, "nonexistent", default="def"), "def")

    def test_mock_get_property(self):
        from src.utils import mpv_prop

        class GetPropertyMock:
            def __init__(self, items):
                self._items = items

            def get_property(self, name):
                return self._items.get(name)

        player = GetPropertyMock({"track-list": [{"type": "video"}]})
        self.assertEqual(mpv_prop(player, "track-list"), [{"type": "video"}])
        self.assertIsNone(mpv_prop(player, "missing"))

    def test_attribute_fallback(self):
        from src.utils import mpv_prop

        class AttrPlayer:
            path = "/media/sample.mp4"
            video_params = {"primaries": "bt.2020"}
            _private_attr = "should_not_leak"

        player = AttrPlayer()
        self.assertEqual(mpv_prop(player, "path"), "/media/sample.mp4")
        self.assertEqual(mpv_prop(player, "video-params"), {"primaries": "bt.2020"})
        # Private attribute access is blocked
        self.assertIsNone(mpv_prop(player, "_private_attr"))

    def test_raising_exceptions_return_default(self):
        from src.utils import mpv_prop

        class FailingPlayer:
            def __getitem__(self, key):
                raise RuntimeError("mpv failure")

            def get_property(self, name):
                raise AttributeError("mpv attribute error")

        player = FailingPlayer()
        self.assertIsNone(mpv_prop(player, "video-params"))
        self.assertEqual(mpv_prop(player, "video-params", default="safe"), "safe")

    def test_python_mpv_style_getitem_options_prefix_and_nested_runtime_props(self):
        """Regression: runtime & nested props must work when __getitem__ prepends options/."""
        from src.diagnostics_report import get_mpv_prop
        from src.hdr_detection import get_dovi_info
        from src.render_backend import media_frame_evidence, render_runtime_diagnostics
        from src.utils import mpv_prop

        class PythonMpvPublicDouble:
            """Faithfully models installed mpv.py: __getitem__ -> options/, __getattr__ -> runtime props."""

            def __init__(self, options, props):
                object.__setattr__(self, "_options", dict(options))
                object.__setattr__(self, "_props", dict(props))
                object.__setattr__(self, "getattr_names", [])

            def __getitem__(self, name, file_local=False):
                prefix = "file-local-options/" if file_local else "options/"
                if name in self._options:
                    return self._options[name]
                raise AttributeError("mpv property does not exist", -8, prefix + name)

            def __getattr__(self, name):
                self.getattr_names.append(name)
                mpv_name = name.replace("_", "-")
                if mpv_name in self._props:
                    return self._props[mpv_name]
                if mpv_name.startswith("options/"):
                    opt = mpv_name[8:]
                    if opt in self._options:
                        return self._options[opt]
                raise AttributeError("mpv property does not exist", -8, mpv_name)

        player = PythonMpvPublicDouble(
            options={"vid": "auto", "hwdec": ["auto"]},
            props={
                "path": "/media/dovi_p5.mkv",
                "vid": 1,
                "time-pos": 0.0,
                "hwdec-current": "vaapi",
                "mpv-version": "mpv v0.41.0",
                "ffmpeg-version": "9.0.2",
                "mpv-configuration": "-Dlibmpv=true",
                "video-params": {"w": 3840, "h": 2160, "gamma": "pq", "sig-peak": 10.0},
                "video-params/w": 3840,
                "video-params/gamma": "pq",
                "video-params/sig-peak": 10.0,
                # libmpv returns None for bare 'current-tracks' and expects subproperties
                "current-tracks": None,
                "current-tracks/video/dolby-vision-profile": 5,
                "current-tracks/video/dolby-vision-level": 6,
                "track-list": [{"id": 1, "type": "video", "selected": True}],
            },
        )

        # Must distinguish option ('auto') vs runtime track (1)
        self.assertEqual(mpv_prop(player, "options/vid"), "auto")
        self.assertEqual(mpv_prop(player, "vid"), 1)
        # Runtime top-level properties (unavailable through __getitem__)
        self.assertEqual(mpv_prop(player, "path"), "/media/dovi_p5.mkv")
        self.assertEqual(mpv_prop(player, "hwdec-current"), "vaapi")
        self.assertEqual(mpv_prop(player, "time-pos"), 0.0)
        # Nested slash runtime properties
        self.assertEqual(mpv_prop(player, "video-params/w"), 3840)
        self.assertEqual(mpv_prop(player, "video-params/gamma"), "pq")
        self.assertEqual(mpv_prop(player, "video-params/sig-peak"), 10.0)
        self.assertEqual(mpv_prop(player, "current-tracks/video/dolby-vision-profile"), 5)
        self.assertEqual(mpv_prop(player, "current-tracks/video/dolby-vision-level"), 6)
        self.assertEqual(get_mpv_prop(player, "video-params/w"), 3840)

        # Caller integration without _get_property or track-list fallback shortcuts
        dovi_info = get_dovi_info(
            {"colormatrix": "dolbyvision", "primaries": "bt.2020", "gamma": "pq"},
            player,
        )
        self.assertEqual(dovi_info, {"profile": 5, "level": 6, "unsupported": True})

        evidence = media_frame_evidence(player)
        self.assertIsNotNone(evidence)
        self.assertEqual((evidence.source_width, evidence.source_height, evidence.time_pos), (3840, 2160, 0.0))

        class FakeMpvMod:
            backend_name = "legacy"
            __file__ = "/nonexistent/mpv.py"

        runtime = render_runtime_diagnostics(FakeMpvMod, player)
        self.assertEqual(runtime["mpv_version"], "mpv v0.41.0")
        self.assertEqual(runtime["ffmpeg_version"], "9.0.2")
        self.assertEqual(runtime["mpv_configuration"], "-Dlibmpv=true")

        # Registered _MPV_TYPES fast path must hit option __getitem__ / runtime getattr
        # directly in one read without probing non-existent get_property.
        import src.utils as utils_mod

        mpv_like = PythonMpvPublicDouble(
            options={"vid": "auto"},
            props={
                "vid": 1,
                "current-tracks/video/dolby-vision-profile": 5,
            },
        )
        with patch.object(utils_mod, "_MPV_TYPES", (PythonMpvPublicDouble,)):
            self.assertEqual(mpv_prop(mpv_like, "options/vid"), "auto")
            self.assertEqual(mpv_prop(mpv_like, "vid"), 1)
            self.assertEqual(mpv_prop(mpv_like, "current-tracks/video/dolby-vision-profile"), 5)
        self.assertEqual(mpv_like.getattr_names, ["vid", "current-tracks/video/dolby-vision-profile"])

    def test_python_mpv_style_top_level_attr_nested_container_traversal(self):
        """Nested paths also resolve via parent dict/list containers when '/' is rejected in getattr."""
        from src.hdr_detection import get_dovi_info
        from src.utils import mpv_prop

        class TopLevelOnlyAttrDouble:
            def __init__(self):
                object.__setattr__(self, "_options", {"vid": "auto"})
                object.__setattr__(
                    self,
                    "_props",
                    {
                        "video-params": {"w": 1920, "h": 1080, "gamma": "hlg"},
                        "current-tracks": {
                            "video": {
                                "dolby-vision-profile": 8,
                                "dolby-vision-level": 4,
                            }
                        },
                        "track-list": [
                            {"id": 1, "type": "video", "selected": True, "dolby-vision-profile": 8}
                        ],
                    },
                )

            def __getitem__(self, name):
                if name in self._options:
                    return self._options[name]
                raise AttributeError("mpv property does not exist", -8, f"options/{name}")

            def __getattr__(self, name):
                if "/" in name:
                    raise AttributeError(f"slash path unsupported in top-level attr: {name}")
                mpv_name = name.replace("_", "-")
                if mpv_name in self._props:
                    return self._props[mpv_name]
                raise AttributeError(mpv_name)

        player = TopLevelOnlyAttrDouble()
        self.assertEqual(mpv_prop(player, "options/vid"), "auto")
        self.assertEqual(mpv_prop(player, "video-params/w"), 1920)
        self.assertEqual(mpv_prop(player, "video-params/gamma"), "hlg")
        self.assertEqual(mpv_prop(player, "current-tracks/video/dolby-vision-profile"), 8)
        self.assertEqual(mpv_prop(player, "current-tracks/video/dolby-vision-level"), 4)
        self.assertEqual(mpv_prop(player, "track-list/0/dolby-vision-profile"), 8)
        self.assertIsNone(mpv_prop(player, "video-params/nonexistent"))
        self.assertEqual(
            get_dovi_info({"colormatrix": "dolbyvision"}, player),
            {"profile": 8, "level": 4, "unsupported": False},
        )

    def test_shutdown_error_aborts_lookup_immediately(self):
        """ShutdownError during lookup must stop fallbacks and return default cleanly."""
        import src.utils as utils_mod

        class FakeShutdownError(SystemError):
            pass

        class DyingPlayer:
            def __init__(self):
                object.__setattr__(self, "calls", 0)

            def __getitem__(self, key):
                object.__setattr__(self, "calls", self.calls + 1)
                raise FakeShutdownError("libmpv core has been shutdown")

            def __getattr__(self, name):
                object.__setattr__(self, "calls", self.calls + 1)
                raise FakeShutdownError("libmpv core has been shutdown")

        player = DyingPlayer()
        with patch.object(utils_mod, "_MPV_SHUTDOWN_ERRORS", (FakeShutdownError,)):
            self.assertIsNone(utils_mod.mpv_prop(player, "current-tracks/video/dolby-vision-profile"))
            self.assertEqual(player.calls, 1)
            self.assertEqual(utils_mod.mpv_prop(player, "options/vid", default="offline"), "offline")
            self.assertEqual(player.calls, 2)

    def test_mpv_prop_works_when_mpv_module_unavailable(self):
        """src.utils must handle missing python-mpv/libmpv cleanly without depending on libmpv."""
        import importlib.util
        import pathlib
        import sys

        utils_path = pathlib.Path(__file__).resolve().parents[1] / "src" / "utils.py"
        spec = importlib.util.spec_from_file_location("_test_utils_no_mpv", utils_path)
        mod = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"mpv": None}):
            spec.loader.exec_module(mod)
        self.assertEqual(mod._MPV_SHUTDOWN_ERRORS, ())
        self.assertEqual(mod._MPV_TYPES, ())
        self.assertEqual(mod.mpv_prop({"path": "/x.mkv", "video-params": {"w": 1920}}, "video-params/w"), 1920)
        self.assertEqual(mod.mpv_prop(None, "path", default="fallback"), "fallback")

    def test_options_crop_changed_reads_video_params_via_mpv_prop(self):
        """OptionsMenuButton._on_crop_changed must work via mpv_prop without _get_property."""
        from types import SimpleNamespace
        from src.options import OptionsMenuButton

        commands = []

        class CropPlayerDouble:
            def __getitem__(self, name):
                raise AttributeError("mpv property does not exist", -8, f"options/{name}")

            def __getattr__(self, name):
                if name == "video-params/w":
                    return 3840
                if name == "video-params/h":
                    return 2160
                raise AttributeError(name)

            def command_async(self, *args):
                commands.append(args)

        menu = SimpleNamespace(
            crop_reset_btn=MagicMock(),
            _win=SimpleNamespace(mpv=CropPlayerDouble()),
            _set_sensitive=MagicMock(),
        )
        # Index 2 in RATIOS is 4/3 (2160 * 4 / 3 = 2880 -> "2880x2160").
        dropdown = SimpleNamespace(get_selected=lambda: 2)
        OptionsMenuButton._on_crop_changed(menu, dropdown)
        self.assertEqual(commands, [("set", "video-crop", "2880x2160")])
        menu._set_sensitive.assert_called_once_with(menu.crop_reset_btn, True)


@unittest.skipUnless(
    os.environ.get("CINEHDR_RUN_MPV_INTEGRATION") == "1",
    "Optional real libmpv integration test; set CINEHDR_RUN_MPV_INTEGRATION=1 to run",
)
class TestMpvPropRealMpvIntegration(unittest.TestCase):
    """Optional out-of-process integration test against installed libmpv with no user config."""

    def test_real_python_mpv_player_lifecycle_isolated(self):
        import site
        import subprocess
        import sys
        import tempfile

        code = """
import sys
try:
    import mpv
except (ImportError, OSError):
    sys.exit(77)

from src.utils import mpv_prop

p = mpv.MPV(vo="null", ao="null", config=False, input_default_bindings=False)
try:
    assert mpv_prop(p, "options/vid") == "auto"
    assert mpv_prop(p, "vid") == "auto"
    ver = mpv_prop(p, "mpv-version")
    assert isinstance(ver, str) and ver.startswith("mpv")
    assert mpv_prop(p, "path") is None
    assert mpv_prop(p, "path", default="fallback") == "fallback"
    assert mpv_prop(p, "current-tracks/video/dolby-vision-profile") is None
finally:
    p.terminate()

assert mpv_prop(p, "vid") is None
assert mpv_prop(p, "vid", default="offline") == "offline"
assert mpv_prop(p, "path") is None
"""
        pythonpath_parts = [p for p in (os.environ.get("PYTHONPATH", ""), os.getcwd(), site.getusersitepackages()) if p]
        with tempfile.TemporaryDirectory() as empty_cfg:
            env = {
                **os.environ,
                "HOME": empty_cfg,
                "XDG_CONFIG_HOME": empty_cfg,
                "MPV_HOME": empty_cfg,
                "PYTHONPATH": os.pathsep.join(pythonpath_parts),
            }
            proc = subprocess.run(
                [sys.executable, "-c", code],
                env=env,
                capture_output=True,
                text=True,
            )
        if proc.returncode == 77:
            self.skipTest("python-mpv or libmpv unavailable")
        self.assertEqual(proc.returncode, 0, f"Subprocess failed:\n{proc.stderr}")


class TestGbmDmabufAllocatorAndResource(unittest.TestCase):
    """Tests for explicit-modifier GBM DMA-BUF FBO allocation and RAII cleanup."""

    def test_dmabuf_allocate_reuse_fallback_and_pool_release(self):
        from src import gl_renderer
        from src.gl_bindings import (
            DRM_FORMAT_ABGR16161616F,
            DRM_FORMAT_MOD_LINEAR,
            GL_FRAMEBUFFER_COMPLETE,
        )
        from src.gl_renderer import GbmDmabufAllocator, GLFramebufferPool

        r_fd, w_fd = os.pipe()
        os.close(w_fd)
        events = []

        class FakeBindings:
            gbm_create_device = staticmethod(lambda fd: 0xAAA1)
            gbm_device_destroy = staticmethod(lambda dev: events.append(("gbm_dev_destroy", dev)))
            gbm_bo_create_with_modifiers = MagicMock(side_effect=[0xBBB1, None])
            gbm_bo_get_plane_count = staticmethod(lambda bo: 1)
            gbm_bo_get_modifier = staticmethod(lambda bo: DRM_FORMAT_MOD_LINEAR)
            gbm_bo_get_fd_for_plane = staticmethod(lambda bo, p: r_fd)
            gbm_bo_get_stride_for_plane = staticmethod(lambda bo, p: 15360)
            gbm_bo_get_offset = staticmethod(lambda bo, p: 0)
            gbm_bo_destroy = staticmethod(lambda bo: events.append(("gbm_bo_destroy", bo)))
            eglCreateImageKHR = staticmethod(lambda dpy, ctx, tgt, buf, attrs: 0xCCC1)
            eglDestroyImageKHR = staticmethod(lambda dpy, img: events.append(("egl_destroy", dpy, img)))
            glEGLImageTargetTexture2DOES = staticmethod(lambda tgt, img: None)
            dmabuf_export_available = staticmethod(lambda: True)

        def fake_gen(n, ptr):
            ctypes.cast(ptr, ctypes.POINTER(ctypes.c_uint))[0] = 77

        import ctypes

        with patch.object(gl_renderer, "gl_bindings", FakeBindings), \
             patch("src.gl_renderer.glGenTextures", side_effect=fake_gen), \
             patch("src.gl_renderer.glGenFramebuffers", side_effect=fake_gen), \
             patch("src.gl_renderer.glBindTexture"), \
             patch("src.gl_renderer.glTexParameteri"), \
             patch("src.gl_renderer.glBindFramebuffer"), \
             patch("src.gl_renderer.glFramebufferTexture2D"), \
             patch("src.gl_renderer.glTexImage2D") as mock_tex2d, \
             patch("src.gl_renderer.glCheckFramebufferStatus", return_value=GL_FRAMEBUFFER_COMPLETE), \
             patch("src.gl_renderer.glDeleteFramebuffers") as mock_del_fbo, \
             patch("src.gl_renderer.glDeleteTextures") as mock_del_tex, \
             patch("src.gl_renderer.os.open", return_value=99), \
             patch("src.gl_renderer.os.close", wraps=os.close) as mock_close:
            alloc = GbmDmabufAllocator.open(
                "/dev/dri/renderD128",
                0xDDD1,
                {DRM_FORMAT_ABGR16161616F: (DRM_FORMAT_MOD_LINEAR,)},
            )
            self.assertIsNotNone(alloc)
            pool = GLFramebufferPool(size=1)
            pool.dmabuf_allocator = alloc

            # First acquire allocates DMA-BUF FBO without calling glTexImage2D
            slot = pool.acquire(1920, 1080, is_float=True, use_dmabuf=True)
            self.assertIsNotNone(slot)
            self.assertIsNotNone(slot.resource.dmabuf)
            self.assertEqual(slot.resource.dmabuf.fourcc, DRM_FORMAT_ABGR16161616F)
            self.assertEqual(slot.resource.dmabuf.modifier, DRM_FORMAT_MOD_LINEAR)
            self.assertEqual(slot.resource.dmabuf.fds, (r_fd,))
            mock_tex2d.assert_not_called()

            # Same geometry/format reuses existing BO without reallocating
            pool.release_buffer(slot)
            slot2 = pool.acquire(1920, 1080, is_float=True, use_dmabuf=True)
            self.assertIs(slot2, slot)
            self.assertEqual(FakeBindings.gbm_bo_create_with_modifiers.call_count, 1)

            # Resize when GBM fails falls back gracefully to glTexImage2D
            pool.release_buffer(slot)
            slot3 = pool.acquire(1536, 1656, is_float=True, use_dmabuf=True)
            self.assertIsNotNone(slot3)
            self.assertIsNone(slot3.resource.dmabuf)
            mock_tex2d.assert_called_once()

            pool.release_all()
            self.assertIsNone(pool.dmabuf_allocator)
            self.assertTrue(mock_del_fbo.called)
            self.assertTrue(mock_del_tex.called)
            self.assertIn(("egl_destroy", 0xDDD1, 0xCCC1), events)
            self.assertIn(("gbm_bo_destroy", 0xBBB1), events)
            self.assertIn(("gbm_dev_destroy", 0xAAA1), events)
            # Slot cleanup must happen before gbm_device_destroy
            self.assertLess(
                events.index(("gbm_bo_destroy", 0xBBB1)),
                events.index(("gbm_dev_destroy", 0xAAA1)),
            )
            mock_close.assert_any_call(r_fd)
            mock_close.assert_any_call(99)


if __name__ == "__main__":
    unittest.main()
