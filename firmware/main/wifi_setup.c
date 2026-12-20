/* The BOOT hotspot: a setup page that stores one test network, run by the
 * venue's access-point rules. */
#include "wifi_setup.h"
#include "stand.h"
#include "stand_words.h"
#include "esp_check.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_system.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "mbedtls/md.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static bool testing;
static nvs_handle_t storage;
static char nonce[33];

/* The channel isn't checked: the stand scans every channel for the network. */
static bool valid(const network_settings_t *s) {
  size_t ssid = strnlen(s->ssid, sizeof(s->ssid));
  size_t pass = strnlen(s->password, sizeof(s->password));
  return ssid && ssid <= 32 && pass >= 8 && pass <= 63;
}

static bool load(nvs_handle_t store, const char *name, network_settings_t *out) {
  network_settings_t value;
  size_t size = sizeof(value);
  if (nvs_get_blob(store,name,&value,&size) != ESP_OK ||
      size != sizeof(value) || !valid(&value)) return false;
  *out=value;
  return true;
}

void wifi_setup_load(nvs_handle_t store, network_settings_t *network) {
  load(store,"wifi_ok",network);
  testing=load(store,"wifi_trial",network);
  if (testing) {
    ESP_ERROR_CHECK(nvs_erase_key(store,"wifi_trial"));
    ESP_ERROR_CHECK(nvs_commit(store));
  }
}

bool wifi_setup_testing(void) { return testing; }

bool wifi_setup_save(nvs_handle_t store, const network_settings_t *network) {
  if (nvs_set_blob(store,"wifi_ok",network,sizeof(*network)) != ESP_OK ||
      nvs_commit(store) != ESP_OK) return false;
  testing = false;
  return true;
}

void wifi_setup_confirm(nvs_handle_t store,const network_settings_t *network) {
  if (testing) wifi_setup_save(store, network);
}

void wifi_setup_request(nvs_handle_t store) {
  if (nvs_set_u8(store,"wifi_setup",1)==ESP_OK && nvs_commit(store)==ESP_OK)
    esp_restart();
}

bool wifi_setup_requested(nvs_handle_t store) {
  uint8_t flag=0;
  if (nvs_get_u8(store,"wifi_setup",&flag)!=ESP_OK || !flag) return false;
  ESP_ERROR_CHECK(nvs_erase_key(store,"wifi_setup"));
  ESP_ERROR_CHECK(nvs_commit(store));
  return true;
}

static int digit(char c) {
  if (c>='0' && c<='9') return c-'0';
  if (c>='a' && c<='f') return c-'a'+10;
  if (c>='A' && c<='F') return c-'A'+10;
  return -1;
}

static bool field(const char *body,const char *name,char *out,size_t cap) {
  char encoded[256];
  if (httpd_query_key_value(body,name,encoded,sizeof(encoded))!=ESP_OK) return false;
  size_t n=0;
  for (const char *p=encoded;*p;p++) {
    unsigned char c=*p;
    if (c=='+') c=' ';
    else if (c=='%') {
      if (!p[1] || !p[2] || digit(p[1])<0 || digit(p[2])<0) return false;
      c=digit(p[1])*16+digit(p[2]); p+=2;
    }
    if (c<32 || c==127 || n+1>=cap) return false;
    out[n++]=c;
  }
  out[n]=0;
  return true;
}

static esp_err_t page(httpd_req_t *r) {
  extern const char setup_page[] asm("_binary_setup_html_start");
  httpd_resp_set_type(r,"text/html; charset=utf-8");
  httpd_resp_set_hdr(r,"Cache-Control","no-store");
  httpd_resp_set_hdr(r,"X-Frame-Options","DENY");
  httpd_resp_set_hdr(r,"Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'");
  const char *token=strstr(setup_page,"@TOKEN@");
  httpd_resp_send_chunk(r,setup_page,token-setup_page);
  httpd_resp_sendstr_chunk(r,nonce);
  httpd_resp_sendstr_chunk(r,token+strlen("@TOKEN@"));
  return httpd_resp_send_chunk(r,NULL,0);
}

static esp_err_t submit(httpd_req_t *r) {
  char body[512], csrf[33];
  network_settings_t value={0};
  if (r->content_len>=sizeof(body)) goto invalid;
  size_t used=0;
  while (used<r->content_len) {
    int n=httpd_req_recv(r,body+used,r->content_len-used);
    if (n<=0) return ESP_FAIL;
    used+=n;
  }
  body[used]=0;
  if (!field(body,"token",csrf,sizeof(csrf)) || strcmp(csrf,nonce))
    return httpd_resp_send_err(r,HTTPD_403_FORBIDDEN,"Reload the setup page.");
  if (!field(body,"ssid",value.ssid,sizeof(value.ssid)) ||
      !field(body,"password",value.password,sizeof(value.password)) ||
      !valid(&value)) goto invalid;
  if (nvs_set_blob(storage,"wifi_trial",&value,sizeof(value))!=ESP_OK ||
      nvs_commit(storage)!=ESP_OK)
    return httpd_resp_send_err(r,HTTPD_500_INTERNAL_SERVER_ERROR,"Could not save settings.");
  httpd_resp_set_type(r,"text/plain; charset=utf-8");
  httpd_resp_sendstr(r,"Saved. The stand restarts and joins this test network when it can't see 40C3. Check the Stands tab in the Manager. If it doesn't show up, open the hotspot again with BOOT and check the settings.");
  vTaskDelay(pdMS_TO_TICKS(700));esp_restart();
  return ESP_OK;
invalid:
  return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"Check the network name (1–32 bytes) and the 8–63 byte password.");
}

