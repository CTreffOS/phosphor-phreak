"""Compare the selector model with actual ESP-IDF selector-rewrite functions.

IDF is optional for the ordinary host suite. When present, compile its own
functions with an in-memory flash adapter; no ESP device is accessed.
"""

import ctypes as c
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_ota_selector_recovery import ERASED, Selectors, entry, NEW, PENDING, ABORTED, VALID


def function(source, signature):
    start = source.index(signature)
    brace = source.index("{", start)
    depth = 1
    end = brace + 1
    while depth:
        if source[end] == "{":
            depth += 1
        elif source[end] == "}":
            depth -= 1
        end += 1
    return source[start:end]


class IDFSelectorContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        idf = Path(os.environ.get("IDF_PATH", "/opt/esp/idf"))
        ops_path = idf / "components/app_update/esp_ota_ops.c"
        common_path = idf / "components/bootloader_support/src/bootloader_common_loader.c"
        boot_path = idf / "components/bootloader_support/src/bootloader_utility.c"
        if not ops_path.exists() or not common_path.exists() or not boot_path.exists():
            raise unittest.SkipTest("ESP-IDF source is not installed")
        ops, common, boot = ops_path.read_text(), common_path.read_text(), boot_path.read_text()
        functions = [function(common, name) for name in (
            "uint32_t bootloader_common_ota_select_crc(",
            "bool bootloader_common_ota_select_invalid(",
            "bool bootloader_common_ota_select_valid(",
            "int bootloader_common_select_otadata(",
            "int bootloader_common_get_active_otadata(",
        )] + [function(ops, name) for name in (
            "static esp_err_t rewrite_ota_seq(",
            "static esp_err_t esp_rewrite_ota_data(",
        )] + [function(boot, "static esp_err_t write_otadata(")]
        # This IDF function contains mutually exclusive preprocessor branches
        # with unbalanced braces before preprocessing, so use its next marker.
        start = boot.index("int bootloader_utility_get_selected_boot_partition(")
        functions.append(boot[start:boot.index("\n/* Return true if a partition", start)])
        functions.append(function(boot, "static void set_actual_ota_seq("))
        prelude = r'''
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <inttypes.h>
typedef int esp_err_t;
typedef int esp_partition_subtype_t;
typedef struct { uint32_t ota_seq; uint8_t seq_label[20]; uint32_t ota_state, crc; } esp_ota_select_entry_t;
typedef struct { size_t erase_size; } esp_partition_t;
typedef struct { uint32_t offset, size; } esp_partition_pos_t;
typedef struct { esp_partition_pos_t ota_info, factory; uint32_t app_count; } bootloader_state_t;
enum { ESP_OK = 0, ESP_ERR_INVALID_ARG = -1, ESP_ERR_NOT_FOUND = -2,
       ESP_OTA_IMG_NEW = 0, ESP_OTA_IMG_PENDING_VERIFY = 1, ESP_OTA_IMG_VALID = 2,
       ESP_OTA_IMG_INVALID = 3, ESP_OTA_IMG_ABORTED = 4 };
#define CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE 1
#define FACTORY_INDEX (-1)
#define INVALID_INDEX (-99)
#define FLASH_SECTOR_SIZE 4096
#define SUB_TYPE_ID(i) ((i) & 0x0f)
#define MAX(a,b) ((a) > (b) ? (a) : (b))
#define MIN(a,b) ((a) < (b) ? (a) : (b))
#define ESP_LOGD(...) ((void)0)
#define ESP_LOGI(...) ((void)0)
#define ESP_LOGE(...) ((void)0)
static uint8_t flash[2][32];
static size_t written;
static const esp_partition_t partition = {4096};
static bool ota_has_initial_contents;
uint32_t esp_rom_crc32_le(uint32_t init, const uint8_t *data, size_t n) {
  uint32_t crc = ~init;
  while (n--) {
    crc ^= *data++;
    for (int bit = 0; bit < 8; bit++) crc = (crc >> 1) ^ (0xedb88320U & -(crc & 1));
  }
  return ~crc;
}
static const esp_partition_t *read_otadata(esp_ota_select_entry_t *out) { memcpy(out, flash, sizeof(flash)); return &partition; }
uint8_t esp_ota_get_app_partition_count(void) { return 2; }
static int set_new_state_otadata(void) { return ESP_OTA_IMG_NEW; }
esp_err_t esp_partition_erase_range(const esp_partition_t *p, size_t offset, size_t size) {
  (void)p; (void)size; memset(flash[offset / 4096], 0xff, 32); return ESP_OK;
}
esp_err_t esp_partition_write(const esp_partition_t *p, size_t offset, const void *data, size_t size) {
  (void)p; memcpy(flash[offset / 4096], data, written); return written == size ? ESP_OK : -3;
}
static bool esp_flash_encryption_enabled(void) { return false; }
static esp_err_t bootloader_common_read_otadata(const esp_partition_pos_t *p, esp_ota_select_entry_t *out) {
  (void)p; memcpy(out, flash, sizeof(flash)); return ESP_OK;
}
static esp_err_t bootloader_flash_erase_sector(uint32_t sector) {
  memset(flash[sector - 15], 0xff, 32); return ESP_OK;
}
static esp_err_t bootloader_flash_write(uint32_t offset, const void *data, size_t size, bool encrypted) {
  (void)encrypted; memcpy(flash[(offset - 0xf000) / 4096], data, written); return written == size ? ESP_OK : -3;
}
'''
        wrappers = r'''
void setup(const uint8_t *bytes, size_t prefix) { memcpy(flash, bytes, 64); written = prefix; }
void output(uint8_t *bytes) { memcpy(bytes, flash, 64); }
int select_slot(int slot) { return esp_rewrite_ota_data(0x10 + slot); }
int active(void) { esp_ota_select_entry_t entries[2]; memcpy(entries, flash, 64); return bootloader_common_get_active_otadata(entries); }
int boot_select(void) {
  bootloader_state_t state = {{0xf000, 8192}, {0, 0}, 2};
  int index = bootloader_utility_get_selected_boot_partition(&state);
  if (index >= 0) set_actual_ota_seq(&state, index);
  return index;
}
'''
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        source = Path(cls.temp.name) / "idf_selector.c"
        library = Path(cls.temp.name) / "idf_selector.so"
        source.write_text(prelude + "\n".join(functions) + wrappers)
        subprocess.run(["cc", "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror", str(source), "-o", str(library)], check=True)
        cls.idf = c.CDLL(str(library))
        cls.idf.setup.argtypes = [c.c_char_p, c.c_size_t]
        cls.idf.output.argtypes = [c.c_void_p]
        cls.idf.select_slot.argtypes = [c.c_int]
        cls.idf.active.restype = c.c_int

    def test_model_matches_idf_erase_and_every_write_prefix(self):
        for previous in (0, 1):
            for prefix in range(33):
                for scenario in ("restore", "no_active", "retry"):
                    with self.subTest(previous=previous, prefix=prefix, scenario=scenario):
                        model = Selectors(previous)
                        if scenario == "no_active":
                            model.sectors = [ERASED, ERASED]
                        elif scenario == "retry":
                            model.set_boot(previous)
                        before = b"".join(model.sectors)
                        self.idf.setup(before, prefix)
                        self.assertEqual(self.idf.active(), model.active() if model.active() is not None else -1)
                        result = self.idf.select_slot(previous)
                        model.set_boot(previous, prefix)
                        actual = c.create_string_buffer(64)
                        self.idf.output(actual)
                        self.assertEqual(actual.raw, b"".join(model.sectors))
                        self.assertEqual(result == 0, prefix == 32)

    def test_initial_selector_is_exactly_idf_crc_layout(self):
        expected = entry(1, VALID)
        self.assertEqual(expected[:4], b"\x01\x00\x00\x00")
        self.assertEqual(expected[-4:], bytes.fromhex("9a984347"))

    def test_bootloader_model_matches_idf_selection_and_state_writes(self):
        for previous in (0, 1):
            cases = [
                [ERASED, ERASED],
                [entry(previous + 1, VALID), entry(previous + 2, NEW)],
                [ERASED, entry(previous + 2, PENDING)],
                [ERASED, entry(previous + 2, ABORTED)],
                [entry(previous + 1, PENDING), entry(previous + 2, PENDING)],
            ]
            for sectors in cases:
                with self.subTest(previous=previous, sectors=sectors):
                    model = Selectors(previous)
                    model.sectors = list(sectors)
                    self.idf.setup(b"".join(sectors), 32)
                    actual_slot = self.idf.boot_select()
                    self.assertEqual(actual_slot, model.boot())
                    actual = c.create_string_buffer(64)
                    self.idf.output(actual)
                    self.assertEqual(actual.raw, b"".join(model.sectors))
