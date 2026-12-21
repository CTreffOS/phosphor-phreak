import subprocess
import tempfile
import unittest
from pathlib import Path

from stand_harness import ROOT


class StandABI(unittest.TestCase):
    def test_shell_and_rust_share_state_and_reinitialization_clears_it(self):
        firmware = ROOT / "firmware"
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / "stand"
            subprocess.run(
                ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(firmware / "main"),
                 "-x", "c", "-", "-L", str(firmware), "-lphosphor", f"-Wl,-rpath,{firmware}",
                 "-o", str(program)],
                check=True, text=True, input="""
#include "stand.h"
#include <assert.h>
#include <string.h>

int main(void) {
  Stand stand;
  const uint8_t mac[6] = {1, 2, 3, 4, 5, 6};
  assert(sizeof(stand) == stand_size());
  assert(sizeof(StandWifi) == stand_wifi_size());
  assert(sizeof(StandStorage) == stand_storage_size());
  stand_init(&stand, mac);
  stand_boot_identity(&stand, 4, true, 12, 0);
  stand_network(&stand, STAND_NETWORK_TEST);
  stand_addresses(&stand, true, false, STAND_DNS_DHCP);
  assert(!stand_download_offer(&stand, NULL, NULL, 7, 8192, 1));
  assert(!stand_download_offer(&stand, "boot", NULL, 7, 8192, 1));
  assert(stand_download_offer(&stand, "boot", "boot", 7, 8192, 1));
  assert(stand_download_chunk(&stand, 7, 0, 4096, 2));
  assert(stand.download.active && stand.download.offset == 4096);
  assert(stand.display.number == 12 && stand.connection.ipv4);
  StandPollFields fields;
  stand_poll_fields(&stand, 3, &fields);
  assert(fields.network == STAND_NETWORK_TEST && fields.stand_number == 12);
  StandStorage storage = {0};
  uint8_t bytes[STAND_MAX_TEST + 1] = {0};
  StandReply reply = {.new_connection = true, .boot = "boot", .test_boot = "boot",
                      .test_id = 1, .test_ttl = 100, .test = bytes, .test_size = sizeof(bytes)};
  stand_apply_reply(&stand, &storage, &reply, 4);
  assert(!stand.test_seen);
  reply.test_size = 0;
  stand_apply_reply(&stand, &storage, &reply, 5);
  assert(!stand.test_seen);
  reply.test = NULL;
  stand_apply_reply(&stand, &storage, &reply, 6);
  assert(stand.test_seen == 1);
  assert(stand.download.active && stand.download.offset == 4096);
  stand_hotspot(&stand);
  stand_init(&stand, mac);
  assert(!memcmp(mac, stand.mac, sizeof(mac)));
  assert(!stand.download.active && !stand.download.offset && !stand.test_seen);
  assert(!stand.display.hotspot && stand.display.level == 25 && !stand.display.number);
  assert(!stand.connection.ipv4 && !stand.connection.network);
}
""")
            subprocess.run([program], check=True)
