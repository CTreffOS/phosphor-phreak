"""Which network a stand joins: 40C3 when it can see it, otherwise the test
network; the network state it reports in its polls; and the identity record
it reads at boot."""

import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_stand import MAC, MINUTE, SECOND

from stand_harness import Stand, Wifi, identity, usb_wifi

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "firmware"))
from provision import identity_record

KEY = bytes(range(32))

NONE, C3, TEST = Stand.NETWORK_NONE, Stand.NETWORK_40C3, Stand.NETWORK_TEST


class NetworkChoice(unittest.TestCase):
    def test_waits_two_seconds_to_join_then_retries_every_fifteen_seconds(self):
        wifi = Wifi(has_test=True, local=0)
        self.assertFalse(wifi.connect_due(0))
        wifi.scanned(True, SECOND)
        self.assertFalse(wifi.connect_due(3 * SECOND - 1))
        self.assertTrue(wifi.connect_due(3 * SECOND))
        self.assertFalse(wifi.connect_due(18 * SECOND - 1))
        self.assertTrue(wifi.connect_due(18 * SECOND))

    def test_disconnect_restarts_delay_and_scan_defers_attempt(self):
        wifi = Wifi(has_test=True, local=0)
        wifi.scanned(False, 0)
        self.assertTrue(wifi.connect_due(2 * SECOND))
        wifi.dropped(5 * SECOND)
        self.assertFalse(wifi.connect_due(7 * SECOND - 1))
        self.assertFalse(wifi.connect_due(7 * SECOND, scanning=True))
        self.assertTrue(wifi.connect_due(8 * SECOND))
        self.assertFalse(wifi.connect_due(23 * SECOND, associated=True))

    def test_fallback_starts_a_fresh_join_delay(self):
        wifi = Wifi(has_test=True, local=0)
        wifi.scanned(True, 0)
        self.assertEqual(wifi.check(MINUTE), TEST)
        self.assertFalse(wifi.connect_due(MINUTE + 2 * SECOND - 1))
        self.assertTrue(wifi.connect_due(MINUTE + 2 * SECOND))

    def test_joins_40c3_when_it_is_visible(self):
        wifi = Wifi(has_test=True, local=0)
        self.assertTrue(wifi.scan_due(0))
        self.assertEqual(wifi.scanned(sees_40c3=True, local=0), C3)

    def test_joins_the_test_network_when_40c3_is_not_visible(self):
        wifi = Wifi(has_test=True, local=0)
        self.assertEqual(wifi.scanned(sees_40c3=False, local=0), TEST)

    def test_the_test_network_takes_over_after_60_s_on_40c3_without_an_address(self):
        wifi = Wifi(has_test=True, local=0)
        wifi.scanned(sees_40c3=True, local=SECOND)
        self.assertEqual(wifi.check(60 * SECOND), NONE)
        self.assertEqual(wifi.check(61 * SECOND), TEST)
        self.assertEqual(wifi.check(62 * SECOND), NONE)

    def test_stays_on_40c3_once_it_has_an_address(self):
        wifi = Wifi(has_test=True, local=0)
        wifi.scanned(sees_40c3=True, local=0)
        wifi.address(True, 30 * SECOND)
        self.assertEqual(wifi.check(5 * MINUTE), NONE)
        self.assertFalse(wifi.scan_due(5 * MINUTE))

    def test_tries_40c3_again_every_5_minutes_from_the_test_network(self):
        wifi = Wifi(has_test=True, local=0)
        wifi.scanned(sees_40c3=True, local=0)
        wifi.check(60 * SECOND)  # no address: the test network
        wifi.address(True, 65 * SECOND)
        self.assertFalse(wifi.scan_due(60 * SECOND + 5 * MINUTE - 1))
        self.assertTrue(wifi.scan_due(60 * SECOND + 5 * MINUTE))
        self.assertEqual(wifi.scanned(sees_40c3=False, local=6 * MINUTE), NONE)
        self.assertFalse(wifi.scan_due(10 * MINUTE))
        self.assertTrue(wifi.scan_due(11 * MINUTE))
        self.assertEqual(wifi.scanned(sees_40c3=True, local=11 * MINUTE), C3)
        self.assertEqual(wifi.check(12 * MINUTE), TEST)

    def test_a_stand_away_from_the_venue_looks_for_40c3_every_5_minutes(self):
        wifi = Wifi(has_test=True, local=0)
        wifi.scanned(sees_40c3=False, local=0)
        wifi.address(True, 5 * SECOND)
        self.assertFalse(wifi.scan_due(5 * MINUTE - 1))
        self.assertTrue(wifi.scan_due(5 * MINUTE))

    def test_without_a_test_network_keeps_scanning_for_40c3(self):
        wifi = Wifi(has_test=False, local=0)
        self.assertEqual(wifi.scanned(sees_40c3=False, local=0), NONE)
        self.assertFalse(wifi.scan_due(9 * SECOND))
        self.assertTrue(wifi.scan_due(10 * SECOND))

    def test_without_a_test_network_stays_on_40c3_without_an_address(self):
        wifi = Wifi(has_test=False, local=0)
        wifi.scanned(sees_40c3=True, local=0)
        self.assertEqual(wifi.check(10 * MINUTE), NONE)

    def test_40c3_gets_another_60_s_after_losing_its_address(self):
        wifi = Wifi(has_test=True, local=0)
        wifi.scanned(sees_40c3=True, local=0)
        wifi.address(True, 10 * SECOND)
        wifi.address(False, 10 * MINUTE)
        self.assertEqual(wifi.check(11 * MINUTE - 1), NONE)
        self.assertEqual(wifi.check(11 * MINUTE), TEST)


