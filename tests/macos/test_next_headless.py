"""Synthetic tests for the local Next assembler. No Android SDK or guest required."""

import copy
import errno
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest import mock
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ports/macos"))
import next_headless as nextpkg


class NextPackage(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.pool = Path(temp.name)
        self.consent = self.pool / "accepted.json"
        self.output = self.pool / "one"

    def receipt(self, rows):
        self.consent.write_text(json.dumps(rows))
        self.consent.chmod(0o600)
        return nextpkg.check_consent(self.consent)

    @staticmethod
    def accepted():
        return [dict(item, confirmed_at_utc="2026-01-01T00:00:00Z") for item in nextpkg.consent_plan()]

    def test_blank_plan_is_never_permission(self):
        with self.assertRaises(ValueError):
            self.receipt(nextpkg.consent_plan())
        self.assertEqual(len(self.receipt(self.accepted())), 64)
        self.assertEqual(len({row["license_id"] for row in self.accepted()}), 3)
        self.assertEqual(len(self.accepted()), 4)
        self.consent.chmod(0o644)
        with self.assertRaises(ValueError):
            nextpkg.check_consent(self.consent)

    def test_wrong_scope_duplicate_and_drift(self):
        for field in ("package", "revision", "url", "license_id", "license_sha256", "sha256", "scope",
                      "confirmed_at_utc"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                rows = self.accepted()
                rows[0][field] += "-different"
                self.receipt(rows)
        for rows in (self.accepted()[:-1], self.accepted()[:3] + self.accepted()[:1]):
            with self.assertRaises(ValueError):
                self.receipt(rows)
        self.receipt(self.accepted())
        self.consent.write_text(self.consent.read_text().replace('{"package"', '{"package":"extra","package"', 1))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            nextpkg.check_consent(self.consent)

    def test_changed_text_archive_or_catalog_stops_before_install(self):
        self.receipt(self.accepted())
        with self.assertRaisesRegex(ValueError, "License text"):
            nextpkg.license_texts({"/repository2-3.xml":
                                   b'<sdk><license id="android-sdk-preview-license">different</license></sdk>'})
        (self.pool / "sdk.xml").write_text("different")
        with self.assertRaisesRegex(ValueError, "Catalog changed"):
            nextpkg.catalogs(self.pool)
        pin = dict(nextpkg.PINS[0], size=3)
        (self.pool / pin["url"].rsplit("/", 1)[-1]).write_bytes(b"bad")
        temp = self.pool / "temp"
        temp.mkdir()
        with mock.patch.object(nextpkg, "PINS", [pin]), mock.patch.object(nextpkg.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "Archive changed"):
                nextpkg.stage_inputs(temp, temp, self.pool)
            run.assert_not_called()

    def test_license_selection_matches_manager_whitespace(self):
        sample = "  terms & conditions — 示例\n".encode()
        key = "android-sdk-preview-license"
        pin = dict(license_id=key, license_sha256=hashlib.sha256(sample.lstrip()).hexdigest())
        node = b'<license id="android-sdk-preview-license">' + sample.replace(b"&", b"&amp;") + b"</license>"
        with mock.patch.object(nextpkg, "PINS", [pin]):
            data = {"/repository2-3.xml": b"<sdk>" + node + b"</sdk>"}
            self.assertEqual(nextpkg.license_texts(data), {key: sample.lstrip()})
            for value in (node * 2, node.replace(b"  terms", b"Terms"), b""):
                with self.assertRaises(ValueError):
                    nextpkg.license_texts({"/repository2-3.xml": b"<sdk>" + value + b"</sdk>"})

    def test_catalog_server_has_two_exact_routes(self):
        data = {url: url.encode() for url in nextpkg.CATALOGS}
        op = build_opener(ProxyHandler({}))
        with nextpkg.local_catalogs(data) as port:
            prefix = f"http://127.0.0.1:{port}"
            for route in data:
                with op.open(prefix + route, timeout=2) as response:
                    self.assertEqual(response.read(), data[route])
            for route in ("/", "/accepted.json", "/repository2-3.xml?extra=1"):
                with self.assertRaises(HTTPError) as caught:
                    op.open(prefix + route, timeout=2)
                self.assertEqual(caught.exception.code, 404)
                caught.exception.close()

    def test_exact_p37_exception_only(self):
        pins = {item["package"]: item for item in nextpkg.PINS}
        rows = []
        for key, name in nextpkg.COMPONENTS.items():
            pin = pins[name]
            row = {"id": key, "revision": pin["revision"], "destination": name.replace(";", "/"),
                   "archive": {"sha256": pin["sha256"], "size": pin["size"]},
                   "archivePath": pin["url"].split("/repository/", 1)[1],
                   "license": {"id": pin["license_id"], "sha256": pin["license_sha256"]}}
            if key == "system-image":
                row.update(catalogueRevision="8", revision="7")
            rows.append(row)
        catalog = dict(platform="macos-arm64", schema=1, components=rows)
        nextpkg.verify_catalogue(catalog)
        for field, bad in (("catalogueRevision", "7"), ("revision", "8"), ("destination", "other"),
                           ("archivePath", "unverified.zip")):
            variant = copy.deepcopy(catalog)
            variant["components"][1][field] = bad
            with self.assertRaises(ValueError):
                nextpkg.verify_catalogue(variant)

    @staticmethod
    def publish(directory, plan):
        directory.mkdir(mode=0o700)
        nextpkg.write_json(directory / nextpkg.CONFIG, dict(plan, instances={}))
        nextpkg.write_json(directory / nextpkg.MARKER, plan)

    def test_port_conflict_rolls_back_whole_block(self):
        attempts = []

        def reserve(base):
            attempts.append(base)
            if base == 21200:
                raise OSError(errno.EADDRINUSE, "in use")

        with mock.patch.object(nextpkg, "probe_block", side_effect=reserve):
            with nextpkg.allocation(self.pool, None) as plan:
                self.assertEqual(attempts, [21200, 21300])
                self.assertEqual(plan, dict(portBase=21300, adbServerPort=21350,
                                            scriptAdbServerPort=21349, shareDefaultAdbServer=False))
            with self.assertRaises(ValueError):
                with nextpkg.allocation(self.pool, 21200):
                    self.fail("must not remap an explicit port base")

    def test_parallel_roots_and_config_drift(self):
        barrier = threading.Barrier(2)
        errors = []

        def allocate(name):
            try:
                barrier.wait(timeout=5)
                with nextpkg.allocation(self.pool, None) as plan:
                    self.publish(self.pool / name, plan)
            except Exception as error:
                errors.append(error)

        with mock.patch.object(nextpkg, "probe_block"):
            threads = [threading.Thread(target=allocate, args=(name,)) for name in ("one", "two")]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)
                self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(nextpkg.reserved_bases(self.pool), {21200, 21300})
            with self.assertRaises(ValueError):
                with nextpkg.allocation(self.pool, 21300):
                    self.fail("reused assigned block")
        file = self.output / nextpkg.CONFIG
        config = nextpkg.read_json(file)
        for key, value in (("shareDefaultAdbServer", True), ("scriptAdbServerPort", 5037), ("instances", {"5": {}}),
                           ("sdkRoot", "/foreign")):
            file.write_text(json.dumps(dict(config, **{key: value})))
            with self.assertRaises(ValueError):
                nextpkg.reserved_bases(self.pool)

    def test_all_ports_on_both_address_families(self):
        with mock.patch.object(socket, "socket") as factory:
            nextpkg.probe_block(21200)
            self.assertEqual(factory.return_value.__exit__.call_count, 200)
            expected = [(addr, p) for p in range(21200, 21300) for addr in ("0.0.0.0", "::")]
            self.assertEqual([call.args[0] for call in factory.return_value.__enter__.return_value.bind.call_args_list],
                             expected)
        for bad in (5037, 20000, 21201, 49100, False):
            with self.assertRaises(ValueError):
                nextpkg.port_config(bad)

    def test_missing_ipv6_and_real_conflict(self):
        def ipv4(family, kind):
            if family == socket.AF_INET6:
                raise OSError(errno.EAFNOSUPPORT, "disabled")
            return mock.MagicMock()
        with mock.patch.object(socket, "socket", side_effect=ipv4):
            nextpkg.probe_block(21200)
        with mock.patch.object(socket, "socket", side_effect=OSError(errno.EMFILE, "limit")):
            with self.assertRaises(OSError):
                nextpkg.probe_block(21200)

    def test_receipt_identity(self):
        rows = self.accepted()
        digest = self.receipt(rows)
        original = nextpkg.check_consent(self.consent, 1)
        self.consent.write_text(json.dumps(rows[::-1], indent=4))
        self.assertEqual(nextpkg.check_consent(self.consent), digest)
        self.assertNotEqual(nextpkg.check_consent(self.consent, 1), original)
        link = self.pool / "link"
        link.symlink_to(self.consent)
        with self.assertRaises(OSError):
            nextpkg.check_consent(link)
        rows[0]["confirmed_at_utc"] = "2026-01-01 00:00:00Z"
        with self.assertRaises(ValueError):
            self.receipt(rows)

    def test_signature_loss_and_inventory_tamper(self):
        for unit in ("tools", "sdk", "licenses"):
            (self.pool / unit).mkdir()
        file = self.pool / "sdk/resource"
        file.write_bytes(b"one")
        baseline = nextpkg.inventory(self.pool)
        file.write_bytes(b"two")
        self.assertNotEqual(nextpkg.inventory(self.pool), baseline)
        os.symlink(self.consent, self.pool / "tools/redirect")
        with self.assertRaises((ValueError, RuntimeError, FileNotFoundError)):
            nextpkg.inventory(self.pool)
        with mock.patch.object(nextpkg.pkg, "entries", return_value=[self.pool / "tools/redirect"]):
            with self.assertRaisesRegex(ValueError, "Unexpected symlink"):
                nextpkg.inventory(self.pool)
        for pin in nextpkg.PINS:
            if pin["package"] in nextpkg.PROGRAMS:
                directory = self.pool / "sdk" / nextpkg.PROGRAMS[pin["package"]]
                directory.mkdir()
                (directory / "source.properties").write_text(
                    f"Pkg.Path={pin['package']}\nPkg.Revision={pin['revision']}\n")
        with mock.patch.object(nextpkg.pkg, "list_xattrs", return_value=nextpkg.pkg.SIGNATURE_XATTRS):
            with self.assertRaisesRegex(ValueError, "Missing signed resource"):
                nextpkg.signatures(self.pool)

    def test_existing_output_and_failed_stage_are_never_published(self):
        args = SimpleNamespace(output=self.output, accepted=self.consent, catalogs=self.pool,
                               manager=self.pool, sdk_tool=self.pool, archives=self.pool, port_base=None)
        self.output.write_text("keep")
        with self.assertRaisesRegex(ValueError, "already exists"):
            nextpkg.assemble(args)
        self.assertEqual(self.output.read_text(), "keep")
        args.output = self.pool / "new"
        self.receipt(self.accepted())
        args.manager = self.output
        before = set(self.pool.iterdir())
        with mock.patch.object(nextpkg.pkg, "arm64_executable"), mock.patch.object(nextpkg.pkg, "space"), \
             mock.patch.object(nextpkg, "catalogs", return_value={}), \
             mock.patch.object(nextpkg, "license_texts", return_value={}), \
             mock.patch.object(nextpkg, "stage_inputs", side_effect=ValueError("aborted")):
            with self.assertRaisesRegex(ValueError, "aborted"):
                nextpkg.assemble(args)
        self.assertEqual(set(self.pool.iterdir()), before)


if __name__ == "__main__":
    unittest.main()
