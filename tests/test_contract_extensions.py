# -*- coding: utf-8 -*-
"""制造类 domain 与 asset-mill server_id 的契约扩展回归锁。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import contracts, gsis  # noqa: E402


class TestManufacturingDomain(unittest.TestCase):
    def base(self, domain):
        return {
            "schema": gsis.SCHEMA_ID, "experiment_id": "MFG-EXT-0001", "domain": domain,
            "status": "NUMERICALLY_SUPPORTED",
            "entity": {"id": "gate-assembly", "version": "0.1.0"},
            "context": {"data_origin": "derived_from_asset", "environment": "local",
                        "dataset_hash": "a" * 64},
            "transformation": {"method": "asset_to_device_ir_to_drawings",
                               "version": "0.1.0"},
            "execution": {"code_commit": "0" * 40, "dataset_hash": "a" * 64,
                          "environment_hash": "b" * 64},
            "result": {"metrics": {"part_count": 3}, "deterministic": True,
                       "uncertainty": {"type": "bounded", "value": 0.0}},
            "evidence": {"level": "machine_checked", "artifacts": ["out/part.dxf"],
                         "tests": ["tests/test_contract_extensions.py"],
                         "limitations": ["未做真实机床试制"]},
        }

    def test_manufacturing_accepted(self):
        self.assertEqual(gsis.validate(self.base("manufacturing")), [])

    def test_unknown_domain_still_rejected(self):
        codes = gsis.validate(self.base("manufactring"))   # 拼写错误
        self.assertTrue(any("domain" in c for c in codes), codes)

    def test_simulation_still_works(self):
        self.assertEqual(gsis.validate(self.base("simulation")), [])


class TestServerIds(unittest.TestCase):
    def test_asset_mill_registered(self):
        self.assertIn("asset-mill", contracts.MCP_SERVER_IDS)

    def test_existing_ids_unchanged(self):
        for x in ("freecad", "build123d", "revit-2027", "onshape"):
            self.assertIn(x, contracts.MCP_SERVER_IDS)

    def test_no_fuzzy_match(self):
        self.assertFalse(contracts.is_known_server("Asset-Mill"))
        self.assertFalse(contracts.is_known_server("freecad-2027"))
        self.assertFalse(contracts.is_known_server(None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
