"""Regression tests for the shipped Delivery graph and economy."""

import os
import unittest
from pathlib import Path

from validate_pack import load_pack, verify_pack


ROOT = Path(os.environ.get("FAXIT_TEST_DATAFORGE", Path(__file__).resolve().parents[1] / "DataForge"))


def task(documents, suffix):
    return next(
        entry for document in documents["dataasset"] for entry in document["assets"]
        if entry["id"] == f"Task_Reborn_{suffix}"
    )


def field(entry, key):
    return next(op for op in entry["properties"] if op["path"] == key)


class PackValidationTests(unittest.TestCase):
    def setUp(self):
        self.documents = load_pack(ROOT)

    def test_shipped_graph(self):
        nodes, references = verify_pack(self.documents)
        self.assertEqual(nodes, 107)
        self.assertGreater(references, 200)

    def test_contract_cannot_complete_eleven_times(self):
        field(task(self.documents, "DataCableContract"), "mMaxTasks")["value"] = 11
        with self.assertRaisesRegex(ValueError, "wrong repeat limit"):
            verify_pack(self.documents)

    def test_second_payment_cannot_grow(self):
        reward = task(self.documents, "NetworkSupply")["rewards"][0]
        field(reward, "mGrowthPerCompletion")["value"] = 0.025
        with self.assertRaisesRegex(ValueError, "invalid point grant"):
            verify_pack(self.documents)

    def test_phase_cycle_is_reported(self):
        field(task(self.documents, "PipeOrder"), "mParentTask")["value"] = 4
        with self.assertRaisesRegex(ValueError, "Cycle or tier reachability failure"):
            verify_pack(self.documents)

    def test_invalid_capacity_type_is_reported(self):
        reward = task(self.documents, "ByteLimit400bytes")["rewards"][0]
        field(reward["unlocks"][0], "mCapacityType")["value"] = "DiskBytes"
        with self.assertRaisesRegex(ValueError, "invalid capacity upgrade"):
            verify_pack(self.documents)

    def test_foundation_cannot_cost_a_part_it_unlocks(self):
        foundation = task(self.documents, "FaxItFoundation")
        field(foundation, "mCosts")["value"][0]["ItemClass"] = (
            "/KLib/Assets/Parts/Production/TimeCrystal/Desc_TimeC_Cable.Desc_TimeC_Cable_C"
        )
        with self.assertRaisesRegex(ValueError, "Cycle or tier reachability failure"):
            verify_pack(self.documents)

    def test_missing_recipe_is_reported(self):
        reward = task(self.documents, "FaxItFoundation")["rewards"][1]
        field(reward["unlocks"][0], "mRecipes")["value"][0] += "_Missing"
        with self.assertRaisesRegex(ValueError, "missing recipe"):
            verify_pack(self.documents)

    def test_bad_asset_mount_is_reported(self):
        field(task(self.documents, "FaxItFoundation"), "mIcon")["value"] = "/WrongMount/Icon.Icon"
        with self.assertRaisesRegex(ValueError, "Invalid object path"):
            verify_pack(self.documents)

    def test_shop_cannot_grant_inventory_slots(self):
        reward = task(self.documents, "DeliverySlots1")["rewards"][0]
        reward["unlocks"][0]["class"] = "/KPrivateCodeLib/Unlocks/BP_DeliverInventorySlotUnlock.BP_DeliverInventorySlotUnlock_C"
        with self.assertRaisesRegex(ValueError, "invalid capacity upgrade"):
            verify_pack(self.documents)

    def test_load_stock_protection_requires_the_nexus_opt_in(self):
        patches = self.documents["cdo"][0]["patches"]
        nexus = next(patch for patch in patches if "Build_CS_Core." in patch["target"])
        field(nexus, "bProtectStockOnByteLimitReduction")["value"] = False
        with self.assertRaisesRegex(ValueError, "Saved Nexus stock protection must be enabled"):
            verify_pack(self.documents)

    def test_faxit_cannot_load_with_satisfactory_plus(self):
        self.documents["pack"][0]["conditions"].pop()
        with self.assertRaisesRegex(ValueError, "Pack gate failed"):
            verify_pack(self.documents)


if __name__ == "__main__":
    unittest.main()
