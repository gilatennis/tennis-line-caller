#pragma once

#include <glib.h>
#include <gst/gst.h>
#include "../config/config.h"

typedef struct {
  GstElement *pipeline;
  GstElement *source;
  GMainLoop *main_loop;
  GstBus *bus;
  Config *config;
} AppContext;

typedef enum {
  APP_CMD_PLAY,
  APP_CMD_STOP,
  APP_CMD_QUIT
} AppCommand;

AppContext *app_init();
void app_start(AppContext *ctx);
void app_handle_command(AppContext *ctx, AppCommand cmd);
void app_set_gain(AppContext *ctx, float gain);
void app_set_exposure(AppContext *ctx, int exposure_us);
void app_cleanup(AppContext *ctx);
