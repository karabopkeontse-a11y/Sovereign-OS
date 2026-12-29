"""Offline tests for the hardware-aware model catalogue."""
import unittest
from sovereign_core.model_intelligence import HardwareProfile, ModelCatalog, intelligence_summary

GIB = 1024 ** 3
MIB = 1024 ** 2

def profile(total=4 * GIB, available=2500 * MIB, free=2 * GIB, arch="amd64"):
    return HardwareProfile(total, available, 2, arch, "windows", free)

class ModelIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.catalog = ModelCatalog()

    def test_registry_contains_only_the_existing_pinned_small_model(self):
        models = self.catalog.list_models()
        self.assertEqual([m.model_id for m in models], ["qwen3.5-0.8b-q4_0"])
        self.assertFalse(models[0].auto_download)
        self.assertEqual(len(models[0].sha256), 64)
        self.assertEqual(models[0].provenance, "pinned")

    def test_hardware_tiers_are_deterministic(self):
        self.assertEqual(profile(total=3 * GIB).resource_tier, "constrained")
        self.assertEqual(profile(total=4 * GIB).resource_tier, "entry")
        self.assertEqual(profile(total=8 * GIB).resource_tier, "standard")
        self.assertEqual(profile(total=16 * GIB).resource_tier, "high_performance")
        self.assertEqual(profile(total=None, available=None).resource_tier, "unknown")

    def test_recommends_existing_small_model_when_resources_are_sufficient(self):
        result = self.catalog.recommend(profile(), task="offline_chat")
        self.assertIsNotNone(result)
        self.assertTrue(result.eligible)
        self.assertEqual(result.status, "eligible_to_install")

    def test_four_gib_laptop_reported_as_3_91_gib_is_not_rejected_by_total_ram_gate(self):
        hardware = profile(total=4_194_304_000, available=2500 * MIB)
        result = self.catalog.evaluate("qwen3.5-0.8b-q4_0", hardware)
        self.assertTrue(result.eligible)

    def test_installed_model_does_not_require_download_space(self):
        result = self.catalog.evaluate("qwen3.5-0.8b-q4_0", profile(free=0),
                                       task="general", installed=True)
        self.assertTrue(result.eligible)
        self.assertEqual(result.status, "eligible_installed")

    def test_new_install_requires_measured_workspace_free_space(self):
        hardware = HardwareProfile(4 * GIB, 2500 * MIB, 2, "amd64", "windows", None)
        result = self.catalog.evaluate("qwen3.5-0.8b-q4_0", hardware)
        self.assertFalse(result.eligible)
        self.assertIn("Free space in the selected workspace could not be verified.", result.reasons)

    def test_low_available_memory_blocks_recommendation(self):
        result = self.catalog.evaluate("qwen3.5-0.8b-q4_0", profile(available=800 * MIB))
        self.assertFalse(result.eligible)
        self.assertIn("Currently available memory is below the conservative minimum.", result.reasons)

    def test_unsupported_architecture_is_not_recommended(self):
        result = self.catalog.evaluate("qwen3.5-0.8b-q4_0", profile(arch="arm64"))
        self.assertFalse(result.eligible)
        self.assertIn("The model runtime does not declare support for this CPU architecture.", result.reasons)

    def test_unknown_model_never_falls_back_to_unreviewed_download(self):
        result = self.catalog.evaluate("unreviewed-model", profile())
        self.assertEqual(result.status, "unknown_model")
        self.assertFalse(result.eligible)
        self.assertIsNone(self.catalog.recommend(profile(), task="unlisted_task"))

    def test_unknown_memory_is_not_treated_as_compatible(self):
        hardware = HardwareProfile(None, None, None, "amd64", "windows", 2 * GIB)
        result = self.catalog.evaluate("qwen3.5-0.8b-q4_0", hardware)
        self.assertFalse(result.eligible)

    def test_summary_does_not_activate_paid_or_downloaded_services(self):
        summary = intelligence_summary(profile())
        self.assertFalse(summary["automatic_downloads_enabled"])
        self.assertFalse(summary["paid_services_enabled"])
        self.assertEqual(summary["recommendations"]["bounded_planning"]["model_id"],
                         "qwen3.5-0.8b-q4_0")

    def test_gpu_and_connectivity_measurements_are_explicit_and_non_speculative(self):
        hardware = HardwareProfile(
            4 * GIB, 2500 * MIB, 2, "amd64", "windows", 2 * GIB,
            ({"name": "Intel Display Adapter", "attached": True},),
            "measured", "connected", "not_tested",
        )
        summary = intelligence_summary(hardware)
        self.assertEqual(summary["gpu"]["adapters"][0]["name"], "Intel Display Adapter")
        self.assertEqual(summary["gpu"]["detection_status"], "measured")
        self.assertEqual(summary["connectivity"]["network_link_status"], "connected")
        self.assertEqual(summary["connectivity"]["internet_status"], "not_tested")
        self.assertFalse(summary["connectivity"]["internet_tested"])
        self.assertEqual(summary["measurement_availability"]["internet"], "not_tested")

    def test_live_dashboard_summary_preserves_measured_and_unavailable_values(self):
        hardware = HardwareProfile(
            8 * GIB, 6 * GIB, 4, "amd64", "windows", 10 * GIB,
            cpu_usage_percent=37.5, memory_used_percent=25.0,
            workspace_total_bytes=100 * GIB, workspace_used_bytes=60 * GIB,
        )
        summary = intelligence_summary(hardware)
        self.assertEqual(summary["cpu_usage_percent"], 37.5)
        self.assertEqual(summary["memory_used_percent"], 25.0)
        self.assertEqual(summary["workspace_total_bytes"], 100 * GIB)
        self.assertEqual(summary["workspace_used_bytes"], 60 * GIB)
        self.assertEqual(summary["measurement_availability"]["cpu_load"], "measured")
        self.assertEqual(summary["measurement_availability"]["memory_pressure"], "measured")

    def test_live_dashboard_does_not_invent_missing_load_or_storage_values(self):
        summary = intelligence_summary(profile())
        self.assertIsNone(summary["cpu_usage_percent"])
        self.assertIsNone(summary["memory_used_percent"])
        self.assertIsNone(summary["workspace_total_bytes"])
        self.assertIsNone(summary["workspace_used_bytes"])
        self.assertEqual(summary["measurement_availability"]["cpu_load"], "unavailable")
        self.assertEqual(summary["measurement_availability"]["memory_pressure"], "unavailable")

    def test_unknown_gpu_and_network_are_not_reported_as_detected_or_online(self):
        hardware = HardwareProfile(4 * GIB, 2500 * MIB, 2, "amd64", "windows", 2 * GIB)
        summary = intelligence_summary(hardware)
        self.assertEqual(summary["gpu"]["detection_status"], "not_measured")
        self.assertEqual(summary["gpu"]["adapters"], [])
        self.assertEqual(summary["connectivity"]["network_link_status"], "unknown")
        self.assertEqual(summary["connectivity"]["internet_status"], "not_tested")

if __name__ == "__main__":
    unittest.main()
