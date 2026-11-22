"""Regression coverage for actionable IL2CPP metadata compatibility diagnostics."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import unity_xuat


class Il2CppMetadataDiagnosisTests(unittest.TestCase):
    def test_unsupported_metadata_explains_runtime_limit_without_reinstall_advice(self) -> None:
        log = "\n".join(
            (
                "[Info   :   BepInEx] Running under Unity 6000.5.7f1",
                "[Error  :InteropManager] Failed to generate Il2Cpp interop assemblies:",
                "System.FormatException: Unsupported metadata version found! "
                "We support 23-106, got 107",
            )
        )
        with tempfile.TemporaryDirectory() as tmp:
            report = unity_xuat.diagnose_hooks(Path(tmp), text=log)

        self.assertFalse(report.ok)
        self.assertEqual(report.code, "il2cpp_metadata_unsupported")
        self.assertIn("6000.5.7f1", report.message)
        self.assertIn("107", report.message)
        self.assertIn("最高支持 106", report.message)
        self.assertIn("离线词库仍可继续填充和保存", report.message)
        self.assertNotIn("重装", report.message)


if __name__ == "__main__":
    unittest.main()
