#include "app/app.h"
#include "input/input.h"


int main(int argc, char *argv[]) {
  gst_init(&argc, &argv);

  AppContext *ctx = app_init();
  app_start(ctx);

  // Listen to keyboard input
  KeyboardInput *kbd = keyboard_attach(ctx);
  UdpInput *udp = udp_attach(ctx, 6000);

  // This is blocking
  g_main_loop_run(ctx->main_loop);

  /* Cleanup */
  keyboard_detach(kbd);
  udp_detach(udp);
  app_cleanup(ctx);

  return 0;
}

