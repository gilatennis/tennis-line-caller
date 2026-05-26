# Dynamic Camera Gain & Exposure Control Plan

## Goal

Allow `analogue-gain` and `exposure-time` to be changed at runtime (while streaming) via UDP or keyboard commands.

## Current State

- `libcamerasrc` gain set to `1`, exposure set to `1500` via pipeline string at init only — immutable after start.
- UDP/keyboard only accept `play`, `stop`, `quit`.

## Why Paired

|            | Exposure time                              | Gain                                |
|------------|--------------------------------------------|-------------------------------------|
| Controls   | Shutter open duration (light collected)    | Signal amplification after capture  |
| Increase → | Brighter image, **more motion blur**       | Brighter image, **more noise**      |
| Tennis     | Short = freeze ball, dark image            | High = brighten dark image          |

Short exposure (1500us = 1/667s) needed to freeze ball motion → image dark → gain compensates. Two knobs, one goal (adequate brightness). Always tuned together.

## Implementation

### 1. Name `libcamerasrc` element

**File:** `cameras/src/streaming/streaming.c:13`

```diff
- "libcamerasrc awb-enable=false ae-enable=false exposure-time=1500 analogue-gain=1 ! "
+ "libcamerasrc name=src awb-enable=false ae-enable=false exposure-time=1500 analogue-gain=1 ! "
```

Giving the element a name allows GStreamer lookup via `gst_bin_get_by_name()`.

### 2. Cache source element reference + add setters

**File:** `cameras/src/app/app.h`

```diff
 typedef struct {
   GstElement *pipeline;
+  GstElement *source;
   GMainLoop *main_loop;
   GstBus *bus;
   Config *config;
 } AppContext;
```

Add declarations:

```diff
 void app_handle_command(AppContext *ctx, AppCommand cmd);
+void app_set_gain(AppContext *ctx, float gain);
+void app_set_exposure(AppContext *ctx, int exposure_us);
```

**File:** `cameras/src/app/app.c`

In `app_init()`, after pipeline creation:

```diff
   GstElement *pipeline = streaming_init(config->central_node_ip, config->camera_stream_port);
+  GstElement *source = gst_bin_get_by_name(GST_BIN(pipeline), "src");
   GstBus *bus = gst_element_get_bus(pipeline);
   GMainLoop *main_loop = g_main_loop_new(NULL, FALSE);

   AppContext *ctx = g_new0(AppContext, 1);
   ctx->pipeline = pipeline;
+  ctx->source = source;
```

New functions:

```c
void app_set_gain(AppContext *ctx, float gain) {
  if (gain < 1.0f) {
    g_print("gain %.2f below minimum (1.0), clamping to 1.0\n", gain);
    gain = 1.0f;
  }
  if (gain > 15.5f) {
    g_print("gain %.2f above maximum (15.5), clamping to 15.5\n", gain);
    gain = 15.5f;
  }
  g_object_set(ctx->source, "analogue-gain", (gfloat)gain, NULL);
  g_print("Gain set to %.2f\n", gain);
}

void app_set_exposure(AppContext *ctx, int exposure_us) {
  if (exposure_us < 29) {
    g_print("exposure %d us below minimum (29 us), clamping to 29\n", exposure_us);
    exposure_us = 29;
  }
  if (exposure_us > 11000) {
    g_print("exposure %d us above maximum (11000 us), clamping to 11000\n", exposure_us);
    exposure_us = 11000;
  }
  g_object_set(ctx->source, "exposure-time", (gint)exposure_us, NULL);
  g_print("Exposure set to %d us\n", exposure_us);
}
```

In `app_cleanup()`:

```diff
   gst_element_set_state(ctx->pipeline, GST_STATE_NULL);
+  if (ctx->source) gst_object_unref(ctx->source);
   if (ctx->bus) gst_object_unref(ctx->bus);
```

### 3. Add gain & exposure command parsing

**File:** `cameras/src/input/udp.c`

In `on_udp_readable()`, after the `quit` branch:

```diff
   } else if (strcmp(buf, "quit") == 0) {
     app_handle_command(udp->ctx, APP_CMD_QUIT);

+  } else if (strncmp(buf, "exposure=", 9) == 0) {
+    int exposure = (int)strtol(buf + 9, NULL, 10);
+    app_set_exposure(udp->ctx, exposure);
+
+  } else if (strncmp(buf, "gain=", 5) == 0) {
+    float gain = strtof(buf + 5, NULL);
+    app_set_gain(udp->ctx, gain);
+
   } else if (buf[0] != '\0') {
```

**File:** `cameras/src/input/keyboard.c`

Same additions in `on_stdin_ready()`:

```diff
   } else if (strcmp(line, "quit") == 0) {
     app_handle_command(ctx, APP_CMD_QUIT);

+  } else if (strncmp(line, "exposure=", 9) == 0) {
+    int exposure = (int)strtol(line + 9, NULL, 10);
+    app_set_exposure(ctx, exposure);
+
+  } else if (strncmp(line, "gain=", 5) == 0) {
+    float gain = strtof(line + 5, NULL);
+    app_set_gain(ctx, gain);
+
   } else if (line[0] != '\0') {
```

## Protocol

| Command           | Type     | Range          | Example          |
|-------------------|----------|----------------|------------------|
| `play`            | —        | —              | `play`           |
| `stop`            | —        | —              | `stop`           |
| `quit`            | —        | —              | `quit`           |
| `gain=<float>`    | float    | 1.0–15.5       | `gain=4.0`       |
| `exposure=<int>`  | int (us) | 29–11000       | `exposure=800`   |

Send via UDP to `camera_control_port`, or type at stdin.
Both work while pipeline is in any state (PLAYING, PAUSED, READY).
Values outside valid range are clamped with a warning printed to camera stdout.

## libcamera / GStreamer Notes

- `analogue-gain` property on `libcamerasrc` is read/write, type `gfloat`.
- `exposure-time` property on `libcamerasrc` is read/write, type `gint`.
- OV9281 sensor valid ranges: gain 1.0–15.5, exposure ~29–11000 us (limited by frame duration of ~11111 us at 90fps).
- Both can be changed at any GStreamer state — hardware applies immediately.

## Files Touched

| File | Lines | Change |
|------|-------|--------|
| `cameras/src/streaming/streaming.c` | 1 | Add `name=src` |
| `cameras/src/app/app.h` | 3 | Add `source` field + `app_set_gain` + `app_set_exposure` decls |
| `cameras/src/app/app.c` | 18 | Cache source ref, two setter functions with clamping, cleanup ref |
| `cameras/src/input/udp.c` | 6 | Parse `exposure=<int>` + `gain=<float>` |
| `cameras/src/input/keyboard.c` | 6 | Parse `exposure=<int>` + `gain=<float>` |

**Total:** 5 files, ~33 lines added, ~1 line changed.
