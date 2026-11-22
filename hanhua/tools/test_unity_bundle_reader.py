"""Focused offline checks for the Unity bundle reader boundary."""
from __future__ import annotations

import struct
import tempfile
import unittest
import os
import types
from pathlib import Path
import unity_xuat


def unityfs_payload(body: bytes = b"x") -> bytes:
    """A minimal header sufficient for the reader's non-parser validation."""
    prefix = b"UnityFS\0" + struct.pack(">I", 7) + b"2022.3.0f1\0" + b"2022.3.0f1\0"
    header = prefix + struct.pack(">QIII", len(prefix) + 20 + len(body), 1, 1, 0)
    return header + body


def prefix_xor_unityfs(raw: bytes, mask: int = 0x5A) -> bytes:
    return raw[:unity_xuat.UNITYFS_PREFIX_XOR_BYTES].translate(
        bytes(value ^ mask for value in range(256))
    ) + raw[unity_xuat.UNITYFS_PREFIX_XOR_BYTES:]


class FakeUnityPy:
    def __init__(self, accepted: bytes | None = None) -> None:
        self.inputs: list[bytes | str] = []
        self.accepted = accepted

    def load(self, value):
        if hasattr(value, "read"):
            decoded = value.read()
            value.seek(0)
            if self.accepted is not None and decoded != self.accepted:
                raise ValueError("fixture mismatch")
            self.inputs.append(decoded)
        else:
            self.inputs.append(value)
        return types.SimpleNamespace()


