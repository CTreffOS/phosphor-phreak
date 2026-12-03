#pragma once
#include "esp_http_server.h"
#include "nvs.h"

typedef struct {
  char ssid[33];
  char password[64];
  uint8_t channel;
} network_settings_t;

/* A pending profile is consumed once. The last confirmed profile survives a
 * failed trial or power loss. All profile writes run before restart or at boot. */
void wifi_setup_load(nvs_handle_t store, network_settings_t *network);
void wifi_setup_confirm(nvs_handle_t store, const network_settings_t *network);
bool wifi_setup_testing(void);
void wifi_setup_request(nvs_handle_t store);
bool wifi_setup_requested(nvs_handle_t store);
void wifi_setup_run(nvs_handle_t store, const network_settings_t *network,
                    const uint8_t mac[6], const uint8_t key[32], const char *name);
void wifi_device_name(const uint8_t mac[6], char name[32]);
