#pragma once

#include "../app/app.h"
#include <glib.h>

typedef struct {
  GIOChannel *stdin_ch;
} KeyboardInput;

KeyboardInput* keyboard_attach(AppContext *ctx);
void keyboard_detach(KeyboardInput *kbd);
