"""Local staging inventory, archive, preflight and recovery regressions."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import release_retention as rt


class RetentionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.store = self.root / "cold"
        self.store.mkdir()
        self.stage = self.make("1.0.14.79", b"old")
        self.plan = self.root / "plan.json"

    def make(self, version, content):
        path = self.root / ("LocalAI-" + version + "-win-x64")
        path.mkdir()
        rows = []
        for name, data in (("QwenLocalChat.WinUI.exe", content), ("Resources/runtime.dll", b"common")):
            p = path / name
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(data)
            rows.append(dict(Path=name, Length=len(data), Sha256=hashlib.sha256(data).hexdigest()))
        info = dict(Version=version, Files=rows, ExecutableSha256=rows[0]["Sha256"])
        (path / "release-manifest.json").write_text(json.dumps(info))
        return path

    def test_repeated_binaries_and_distinct_versions_restore_independently(self):
        other = self.make("1.0.14.80", b"new")
        for folder in [self.stage, other]:
            saved = rt.save(folder, self.store)
            self.plan.write_text(json.dumps(saved))
            self.assertEqual(rt.ready(folder, self.store, self.plan), hashlib.sha256(self.plan.read_bytes()).hexdigest())
            with self.assertRaisesRegex(ValueError, "remain"):
                rt.verify(folder, self.store)
            for e in saved["entries"]:
                Path(e["path"]).unlink()
            self.assertEqual(rt.verify(folder, self.store)["archived"], 2)
            target = self.root / saved["version"]
            rt.restore(folder / "release-manifest.json", self.store, target)
            self.assertEqual((target / "QwenLocalChat.WinUI.exe").read_bytes(), b"new" if folder == other else b"old")
            with self.assertRaises(FileExistsError):
                rt.restore(folder / "release-manifest.json", self.store, target)
        self.assertEqual(len(list(self.store.glob("*.gz"))), 3)

    def test_missing_record_and_old_unlisted_stage_are_visible(self):
        saved = rt.save(self.stage, self.store)
        saved["entries"].pop()
        self.plan.write_text(json.dumps(saved))
        with self.assertRaisesRegex(ValueError, "plan"):
            rt.ready(self.stage, self.store, self.plan)
        other = self.make("1.0.14.80", b"new")
        (other / "release-manifest.json").unlink()
        (self.root / "LocalAI-Setup-1.0.14.80.exe").write_bytes(b"keep")
        (self.root / "customer-data").mkdir()
        found = rt.audit(self.root)
        self.assertEqual({x["root"] for x in found["expanded"]}, {str(other), str(self.stage)})
        self.assertEqual(len(found["installers"]), 1)
        (self.stage / "user-file").write_bytes(b"x")
        with self.assertRaisesRegex(ValueError, "extra files"):
            rt.save(self.stage, self.store)

    def test_missing_or_corrupt_store_cannot_authorize_removal(self):
        saved = rt.save(self.stage, self.store)
        self.plan.write_text(json.dumps(saved))
        obj = next(self.store.glob("*.gz"))
        obj.write_bytes(b"not gzip")
        with self.assertRaises(OSError):
            rt.ready(self.stage, self.store, self.plan)
        obj.unlink()
        with self.assertRaises(FileNotFoundError):
            rt.ready(self.stage, self.store, self.plan)
        self.assertFalse(obj.exists())
        self.assertTrue((self.stage / "Resources/runtime.dll").exists())

    def test_same_length_wrong_bytes_and_traversal(self):
        (self.stage / "Resources/runtime.dll").write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "Wrong payload"):
            rt.save(self.stage, self.store)
        mf = self.stage / "release-manifest.json"
        bad = json.loads(mf.read_text())
        bad["Files"][1]["Path"] = "../outside"
        mf.write_text(json.dumps(bad))
        with self.assertRaisesRegex(ValueError, "Invalid release"):
            rt.restore(mf, self.store, self.root / "new")
        self.assertFalse((self.root / "new").exists())

    def release_policy(self, current, rollback, releases):
        return {"schema": 1, "current_version": current,
                "rollback_versions": rollback, "releases": releases}

    def artifact(self, path):
        return {"path": str(path), "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    def bundle(self, version, payload):
        folder = self.root / ("delivery-" + version)
        folder.mkdir()
        installer = folder / ("LocalAI-Setup-" + version + ".exe")
        source = folder / (version + "-source.zip")
        manifest = folder / "release-manifest.json"
        installer.write_bytes(b"setup-" + payload)
        source.write_bytes(b"source-" + payload)
        manifest.write_text(json.dumps({"Version": version, "Files": ["fixture"]}))
        return {"installer": self.artifact(installer), "source": self.artifact(source),
                "manifest": self.artifact(manifest)}

    def test_rotation_policy_protects_current_two_verified_fallbacks_and_marks_only_replaced_minor(self):
        releases = {}
        for version in ("1.0.14.85", "1.0.14.84", "1.0.14.83", "1.0.14.82"):
            artifacts = self.bundle(version, version.encode())
            releases[version] = {"artifacts": artifacts, "stable": True,
                                 "rollback_verified": True, "change": "minor",
                                 "replaced": version == "1.0.14.82",
                                 "independent_delivery": False, "in_use": False,
                                 "awaiting_acceptance": False}
        report = rt.audit(self.root, self.release_policy("1.0.14.85", ["1.0.14.84", "1.0.14.83"], releases))
        by_version = {item["version"]: item for item in report["rotation"]}
        self.assertEqual(by_version["1.0.14.85"]["decision"], "preserve")
        self.assertEqual(by_version["1.0.14.84"]["reason"], "required_rollback")
        self.assertEqual(by_version["1.0.14.83"]["reason"], "required_rollback")
        self.assertEqual(by_version["1.0.14.82"]["decision"], "ordinary_cleanup_candidate")

    def test_bad_rollback_evidence_blocks_rotation_of_otherwise_replaceable_packages(self):
        releases = {}
        for v in ("1.0.14.85", "1.0.14.84", "1.0.14.83", "1.0.14.82"):
            releases[v] = dict(artifacts=self.bundle(v, v.encode()), stable=True,
                               rollback_verified=True, change="minor", replaced=v.endswith(".82"),
                               independent_delivery=False, in_use=False, awaiting_acceptance=False)
        policy = self.release_policy("1.0.14.85", ["1.0.14.84", "1.0.14.83"], releases)
        for field, bad in (("stable", False), ("rollback_verified", False), ("awaiting_acceptance", True)):
            with self.subTest(field=field):
                record = releases["1.0.14.83"]
                good = record[field]
                record[field] = bad
                self.assertTrue(all(r["decision"] == "preserve" for r in rt.audit(self.root, policy)["rotation"]))
                record[field] = good
        Path(releases["1.0.14.84"]["artifacts"]["source"]["path"]).write_bytes(b"damaged")
        self.assertTrue(all(r["decision"] == "preserve" for r in rt.audit(self.root, policy)["rotation"]))

    def test_rotation_policy_is_conservative_for_missing_proof_same_version_conflict_and_unpublished_major(self):
        good = self.bundle("1.0.14.85", b"good")
        bad = self.bundle("1.0.14.84", b"old")
        older = self.bundle("1.0.14.83", b"older")
        (self.root / "second").mkdir()
        (self.root / "second" / "LocalAI-Setup-1.0.14.84.exe").write_bytes(b"different")
        major = self.bundle("1.0.14.80", b"major")
        bad["source"]["sha256"] = "0" * 64
        releases = {
            "1.0.14.85": {"artifacts": good, "stable": True, "rollback_verified": True,
                            "change": "minor", "replaced": False, "independent_delivery": False,
                            "in_use": True, "awaiting_acceptance": False},
            "1.0.14.84": {"artifacts": bad, "stable": True, "rollback_verified": True,
                            "change": "minor", "replaced": True, "independent_delivery": False,
                            "in_use": False, "awaiting_acceptance": False},
            "1.0.14.83": {"artifacts": older, "stable": True, "rollback_verified": True,
                            "change": "minor", "replaced": False, "independent_delivery": False,
                            "in_use": False, "awaiting_acceptance": False},
            "1.0.14.80": {"artifacts": major, "stable": True, "rollback_verified": True,
                            "change": "major", "replaced": True, "independent_delivery": False,
                            "in_use": False, "awaiting_acceptance": False,
                            "github_release": None},
        }
        report = rt.audit(self.root, self.release_policy("1.0.14.85", ["1.0.14.84", "1.0.14.83"], releases))
        by_version = {item["version"]: item for item in report["rotation"]}
        self.assertEqual(by_version["1.0.14.84"]["decision"], "preserve")
        self.assertIn(by_version["1.0.14.84"]["reason"], {"artifact_mismatch", "same_version_conflict"})
        self.assertEqual(by_version["1.0.14.80"]["reason"], "major_not_publicly_verified")

    def test_rotation_policy_requires_matching_retained_github_download_receipt_for_major_review(self):
        protected = {}
        for version in ("1.0.14.85", "1.0.14.84", "1.0.14.83"):
            protected[version] = {"artifacts": self.bundle(version, version.encode()), "stable": True,
                                  "rollback_verified": True, "change": "minor", "replaced": False,
                                  "independent_delivery": False, "in_use": version == "1.0.14.85",
                                  "awaiting_acceptance": False}
        major = self.bundle("1.0.14.80", b"major")
        receipt = self.root / "download-receipt.json"
        receipt.write_text(json.dumps({"repository": "luokow/Local-AI-Desktop", "tag": "v1.0.14.80",
                                       "downloaded": True, "run": 12345, "commit": "a" * 40,
                                       "asset_name": "LocalAI-Setup-1.0.14.80.exe",
                                       "bytes": major["installer"]["bytes"],
                                       "sha256": major["installer"]["sha256"]}))
        release = {"artifacts": major, "stable": True, "rollback_verified": True,
                   "change": "major", "replaced": True, "independent_delivery": False,
                   "in_use": False, "awaiting_acceptance": False,
                   "github_release": {"tag": "v1.0.14.80", "asset_name": "LocalAI-Setup-1.0.14.80.exe",
                                      "bytes": major["installer"]["bytes"],
                                      "sha256": major["installer"]["sha256"],
                                      "download_receipt": {"path": str(receipt),
                                                           "sha256": self.artifact(receipt)["sha256"]}}}
        protected["1.0.14.80"] = release
        report = rt.audit(self.root, self.release_policy("1.0.14.85", ["1.0.14.84", "1.0.14.83"], protected))
        by_version = {item["version"]: item for item in report["rotation"]}
        self.assertEqual(by_version["1.0.14.80"]["decision"], "published_major_review_candidate")
        original = json.loads(receipt.read_text())
        for field, bad in (("downloaded", False), ("run", 0), ("commit", "unverified")):
            with self.subTest(field=field):
                receipt.write_text(json.dumps({**original, field: bad}))
                release["github_release"]["download_receipt"]["sha256"] = self.artifact(receipt)["sha256"]
                report = rt.audit(self.root, self.release_policy("1.0.14.85", ["1.0.14.84", "1.0.14.83"], protected))
                self.assertEqual(report["rotation"][-1]["reason"], "major_not_publicly_verified")
        receipt.write_text("{}")
        result = rt.audit(self.root, self.release_policy("1.0.14.85", ["1.0.14.84", "1.0.14.83"], protected))
        self.assertEqual(result["rotation"][-1]["reason"], "major_not_publicly_verified")


if __name__ == "__main__":
    unittest.main()
