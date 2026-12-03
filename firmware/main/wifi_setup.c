#include "wifi_setup.h"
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
static uint8_t initial_channel;

static bool valid(const network_settings_t *s) {
  size_t ssid = strnlen(s->ssid, sizeof(s->ssid));
  size_t pass = strnlen(s->password, sizeof(s->password));
  return ssid && ssid <= 32 && pass >= 8 && pass <= 63 &&
         s->channel >= 1 && s->channel <= 11;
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

void wifi_setup_confirm(nvs_handle_t store,const network_settings_t *network) {
  if (testing && nvs_set_blob(store,"wifi_ok",network,sizeof(*network))==ESP_OK &&
      nvs_commit(store)==ESP_OK) testing=false;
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
  char channel[4];
  snprintf(channel,sizeof(channel),"%u",initial_channel);
  httpd_resp_set_type(r,"text/html; charset=utf-8");
  httpd_resp_set_hdr(r,"Cache-Control","no-store");
  httpd_resp_set_hdr(r,"X-Frame-Options","DENY");
  httpd_resp_set_hdr(r,"Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'");
  const char *split=strstr(setup_page,"@CHANNEL@");
  const char *token=strstr(split,"@TOKEN@");
  httpd_resp_send_chunk(r,setup_page,split-setup_page);
  httpd_resp_sendstr_chunk(r,channel);
  split+=strlen("@CHANNEL@");
  httpd_resp_send_chunk(r,split,token-split);
  httpd_resp_sendstr_chunk(r,nonce);
  httpd_resp_sendstr_chunk(r,token+strlen("@TOKEN@"));
  return httpd_resp_send_chunk(r,NULL,0);
}

static esp_err_t submit(httpd_req_t *r) {
  char body[512], csrf[33], channel[3];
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
      !field(body,"channel",channel,sizeof(channel)) ||
      !channel[0] || strspn(channel,"0123456789")!=strlen(channel)) goto invalid;
  value.channel=atoi(channel);
  if (!valid(&value)) goto invalid;
  if (nvs_set_blob(storage,"wifi_trial",&value,sizeof(value))!=ESP_OK ||
      nvs_commit(storage)!=ESP_OK)
    return httpd_resp_send_err(r,HTTPD_500_INTERNAL_SERVER_ERROR,"Could not save settings.");
  httpd_resp_set_type(r,"text/plain; charset=utf-8");
  httpd_resp_sendstr(r,"Trying the network. Reconnect your laptop to that WLAN and open Fleet. If the stand cannot join within 45 seconds, reconnect to its setup hotspot and try again.");
  vTaskDelay(pdMS_TO_TICKS(700));esp_restart();
  return ESP_OK;
invalid:
  return httpd_resp_send_err(r,HTTPD_400_BAD_REQUEST,"Check the SSID, 8–63 byte password and channel (1–11).");
}

void wifi_device_name(const uint8_t mac[6], char name[32]) {
  // Match editor/stand_name.py: hash the lowercase, unseparated station MAC.
  static const char *const colors[] = {"Amber","Blue","Coral","Golden","Jade","Lilac","Ruby","Silver"};
  static const char *const lights[] = {"Beacon","Comet","Ember","Flare","Lantern","Nova","Spark","Star"};
  char id[13];
  uint8_t hash[32];
  snprintf(id,sizeof(id),"%02x%02x%02x%02x%02x%02x",mac[0],mac[1],mac[2],mac[3],mac[4],mac[5]);
  ESP_ERROR_CHECK(mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),
                             (const uint8_t *)id,12,hash));
  snprintf(name,32,"Phosphor-%s-%s-%02X%02X%02X",colors[hash[0]%8],lights[hash[1]%8],
           mac[3],mac[4],mac[5]);
}

void wifi_setup_run(nvs_handle_t store,const network_settings_t *network,
                    const uint8_t mac[6],const uint8_t key[32],const char *name) {
  storage=store;initial_channel=network->channel;
  esp_netif_create_default_wifi_ap();
  wifi_config_t cfg={0};
  snprintf((char*)cfg.ap.ssid,sizeof(cfg.ap.ssid),"%s",name);
  char label[32];
  snprintf(label,sizeof(label),"wifi-setup:%02x%02x%02x%02x%02x%02x",
           mac[0],mac[1],mac[2],mac[3],mac[4],mac[5]);
  uint8_t hash[32];
  ESP_ERROR_CHECK(mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),key,32,
                                  (uint8_t*)label,strlen(label),hash));
  for (int i=0;i<8;i++) sprintf((char*)cfg.ap.password+i*2,"%02x",hash[i]);
  cfg.ap.authmode=WIFI_AUTH_WPA2_PSK;cfg.ap.max_connection=2;cfg.ap.channel=initial_channel;
  ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
  ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP,&cfg));
  ESP_ERROR_CHECK(esp_wifi_start());
  esp_fill_random(hash,16);
  for (int i=0;i<16;i++) sprintf(nonce+i*2,"%02x",hash[i]);
  httpd_config_t config=HTTPD_DEFAULT_CONFIG();config.stack_size=6144;
  httpd_handle_t server;
  ESP_ERROR_CHECK(httpd_start(&server,&config));
  const httpd_uri_t get={.uri="/",.method=HTTP_GET,.handler=page},
                    post={.uri="/wifi",.method=HTTP_POST,.handler=submit};
  ESP_ERROR_CHECK(httpd_register_uri_handler(server,&get));
  ESP_ERROR_CHECK(httpd_register_uri_handler(server,&post));
  ESP_LOGI("setup","Connect to %s and open http://192.168.4.1/",cfg.ap.ssid);
  vTaskDelay(pdMS_TO_TICKS(600000));
  esp_restart();
}
