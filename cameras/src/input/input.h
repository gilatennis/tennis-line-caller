#pragma once

#include "../app/app.h"
#include <glib.h>
#include <gio/gio.h>

typedef struct {
  GIOChannel *stdin_ch;
} KeyboardInput;

KeyboardInput* keyboard_attach(AppContext *ctx);
void keyboard_detach(KeyboardInput *kbd);

typedef struct {
  GSocket *socket;
  GSource *source;
  AppContext *ctx;
} UdpInput;

UdpInput *udp_attach(AppContext *ctx, int port);
void udp_detach(UdpInput *udp);
