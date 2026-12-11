#!/usr/bin/env python3
"""Unittest suite for boxline_margin_check.py, fully offline and deterministic."""

from __future__ import annotations

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import boxline_margin_check as bmc  # noqa: E402


class RateFetchTests(unittest.TestCase):
    def test_offline_returns_fallback_snapshot(self):
        rates = bmc.fetch_rates(live=False)
        self.assertEqual(rates["sofrPct"], bmc.FALLBACK_RATES["sofrPct"])
        self.assertEqual(rates["source"], "offline-fallback")

    def test_network_failure_falls_back(self):
        with mock.patch.object(bmc.urllib.request, "urlopen", side_effect=OSError("boom")):
            rates = bmc.fetch_rates(live=True)
        self.assertEqual(rates["source"], "offline-fallback")

    def test_live_payload_overrides_fallback(self):
        payload = json.dumps({"sofrPct": 3.5, "estrPct": 2.0, "source": "test-live"}).encode()
        fake = mock.MagicMock()
        fake.read.return_value = payload
        fake.__enter__ = lambda self: self
        fake.__exit__ = lambda *args: False
        with mock.patch.object(bmc.urllib.request, "urlopen", return_value=fake):
            rates = bmc.fetch_rates(live=True)
        self.assertEqual(rates["sofrPct"], 3.5)
        self.assertEqual(rates["source"], "test-live")


class AprMathTests(unittest.TestCase):
    def test_section_1256_blend_is_seventy_percent_of_rate(self):
        self.assertAlmostEqual(bmc.section_1256_after_tax_pct(4.0, 24.0), 4.0 * 0.832, places=3)

    def test_ibkr_tiers_blend_upward_with_size(self):
        small = bmc.ibkr_blended_pct(50_000, 4.0)
        large = bmc.ibkr_blended_pct(2_000_000, 4.0)
        self.assertGreater(small, large)
        self.assertAlmostEqual(small, 5.5, places=3)

    def test_eur_broker_uses_estr_and_skips_1256(self):
        result = bmc.build_comparison(200_000, "eu_lombard", 12, 24.0, dict(bmc.FALLBACK_RATES))
        self.assertEqual(result["currency"], "EUR")
        self.assertEqual(result["market"], "ESTX50_EUR")
        self.assertAlmostEqual(result["boxAfterTaxAprPct"], result["boxGrossAprPct"], places=3)

    def test_us_broker_applies_after_tax_discount(self):
        result = bmc.build_comparison(500_000, "schwab", 12, 24.0, dict(bmc.FALLBACK_RATES))
        self.assertEqual(result["currency"], "USD")
        self.assertLess(result["boxAfterTaxAprPct"], result["boxGrossAprPct"])

    def test_savings_scale_with_borrow(self):
        one = bmc.build_comparison(100_000, "schwab", 12, 24.0, dict(bmc.FALLBACK_RATES))
        two = bmc.build_comparison(200_000, "schwab", 12, 24.0, dict(bmc.FALLBACK_RATES))
        self.assertAlmostEqual(two["annualSavingsGross"], one["annualSavingsGross"] * 2, delta=2)


class CliTests(unittest.TestCase):
    def run_cli(self, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = bmc.main(argv)
        return code, buf.getvalue()

    def test_table_contains_trial_and_mcp_urls(self):
        code, out = self.run_cli(["--borrow", "500000", "--broker", "schwab", "offline"])
        self.assertEqual(code, 0)
        self.assertIn("https://useboxline.com/?broker=schwab", out)
        self.assertIn("https://useboxline.com/api/mcp", out)
        self.assertIn("Annual savings after tax", out)

    def test_json_mode_is_parseable(self):
        code, out = self.run_cli(["--borrow", "250000", "--broker", "fidelity", "--json", "offline"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["broker"], "fidelity")
        self.assertEqual(payload["trialUrl"], "https://useboxline.com/?broker=fidelity")

    def test_rejects_non_positive_borrow(self):
        code, _ = self.run_cli(["--borrow", "0", "offline"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
