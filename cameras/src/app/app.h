#pragma once

#include <glib.h>
#include <gst/gst.h>
#include "../config/config.h"

typedef struct {
  GstElement *pipeline;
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
void app_cleanup(AppContext *ctx);
