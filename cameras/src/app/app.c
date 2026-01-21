#include "app.h"
#include "gst/gstelement.h"
#include <gst/gst.h>
#include "../streaming/streaming.h"

// FIXME:
// this is the central processing computer's IP
// this should be retrieved via config somehow
const char *IP_ARCH_PC = "192.168.18.46";
const char *IP_MACBOOK = "192.168.18.239";

// FIXME: this should be different for each pi
const int port = 5000;

AppContext *app_init() {
  GstElement *pipeline = streaming_init(IP_MACBOOK, port);
  GstBus *bus = gst_element_get_bus(pipeline);
  GMainLoop *main_loop = g_main_loop_new(NULL, FALSE);

  AppContext *ctx = g_new0(AppContext, 1);
  ctx->pipeline = pipeline;
  ctx->bus = bus;
  ctx->main_loop = main_loop;

  // TODO: handle error from bus

  return ctx;
}

void app_start(AppContext *ctx) {
  g_print("starting application... \n");

  /* optional: additional app start logic if required */
}

void app_handle_command(AppContext *ctx, AppCommand cmd) {
  if (cmd == APP_CMD_PLAY) {
    gst_element_set_state(ctx->pipeline, GST_STATE_PLAYING);
    return;
  }

  if (cmd == APP_CMD_STOP) {
    gst_element_set_state(ctx->pipeline, GST_STATE_NULL);
    return;
  }

  if (cmd == APP_CMD_QUIT) {
    gst_element_set_state(ctx->pipeline, GST_STATE_NULL);
    g_main_loop_quit(ctx->main_loop);
    return;
  }
}

void app_cleanup(AppContext *ctx) {
  gst_element_set_state(ctx->pipeline, GST_STATE_NULL);
  if (ctx->bus) gst_object_unref(ctx->bus);
  gst_object_unref(ctx->pipeline);
  g_main_loop_unref(ctx->main_loop);
}
