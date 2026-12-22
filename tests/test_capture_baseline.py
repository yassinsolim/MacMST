import json
import importlib.util
import pathlib
import tempfile
import unittest
from unittest import mock


SOURCE = pathlib.Path(__file__).resolve().parents[1] / "tools" / "capture_baseline.py"
SPEC = importlib.util.spec_from_file_location("capture_baseline", SOURCE)
capture = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(capture)


class CapturePrivacyTests(unittest.TestCase):
    def test_public_i2c_capabilities_remain_scalar_and_private_blobs_omitted(self):
        source = {"IOI2CTransactionTypes": 0x10, "IOI2CBusType": 2,
                  "IOI2CInterfaceID": 123, "IOI2CSupportedCommFlags": 2,
                  "IODisplayEDID": b"PRIVATE", "DisplaySerialNumber": 123456,
                  "IOFBI2CInterfaceIDs": [123], "Unknown": "PRIVATE"}
        self.assertEqual(capture.select_registry_properties(source),
                         {"IOI2CTransactionTypes": 0x10, "IOI2CBusType": 2,
                          "IOI2CInterfaceID": 123, "IOI2CSupportedCommFlags": 2})

    def test_symbol_name_extraction_has_no_addresses_or_abi_claims(self):
        source = "exports: [ _IODPDeviceReadDPCD, _IOAVServiceReadI2C, _Unrelated ]\n_IODPDeviceReadDPCD 0xdeadbeef"
        self.assertEqual(capture.extract_display_symbol_names(source),
                         ["_IOAVServiceReadI2C", "_IODPDeviceReadDPCD"])

    def test_registry_keeps_raw_numbers_not_unique_identifiers(self):
        source = {"idVendor": 4660, "idProduct": 22136, "LinkRate": 30,
                  "USB Serial Number": "PRIVATE", "IOPlatformUUID": "PRIVATE",
                  "IODisplayEDID": b"PRIVATE", "EventLog": {"token": "PRIVATE"},
                  "UnknownField": "PRIVATE"}
        self.assertEqual(capture.select_registry_properties(source),
                         {"idVendor": 4660, "idProduct": 22136, "LinkRate": 30})

    def test_profiler_nested_identifiers_removed(self):
        source = {"SPDisplaysDataType": [{"_name": "Example GPU", "spdisplays_ndrvs": [
            {"_name": "Example Display", "_spdisplays_display-product-id": "1234",
             "_spdisplays_display-serial-number": "PRIVATE", "spdisplays_uuid": "PRIVATE"}]}],
                  "SPHardwareDataType": [{"chip_type": "Apple M5", "serial_number": "PRIVATE"}],
                  "UnrelatedData": {"token": "PRIVATE"}}
        result = capture.sanitize_profiler(source)
        self.assertNotIn("PRIVATE", str(result))
        self.assertEqual(result["SPHardwareDataType"], [{"chip_type": "Apple M5"}])
        self.assertEqual(result["SPDisplaysDataType"][0]["spdisplays_ndrvs"][0]["_name"], "Example Display")

    def test_thunderbolt_host_name_omitted(self):
        source = {"SPThunderboltDataType": [{"_name": "Personal Computer", "switch_uid": "PRIVATE",
                                            "_items": [{"vendor_id": "0x1234", "uid": "PRIVATE"}]}]}
        result = capture.sanitize_profiler(source)
        self.assertEqual(result, {"SPThunderboltDataType": [{"_items": [{"vendor_id": "0x1234"}]}]})

    def test_registry_tree_keeps_display_ancestry_only(self):
        source = "+-o Host  <class IORegistryRoot, id 0x1>\n  +-o arm-io  <class AppleARMIO, id 0x2>\n    +-o dcpext0  <class AppleARMIODevice, id 0x3>\n      +-o AppleDCPExpert  <class AppleDCPExpert, id 0x4>\n    +-o Unrelated  <class OtherDevice, id 0x5>"
        result = capture.select_registry_tree(source)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[1]["ancestors"], ["arm-io", "dcpext0"])
        self.assertNotIn("Unrelated", str(result))

    def test_registry_tree_retains_alternate_public_interfaces(self):
        source = "+-o Host <class IORegistryRoot, id 0x1>\n  +-o fb <class IOFramebuffer, id 0x2>\n    +-o bus <class IOFramebufferI2CInterface, id 0x3>\n    +-o display <class IODisplayConnect, id 0x4>"
        result = capture.select_registry_tree(source)
        self.assertEqual([entry["class"] for entry in result],
                         ["IOFramebuffer", "IOFramebufferI2CInterface", "IODisplayConnect"])
        self.assertEqual(result[1]["ancestors"], ["fb"])
        self.assertNotIn("Host", str(result))

    def test_malformed_command_output_is_recorded_not_raised(self):
        def execute(argv):
            raw = b"[" * 200000 if "system_profiler" in argv[0] else b"<plist><dict>" if "-a" in argv else b""
            return {"argv": argv, "status": "error"}, raw

        with tempfile.TemporaryDirectory() as directory, mock.patch.object(capture, "execute", execute), \
                mock.patch("builtins.print"):
            output = pathlib.Path(directory) / "baseline"
            capture.capture(output)
            statuses = [record["status"] for record in json.loads((output / "manifest.json").read_text())["commands"]]
        self.assertEqual(statuses.count("parse_error"), 1 + len(capture.REGISTRY_CLASSES))


if __name__ == "__main__":
    unittest.main()