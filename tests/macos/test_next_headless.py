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
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from unittest import mock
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
        pins, docs = self.catalog_inputs()
        docs[nextpkg.SDK_ROUTE].find("license").text = "changed"
        with self.assertRaisesRegex(ValueError, "License text"):
            self.read_catalogs(pins, docs)
        (self.pool / "sdk.xml").write_text("different")
        with self.assertRaisesRegex(ValueError, "Invalid catalog"):
            nextpkg.catalogs(self.pool)
        pin = dict(nextpkg.PINS[0], size=3)
        (self.pool / pin["url"].rsplit("/", 1)[-1]).write_bytes(b"bad")
        temp = self.pool / "temp"
        temp.mkdir()
        with mock.patch.object(nextpkg, "PINS", [pin]), mock.patch.object(nextpkg.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "Archive changed"):
                nextpkg.stage_inputs(temp, temp, self.pool)
            run.assert_not_called()

    def catalog_inputs(self):
        docs = {route: ET.Element(tag) for route, (_, tag) in nextpkg.CATALOGS.items()}
        pins = copy.deepcopy(nextpkg.PINS)
        for row in pins:
            image = row["package"] == nextpkg.COMPONENTS["system-image"]
            root = docs[nextpkg.PLAY_ROUTE if image else nextpkg.SDK_ROUTE]
            key = row["license_id"]
            text = f"terms & conditions for {key}\n"
            row["license_sha256"] = hashlib.sha256(text.encode()).hexdigest()
            if root.find(f"license[@id='{key}']") is None:
                ET.SubElement(root, "license", id=key).text = text
            node = ET.SubElement(root, "remotePackage", path=row["package"])
            ET.SubElement(node, "uses-license", ref=key)
            ET.SubElement(node, "channelRef", ref="channel-2" if key == "android-sdk-preview-license" else "channel-0")
            rev = ET.SubElement(node, "revision")
            for name, part in zip(("major", "minor", "micro"), row["revision"].split(".")):
                ET.SubElement(rev, name).text = part
        return pins, docs

    def read_catalogs(self, pins, docs):
        for route, doc in docs.items():
            (self.pool / nextpkg.CATALOGS[route][0]).write_bytes(ET.tostring(doc, encoding="utf-8"))
        with mock.patch.object(nextpkg, "PINS", pins):
            return nextpkg.catalogs(self.pool)

    def test_catalog_ignores_unrelated_changes_and_only_serves_pinned_licenses(self):
        pins, docs = self.catalog_inputs()
        expected = self.read_catalogs(pins, docs)
        sdk = docs[nextpkg.SDK_ROUTE]
        ET.SubElement(sdk, "remotePackage", path="unrelated")
        ET.SubElement(sdk, "license", id="other").text = "another license"
        self.assertEqual(self.read_catalogs(pins, docs), expected)
        manifests, texts = expected
        self.assertEqual(set(texts), {pin["license_id"] for pin in pins})
        for data in manifests.values():
            self.assertNotIn(b"remotePackage", data)
            self.assertNotIn(b"another license", data)
            for node in ET.fromstring(data):
                self.assertEqual(node.text.encode(), texts[node.get("id")])

    def test_catalog_rolls_all_stable_slots_without_changing_local_inputs(self):
        pins, docs = self.catalog_inputs()
        original = copy.deepcopy(pins)
        expected = self.read_catalogs(pins, docs)
        for root in docs.values():
            for node in root.findall("remotePackage"):
                if node.get("path").startswith("emulators;"):
                    continue
                rev = node.find("revision")
                rev.clear()
                if node.get("path") == "emulator":
                    ET.SubElement(rev, "major").text = "37"
                    ET.SubElement(rev, "minor").text = "4"
                else:
                    ET.SubElement(rev, "major").text = "38" if node.get("path") == "platform-tools" else "9"
                    if node.get("path") == "platform-tools":
                        self.assertEqual(self.read_catalogs(pins, docs), expected)
                        ET.SubElement(rev, "micro").text = "1"
                # The upstream archive can change or disappear entirely.
                ET.SubElement(ET.SubElement(node, "archives"), "url").text = "ignored.zip"
                self.assertEqual(self.read_catalogs(pins, docs), expected)
        self.assertEqual(pins, original)

    def test_catalog_refuses_changed_or_ambiguous_inputs(self):
        for target in ("duplicate", "nested", "missing", "channel", "preview", "older", "older-image",
                       "license-ref", "duplicate-package", "duplicate-field", "wrong-route", "shared-license",
                       "duplicate-revision", "no-major", "invalid-number", "unstable"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                pins, docs = self.catalog_inputs()
                sdk = docs[nextpkg.SDK_ROUTE]
                node = sdk.find("remotePackage")
                if target == "duplicate":
                    sdk.append(copy.deepcopy(sdk.find("license")))
                elif target == "nested":
                    node.append(copy.deepcopy(sdk.find("license")))
                elif target == "missing":
                    sdk.remove(node)
                elif target == "channel":
                    node.find("channelRef").set("ref", "channel-0")
                elif target == "preview":
                    node.find("revision/micro").text = "12"
                elif target == "older":
                    sdk.find("remotePackage[@path='platform-tools']/revision/micro").text = "0"
                elif target == "older-image":
                    docs[nextpkg.PLAY_ROUTE].find("remotePackage/revision/major").text = "7"
                elif target == "license-ref":
                    node.find("uses-license").set("ref", "android-sdk-license")
                elif target == "duplicate-package":
                    sdk.append(copy.deepcopy(node))
                elif target == "duplicate-field":
                    node.append(copy.deepcopy(node.find("uses-license")))
                elif target == "duplicate-revision":
                    node.find("revision").append(copy.deepcopy(node.find("revision/minor")))
                elif target == "no-major":
                    node.find("revision").remove(node.find("revision/major"))
                elif target == "invalid-number":
                    node.find("revision/major").text = "-2"
                elif target == "unstable":
                    ET.SubElement(node.find("revision"), "preview").text = "1"
                elif target == "shared-license":
                    pins[-1]["license_sha256"] = "0" * 64
                else:
                    docs[nextpkg.PLAY_ROUTE] = sdk
                self.read_catalogs(pins, docs)

    def test_catalog_disallows_dtd_and_non_utf8(self):
        for data in (b'<!DOCTYPE sdk><sdk/>', b'<sdk>\xff</sdk>', b'<\0s\0d\0k\0/>'):
            (self.pool / "sdk.xml").write_bytes(data)
            with self.assertRaisesRegex(ValueError, "Invalid catalog"):
                nextpkg.catalogs(self.pool)

    def test_catalog_bom_and_license_normalization_are_single_pass(self):
        pins, docs = self.catalog_inputs()
        node = docs[nextpkg.SDK_ROUTE].find("license")
        node.text = "  terms & conditions — 示例\r\n"
        expected = "terms & conditions — 示例\n".encode()
        pins[0]["license_sha256"] = hashlib.sha256(expected).hexdigest()
        for route, doc in docs.items():
            (self.pool / nextpkg.CATALOGS[route][0]).write_bytes(ET.tostring(doc, encoding="utf-8-sig"))
        with mock.patch.object(nextpkg, "PINS", pins), mock.patch.object(ET, "fromstring", wraps=ET.fromstring) as parse, \
             mock.patch.object(hashlib, "sha256", wraps=hashlib.sha256) as digest:
            _, texts = nextpkg.catalogs(self.pool)
        self.assertEqual(texts[node.get("id")], expected)
        self.assertEqual((parse.call_count, digest.call_count), (2, 3))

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

    @staticmethod
    def catalogue():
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
        return dict(platform="macos-arm64", schema=1, components=rows)

    def test_exact_p37_exception_only(self):
        catalog = self.catalogue()
        with self.assertRaises(ValueError):
            nextpkg.verify_catalogue(dict(catalog, schema=True))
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
        (self.pool / "tools/redirect").unlink()
        (self.pool / "tools/resource").write_bytes(b"inside")
        (self.pool / "tools/redirect").symlink_to("resource")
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

    def test_failed_invocation_redacts_before_truncating(self):
        tool = self.pool / "private   tools" / "custom-verifier"
        bad = dict(ok=False, error=dict(code="not_ready", message=f"missing {self.output}/sdk and {tool}",
                                        advice="fix first\npassword=do-not-print", details=dict(raw="private")),
                   data="sensitive")
        for stdout, stderr, want in [
                (json.dumps(bad).encode(), b"ignored", "not_ready missing"),
                (b'{"ok":false,"error":{"message":"access_token=do-not-print"}}', b"", "<redacted>"),
                (b"", b"client_secret=do-not-print", "<redacted>"),
                (b"malformed sensitive", f"cannot read {tool} token=do-not-print".encode(), "cannot read"),
                (b'{"ok":true,"data":"private"}', b"", "no usable error details"),
                (b'{"ok":false,"ok":true}', b"fallback", "fallback"),
                (b"oops", b"x" * 2048 + str(tool).encode(), "xxx")]:
            result = SimpleNamespace(returncode=4, stderr=stderr, stdout=stdout)
            with self.subTest(want=want), mock.patch.object(nextpkg.subprocess, "run", return_value=result):
                with self.assertRaisesRegex(ValueError, want) as caught:
                    nextpkg.invoke(self.output, [tool, "verify"])
                text = str(caught.exception)
                self.assertLessEqual(len(text), 1100)
                for secret in (str(self.pool), tool.name, "sensitive", "private", "do-not-print", "\n", "ignored"):
                    self.assertNotIn(secret, text)
        with mock.patch.object(nextpkg.subprocess, "run", side_effect=nextpkg.subprocess.TimeoutExpired([tool], 300)):
            with self.assertRaisesRegex(ValueError, "TimeoutExpired") as caught:
                nextpkg.invoke(self.output, [tool, "catalogue"])
            self.assertNotIn(str(tool), str(caught.exception))
        with self.assertRaisesRegex(ValueError, "SDK tool") as caught:
            nextpkg.check_tool(tool)
        self.assertNotIn(str(tool), str(caught.exception))

    def test_failure_detail_limits_utf8_bytes(self):
        result = SimpleNamespace(stdout=b"", stderr=("界" * 400).encode())
        detail = nextpkg.failure_detail(result, self.output, self.pool / "verifier")
        self.assertEqual(detail, "界" * 341)

    def test_assemble_does_not_print_manager_path(self):
        manager = self.pool / "private-manager-name"
        args = SimpleNamespace(output=self.output, accepted=self.consent, catalogs=self.pool,
                               manager=manager, sdk_tool=self.pool, archives=self.pool, port_base=None)
        self.receipt(self.accepted())
        with mock.patch.object(nextpkg, "catalogs", return_value=({}, {})):
            with self.assertRaisesRegex(ValueError, "arm64 Manager") as caught:
                nextpkg.assemble(args)
            self.assertNotIn(manager.name, str(caught.exception))
            self.assertNotIn(str(self.pool), str(caught.exception))
            with mock.patch.object(nextpkg.pkg, "arm64_executable"), mock.patch.object(nextpkg.pkg, "space"):
                with self.assertRaisesRegex(ValueError, "stage the Manager") as caught:
                    nextpkg.assemble(args)
                self.assertNotIn(str(self.pool), str(caught.exception))
        self.assertFalse(self.output.exists())

    def test_verify_rejects_noninteger_schema_before_receipt(self):
        self.output.mkdir(mode=0o700)
        for schema in (True, False, 1.0, 2.0, "1", 3):
            with self.subTest(schema=schema):
                (self.output / nextpkg.MARKER).write_text(json.dumps(dict(schema=schema)))
                with self.assertRaisesRegex(ValueError, "Wrong package"):
                    nextpkg.verify(SimpleNamespace(output=self.output))

    @unittest.skipUnless(Path("/usr/bin/sandbox-exec").is_file(), "macOS sandbox required")
    def test_install_and_verify_through_sandbox(self):
        # Real processes and isolated loopback server. Only the signed SDK
        # payloads are substituted, with synthetic license and receipt data.
        root = self.output
        root.mkdir(mode=0o700)
        for name in ("tools", "sdk", "licenses", "home", "tmp"):
            (root / name).mkdir(mode=0o700)
        tool = self.pool / "private verifier"
        manager = root / "tools/modavd"
        pins = copy.deepcopy(nextpkg.PINS)
        for pin in pins:
            payload = pin["license_id"].encode()
            (root / "licenses" / (pin["license_id"] + ".txt")).write_bytes(payload)
            pin["license_sha256"] = hashlib.sha256(payload).hexdigest()
        with mock.patch.object(nextpkg, "PINS", pins), mock.patch.object(nextpkg, "signatures"), \
                mock.patch.object(nextpkg.pkg, "arm64_executable"):
            catalog = self.catalogue()
            summary = {c["id"]: dict(archiveSha256=c["archive"]["sha256"]) for c in catalog["components"]}
            tool.write_text("#!/bin/sh\ncase $1 in\ncatalogue) echo '" + json.dumps(catalog) +
                            "' ;;\nverify) echo '" + json.dumps(summary) + "' ;;\n*) exit 1 ;;\nesac\n")
            tool.chmod(0o700)
            manager.write_text("""#!/bin/sh
set -eu
test "$1" = --root && test "$2" = "$PWD" && test "$3" = --json || exit 2
test "$4 $5 $6 $8" = "components fetch --mirror-url --accept-license" || exit 3
case "$7" in http://127.0.0.1:*/) ;; *) exit 4 ;; esac
if [ "$#" -eq 8 ]; then
    test ! -e sdk/installed || exit 5
    touch sdk/installed
    skip=false
else
    test "$9 ${10}" = "--engine next" && test -f sdk/installed || exit 6
    skip=true
fi
echo '{"ok":true,"data":{"components":[{"id":"platform-tools","skipped":'$skip'},{"id":"system-image","skipped":'$skip'}]}}'
""")
            manager.chmod(0o700)
            root = root.resolve()
            nextpkg.install_components(root, tool, {})
            args = SimpleNamespace(output=root, accepted=self.consent, sdk_tool=tool)
            nextpkg.write_json(root / nextpkg.CONFIG, dict(nextpkg.port_config(21200), instances={}))
            marker = dict(schema=2, scope=nextpkg.SCOPE, sources=pins, portBase=21200,
                          inventory=nextpkg.inventory(root), consentSHA256=self.receipt(self.accepted()))
            nextpkg.write_json(root / nextpkg.MARKER, marker)
            self.assertEqual(nextpkg.verify(args), 21200)
            original = tool.read_text()
            digest = summary["system-image"]["archiveSha256"]
            # Only corrupt the verify response, leaving the catalogue intact.
            head, tail = original.split("verify) echo ")
            tool.write_text(head + "verify) echo " + tail.replace(digest, "0" * 64))
            with self.assertRaisesRegex(ValueError, "Receipt digest mismatch"):
                nextpkg.verify(args)
            tool.write_text("#!/bin/sh\necho '{\"ok\":false,\"error\":{\"code\":\"not_ready\"}}'\nexit 4\n")
            with self.assertRaisesRegex(ValueError, "not_ready"):
                nextpkg.verify(args)
            (root / "sdk/installed").write_text("tampered")
            with self.assertRaisesRegex(ValueError, "Immutable"):
                nextpkg.verify(args)
            (root / "sdk/installed").unlink()
            tool.write_text(original)
            manager.write_text(manager.read_text().replace("skip=true", "skip=false"))
            with self.assertRaisesRegex(ValueError, "install or reuse"):
                nextpkg.install_components(root, tool, {})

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
             mock.patch.object(nextpkg, "catalogs", return_value=({}, {})), \
             mock.patch.object(nextpkg, "stage_inputs", side_effect=ValueError("aborted")):
            with self.assertRaisesRegex(ValueError, "aborted"):
                nextpkg.assemble(args)
        self.assertEqual(set(self.pool.iterdir()), before)


if __name__ == "__main__":
    unittest.main()
