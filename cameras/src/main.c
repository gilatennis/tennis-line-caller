#include "glib.h"
#include <bits/time.h>
#include <gst/app/gstappsink.h>
#include <gst/gst.h>
#include <stdint.h>
#include <stdio.h>


static GstFlowReturn on_new_sample(GstAppSink *sink, gpointer user_data) {
  GstSample *sample = gst_app_sink_pull_sample(sink);
  if (!sample)
    return GST_FLOW_ERROR;

  GstBuffer *buffer = gst_sample_get_buffer(sample);
  if (!buffer) {
    gst_sample_unref(sample);
    return GST_FLOW_OK;
  }

  GstClockTime pts = GST_BUFFER_PTS(buffer);

  GstClock *clock = gst_element_get_clock(GST_ELEMENT(sink));
  GstClockTime now = gst_clock_get_time(clock);
  GstClockTime base = gst_element_get_base_time(GST_ELEMENT(sink));

  GstClockTime running_time = now - base;

  if (GST_CLOCK_TIME_IS_VALID(pts)) {
    int64_t latency_ns = running_time - pts;
    printf("Latency: %.2f ms\n", latency_ns / 1e6);
  }

  gst_sample_unref(sample);
  return GST_FLOW_OK;
}

int main(int argc, char *argv[]) {
  printf("Initializing GStreamer\n");
  gst_init(&argc, &argv);

  printf("Creating pipeline\n");
  GstElement *pipeline = gst_parse_launch(
    // Webcam
    // "v4l2src device=/dev/video0 ! "
    // "video/x-raw,format=YUY2,width=640,height=480,framerate=30/1 ! "

    // Raspberry Pi Camera module ov9281
    "libcamerasrc awb-enable=false ! "
    "video/x-raw,format=NV12,width=1280,height=720,framerate=60/1 ! "

    "tee name=t "

    "t. ! queue leaky=downstream max-size-buffers=1 ! "
    "appsink name=sink emit-signals=true sync=false max-buffers=1 drop=true "

    "t. ! queue ! videoconvert ! "
    "x264enc tune=zerolatency speed-preset=ultrafast "
    "key-int-max=30 bframes=0 bitrate=2000 ! "
    "rtph264pay config-interval=1 pt=96 ! "
    "udpsink host=192.168.18.238 port=5000 sync=false",
    NULL
  );

  printf("Getting appsink\n");
  GstElement *sink = gst_bin_get_by_name(GST_BIN(pipeline), "sink");

  printf("Connecting appsink signal\n");
  g_signal_connect(sink, "new-sample", G_CALLBACK(on_new_sample), NULL);

  printf("Setting pipeline to PLAYING\n");
  GstStateChangeReturn ret = gst_element_set_state(pipeline, GST_STATE_PLAYING);

  printf("State change return: %d\n", ret);

  printf("Starting main loop\n");
  GMainLoop *loop = g_main_loop_new(NULL, FALSE);
  g_main_loop_run(loop);

  gst_element_set_state(pipeline, GST_STATE_NULL);
  gst_object_unref(pipeline);
  g_main_loop_unref(loop);

  return 0;
}
