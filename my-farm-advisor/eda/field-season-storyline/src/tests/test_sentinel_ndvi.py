"""Unit tests for metadata-driven Sentinel-2 reflectance and NDVI conversion.

Covers the three required encodings:
* raw pre-offset DN (baseline < 04.00)
* offset-encoded DN (baseline >= 04.00)
* already-harmonized reflectance (offset already applied)

Run with::

    python -m unittest discover -s my-farm-advisor/eda/field-season-storyline/src/tests
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from storyline.sentinel_metadata import build_sidecar_entry  # noqa: E402
from storyline.sentinel_ndvi import (  # noqa: E402
    BandEncoding,
    SceneMetadataError,
    compute_legacy_raw_ndvi,
    compute_ndvi,
    resolve_band_encoding,
)


class PreOffsetRawTests(unittest.TestCase):
    def test_baseline_02_and_03_have_zero_offset(self) -> None:
        for baseline in ("02.12", "03.00"):
            encoding = resolve_band_encoding(
                {"processing_baseline": baseline, "harmonized": False}
            )
            self.assertEqual(encoding.red_offset, 0.0, baseline)
            self.assertEqual(encoding.nir_offset, 0.0, baseline)

    def test_raw_dn_ndvi_is_unchanged(self) -> None:
        encoding = resolve_band_encoding(
            {"processing_baseline": "03.00", "harmonized": False}
        )
        ndvi = compute_ndvi(
            np.array([[1000.0]], dtype="uint16"),
            np.array([[3000.0]], dtype="uint16"),
            encoding,
        )
        self.assertAlmostEqual(float(ndvi[0, 0]), 0.5, places=6)


class OffsetEncodedTests(unittest.TestCase):
    def test_baseline_04_and_later_use_minus_1000(self) -> None:
        for baseline in ("04.00", "05.09", "05.10", "05.11"):
            encoding = resolve_band_encoding(
                {"processing_baseline": baseline, "harmonized": False}
            )
            self.assertEqual(encoding.red_offset, -1000.0, baseline)
            self.assertEqual(encoding.nir_offset, -1000.0, baseline)
            self.assertEqual(encoding.source, "processing_baseline")

    def test_offset_encoded_dn_needs_correction(self) -> None:
        encoding = resolve_band_encoding(
            {"processing_baseline": "04.00", "harmonized": False}
        )
        red = np.array([[2000.0]], dtype="uint16")
        nir = np.array([[4000.0]], dtype="uint16")
        corrected = compute_ndvi(red, nir, encoding)
        legacy = compute_legacy_raw_ndvi(red, nir)
        # (3000 - 1000) / (3000 + 1000) = 0.5
        self.assertAlmostEqual(float(corrected[0, 0]), 0.5, places=6)
        # Raw ratio is biased low: (4000 - 2000) / (4000 + 2000) = 1/3
        self.assertAlmostEqual(float(legacy[0, 0]), 1.0 / 3.0, places=6)


class AlreadyHarmonizedTests(unittest.TestCase):
    def test_harmonized_flag_wins_over_baseline(self) -> None:
        encoding = resolve_band_encoding(
            {"processing_baseline": "05.10", "harmonized": True}
        )
        self.assertEqual(encoding.red_offset, 0.0)
        self.assertEqual(encoding.nir_offset, 0.0)
        self.assertEqual(encoding.source, "harmonized")

    def test_harmonized_is_not_double_corrected(self) -> None:
        encoding = resolve_band_encoding(
            {"processing_baseline": "05.10", "harmonized": True}
        )
        red = np.array([[1000.0]], dtype="uint16")
        nir = np.array([[3000.0]], dtype="uint16")
        ndvi = compute_ndvi(red, nir, encoding)
        self.assertAlmostEqual(float(ndvi[0, 0]), 0.5, places=6)

        # A second -1000 correction would push the result to 1.0.
        double_corrected = compute_ndvi(
            red, nir, resolve_band_encoding({"boa_add_offset": -1000.0})
        )
        self.assertAlmostEqual(float(double_corrected[0, 0]), 1.0, places=6)

    def test_harmonized_flag_without_baseline_is_sufficient(self) -> None:
        encoding = resolve_band_encoding({"harmonized": True})
        self.assertEqual(encoding.red_offset, 0.0)
        self.assertEqual(encoding.nir_offset, 0.0)


class EncodingResolutionTests(unittest.TestCase):
    def test_missing_metadata_raises_instead_of_year_guessing(self) -> None:
        with self.assertRaises(SceneMetadataError):
            resolve_band_encoding({"scene_date": "2022-08-18"})

    def test_explicit_scene_offset_wins(self) -> None:
        encoding = resolve_band_encoding(
            {"processing_baseline": "05.10", "boa_add_offset": -1000.0}
        )
        self.assertEqual(encoding.red_offset, -1000.0)
        self.assertEqual(encoding.source, "boa_add_offset")

    def test_asset_raster_bands_offset_is_authoritative(self) -> None:
        item = {
            "properties": {"s2:processing_baseline": "05.10"},
            "assets": {
                "B04": {"raster:bands": [{"scale": 0.0001, "offset": -1000.0}]},
                "B08": {"raster:bands": [{"scale": 0.0001, "offset": -1000.0}]},
            },
        }
        encoding = resolve_band_encoding(item)
        self.assertEqual(encoding.red_offset, -1000.0)
        self.assertEqual(encoding.nir_offset, -1000.0)
        self.assertEqual(encoding.source, "asset_raster_bands")

    def test_band_specific_offsets(self) -> None:
        encoding = resolve_band_encoding(
            {
                "red_offset": -1000.0,
                "nir_offset": 0.0,
                "red_scale": 1.0,
                "nir_scale": 1.0,
            }
        )
        red = np.array([[2000.0]], dtype="uint16")
        nir = np.array([[3000.0]], dtype="uint16")
        ndvi = compute_ndvi(red, nir, encoding)
        # red -> 1000, nir -> 3000
        self.assertAlmostEqual(float(ndvi[0, 0]), 0.5, places=6)

    def test_equal_scales_cancel_in_ndvi(self) -> None:
        red = np.array([[1234.0]], dtype="uint16")
        nir = np.array([[4321.0]], dtype="uint16")
        a = compute_ndvi(
            red, nir, BandEncoding(red_scale=1.0, nir_scale=1.0)
        )
        b = compute_ndvi(
            red,
            nir,
            BandEncoding(
                red_scale=0.0001,
                nir_scale=0.0001,
            ),
        )
        self.assertAlmostEqual(float(a[0, 0]), float(b[0, 0]), places=6)


class NodataTests(unittest.TestCase):
    def test_zero_dn_is_masked(self) -> None:
        encoding = resolve_band_encoding(
            {"processing_baseline": "04.00", "harmonized": False}
        )
        red = np.array([[0.0, 2000.0]], dtype="uint16")
        nir = np.array([[4000.0, 4000.0]], dtype="uint16")
        ndvi = compute_ndvi(red, nir, encoding)
        self.assertTrue(np.isnan(ndvi[0, 0]))
        self.assertAlmostEqual(float(ndvi[0, 1]), 0.5, places=6)

    def test_valid_mask_is_respected(self) -> None:
        encoding = resolve_band_encoding({"processing_baseline": "03.00"})
        red = np.array([[1000.0, 1000.0]], dtype="uint16")
        nir = np.array([[3000.0, 3000.0]], dtype="uint16")
        mask = np.array([[True, False]])
        ndvi = compute_ndvi(red, nir, encoding, valid_mask=mask)
        self.assertAlmostEqual(float(ndvi[0, 0]), 0.5, places=6)
        self.assertTrue(np.isnan(ndvi[0, 1]))


class SidecarBuildTests(unittest.TestCase):
    def test_build_entry_from_stac_item(self) -> None:
        item = {
            "id": "S2B_MSIL2A_20220818T163839_R126_T16TDL_20220820T025740",
            "properties": {
                "datetime": "2022-08-18T16:38:39.024000Z",
                "s2:processing_baseline": "04.00",
                "s2:reflectance_conversion_factor": 1.01,
            },
            "assets": {},
        }
        entry = build_sidecar_entry(item)
        self.assertEqual(entry["scene_date"], "2022-08-18")
        self.assertEqual(entry["processing_baseline"], "04.00")
        self.assertEqual(entry["boa_add_offset"], -1000.0)
        self.assertEqual(entry["quantification_value"], 0.0001)

    def test_build_entry_rejects_item_without_offset_signal(self) -> None:
        item = {"id": "X", "properties": {}, "assets": {}}
        with self.assertRaises(SceneMetadataError):
            build_sidecar_entry(item)


if __name__ == "__main__":
    unittest.main()