class NetworkState(unittest.TestCase):
    def setUp(self):
        self.stand = Stand(MAC)

    def test_polls_report_the_network_address_families_and_dns_source(self):
        self.stand.network(C3)
        self.stand.addresses(ipv4=False, ipv6_global=True, dns=Stand.DNS_RA)
        f = self.stand.poll_fields(0)
        self.assertEqual((f.network, f.ipv4, f.ipv6_global, f.dns), (C3, False, True, Stand.DNS_RA))

    def test_losing_the_network_clears_its_addresses(self):
        self.stand.network(TEST)
        self.stand.addresses(ipv4=True, ipv6_global=True, dns=Stand.DNS_DHCP)
        self.stand.network(NONE)
        f = self.stand.poll_fields(0)
        self.assertEqual((f.network, f.ipv4, f.ipv6_global, f.dns), (NONE, False, False, Stand.DNS_NONE))


class IdentityRecord(unittest.TestCase):
    def test_each_record_requires_its_full_checksum(self):
        profile = (b"Travel", b"password")
        record = identity_record(7, KEY, profile)
        for size in range(177):
            self.assertEqual(identity(record[:size]), (7, KEY) if size >= 42 else None)
            self.assertEqual(usb_wifi(record[:size]), profile if size >= 176 else None)

    def test_rejects_malformed_wifi_even_with_a_valid_checksum(self):
        record = identity_record(7, KEY, (b"Travel", b"password"))
        for offset, value in ((0, 0), (4, 0), (36, 1), (44, 0), (100, 1)):
            with self.subTest(offset=offset):
                malformed = bytearray(record[:172])
                malformed[64 + offset] = value
                malformed += zlib.crc32(malformed[64:]).to_bytes(4, "little")
                self.assertIsNone(usb_wifi(bytes(malformed)))

    def test_failed_usb_clear_does_not_override_a_later_hotspot_change(self):
        wifi = (b"Travel", b"password")
        record = identity_record(7, KEY, wifi)
        saved = {}

        def boot(image):
            profile = usb_wifi(image, saved)
            if profile:
                saved["wifi"] = profile
            return saved["wifi"]

        self.assertEqual(boot(record), wifi)
        saved["wifi"] = (b"Home", b"new password")
        # Flash still contains the original USB record after a failed clear.
        self.assertEqual(boot(record), (b"Home", b"new password"))
        self.assertEqual(boot(identity_record(7, KEY, wifi)), wifi)

    def test_optional_usb_network_has_its_own_integrity_check(self):
        wifi = ("é".encode() * 16, b"x" * 63)
        record = identity_record(7, KEY, wifi)
        self.assertEqual(identity(record), (7, KEY))
        self.assertEqual(usb_wifi(record), wifi)
        self.assertIsNone(usb_wifi(identity_record(7, KEY)))
        self.assertIsNone(usb_wifi(record[:100]))
        self.assertIsNone(usb_wifi(record[:110] + b"!" + record[111:]))
        self.assertIsNone(usb_wifi(identity_record(7, KEY, (b"Travel", b"short"))))

    def test_reads_the_number_and_key_the_provisioning_script_writes(self):
        self.assertEqual(identity(identity_record(7, KEY)), (7, KEY))

    def test_an_erased_partition_holds_no_identity(self):
        self.assertIsNone(identity(b"\xff" * 0x1000))

    def test_a_record_with_a_wrong_crc_magic_or_version_holds_no_identity(self):
        record = identity_record(7, KEY)
        for at, value in ((10, 0), (0, ord("X")), (4, 2)):
            with self.subTest(at=at):
                broken = bytearray(record)
                broken[at] = value
                self.assertIsNone(identity(bytes(broken)))

    def test_a_short_read_holds_no_identity(self):
        self.assertIsNone(identity(identity_record(7, KEY)[:41]))


if __name__ == "__main__":
    unittest.main()
