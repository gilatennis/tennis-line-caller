#include "input.h"
#include <gio/gio.h>
#include <glib.h>
#include <sys/socket.h>


static gboolean on_udp_readable(GSocket *socket, GIOCondition cond, gpointer data) {
  UdpInput *udp = data;

  if (cond & (G_IO_HUP | G_IO_ERR)) {
    g_print("UDP socket error\n");
    return G_SOURCE_CONTINUE;
  }

  gchar buf[128];
  GError *err = NULL;

  gssize len = g_socket_receive(socket,
                                buf,
                                sizeof(buf) -1,
                                NULL,
                                &err);

  if (len < 0) {
    g_printerr("UDP receive error: %s\n", err->message);
    g_error_free(err);
    return G_SOURCE_CONTINUE;
  }

  buf[len] = '\0';

  // trim newline
  buf[strcspn(buf, "\r\n")] = '\0';

  if (strcmp(buf, "play") == 0) {
    app_handle_command(udp->ctx, APP_CMD_PLAY);

  } else if (strcmp(buf, "stop") == 0) {
    app_handle_command(udp->ctx, APP_CMD_STOP);

  } else if (strcmp(buf, "quit") == 0) {
    app_handle_command(udp->ctx, APP_CMD_QUIT);

  } else if (strncmp(buf, "exposure=", 9) == 0) {
    int exposure = (int)strtol(buf + 9, NULL, 10);
    app_set_exposure(udp->ctx, exposure);

  } else if (strncmp(buf, "gain=", 5) == 0) {
    float gain = strtof(buf + 5, NULL);
    app_set_gain(udp->ctx, gain);

  } else if (buf[0] != '\0') {
    g_print("UDP unknown command: '%s'\n", buf);
  }

  return G_SOURCE_CONTINUE;
}


UdpInput *udp_attach(AppContext *ctx, int port) {
  UdpInput *udp = g_new0(UdpInput, 1);
  udp->ctx = ctx;

  GError *err = NULL;
  udp->socket = g_socket_new(G_SOCKET_FAMILY_IPV4,
                             G_SOCKET_TYPE_DATAGRAM,
                             G_SOCKET_PROTOCOL_UDP,
                             &err);

  if (!udp->socket) {
    g_printerr("Failed to create UDP socket: %s\n", err->message);
    g_error_free(err);
    g_free(udp);
    return NULL;
  }

  g_socket_set_option(udp->socket, SOL_SOCKET, SO_RCVBUF, 262144, NULL);

  GInetAddress *addr = g_inet_address_new_any(G_SOCKET_FAMILY_IPV4);
  GSocketAddress *saddr = g_inet_socket_address_new(addr, port);

  if (!g_socket_bind(udp->socket, saddr, TRUE, &err)) {
    g_printerr("UDP bind failed: %s\n", err->message);
    g_error_free(err);
    g_object_unref(saddr);
    g_object_unref(addr);
    g_object_unref(udp->socket);
    g_free(udp);
    return NULL;
  } 

  g_object_unref(saddr);
  g_object_unref(addr);

  udp->source = g_socket_create_source(udp->socket,
                                       G_IO_IN,
                                       NULL);
  g_source_set_callback(udp->source,
                        (GSourceFunc)on_udp_readable,
                        udp,
                        NULL);

  // need to attach source to main loop,
  // which will monitor the socket
  g_source_attach(udp->source, NULL);

  g_print("UDP input listening on port %d\n", port);
  return udp;
}


void udp_detach(UdpInput *udp) {
  if (!udp) return;

  if (udp->source) {
    g_source_destroy(udp->source);
    g_source_unref(udp->source);
  }

  if (udp->socket) {
    g_object_unref(udp->socket);
  }

  g_free(udp);
}
