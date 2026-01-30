#include "glib.h"
#include "glibconfig.h"
#include <libconfig.h>
#include <stdio.h>
#include <stdlib.h>
#include <cjson/cJSON.h>
#include "config.h"

const char *CAMERA_CONF_FILEPATH = "camera.conf";
const char *SYSTEM_CONF_JSON_FILEPATH = "system_config.json";

int load_camera_config(Config *config) {
  config_t cfg;
  config_init(&cfg);

  if (config_read_file(&cfg, CAMERA_CONF_FILEPATH) != CONFIG_TRUE) {
    g_printerr("Could not read camera.conf file \n");
    config_destroy(&cfg);
    return FALSE;
  }

  if (config_lookup_int(&cfg, "CAMERA_ID", &config->camera_id) != CONFIG_TRUE) {
    g_printerr("CAMERA_ID not found in conf file \n");
    config_destroy(&cfg);
    return FALSE;
  }

  return TRUE;
}

// TODO: how to handle error?
char *read_file(const char *filename) {
  FILE *f = fopen(filename, "rb");
  if (f == NULL) {
    g_printerr("failed to open file %s \n", filename);
    return NULL;
  }

  fseek(f, 0, SEEK_END);
  long len = ftell(f);
  rewind(f);

  char *data = malloc(len + 1);
  fread(data, 1, len, f);
  data[len] = 0;
  fclose(f);

  return data;
}


// TODO: how to handle error?
int load_system_config(Config *config) {
  char *json_text = read_file(SYSTEM_CONF_JSON_FILEPATH);
  if (json_text == NULL) {
    g_printerr("read_file error \n");
    return FALSE;
  }
  cJSON *json = cJSON_Parse(json_text);

  cJSON *central_node = cJSON_GetObjectItem(json, "central_node");
  cJSON *central_node_ip = cJSON_GetObjectItem(central_node, "ip");

  config->central_node_ip = central_node_ip->valuestring;

  cJSON *cams = cJSON_GetObjectItem(json, "cameras");
  int n = cJSON_GetArraySize(cams);

  for (int i = 0; i < n; i++) {
    cJSON *cam = cJSON_GetArrayItem(cams, i);
    cJSON *cam_id = cJSON_GetObjectItem(cam, "id");
    cJSON *cam_pos = cJSON_GetObjectItem(cam, "position");
    cJSON *cam_stream_port = cJSON_GetObjectItem(cam, "stream_port");
    cJSON *cam_control_port = cJSON_GetObjectItem(cam, "control_port");

    if (config->camera_id == cam_id->valueint) {
      config->camera_position = cam_pos->valuestring;
      config->camera_stream_port = cam_stream_port->valueint;
      config->camera_control_port = cam_control_port->valueint;
      break;
    }
  }

  return TRUE;
}


int load_config(Config *config) {
  int success = load_camera_config(config);

  if (!success) {
    g_printerr("Failed to load camera config \n");
    return FALSE;
  }

  success = load_system_config(config);
  if (!success) {
    g_printerr("Could not load system config \n");
    return FALSE;
  }

  return TRUE;
}


void cleanup_config(Config *config) {
  if (!config) return;

  g_clear_pointer(&config->camera_position, g_free);
  g_clear_pointer(&config->central_node_ip, g_free);

  g_free(config);
}