void wifi_device_name(const uint8_t mac[6], char name[32]) {
  // Match manager/stand_name.py: hash the lowercase, unseparated station MAC.
  char id[13];
  uint8_t hash[32];
  snprintf(id,sizeof(id),"%02x%02x%02x%02x%02x%02x",mac[0],mac[1],mac[2],mac[3],mac[4],mac[5]);
  ESP_ERROR_CHECK(mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),
                             (const uint8_t *)id,12,hash));
  snprintf(name,32,"Phosphor-%s-%s-%02X%02X%02X",
           colors[hash[0] % (sizeof(colors)/sizeof(colors[0]))],
           lights[hash[1] % (sizeof(lights)/sizeof(lights[0]))],
           mac[3],mac[4],mac[5]);
}

/* The channel the fewest access points around overlap, of 1, 5 and 9. */
static uint8_t quiet_channel(void) {
  static wifi_ap_record_t heard[32];
  static uint8_t channels[32];
  uint16_t n=sizeof(heard)/sizeof(heard[0]);
  ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
  ESP_ERROR_CHECK(esp_wifi_start());
  if (esp_wifi_scan_start(NULL,true)!=ESP_OK ||
      esp_wifi_scan_get_ap_records(&n,heard)!=ESP_OK) n=0;
  esp_wifi_clear_ap_list();
  ESP_ERROR_CHECK(esp_wifi_stop());
  for (uint16_t i=0;i<n;i++) channels[i]=heard[i].primary;
  return stand_hotspot_channel(channels,n);
}

/* The venue's rules for an access point: channel 1, 5 or 9 at 20 MHz, no
 * 802.11b, at least 12 Mbit/s, a beacon every 100 ms or less often, about
 * 6 dBm, and an SSID that doesn't start with "40C3" (the device name starts
 * with "Phosphor-"). */
void wifi_setup_run(nvs_handle_t store,const uint8_t key[32],const char *name) {
  storage=store;
  uint8_t channel=quiet_channel();
  esp_netif_create_default_wifi_ap();
  wifi_config_t cfg={0};
  size_t ssid=strnlen(name,sizeof(cfg.ap.ssid));
  memcpy(cfg.ap.ssid,name,ssid);
  cfg.ap.ssid_len=ssid;
  /* The password: HMAC-SHA256(stand key, "hotspot"), first 8 bytes in hex.
   * The Manager shows it for each stand (manager/stands.py, whose test pins
   * the value for a known key). */
  uint8_t hash[32];
  ESP_ERROR_CHECK(mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),key,32,
                                  (const uint8_t*)"hotspot",7,hash));
  for (int i=0;i<8;i++) sprintf((char*)cfg.ap.password+i*2,"%02x",hash[i]);
  cfg.ap.authmode=WIFI_AUTH_WPA2_PSK;cfg.ap.pairwise_cipher=WIFI_CIPHER_TYPE_CCMP;
  cfg.ap.max_connection=2;cfg.ap.channel=channel;cfg.ap.beacon_interval=100;
  ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
  /* 11g/n without b isn't a protocol set ESP-IDF lists; the 11b rates go below. */
  ESP_ERROR_CHECK(esp_wifi_set_protocol(WIFI_IF_AP,WIFI_PROTOCOL_11B|WIFI_PROTOCOL_11G|WIFI_PROTOCOL_11N));
  ESP_ERROR_CHECK(esp_wifi_set_bandwidth(WIFI_IF_AP,WIFI_BW_HT20));
  /* No 802.11b rates, and frames sent at 12 Mbit/s rather than below. */
  ESP_ERROR_CHECK(esp_wifi_config_11b_rate(WIFI_IF_AP,true));
  ESP_ERROR_CHECK(esp_wifi_config_80211_tx_rate(WIFI_IF_AP,WIFI_PHY_RATE_12M));
  ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP,&cfg));
  ESP_ERROR_CHECK(esp_wifi_start());
  /* In 0.25 dBm steps: 6 dBm. */
  ESP_ERROR_CHECK(esp_wifi_set_max_tx_power(24));
  esp_fill_random(hash,16);
  for (int i=0;i<16;i++) sprintf(nonce+i*2,"%02x",hash[i]);
  httpd_config_t config=HTTPD_DEFAULT_CONFIG();config.stack_size=6144;
  httpd_handle_t server;
  ESP_ERROR_CHECK(httpd_start(&server,&config));
  const httpd_uri_t get={.uri="/",.method=HTTP_GET,.handler=page},
                    post={.uri="/wifi",.method=HTTP_POST,.handler=submit};
  ESP_ERROR_CHECK(httpd_register_uri_handler(server,&get));
  ESP_ERROR_CHECK(httpd_register_uri_handler(server,&post));
  ESP_LOGI("setup","Connect to %s on channel %u and open http://192.168.4.1/",name,channel);
  vTaskDelay(pdMS_TO_TICKS(600000));
  esp_restart();
}
