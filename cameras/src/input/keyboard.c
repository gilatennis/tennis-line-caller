#include "input.h"
#include <glib.h>
#include <stdio.h>
#include "../app/app.h"


static gboolean on_stdin_ready(GIOChannel *source, GIOCondition cond, gpointer data) {
  AppContext *ctx = (AppContext *)data;

  if (cond & (G_IO_HUP | G_IO_ERR | G_IO_NVAL)) {
    g_print("stdin closed/error; keyboard input disabled\n");
    return G_SOURCE_REMOVE;
  }

  gchar *line = NULL;
  gsize len = 0;
  GError *err = NULL;

  GIOStatus status = g_io_channel_read_line(source, &line, &len, NULL, &err);
  if (status == G_IO_STATUS_ERROR) {
    g_printerr("stdin read error: %s\n", err ? err->message : "unknown");
    if (err) g_error_free(err);
    g_free(line);
    return G_SOURCE_CONTINUE;
  }

  if (status == G_IO_STATUS_EOF) {
    g_print("stdin EOF; keyboard input disabled\n");
    g_free(line);
    return G_SOURCE_REMOVE;
  }

  if (!line) {
    return G_SOURCE_CONTINUE;
  }

  // trim newline
  line[strcspn(line, "\r\n")] = '\0';

  if (strcmp(line, "play") == 0) {
    app_handle_command(ctx, APP_CMD_PLAY);

  } else if (strcmp(line, "stop") == 0) {
    app_handle_command(ctx, APP_CMD_STOP);

  } else if (strcmp(line, "quit") == 0) {
    app_handle_command(ctx, APP_CMD_QUIT);

  } else if (strncmp(line, "exposure=", 9) == 0) {
    int exposure = (int)strtol(line + 9, NULL, 10);
    app_set_exposure(ctx, exposure);

  } else if (strncmp(line, "gain=", 5) == 0) {
    float gain = strtof(line + 5, NULL);
    app_set_gain(ctx, gain);

  } else if (line[0] != '\0') {
    g_print("unknown command: '%s' ", line);
  }

  g_free(line);
  return G_SOURCE_CONTINUE;
}


KeyboardInput* keyboard_attach(AppContext *ctx) {
  KeyboardInput *kbd = g_new0(KeyboardInput, 1);
  kbd->stdin_ch = g_io_channel_unix_new(fileno(stdin));
  g_io_add_watch(kbd->stdin_ch, G_IO_IN | G_IO_HUP | G_IO_ERR | G_IO_NVAL,
                 on_stdin_ready, ctx);

  g_print("Idle. Type: play | stop | quit\n");
  return kbd;
}

void keyboard_detach(KeyboardInput *kbd) {
  if (!kbd) return;
  if (kbd->stdin_ch) {
    g_io_channel_unref(kbd->stdin_ch);
  }
  g_free(kbd);
}
