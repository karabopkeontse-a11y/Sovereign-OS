import unittest

from sovereign_core.hardware_profile import build_hardware_profile


_GIB = 1024 ** 3


class HardwareProfileTests(unittest.TestCase):
    def profile(self, ram=4, disk=80, **kwargs):
        return build_hardware_profile(
            system_name="Windows",
            architecture="AMD64",
            cpu_name="Intel Celeron N3060",
            cpu_count=2,
            total_memory_bytes=ram * _GIB,
            available_memory_bytes=max(1, ram - 1) * _GIB,
            free_disk_bytes=disk * _GIB,
            **kwargs,
        )

    def test_four_gib_machine_is_minimal_and_local_image_model_is_not_recommended(self):
        result = self.profile()
        self.assertEqual(result["profile"], "minimal")
        self.assertEqual(result["local_image_model"]["status"], "not_recommended")
        self.assertFalse(result["local_image_model"]["recommended"])
        self.assertFalse(result["local_image_model"]["installed"])
        self.assertFalse(result["local_image_model"]["automatic_install"])
        self.assertIn("12 GiB", result["local_image_model"]["reason"])

    def test_cpu_only_machine_requires_opt_in_experiment_not_default_install(self):
        result = self.profile(ram=16, disk=30)
        self.assertEqual(result["profile"], "standard")
        self.assertEqual(result["local_image_model"]["status"], "cpu_experiment_only")
        self.assertTrue(result["local_image_model"]["recommended"])
        self.assertFalse(result["local_image_model"]["installed"])

    def test_verified_accelerator_still_requires_backend_smoke_test(self):
        result = self.profile(ram=32, disk=40, accelerator="Verified test accelerator")
        self.assertEqual(result["profile"], "accelerated_candidate")
        self.assertEqual(result["local_image_model"]["status"], "accelerator_candidate")
        self.assertIn("smoke test", result["local_image_model"]["reason"])

    def test_low_disk_space_blocks_local_model_even_with_sufficient_ram(self):
        result = self.profile(ram=32, disk=10)
        self.assertEqual(result["local_image_model"]["status"], "not_recommended")
        self.assertIn("20 GiB", result["local_image_model"]["reason"])

    def test_missing_measurements_are_reported_as_unknown_not_absent(self):
        result = build_hardware_profile(
            system_name="test",
            architecture="test",
            cpu_name="test",
            cpu_count=2,
            total_memory_bytes=None,
            available_memory_bytes=None,
            free_disk_bytes=None,
            collect_missing=False,
        )
        self.assertEqual(result["profile"], "unknown")
        self.assertEqual(
            result["local_image_model"]["status"], "insufficient_hardware_data"
        )
        self.assertIsNone(result["accelerator"]["name"])

    def test_scan_is_read_only_and_never_installs_or_starts_services(self):
        result = self.profile()
        self.assertTrue(result["scan"]["read_only"])
        self.assertFalse(result["scan"]["network_accessed"])
        self.assertFalse(result["scan"]["background_process_started"])


if __name__ == "__main__":
    unittest.main()
