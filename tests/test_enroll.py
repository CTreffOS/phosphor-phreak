import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from firmware import enroll
from stand_name import network_name


class Enrollment(unittest.TestCase):
    iface = "wlan0"
    stand = enroll.Hotspot("b81f3f2d9588", "B8:1F:3F:2D:95:89", "Phosphor-Jade-Nova-2D9588")
    scan = f"{stand.bssid}:WPA2:{stand.ssid}"
    target = enroll.TargetNetwork("Test & Show", "a+b=password", 6)

    def test_scan_requires_matching_bssid_name_and_security(self):
        bssid, ssid = self.stand.bssid, self.stand.ssid
        scan = "\n".join(f"{bssid}:{security}:{name}" for security, name in [
            ("WPA2", "Phosphor-2D9588"), ("WPA2", ssid), ("", ssid),
            ("WPA2 802.1X", ssid), ("WPA2", ssid + "0"), ("WPA2", "Show: WLAN"),
            ("WPA2", "Phosphor-Amber-Nova-2D9588")])
        self.assertEqual(list(enroll.candidates(scan)), [self.stand])
        current = network_name(self.stand.mac)
        self.assertNotEqual(current, ssid)
        self.assertEqual(next(enroll.candidates(f"{bssid}:WPA2:{current}")).ssid, current)

    def test_expanded_names_fit_hotspot_and_hostname_buffers(self):
        from stand_name import COLORS, LIGHTS
        self.assertEqual(len(set(COLORS)) * len(set(LIGHTS)), 4096)
        longest = f"{max(COLORS, key=len)} {max(LIGHTS, key=len)}"
        with patch("stand_name.friendly_name", return_value=longest):
            self.assertLessEqual(len(network_name("ffffffffffff").encode("ascii")), 31)

    @patch.object(enroll.socket, "socket")
    def test_setup_socket_bound_before_connecting(self, factory):
        enroll.SetupConnection(self.iface).connect()
        calls = factory.return_value.method_calls
        self.assertEqual(calls[0].args, (enroll.socket.SOL_SOCKET, enroll.socket.SO_BINDTODEVICE, b"wlan0"))
        self.assertEqual(calls[-1].args, (("192.168.4.1", 80),))

    @patch.object(enroll, "SetupConnection")
    def test_submission_encodes_credentials_and_form_token(self, http):
        from unittest.mock import Mock
        conn = http.return_value
        page = Mock(status=200)
        page.read.return_value = b'<form action="/wifi"><input name="token" value="' + b"a"*32 + b'">'
        reply = Mock(status=200)
        reply.read.return_value = b"Saved."
        conn.getresponse.side_effect = [page, reply]
        enroll.submit(self.iface, self.target)
        method, path, body, _ = conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/wifi"))
        self.assertEqual(parse_qs(body), {"ssid": ["Test & Show"], "password": ["a+b=password"],
                                          "channel": ["6"], "token": ["a"*32]})
        conn.close.assert_called_once()
        reply.status = 403
        conn.getresponse.side_effect = [page, reply]
        with self.assertRaises(enroll.SubmissionRejected):
            enroll.submit(self.iface, self.target)

    def test_credential_bytes_match_firmware(self):
        self.assertTrue(enroll.valid_field("Show\u00a0WLAN", 1, 32))
        self.assertTrue(enroll.valid_field("é" * 16, 1, 32))
        for invalid in ("é" * 17, "bad\nname", "bad\x7fname"):
            self.assertFalse(enroll.valid_field(invalid, 1, 32))

    @patch.object(enroll, "submit", side_effect=OSError("Setup page unavailable"))
    @patch.object(enroll, "nm", return_value="original-profile")
    def test_restore_after_setup_failure(self, nm, submit):
        with self.assertRaises(OSError):
            enroll.enroll(self.iface, self.stand, bytes(32), self.target)
        self.assertEqual(nm.call_args_list[-2].args[:2], ("connection", "delete"))
        self.assertEqual(nm.call_args.args, ("connection", "up", "uuid", "original-profile",
                                            "ifname", self.iface))

    @patch.object(enroll.time, "sleep")
    @patch.object(enroll.time, "monotonic", side_effect=[0, 0, 5, 30, 30])
    @patch.object(enroll, "enroll", side_effect=[OSError("association failed"), None])
    @patch.object(enroll, "nm")
    def test_watch_recovers_and_accepts_same_named_target(self, nm, connect, clock, sleep):
        nm.side_effect = [RuntimeError("busy"), self.scan, self.scan, self.scan, self.scan, KeyboardInterrupt]
        target = enroll.TargetNetwork(self.stand.ssid, "testpassword", 6)
        with self.assertRaises(KeyboardInterrupt):
            enroll.watch(self.iface, bytes(32), target)
        self.assertEqual(connect.call_count, 2)
        connect.assert_called_with(self.iface, self.stand, bytes(32), target)

    @patch.object(enroll.time, "sleep")
    @patch.object(enroll, "enroll", side_effect=enroll.SubmissionUnconfirmed("lost reply"))
    @patch.object(enroll, "nm")
    def test_no_automatic_resubmission_after_lost_reply(self, nm, connect, sleep):
        nm.side_effect = [self.scan, self.scan, KeyboardInterrupt]
        with self.assertRaises(KeyboardInterrupt):
            enroll.watch(self.iface, bytes(32), self.target)
        connect.assert_called_once()

    @patch.object(enroll.time, "sleep")
    @patch.object(enroll.time, "monotonic", side_effect=[0, 0, 40, 50, 50])
    @patch.object(enroll, "enroll")
    @patch.object(enroll, "nm")
    def test_returning_hotspot_gets_one_retry(self, nm, connect, clock, sleep):
        nm.side_effect = [self.scan, self.scan, "", self.scan, self.scan, "", self.scan, KeyboardInterrupt]
        with self.assertRaises(KeyboardInterrupt):
            enroll.watch(self.iface, bytes(32), self.target)
        self.assertEqual(connect.call_count, 2)