class UnityBundleReaderTests(unittest.TestCase):
    def test_unitypy_version_requirement_accepts_current_stable_release(self) -> None:
        self.assertEqual(unity_xuat.unitypy_version_tuple("1.25.4"), (1, 25, 4))
        self.assertEqual(unity_xuat.unitypy_version_tuple("1.25.4.dev1"), (1, 25, 4))
        self.assertIsNone(unity_xuat.unitypy_version_tuple("unknown"))
        self.assertLess(unity_xuat.unitypy_version_tuple("1.25.3"), unity_xuat.MIN_UNITYPY_VERSION)

    def test_raw_standard_string_table_preserves_utf8_when_typetree_is_mojibake(self) -> None:
        rows = [(31, "次の日へ"), (32, "設定"), (33, "第一行\n第二行")]
        raw = bytearray(b"prefix")
        raw.extend(struct.pack("<I", len(rows)))
        for entry_id, text in rows:
            encoded = text.encode("utf-8")
            raw.extend(struct.pack("<Q", entry_id))
            raw.extend(struct.pack("<i", len(encoded)))
            raw.extend(encoded)
            raw.extend(b"\0" * ((-len(raw)) % 4))
            raw.extend(struct.pack("<I", 0))
        parsed = {"m_TableData": [
            {"m_Id": 31, "m_Localized": "???"},
            {"m_Id": 32, "m_Localized": "??"},
            {"m_Id": 33, "m_Localized": "???\n???"},
        ]}
        self.assertEqual(
            unity_xuat.raw_standard_string_table_values(bytes(raw), parsed),
            [("次の日へ", "31"), ("設定", "32"), ("第一行\n第二行", "33")],
        )

    def test_unitypy_version_requirement_accepts_current_stable_release(self) -> None:
        self.assertEqual(unity_xuat.unitypy_version_tuple("1.25.4"), (1, 25, 4))
        self.assertEqual(unity_xuat.unitypy_version_tuple("1.25.4.dev1"), (1, 25, 4))
        self.assertIsNone(unity_xuat.unitypy_version_tuple("unknown"))
        self.assertLess(
            unity_xuat.unitypy_version_tuple("1.25.3"),
            unity_xuat.MIN_UNITYPY_VERSION,
        )

    def test_verified_prefix_xor_unityfs_decodes_only_fixed_header(self) -> None:
        raw = unityfs_payload(b"payload that must stay raw" + b"x" * 80)
        encoded = prefix_xor_unityfs(raw)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "loc_japanese"
            path.write_bytes(encoded)
            loader = FakeUnityPy(raw)
            env, signature = unity_xuat.unitypy_load_path(loader, path)
            self.assertIsNotNone(env)
            self.assertEqual(signature, "prefix-xor:UnityFS")
            self.assertEqual(loader.inputs, [raw])
            self.assertEqual(unity_xuat.unity_container_signature(path), "prefix-xor:UnityFS")
            env._localai_xor_stream.close()

    def test_prefix_xor_stream_keeps_raw_payload_after_boundary_when_seeking(self) -> None:
        raw = unityfs_payload(bytes(range(80)))
        encoded = prefix_xor_unityfs(raw, mask=0x6C)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "localization"
            path.write_bytes(encoded)
            stream = unity_xuat._prefix_xor_unityfs_stream(path)
            self.assertIsNotNone(stream)
            self.assertEqual(stream.read(17), raw[:17])
            self.assertEqual(stream.read(80), raw[17:97])
            stream.seek(60)
            self.assertEqual(stream.read(20), raw[60:80])
            stream.close()

    def test_extensionless_verified_prefix_container_is_discovered(self) -> None:
        raw = unityfs_payload(b"discovery payload" + b"x" * 80)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stream = root / "Game_Data" / "StreamingAssets"
            stream.mkdir(parents=True)
            wrapped = stream / "localization"
            wrapped.write_bytes(prefix_xor_unityfs(raw))
            (stream / "plain-data").write_bytes(b"not a Unity container")
            self.assertEqual(unity_xuat.iter_unity_asset_files(root), [wrapped])

    def test_prefix_xor_requires_valid_full_header(self) -> None:
        raw = bytearray(unityfs_payload(b"x" * 80))
        raw[0:7] = b"UnityFS"
        raw[40] ^= 0x01
        encoded = prefix_xor_unityfs(bytes(raw))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "not-a-container"
            path.write_bytes(encoded)
            self.assertIsNone(unity_xuat._prefix_xor_unityfs_stream(path))
            self.assertEqual(unity_xuat.unity_container_signature(path), "extension_only")

    def test_verified_xor_unityfs_is_opened_in_memory(self) -> None:
        raw = unityfs_payload(b"payload")
        mask = 0x5A
        encoded = raw.translate(bytes(value ^ mask for value in range(256)))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "custom.bundle"
            path.write_bytes(encoded)
            loader = FakeUnityPy(raw)
            env, signature = unity_xuat.unitypy_load_path(loader, path)
            self.assertIsNotNone(env)
            self.assertEqual(signature, "xor:UnityFS")
            self.assertEqual(loader.inputs, [raw])
            env._localai_xor_stream.close()
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_normal_bundle_remains_a_path_input(self) -> None:
        raw = unityfs_payload()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "normal.bundle"
            path.write_bytes(raw)
            loader = FakeUnityPy(raw)
            _, signature = unity_xuat.unitypy_load_path(loader, path)
            self.assertEqual(signature, "UnityFS")
            self.assertEqual(loader.inputs, [str(path)])

    def test_xor_candidate_requires_full_header_validation(self) -> None:
        bad = bytearray(unityfs_payload())
        struct.pack_into(">Q", bad, bad.index(b"\0", 12) + 1 + len(b"2022.3.0f1") + 1, len(bad) + 1)
        mask = 0x31
        encoded = bytes(bad).translate(bytes(value ^ mask for value in range(256)))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "invalid.bundle"
            path.write_bytes(encoded)
            loader = FakeUnityPy()
            with self.assertRaisesRegex(unity_xuat.UnityContainerReadError, "declared length"):
                unity_xuat.unitypy_load_path(loader, path)
            self.assertEqual(loader.inputs, [])

    def test_verified_xor_has_no_size_cutoff_or_output_file(self) -> None:
        raw = unityfs_payload(b"longer body")
        encoded = raw.translate(bytes(value ^ 0x7F for value in range(256)))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "large.bundle"
            path.write_bytes(encoded)
            loader = FakeUnityPy(raw)
            env, signature = unity_xuat.unitypy_load_path(loader, path)
            self.assertEqual(signature, "xor:UnityFS")
            self.assertEqual(loader.inputs, [raw])
            env._localai_xor_stream.close()
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_real_unitypy_opens_opt_in_xor_fixture(self) -> None:
        fixture = os.environ.get("HANHUA_XOR_UNITYFS_FIXTURE")
        if not fixture:
            self.skipTest("set HANHUA_XOR_UNITYFS_FIXTURE to an encoded UnityFS bundle")
        try:
            import UnityPy
        except ImportError:
            self.skipTest("UnityPy unavailable")
        env, signature = unity_xuat.unitypy_load_path(UnityPy, Path(fixture))
        self.assertEqual(signature, "xor:UnityFS")
        self.assertGreater(len(list(env.objects)), 0)
        env._localai_xor_stream.close()

    def test_real_unitypy_opens_opt_in_prefix_xor_fixture(self) -> None:
        fixture = os.environ.get("HANHUA_PREFIX_XOR_UNITYFS_FIXTURE")
        if not fixture:
            self.skipTest("set HANHUA_PREFIX_XOR_UNITYFS_FIXTURE to a prefix-XOR UnityFS bundle")
        try:
            import UnityPy
        except ImportError:
            self.skipTest("UnityPy unavailable")
        env, signature = unity_xuat.unitypy_load_path(UnityPy, Path(fixture))
        self.assertEqual(signature, "prefix-xor:UnityFS")
        self.assertGreater(len(list(env.objects)), 0)
        env._localai_xor_stream.close()


if __name__ == "__main__":
    unittest.main()
