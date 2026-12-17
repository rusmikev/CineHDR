#!/usr/bin/env python3
"""Hermetic checks for the test-pattern generator tests/generate_patterns.py."""

from __future__ import annotations

import copy
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_TESTS_DIR = _PROJECT_ROOT / "tests"
for _path in (str(_PROJECT_ROOT), str(_TESTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import generate_patterns


def fixture_provenance(mode: str) -> dict:
    spec = generate_patterns.fixture_spec(mode)
    stream = {
        "codec_name": "ffv1",
        "width": generate_patterns.WIDTH,
        "height": generate_patterns.HEIGHT,
        "pix_fmt": spec.pixel_format,
        "color_range": spec.color_range,
        "color_space": spec.color_space,
        "color_transfer": spec.color_transfer,
        "color_primaries": spec.color_primaries,
        "r_frame_rate": f"{generate_patterns.FPS}/1",
        "nb_read_frames": str(generate_patterns.FRAME_COUNT),
    }
    return {
        "schema": generate_patterns.FIXTURE_SCHEMA,
        "generator_revision": generate_patterns.GENERATOR_REVISION,
        "mode": mode,
        "dimensions": {"width": generate_patterns.WIDTH, "height": generate_patterns.HEIGHT},
        "fps": generate_patterns.FPS,
        "frame_count": generate_patterns.FRAME_COUNT,
        "ffmpeg_version": "ffmpeg version 8.1.4",
        "ffprobe_version": "ffprobe version 8.1.4",
        "sha256": "0" * 64,
        "stream": stream,
        "patches": generate_patterns.serialized_patches(spec),
        "path": f"/tmp/cinehdr-gate2-{mode}.mkv",
    }


def yuv_fixture_provenance(mode: str) -> dict:
    spec = generate_patterns.fixture_spec(mode)
    fixture = fixture_provenance(mode)
    stream = generate_patterns.expected_yuv_stream(spec)
    stream["format_name"] = "mov,mp4"
    fixture.update({
        "schema": generate_patterns.HEVC_FIXTURE_SCHEMA,
        "generator_revision": generate_patterns.HEVC_GENERATOR_REVISION,
        "fixture_profile": generate_patterns.HEVC_MAIN10_YUV420P10_PROFILE,
        "stream": stream,
        "path": f"/tmp/cinehdr-gate2-hevc-{mode}.mp4",
        "x265_identity": {
            "encoder": "x265 [info]: HEVC encoder version test",
            "build": "x265 [info]: build info test 10bit",
        },
        "raw_artifacts": {
            "source_rgb": {"filename": "source.raw", "sha256": "1" * 64, "size": 8294400},
            "encoder_yuv": {"filename": "encoder.raw", "sha256": "2" * 64, "size": 4147200},
            "decoded_yuv": {"filename": "decoded.raw", "sha256": "2" * 64, "size": 4147200},
            "reconstructed_rgb": {"filename": "reconstructed.raw", "sha256": "3" * 64, "size": 8294400},
        },
        "decoded_yuv_frame_content": {
            "policy": "all-decoded-frames-byte-identical",
            "frame_count": generate_patterns.FRAME_COUNT,
            "frame_size": generate_patterns.yuv_frame_size(),
            "first_frame_sha256": "4" * 64,
        },
        "conversion": {
            "source_pixel_format": "gbrp10le",
            "encoder_pixel_format": generate_patterns.HEVC_PIXEL_FORMAT,
            "range": "full",
            "matrix": generate_patterns.yuv_matrix(spec),
            "filter": generate_patterns.yuv_conversion_filter(spec),
            "inverse_filter": generate_patterns.yuv_inverse_filter(spec),
        },
        "encoding": {
            "codec": "libx265",
            "profile": "main10",
            "preset": generate_patterns.HEVC_X265_PRESET,
            "x265_params": generate_patterns.HEVC_X265_PARAMS,
            "threads": 1,
            "chroma_location": generate_patterns.HEVC_CHROMA_LOCATION,
            "container": generate_patterns.HEVC_CONTAINER,
            "muxer": generate_patterns.HEVC_MUXER,
            "command": [
                "ffmpeg", "-c:v", "libx265",
                *generate_patterns.HEVC_MP4_OUTPUT_OPTIONS, "fixture.mp4",
            ],
        },
        "rgb_yuv_reconstruction_error": {
            "source_pixel_format": "gbrp10le",
            "reconstructed_pixel_format": "gbrp10le",
            "component_count": generate_patterns.WIDTH * generate_patterns.HEIGHT * 3,
            "nonzero_component_count": 1,
            "maximum_absolute_10bit_code_error": 1,
            "mean_absolute_10bit_code_error": 0.1,
            "policy": "diagnostic-only; no color tolerance is inferred from this conversion",
            "patch_samples": [
                {
                    "name": patch.name,
                    "source_rgb_10bit": [1, 2, 3],
                    "reconstructed_rgb_10bit": [1, 2, 3],
                    "delta_rgb_10bit": [0, 0, 0],
                }
                for patch in spec.patches
            ],
        },
    })
    return fixture


class TestFixtureMathAndLayout(unittest.TestCase):
    def test_pq_reference_values_are_stable(self) -> None:
        self.assertAlmostEqual(generate_patterns.linear_to_pq(0.0), 7.309559025783966e-07, places=12)
        self.assertAlmostEqual(generate_patterns.linear_to_pq(203.0), 0.5806888810416109, places=12)
        self.assertAlmostEqual(generate_patterns.linear_to_pq(10000.0), 1.0, places=12)
        self.assertEqual(generate_patterns.linear_to_pq(-1.0), generate_patterns.linear_to_pq(0.0))

    def test_srgb_full_range_math_and_patch_layout(self) -> None:
        self.assertEqual(generate_patterns.linear_to_srgb(0.0), 0.0)
        self.assertAlmostEqual(generate_patterns.linear_to_srgb(1.0), 1.0)
        self.assertAlmostEqual(generate_patterns.linear_to_srgb(0.18), 0.4613561295, places=9)
        for mode, pixel_format, transfer in (
            ("hdr", "gbrp10le", "smpte2084"),
            ("hlg", "gbrp10le", "arib-std-b67"),
            ("sdr", "gbrp10le", "iec61966-2-1"),
        ):
            spec = generate_patterns.fixture_spec(mode)
            self.assertEqual(spec.pixel_format, pixel_format)
            self.assertEqual(spec.color_transfer, transfer)
            self.assertEqual(len(spec.patches), 8)
            self.assertEqual({patch.name for patch in spec.patches}, {
                "black", "near_black", "reference_white", "peak_white",
                "red_primary", "green_primary", "blue_primary", "neutral_gradient",
            })
            self.assertIsNotNone(next(patch for patch in spec.patches if patch.name == "neutral_gradient").gradient_end)

    def test_raw_frames_are_planar_and_deterministic(self) -> None:
        hdr = generate_patterns.fixture_spec("hdr")
        sdr = generate_patterns.fixture_spec("sdr")
        self.assertEqual(generate_patterns.raw_frame(hdr), generate_patterns.raw_frame(hdr))
        self.assertEqual(len(generate_patterns.raw_frame(hdr)), generate_patterns.WIDTH * generate_patterns.HEIGHT * 3 * 2)
        self.assertEqual(len(generate_patterns.raw_frame(sdr)), generate_patterns.WIDTH * generate_patterns.HEIGHT * 3 * 2)
        self.assertEqual(generate_patterns.raw_frame(hdr)[:6], b"\0" * 6)
        self.assertEqual(generate_patterns.patch_centers()["reference_white"], (200, 45))
        self.assertEqual(
            generate_patterns.patch_centers(readback_origin="bottom-left")["reference_white"],
            (200, 135),
        )

    def test_stream_metadata_requires_full_range_rgb_tags(self) -> None:
        fixture = fixture_provenance("hdr")
        generate_patterns.validate_stream_metadata(generate_patterns.fixture_spec("hdr"), fixture["stream"])
        invalid = copy.deepcopy(fixture["stream"])
        invalid["color_range"] = "tv"
        with self.assertRaises(generate_patterns.FixtureError):
            generate_patterns.validate_stream_metadata(generate_patterns.fixture_spec("hdr"), invalid)
        invalid = copy.deepcopy(fixture["stream"])
        del invalid["color_transfer"]
        with self.assertRaises(generate_patterns.FixtureError):
            generate_patterns.validate_stream_metadata(generate_patterns.fixture_spec("hdr"), invalid)

    def test_fixture_profiles_preserve_rgb_default_and_declare_yuv_contract(self) -> None:
        rgb = fixture_provenance("hdr")
        self.assertNotIn("fixture_profile", rgb)
        self.assertEqual(
            generate_patterns.fixture_profile_from_metadata(rgb),
            generate_patterns.RGB_FFV1_PROFILE,
        )
        yuv = yuv_fixture_provenance("hdr")
        self.assertEqual(
            yuv["fixture_profile"], generate_patterns.HEVC_MAIN10_YUV420P10_PROFILE
        )
        self.assertEqual(yuv["stream"]["codec_name"], "hevc")
        self.assertEqual(yuv["stream"]["profile"], "Main 10")
        self.assertEqual(yuv["stream"]["pix_fmt"], "yuv420p10le")
        self.assertEqual(yuv["stream"]["color_space"], "bt2020nc")
        self.assertEqual(yuv["stream"]["avg_frame_rate"], "24/1")
        self.assertEqual(yuv["stream"]["time_base"], "1/24000")
        self.assertEqual(yuv["stream"]["duration"], "1.000000")
        self.assertIn("mp4", yuv["stream"]["format_name"].split(","))
        self.assertIn("lossless=1", yuv["encoding"]["x265_params"])
        self.assertEqual(yuv["encoding"]["container"], "iso-bmff-mp4")
        self.assertEqual(yuv["encoding"]["muxer"], "mp4")
        self.assertEqual(
            yuv["decoded_yuv_frame_content"],
            {
                "policy": "all-decoded-frames-byte-identical",
                "frame_count": generate_patterns.FRAME_COUNT,
                "frame_size": generate_patterns.yuv_frame_size(),
                "first_frame_sha256": "4" * 64,
            },
        )
        self.assertEqual(
            generate_patterns.hevc_media_path(Path("/tmp"), "hdr").suffix, ".mp4"
        )
        self.assertEqual(
            generate_patterns.fixture_media_path(Path("/tmp"), "hdr").suffix, ".mkv"
        )
        self.assertIn("matrix=bt2020nc", yuv["conversion"]["filter"])
        self.assertIn("matrix=gbr", yuv["conversion"]["inverse_filter"])

    def test_hevc_frame_content_requires_every_decoded_frame_to_match(self) -> None:
        frame = b"\x5a" * generate_patterns.yuv_frame_size()
        content = frame * generate_patterns.FRAME_COUNT
        self.assertEqual(
            generate_patterns.decoded_yuv_frame_content(content),
            {
                "policy": "all-decoded-frames-byte-identical",
                "frame_count": generate_patterns.FRAME_COUNT,
                "frame_size": generate_patterns.yuv_frame_size(),
                "first_frame_sha256": generate_patterns.sha256_bytes(frame),
            },
        )
        mismatched = bytearray(content)
        mismatched[-1] ^= 1
        with self.assertRaisesRegex(generate_patterns.FixtureError, "byte-identical"):
            generate_patterns.decoded_yuv_frame_content(bytes(mismatched))

    def test_cached_hevc_rejects_tampered_error_model_without_ffmpeg(self) -> None:
        """The cache must rederive diagnostic evidence rather than trust JSON."""

        spec = generate_patterns.fixture_spec("hdr")
        metadata = yuv_fixture_provenance("hdr")
        metadata["encoding"]["command"] = [
            "ffmpeg", "-bitexact", "-c:v", "libx265",
            *generate_patterns.HEVC_MP4_OUTPUT_OPTIONS, "fixture.mp4",
        ]
        with tempfile.TemporaryDirectory() as temporary_directory:
            cache_dir = Path(temporary_directory)
            media = generate_patterns.hevc_media_path(cache_dir, spec.mode)
            media.write_bytes(b"iso-bmff-mp4")
            metadata_path = cache_dir / "fixture.json"
            metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
            raw_paths = generate_patterns.hevc_raw_paths(cache_dir, spec.mode)
            raw_paths["source_rgb"].write_bytes(b"source")
            raw_paths["reconstructed_rgb"].write_bytes(b"reconstructed")

            yuv_artifact = {
                "filename": "raw", "sha256": "2" * 64,
                "size": generate_patterns.yuv_frame_size() * generate_patterns.FRAME_COUNT,
            }
            with mock.patch.object(generate_patterns, "sha256_file", return_value="0" * 64), \
                 mock.patch.object(generate_patterns, "repeated_raw_frames", return_value=b"source"), \
                 mock.patch.object(generate_patterns, "_require_raw_artifact"), \
                 mock.patch.object(generate_patterns, "_raw_artifact", return_value=yuv_artifact), \
                 mock.patch.object(generate_patterns, "_decode_hevc_to_yuv"), \
                 mock.patch.object(
                     generate_patterns, "ffprobe_yuv_stream", return_value=metadata["stream"]
                 ), \
                 mock.patch.object(
                     generate_patterns, "rgb_yuv_error_model", return_value={"computed": "not-json"}
                 ):
                self.assertIsNone(generate_patterns._valid_cached_hevc_fixture(
                    spec, cache_dir, media, metadata_path, raw_paths, "ffmpeg", "ffprobe"
                ))

    def test_cached_hevc_rejects_tampered_frame_content_without_ffmpeg(self) -> None:
        """The cache must recalculate the continuous-delivery frame proof."""

        spec = generate_patterns.fixture_spec("hdr")
        metadata = yuv_fixture_provenance("hdr")
        metadata["encoding"]["command"] = [
            "ffmpeg", "-bitexact", "-c:v", "libx265",
            *generate_patterns.HEVC_MP4_OUTPUT_OPTIONS, "fixture.mp4",
        ]
        with tempfile.TemporaryDirectory() as temporary_directory:
            cache_dir = Path(temporary_directory)
            media = generate_patterns.hevc_media_path(cache_dir, spec.mode)
            media.write_bytes(b"iso-bmff-mp4")
            metadata_path = cache_dir / "fixture.json"
            metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
            raw_paths = generate_patterns.hevc_raw_paths(cache_dir, spec.mode)
            raw_paths["source_rgb"].write_bytes(b"source")
            raw_paths["reconstructed_rgb"].write_bytes(b"reconstructed")
            raw_paths["decoded_yuv"].write_bytes(
                b"\x5a" * (generate_patterns.yuv_frame_size() * generate_patterns.FRAME_COUNT)
            )
            yuv_artifact = {
                "filename": "raw", "sha256": "2" * 64,
                "size": generate_patterns.yuv_frame_size() * generate_patterns.FRAME_COUNT,
            }
            with mock.patch.object(generate_patterns, "sha256_file", return_value="0" * 64), \
                 mock.patch.object(generate_patterns, "repeated_raw_frames", return_value=b"source"), \
                 mock.patch.object(generate_patterns, "_require_raw_artifact"), \
                 mock.patch.object(generate_patterns, "_raw_artifact", return_value=yuv_artifact), \
                 mock.patch.object(generate_patterns, "_decode_hevc_to_yuv"), \
                 mock.patch.object(
                     generate_patterns, "ffprobe_yuv_stream", return_value=metadata["stream"]
                 ), \
                 mock.patch.object(
                     generate_patterns,
                     "rgb_yuv_error_model",
                     return_value=metadata["rgb_yuv_reconstruction_error"],
                 ):
                self.assertIsNone(generate_patterns._valid_cached_hevc_fixture(
                    spec, cache_dir, media, metadata_path, raw_paths, "ffmpeg", "ffprobe"
                ))

    def test_wcg_sdr_spec_and_invariants(self) -> None:
        """P1.3: WCG-SDR fixture has BT.2020 primaries + SDR transfer (iec61966-2-1) and is not HDR."""
        from src.hdr_detection import is_hdr_content

        spec = generate_patterns.fixture_spec("wcg-sdr")
        sdr_spec = generate_patterns.fixture_spec("sdr")
        self.assertEqual(spec.mode, "wcg-sdr")
        self.assertEqual(spec.pixel_format, "gbrp10le")
        self.assertEqual(spec.color_range, "pc")
        self.assertEqual(spec.color_space, "gbr")
        self.assertEqual(spec.color_primaries, "bt2020")
        self.assertEqual(spec.color_transfer, "iec61966-2-1")
        self.assertNotEqual(spec.color_transfer, "bt1886")
        self.assertEqual(spec.target_primaries, "bt.709")
        self.assertEqual(spec.target_transfer, "srgb")
        self.assertEqual(spec.target_peak_nits, 100.0)
        self.assertEqual(spec.sample_bits, 10)
        self.assertEqual(spec.patches, sdr_spec.patches)
        self.assertEqual(generate_patterns.raw_frame(spec), generate_patterns.raw_frame(sdr_spec))
        self.assertEqual(generate_patterns.yuv_matrix(spec), "bt2020nc")
        self.assertIn("primariesin=bt2020:transferin=iec61966-2-1", generate_patterns.yuv_conversion_filter(spec))
        self.assertIn("matrix=bt2020nc", generate_patterns.yuv_conversion_filter(spec))

        # WCG-SDR video-params must NOT be classified as HDR content
        self.assertFalse(
            is_hdr_content({
                "primaries": "bt.2020",
                "gamma": "srgb",
                "colormatrix": "bt.2020-ncl",
                "sig-peak": 1.0,
            })
        )

    def test_generate_patterns_cli_modes_preserve_all_and_support_wcg_sdr(self) -> None:
        """--mode all preserves ('hdr', 'hlg', 'sdr'); --mode wcg-sdr generates only wcg-sdr."""
        called_modes: list[str] = []

        def fake_ensure_fixture(mode: str, cache_dir: Path, **kwargs) -> dict:
            called_modes.append(mode)
            return fixture_provenance(mode)

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(generate_patterns, "ensure_fixture", side_effect=fake_ensure_fixture), \
                 contextlib.redirect_stdout(io.StringIO()) as out_all:
                rc = generate_patterns.main(["--cache-dir", tmp, "--mode", "all"])
            self.assertEqual(rc, 0)
            self.assertEqual(called_modes, ["hdr", "hlg", "sdr"])
            payload_all = json.loads(out_all.getvalue())
            self.assertEqual([f["mode"] for f in payload_all["fixtures"]], ["hdr", "hlg", "sdr"])

            called_modes.clear()
            with mock.patch.object(generate_patterns, "ensure_fixture", side_effect=fake_ensure_fixture), \
                 contextlib.redirect_stdout(io.StringIO()) as out_wcg:
                rc_wcg = generate_patterns.main(["--cache-dir", tmp, "--mode", "wcg-sdr"])
            self.assertEqual(rc_wcg, 0)
            self.assertEqual(called_modes, ["wcg-sdr"])
            payload_wcg = json.loads(out_wcg.getvalue())
            self.assertEqual([f["mode"] for f in payload_wcg["fixtures"]], ["wcg-sdr"])
            self.assertEqual(payload_wcg["fixtures"][0]["stream"]["color_primaries"], "bt2020")
            self.assertEqual(payload_wcg["fixtures"][0]["stream"]["color_transfer"], "iec61966-2-1")

    def test_wcg_sdr_hermetic_ensure_fixture_contract(self) -> None:
        """Hermetically verify ensure_fixture('wcg-sdr') command & metadata validation without invoking real ffmpeg/ffprobe."""
        spec = generate_patterns.fixture_spec("wcg-sdr")
        expected_stream = generate_patterns._expected_stream(spec)
        recorded_cmds: list[list[str]] = []

        def fake_run_checked(cmd: list[str]) -> subprocess.CompletedProcess[str]:
            recorded_cmds.append(cmd)
            media_arg = Path(cmd[-1])
            media_arg.write_bytes(b"hermetic-ffv1-wcg-sdr")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            with mock.patch.object(generate_patterns.shutil, "which", return_value="/usr/bin/mock"), \
                 mock.patch.object(generate_patterns, "_run_checked", side_effect=fake_run_checked), \
                 mock.patch.object(generate_patterns, "ffprobe_stream", return_value=dict(expected_stream)), \
                 mock.patch.object(generate_patterns, "tool_version", side_effect=lambda exe: f"{exe} version 8.1.4 "):
                result = generate_patterns.ensure_fixture("wcg-sdr", cache_dir)

            self.assertEqual(result["mode"], "wcg-sdr")
            self.assertEqual(result["stream"]["color_primaries"], "bt2020")
            self.assertEqual(result["stream"]["color_transfer"], "iec61966-2-1")
            self.assertEqual(len(recorded_cmds), 1)
            self.assertIn("-color_primaries", recorded_cmds[0])
            self.assertIn("bt2020", recorded_cmds[0])
            self.assertIn("iec61966-2-1", recorded_cmds[0])

    def test_hlg_relative_math_patch_codes_and_hermetic_contract(self) -> None:
        """P1.3: HLG fixture uses relative [0, 1] ARIB STD-B67 math (not absolute nits), deterministic 10-bit codes, and HDR content detection."""
        from src.hdr_detection import is_hdr_content

        self.assertEqual(generate_patterns.linear_to_hlg(0.0), 0.0)
        self.assertEqual(generate_patterns.linear_to_hlg(-0.5), 0.0)
        self.assertAlmostEqual(generate_patterns.linear_to_hlg(1.0 / 12.0), 0.5, places=12)
        self.assertAlmostEqual(generate_patterns.linear_to_hlg(0.75), 0.9470986396, places=9)
        self.assertAlmostEqual(generate_patterns.linear_to_hlg(1.0), 1.0, places=6)

        spec = generate_patterns.fixture_spec("hlg")
        self.assertEqual(spec.mode, "hlg")
        self.assertEqual(spec.pixel_format, "gbrp10le")
        self.assertEqual(spec.color_range, "pc")
        self.assertEqual(spec.color_space, "gbr")
        self.assertEqual(spec.color_primaries, "bt2020")
        self.assertEqual(spec.color_transfer, "arib-std-b67")
        for patch in spec.patches:
            for c in patch.rgb:
                self.assertGreaterEqual(c, 0.0)
                self.assertLessEqual(c, 1.0)

        frame = generate_patterns.raw_frame(spec)
        centers = generate_patterns.patch_centers()
        expected_10bit = {
            "black": (0, 0, 0),
            "near_black": (396, 396, 396),
            # Historical frozen expectation: legacy 1s fixture parameterized reference_white
            # as 0.75 relative scene light -> linear_to_hlg(0.75) gives 10-bit code 969.
            "reference_white": (969, 969, 969),
            "peak_white": (1023, 1023, 1023),
            "red_primary": (1023, 0, 0),
            "green_primary": (0, 1023, 0),
            "blue_primary": (0, 0, 1023),
            "neutral_gradient": (894, 894, 894),
        }
        for name, exp_rgb in expected_10bit.items():
            cx, cy = centers[name]
            self.assertEqual(
                generate_patterns.sample_gbrp10le_frame(
                    frame, generate_patterns.WIDTH, generate_patterns.HEIGHT, cx, cy
                ),
                exp_rgb,
            )

        self.assertTrue(
            is_hdr_content({
                "primaries": "bt.2020",
                "gamma": "hlg",
                "colormatrix": "bt.2020-ncl",
            })
        )

        expected_stream = generate_patterns._expected_stream(spec)
        recorded_cmds: list[list[str]] = []

        def fake_run_checked(cmd: list[str]) -> subprocess.CompletedProcess[str]:
            recorded_cmds.append(cmd)
            Path(cmd[-1]).write_bytes(b"hermetic-ffv1-hlg")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            with mock.patch.object(generate_patterns.shutil, "which", return_value="/usr/bin/mock"), \
                 mock.patch.object(generate_patterns, "_run_checked", side_effect=fake_run_checked), \
                 mock.patch.object(generate_patterns, "ffprobe_stream", return_value=dict(expected_stream)), \
                 mock.patch.object(generate_patterns, "tool_version", side_effect=lambda exe: f"{exe} version 8.1.4 "):
                result = generate_patterns.ensure_fixture("hlg", cache_dir)
            self.assertEqual(result["mode"], "hlg")
            self.assertEqual(result["stream"]["color_primaries"], "bt2020")
            self.assertEqual(result["stream"]["color_transfer"], "arib-std-b67")
            self.assertEqual(len(recorded_cmds), 1)
            self.assertIn("arib-std-b67", recorded_cmds[0])

    def test_hlg_reference_white_audit_positive_and_negative_controls(self) -> None:
        """Audit of historical 1s HLG fixture vs ITU-R BT.2408-4 reference white (positive/negative controls).

        Inventory of consumers and frozen numerical expectations:
          1. tests/generate_patterns.py:
             - fixture_spec("hlg") specifies patch "reference_white" with (0.75, 0.75, 0.75) relative scene light.
             - raw_frame encodes this via linear_to_hlg(0.75) to 10-bit code 969 (~94.7% signal level).
             - L4_HLG_VISUAL_ORACLE correctly uses reference_white_hlg_signal = 0.75, reference_white_10bit = 767.
          2. tests/test_generate_patterns.py:
             - test_hlg_relative_math_patch_codes_and_hermetic_contract freezes expected_10bit["reference_white"] at (969, 969, 969).
          3. tools/validation/README.md:
             - Runbook documents that L4 reference white strip is 75% HLG signal level (code 767), not scene light.

        Positive control of value:
          - BT.2408-4 Section 5.2.1 defines HLG Reference White at 75% of nominal peak signal level (E' = 0.75).
          - In full-range 10-bit: round(0.75 * 1023) = 767 (HLG_REFERENCE_WHITE_10BIT_CODE, L4_HLG_REFERENCE_WHITE_10BIT).
          - The corresponding relative scene light L is ~0.264963401 (hlg_reference_white_scene_light()).
          - Round-trip: linear_to_hlg(hlg_to_linear(0.75)) == 0.75 -> code 767.

        Negative control of mixing scene-light with signal level:
          - Confusing 0.75 relative scene light (L = 0.75) with 0.75 signal level (E' = 0.75) encodes to:
            linear_to_hlg(0.75) = 0.9470986396... -> code 969.
          - 969 / 1023 = 94.7% signal level, which is a near-peak highlight, NOT 75% diffuse reference white.
          - Mixing error is +202 code steps (+19.7% of full 10-bit scale).
        """
        # 1. Positive control of value (ITU-R BT.2408-4 standard reference white)
        # Verify canonical constant and unified aliases resolve to the identical single source of truth
        self.assertEqual(generate_patterns.HLG_REFERENCE_WHITE_SIGNAL, 0.75)
        self.assertEqual(generate_patterns.HLG_REFERENCE_WHITE_10BIT, 767)
        self.assertEqual(generate_patterns.HLG_REFERENCE_WHITE_SIGNAL_LEVEL, 0.75)
        self.assertEqual(generate_patterns.HLG_REFERENCE_WHITE_10BIT_CODE, 767)
        self.assertEqual(generate_patterns.L4_HLG_REFERENCE_WHITE_SIGNAL, 0.75)
        self.assertEqual(generate_patterns.L4_HLG_REFERENCE_WHITE_10BIT, 767)
        self.assertIs(generate_patterns.HLG_REFERENCE_WHITE_SIGNAL_LEVEL, generate_patterns.HLG_REFERENCE_WHITE_SIGNAL)
        self.assertIs(generate_patterns.L4_HLG_REFERENCE_WHITE_SIGNAL, generate_patterns.HLG_REFERENCE_WHITE_SIGNAL)

        scene_light_ref_white = generate_patterns.hlg_reference_white_scene_light()
        self.assertAlmostEqual(scene_light_ref_white, 0.2649626, places=6)
        signal_from_scene_light = generate_patterns.linear_to_hlg(scene_light_ref_white)
        self.assertAlmostEqual(signal_from_scene_light, 0.75, places=7)
        self.assertEqual(round(signal_from_scene_light * 1023), 767)

        # Round-trip decode/encode
        self.assertAlmostEqual(generate_patterns.hlg_to_linear(0.75), scene_light_ref_white, places=7)
        self.assertAlmostEqual(generate_patterns.linear_to_hlg(generate_patterns.hlg_to_linear(0.75)), 0.75, places=7)

        # 2. Negative control: confusing scene-light with signal level
        confused_signal = generate_patterns.linear_to_hlg(generate_patterns.HLG_HISTORICAL_1S_SCENE_LIGHT)
        confused_code = round(confused_signal * 1023)
        self.assertEqual(confused_code, generate_patterns.HLG_HISTORICAL_1S_10BIT_CODE)
        self.assertEqual(confused_code, 969)

        # Demonstrate the numerical discrepancy
        code_delta = confused_code - generate_patterns.HLG_REFERENCE_WHITE_10BIT_CODE
        self.assertEqual(code_delta, 202)
        self.assertNotEqual(confused_code, generate_patterns.HLG_REFERENCE_WHITE_10BIT_CODE)
        self.assertGreater(confused_signal, 0.94)  # 94.7% signal level is highlight, not diffuse white
        self.assertLess(scene_light_ref_white, 0.30)  # Diffuse white is ~26.5% scene reflectance

        # 3. Verification of historical fixture provenance and frozen consumer expectations
        spec = generate_patterns.fixture_spec("hlg")
        ref_patch = next(p for p in spec.patches if p.name == "reference_white")
        self.assertEqual(ref_patch.rgb, (0.75, 0.75, 0.75))  # Historical scene-light input
        raw_code = generate_patterns._encode_component(spec, ref_patch.rgb[0])
        self.assertEqual(raw_code, 969)  # Frozen historical 10-bit expectation in 1s fixture

    def test_l4_hdr10_pattern_layout_codes_and_hermetic_cli(self) -> None:
        """Hermetically verify L4 HDR10 PQ/BT.2020 pattern (100/203/400/600/800/1000 nits) without invoking real ffmpeg."""
        patches = generate_patterns.l4_hdr10_patches(width=600, height=360)
        self.assertEqual([p["nits"] for p in patches], [100.0, 203.0, 400.0, 600.0, 800.0, 1000.0])
        self.assertEqual(
            [p["label"] for p in patches],
            ["100 NIT", "203 NIT", "400 NIT", "600 NIT", "800 NIT", "1000 NIT"],
        )
        self.assertEqual(
            [p["expected_rgb_10bit"][0] for p in patches],
            [520, 594, 668, 712, 744, 769],
        )

        frame = generate_patterns.l4_hdr10_raw_frame(width=600, height=360)
        self.assertEqual(len(frame), 600 * 360 * 3 * 2)
        for patch in patches:
            cx = patch["sample_center"]["x"]
            cy = patch["sample_center"]["y"]
            rgb = generate_patterns.sample_gbrp10le_frame(frame, 600, 360, cx, cy)
            self.assertEqual(list(rgb), patch["expected_rgb_10bit"])

            rb = patch["reference_203_strip_bounds"]
            ref_y = (rb["y0"] + rb["y1"]) // 2
            ref_rgb = generate_patterns.sample_gbrp10le_frame(frame, 600, 360, cx, ref_y)
            self.assertEqual(list(ref_rgb), [594, 594, 594])

        with tempfile.TemporaryDirectory() as tmp:
            fake_l4 = {
                "schema": generate_patterns.L4_HDR10_SCHEMA,
                "mode": generate_patterns.L4_HDR10_MODE,
                "duration_seconds": generate_patterns.L4_HDR10_DURATION_SECONDS,
                "path": str(Path(tmp) / "cinehdr-l4-hdr10-pq-bt2020-60s.mkv"),
            }
            with mock.patch.object(
                generate_patterns, "ensure_l4_hdr10_pattern", return_value=fake_l4
            ) as mock_l4, contextlib.redirect_stdout(io.StringIO()) as out_l4:
                rc = generate_patterns.main(["--cache-dir", tmp, "--mode", "l4-hdr10"])
            self.assertEqual(rc, 0)
            mock_l4.assert_called_once()
            payload = json.loads(out_l4.getvalue())
            self.assertEqual(payload["schema"], generate_patterns.L4_HDR10_SCHEMA)
            self.assertEqual(payload["mode"], "l4-hdr10")

    def test_l4_hlg_pattern_layout_codes_and_hermetic_cli(self) -> None:
        """Hermetically verify L4 HLG relative scene-light pattern without invoking real ffmpeg."""
        patches = generate_patterns.l4_hlg_patches(width=600, height=360)
        self.assertEqual([p["scene_level"] for p in patches], [0.05, 0.18, 0.50, 0.75, 0.88, 1.0])
        self.assertEqual(
            [p["label"] for p in patches],
            ["5% HLG", "18% HLG", "50% HLG", "75% HLG", "88% HLG", "100% HLG"],
        )
        self.assertEqual(
            [p["expected_rgb_10bit"][0] for p in patches],
            [396, 688, 892, 969, 999, 1023],
        )

        frame = generate_patterns.l4_hlg_raw_frame(width=600, height=360)
        self.assertEqual(len(frame), 600 * 360 * 3 * 2)
        for patch in patches:
            cx = patch["sample_center"]["x"]
            cy = patch["sample_center"]["y"]
            rgb = generate_patterns.sample_gbrp10le_frame(frame, 600, 360, cx, cy)
            self.assertEqual(list(rgb), patch["expected_rgb_10bit"])

            rb = patch["reference_75_strip_bounds"]
            ref_y = (rb["y0"] + rb["y1"]) // 2
            ref_rgb = generate_patterns.sample_gbrp10le_frame(frame, 600, 360, cx, ref_y)
            self.assertEqual(list(ref_rgb), [767, 767, 767])

        with tempfile.TemporaryDirectory() as tmp:
            fake_l4 = {
                "schema": generate_patterns.L4_HLG_SCHEMA,
                "mode": generate_patterns.L4_HLG_MODE,
                "duration_seconds": generate_patterns.L4_HLG_DURATION_SECONDS,
                "path": str(Path(tmp) / "cinehdr-l4-hlg-bt2020-60s.mkv"),
                "visual_oracle": generate_patterns.L4_HLG_VISUAL_ORACLE,
            }
            with mock.patch.object(
                generate_patterns, "ensure_l4_hlg_pattern", return_value=fake_l4
            ) as mock_l4, contextlib.redirect_stdout(io.StringIO()) as out_l4:
                rc = generate_patterns.main(["--cache-dir", tmp, "--mode", "l4-hlg"])
            self.assertEqual(rc, 0)
            mock_l4.assert_called_once()
            payload = json.loads(out_l4.getvalue())
            self.assertEqual(payload["schema"], generate_patterns.L4_HLG_SCHEMA)
            self.assertEqual(payload["mode"], "l4-hlg")
            self.assertEqual(
                payload["fixtures"][0]["visual_oracle"]["reference_white_hlg_signal"], 0.75
            )

    def test_l4_hlg_pattern_live_encode_decode_and_metadata(self) -> None:
        """Integration test: encode 1-frame live fixture through ffmpeg/ffprobe and verify stream & pixels."""
        if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
            self.skipTest("ffmpeg/ffprobe unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            media = generate_patterns.l4_hlg_media_path(cache_dir)
            patches = generate_patterns.l4_hlg_patches()

            # Temporarily set FRAME_COUNT=24 (1s at 24fps) to make integration test fast (<1s)
            with mock.patch.object(generate_patterns, "L4_HLG_FRAME_COUNT", 24), \
                 mock.patch.object(generate_patterns, "L4_HLG_DURATION_SECONDS", 1.0):
                decoded_frame = generate_patterns._l4_hlg_encode_and_decode_frame0(
                    "ffmpeg", cache_dir, media
                )
                decoded_samples = generate_patterns._l4_hlg_verify_decoded_patches(
                    decoded_frame, patches
                )
                stream, _ = generate_patterns._l4_hlg_probe_and_validate_stream(
                    "ffprobe", media
                )

            self.assertEqual(stream["codec_name"], "ffv1")
            self.assertEqual(stream["pix_fmt"], "gbrp10le")
            self.assertEqual(stream["color_transfer"], "arib-std-b67")
            self.assertEqual(stream["color_primaries"], "bt2020")
            self.assertEqual(len(decoded_samples), 6)
            for sample in decoded_samples:
                self.assertEqual(sample["decoded_rgb_10bit"], sample["expected_rgb_10bit"])


if __name__ == "__main__":
    unittest.main()
