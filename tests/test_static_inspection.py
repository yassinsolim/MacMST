import contextlib
import io
import json
import pathlib
import struct
import sys
import tempfile
import unittest
from unittest import mock


sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import inspect_userserver
import scan_mst


class ScanTests(unittest.TestCase):
    def test_compare_negative_is_not_a_positive_constant(self):
        # cmp w0, #0x48; cmn w0, #0x48; cmn x0, #0x48; cmn w0, #0
        events = scan_mst.immediate_events(struct.pack("<4I", 0x7101201f, 0x3101201f, 0xb101201f, 0x3100001f), 0x1000)
        self.assertEqual([event["value"] for event in events], [0x48, (1 << 32) - 0x48, (1 << 64) - 0x48, 0])

    def test_debugger_stabs_are_not_section_symbols(self):
        strings = b"\0real\0stab\0"
        table = b"".join(struct.pack("<IBBHQ", name, kind, 1, 0, address) for name, kind, address in
                         ((1, 0x0e, 0x10), (1, 0x0f, 0x14), (1, 0x1e, 0x18), (6, 0x2e, 0x20), (6, 0x4e, 0x30)))
        symbols = scan_mst.cached_symbols(table, len(strings), lambda offset, size: strings[offset:offset + size])
        self.assertEqual([symbol["address"] for symbol in symbols], [0x10, 0x14, 0x18])


class UserServerReportTests(unittest.TestCase):
    def test_unusable_driver_personality_keeps_the_report(self):
        plist = b'<?xml version="1.0"?><plist version="1.0">'
        personality = (plist + b"<dict><key>CFBundleIdentifier</key><string>com.apple.driver.DCPDPFamilyProxy</string>"
                       b"<key>IOKitPersonalities</key><array/></dict></plist>")
        for name, content in (("missing", None), ("truncated", plist + b"<dict>"),
                              ("not_a_dictionary", plist + b"<array/></plist>"), ("personalities", personality)):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                root = pathlib.Path(directory).resolve()
                (root / "tools").mkdir()
                tool = root / "tools/inspect_userserver.py"
                tool.touch()
                baseline = root / "artifacts/probes/baseline"
                baseline.mkdir(parents=True)
                (baseline / "macmst-probe.json").write_text("{}")
                information = root / "Info.plist"
                if content is not None:
                    information.write_bytes(content)
                reader = mock.Mock(calls=["retained-call"])
                reader.collect.side_effect = lambda _: inspect_userserver.driver_personality(information)
                with mock.patch.object(inspect_userserver, "__file__", str(tool)), \
                        mock.patch.object(inspect_userserver, "RegistryReader", return_value=reader), \
                        mock.patch.object(sys, "platform", "darwin"), \
                        mock.patch.object(sys, "argv", ["inspect_userserver", "--baseline", str(baseline)]), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(inspect_userserver.main(), 1)
                report, = (root / "artifacts/probes").glob("userserver-*/userserver.json")
                retained = json.loads(report.read_text())
                self.assertTrue(retained["error"])
                self.assertEqual(retained["calls"], ["retained-call"])


if __name__ == "__main__":
    unittest.main()
