#include "glib.h"
#include <bits/time.h>
#include <gst/app/gstappsink.h>
#include <gst/gst.h>
#include <stdint.h>
#include <stdio.h>

// TODO: rename the function to something more descriptive
// how to use:
//   printf("Getting appsink\n");
//   GstElement *sink = gst_bin_get_by_name(GST_BIN(pipeline), "sink");
//   printf("Connecting appsink signal\n");
//   g_signal_connect(sink, "new-sample", G_CALLBACK(on_new_sample), NULL);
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

