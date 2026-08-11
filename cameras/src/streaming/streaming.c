#include <gst/gst.h>

GstElement* streaming_init(const char *host, int port) {
  gchar *pipeline_desc = g_strdup_printf(
    // Webcam
    // "v4l2src device=/dev/video0 ! "
    // "video/x-raw,format=YUY2,width=640,height=480,framerate=30/1 ! "

    // Raspberry Pi Camera module ov9281
    // ae-enable=false: disable auto-exposure for consistent manual control
    // exposure-time=1500: 1500us (1/667s) -- short enough to freeze tennis ball motion
    // analogue-gain: increase to brighten image (compensate for short exposure)
    "libcamerasrc name=src awb-enable=false ae-enable=false exposure-time=1500 analogue-gain=1 ! "
    "video/x-raw,format=NV12,width=1280,height=720,framerate=90/1 ! "

    "tee name=t "

    "t. ! queue leaky=downstream max-size-buffers=1 ! "
    "appsink name=sink emit-signals=true sync=false max-buffers=1 drop=true "

    "t. ! queue leaky=downstream max-size-buffers=2 ! "
    "videoconvert ! "
    "x264enc tune=zerolatency speed-preset=ultrafast "
    "key-int-max=45 bframes=0 bitrate=2500 intra-refresh=true ! "
    "rtph264pay config-interval=10 pt=96 ! "

    // INFO: we can later change the host and port at runtime using
    // GstElement *udpsink = gst_bin_get_by_name(GST_BIN(pipeline), "udp_out");
    // g_object_set(udpsink, "host", host, "port", port, NULL);
    "udpsink name=udp_out host=%s port=%d sync=false",
    host,
    port
  );

  GstElement *pipeline = gst_parse_launch(pipeline_desc, NULL);
  g_free(pipeline_desc);

  return pipeline;
}

// TODO: cleanup functions?

void set_pipeline_state(GstElement *pipeline, GstState state) {
  GstStateChangeReturn ret = gst_element_set_state(pipeline, state);
  g_print("set_state(%s) -> %d\n",
          (state == GST_STATE_PLAYING) ? "PLAYING" :
          (state == GST_STATE_NULL)    ? "NULL" : "OTHER",
          ret);
}

