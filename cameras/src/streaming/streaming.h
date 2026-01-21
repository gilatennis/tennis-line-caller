#pragma once
#include <gst/gst.h>

GstElement* streaming_init(const char *host, int port);
void set_pipeline_state(GstElement *pipeline, GstState state);
