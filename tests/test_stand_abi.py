import subprocess
import tempfile
import unittest
from pathlib import Path

from stand_harness import ROOT


class StandABI(unittest.TestCase):
    def run_shell(self, source):
        firmware = ROOT / "firmware"
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / "stand"
            subprocess.run(
                ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(firmware / "main"),
                 "-x", "c", "-", "-L", str(firmware), "-lphosphor", f"-Wl,-rpath,{firmware}",
                 "-o", str(program)],
                check=True, text=True, input=source)
            subprocess.run([program], check=True)

    def test_wifi_task_retries_scans_and_clears_the_old_address_when_switching(self):
        self.run_shell("""
#include "stand.h"
#include <assert.h>

static int scans;
static bool scan(void) { return ++scans > 1; }

int main(void) {
  StandWifi wifi;
  stand_wifi_init(&wifi, true, 0);
  StandWifiEvents events = {0};
  StandWifiAction action = stand_wifi_step(&wifi, events, scan, 0);
  assert(scans == 1 && !wifi.scanning && !action.join && !action.connect);
  stand_wifi_step(&wifi, events, scan, 250000);
  stand_wifi_step(&wifi, events, scan, 500000);
  assert(scans == 2 && wifi.scanning);
  events.scan_done = true;
  action = stand_wifi_step(&wifi, events, scan, 1000000);
  assert(action.join == STAND_NETWORK_TEST && !action.online && !action.connect);
  events.scan_done = false;
  events.dropped = true;
  action = stand_wifi_step(&wifi, events, scan, 3000000);
  assert(!action.connect);
  events.dropped = false;
  assert(stand_wifi_step(&wifi, events, scan, 5000000).connect);
  events.associated = events.addressed = true;
  action = stand_wifi_step(&wifi, events, scan, 301000000);
  assert(scans == 3 && action.online == STAND_NETWORK_TEST && !action.connect);
  events.scan_done = events.sees_venue = true;
  action = stand_wifi_step(&wifi, events, scan, 302000000);
  assert(action.join == STAND_NETWORK_40C3 && !action.online && !action.connect);
  events = (StandWifiEvents){0};
  action = stand_wifi_step(&wifi, events, scan, 362000000);
  assert(action.join == STAND_NETWORK_TEST && !action.connect);
}
""")

    def test_refused_venue_settings_prevent_join_even_with_a_scan_result(self):
        self.run_shell("""
#include "stand.h"
#include <assert.h>

int main(void) {
  StandWifi wifi;
  stand_wifi_init(&wifi, true, 0);
  StandWifiEvents events = {0};
  assert(stand_wifi_step(&wifi, events, NULL, 0).join == STAND_NETWORK_TEST);
  events.scan_done = events.sees_venue = true;
  assert(!stand_wifi_step(&wifi, events, NULL, 1000000).join);
}
""")

    def test_reply_distinguishes_invalid_payloads_from_cancellation(self):
        self.run_shell("""
#include "stand.h"
#include <assert.h>
#include <string.h>

static bool numbered, valid_hash, present, valid_image;
static StandJsonField field(const void *root, const char *name) {
  if (!strcmp(name, "stand_number"))
    return (StandJsonField){.number = -1, .null_value = numbered, .present = numbered};
  if (!strcmp(name, "pp01"))
    return (StandJsonField){.present = present, .text = present ? "data" : NULL};
  return (StandJsonField){.object = root, .number = 7, .numeric = true, .text = "value"};
}
static bool decode(const char *text, uint8_t *out, size_t capacity, size_t *size) {
  assert(capacity >= 1 && !strcmp(text, "data"));
  out[0] = 42;
  *size = valid_image ? 1 : capacity + 1;
  return valid_image;
}
static bool matches(const uint8_t *bytes, size_t size, const char *expected) {
  assert(size == 1 && bytes[0] == 42 && !strcmp(expected, "value"));
  return valid_hash;
}
static bool save(uint8_t level) { return level == 7; }

int main(void) {
  StandReplyOps ops = {field, decode, matches, save};
  StandReply reply = {0};
  StandStorage storage = {0};
  StandPayloads out = {0};
  int root = 0;
  assert(!stand_decode_reply(&root, &ops, &storage, &reply, &out));
  numbered = valid_hash = present = valid_image = true;
  assert(stand_decode_reply(&root, &ops, &storage, &reply, &out));
  assert(reply.number == 0 && reply.start == 7 && storage.level == 7);
  assert(out.release_size == 1 && out.test_size == 1 && reply.test_ttl == 7);
  valid_hash = false;
  assert(stand_decode_reply(&root, &ops, &storage, &reply, &out));
  assert(!out.release_size && out.test_size == 1);
  valid_image = false;
  assert(stand_decode_reply(&root, &ops, &storage, &reply, &out));
  assert(!out.release_size && !out.test_size && !out.test_boot && !reply.test_id);
  present = false;
  assert(stand_decode_reply(&root, &ops, &storage, &reply, &out));
  assert(out.test_boot && reply.test_id == 7 && !out.test_size);
}
""")

    def test_download_rechecks_the_offer_after_http_and_verification(self):
        self.run_shell("""
#include "stand.h"
#include <assert.h>

static int opens, aborts, writes;
static int64_t local;
static bool open_slot(void) { ++opens; return true; }
static void abort_slot(void) { ++aborts; }
static int64_t now(void) { return local; }
static bool write_slot(const uint8_t *bytes, uint32_t length) {
  assert(bytes && length == 4096);
  ++writes;
  return true;
}

int main(void) {
  StandSlotOps ops = {open_slot, abort_slot, write_slot, now};
  StandTransfer t = {0};
  StandDownloadStatus s = {0};
  StandDownload d = {0};
  uint8_t bytes[4096] = {0};
  StandResponse r = {.bytes = bytes, .capacity = 4096, .len = 4096, .first = 1};
  assert(pp_download_offer(&d, "b", "b", 1, 8192, 0));
  assert(stand_next_range(&d, &t, &s, 1, true, 4096, &ops));
  assert(!stand_write_range(&d, &t, &s, true, &r, 503, &ops));
  assert(t.retry_ms == 2000 && !writes && !d.offset);
  assert(stand_next_range(&d, &t, &s, 1, true, 4096, &ops));
  assert(t.counter == 2 && opens == 1);
  assert(pp_download_offer(&d, "b", "b", 2, 8192, 0));
  assert(!stand_write_range(&d, &t, &s, false, &r, 200, &ops));
  assert(!stand_next_range(&d, &t, &s, 1, false, 4096, &ops));
  assert(!writes && !s.error && d.active);
  for (int i = 0; i < 2; ++i) {
    assert(stand_next_range(&d, &t, &s, 2, true, 4096, &ops));
    assert(t.counter == (uint32_t)i + 1 && t.offset == d.offset);
    assert(stand_write_range(&d, &t, &s, true, &r, 200, &ops) == (i == 1));
  }
  assert(writes == 2 && opens == 2 && aborts == 1);
  assert(pp_download_offer(&d, "b", "b", 3, 8192, 0));
  stand_finish_range(&d, &t, &s, true);
  assert(!s.verified && !t.held && d.active);
  assert(stand_next_range(&d, &t, &s, 3, true, 4096, &ops));
  local = 300000000;
  assert(!stand_write_range(&d, &t, &s, true, &r, 200, &ops));
  assert(!d.active && s.error && writes == 2);
  assert(!stand_next_range(&d, &t, &s, 3, false, 4096, &ops));
  assert(aborts == 2);
}
""")

    def test_boot_distinguishes_missing_markers_from_storage_faults(self):
        self.run_shell("""
#include "stand.h"
#include <assert.h>
#include <string.h>

static bool keyed, clean;
static int result, reads, imports, checks;
static bool identity(void *ctx, uint16_t *number) {
  assert(!ctx);
  *number = 4;
  return keyed;
}
static int read_blob(const char *name, uint8_t *out, size_t size) {
  ++reads;
  assert(!strcmp(name, size == 7 ? "wifi_usb" : "usb_done"));
  memset(out, 0, size);
  return result;
}
static bool import_wifi(void *ctx, uint8_t *tag) {
  assert(!ctx && !*tag);
  ++imports;
  return false;
}
static uint16_t number(void) { return 12; }
static int64_t now(void) { return 10; }
static bool initial(void) { return true; }
static bool absent(void) { ++checks; return clean; }
static bool bootstrap(const uint8_t *marker, bool valid, bool ota0, bool matches, bool ok) {
  assert(*marker == 'P' && valid && ota0);
  return !matches || ok;
}
int main(void) {
  Stand s;
  stand_init(&s, (uint8_t[6]){0});
  StandStartup ops = {NULL, identity, read_blob, import_wifi, number, now};
  const char *error = NULL;
  assert(!stand_startup(&s, 50, &ops, &error) && !reads);
  keyed = true;
  result = 3;
  assert(stand_startup(&s, 50, &ops, &error) && error && !imports);
  result = STAND_BLOB_MISSING;
  assert(stand_startup(&s, 50, &ops, &error) && error && imports == 1);
  StandUsbBoot boot = {true, false, true, true, read_blob, initial, absent, bootstrap};
  uint8_t marker[USB_TRIAL_MARKER_SIZE] = {0};
  assert(stand_boot_usb(marker, &boot) && reads == 2);
  marker[0] = 'P';
  assert(stand_boot_usb(marker, &boot) && !checks);
  result = STAND_BLOB_ERROR;
  assert(!stand_boot_usb(marker, &boot) && !checks);
  result = USB_TRIAL_RECEIPT_SIZE;
  assert(!stand_boot_usb(marker, &boot) && checks == 1);
  clean = true;
  assert(stand_boot_usb(marker, &boot) && checks == 2);
}
""")

    def test_frame_output_waits_for_the_driver_before_reusing_pixels(self):
        self.run_shell("""
#include "stand.h"
#include <assert.h>

static int frames, cleared, armed, stopped, sent, waits;
static bool complete, timer_ready, notified, accepted;
static int64_t local;
static int64_t prepare(void) { ++frames; return 1000; }
static int64_t now(void) { assert(cleared == frames); return local; }
static bool notification(uint32_t ms) {
  if (!ms) ++cleared;
  else assert(ms == 100 && timer_ready);
  return notified;
}
static bool arm(uint64_t us) {
  assert(us == 1000);
  ++armed;
  return timer_ready;
}
static void stop(void) { ++stopped; }
static bool transmit(void) { ++sent; return accepted; }
static bool done(void) { ++waits; return complete; }

int main(void) {
  StandFrameOutput output = {prepare, now, notification, arm, stop, transmit, done};
  bool pending = false;
  accepted = timer_ready = true;
  stand_output_frame(&output, &pending);
  assert(pending && frames == 1 && stopped == 1 && sent == 1);
  stand_output_frame(&output, &pending);
  assert(pending && waits == 1 && frames == 1 && sent == 1);
  complete = notified = true;
  stand_output_frame(&output, &pending);
  assert(waits == 2 && frames == 2 && sent == 2 && stopped == 1);
  accepted = timer_ready = false;
  stand_output_frame(&output, &pending);
  assert(!pending && armed == 3 && waits == 3 && stopped == 1);
  local = 1100;
  stand_output_frame(&output, &pending);
  assert(waits == 3 && armed == 3 && sent == 4 && cleared == 4);
}
""")

    def test_poll_writes_only_within_the_callers_buffer(self):
        self.run_shell("""
#include "stand.h"
#include <assert.h>
#include <string.h>

int main(void) {
  Stand s;
  stand_init(&s, (uint8_t[6]){0});
  StandPollStatus status = {.firmware = "v1", .boot_id = "boot"};
  char body[1024];
  assert(!stand_poll_body(&s, 1, &status, NULL, sizeof(body)));
  assert(!stand_poll_body(&s, 1, &status, body, SIZE_MAX));
  size_t len = stand_poll_body(&s, 1, &status, body, sizeof(body));
  assert(len > 0 && len + 1 < sizeof(body) && strlen(body) == len);
  memset(body, '!', sizeof(body));
  assert(!stand_poll_body(&s, 1, &status, body, len));
  assert(body[len] == '!');
  assert(stand_poll_body(&s, 1, &status, body, len + 1) == len);
  assert(!body[len] && body[len + 1] == '!');
  StandUpdateStatus update = {0};
  assert(!stand_poll_update(body, len + 1, SIZE_MAX, &update, NULL, NULL));
  assert(!body[len] && body[len + 1] == '!');
}
""")

    def test_shell_and_rust_share_state_and_reinitialization_clears_it(self):
        self.run_shell("""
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
