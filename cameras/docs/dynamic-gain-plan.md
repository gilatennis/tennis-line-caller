# Dynamic Camera Gain Control Plan

## Goal
Allow `analogue-gain` to be changed at runtime (while streaming) via UDP or keyboard commands.

## Current State
- `libcamerasrc` gain set to `1` via pipeline string at init only — immutable after start.
- UDP/keyboard only accept `play`, `stop`, `quit`.

## Implementation

### 1. Name `libcamerasrc` element
**File:** `cameras/src/streaming/streaming.c:13`

```diff
- "libcamerasrc awb-enable=false ae-enable=false exposure-time=1500 analogue-gain=1 ! "
+ "libcamerasrc name=src awb-enable=false ae-enable=false exposure-time=1500 analogue-gain=1 ! "
```

Giving the element a name allows GStreamer lookup via `gst_bin_get_by_name()`.

### 2. Cache source element reference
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

Add `app_set_gain()` declaration:

```diff
 void app_handle_command(AppContext *ctx, AppCommand cmd);
+void app_set_gain(AppContext *ctx, float gain);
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

New function:

```c
void app_set_gain(AppContext *ctx, float gain) {
  g_object_set(ctx->source, "analogue-gain", (gfloat)gain, NULL);
  g_print("Gain set to %.2f\n", gain);
}
```

In `app_cleanup()`:

```diff
   gst_element_set_state(ctx->pipeline, GST_STATE_NULL);
+  if (ctx->source) gst_object_unref(ctx->source);
   if (ctx->bus) gst_object_unref(ctx->bus);
```

### 3. Add gain command parsing
**File:** `cameras/src/input/udp.c`

In `on_udp_readable()`, after the `quit` branch:

```diff
   } else if (strcmp(buf, "quit") == 0) {
     app_handle_command(udp->ctx, APP_CMD_QUIT);

+  } else if (strncmp(buf, "gain=", 5) == 0) {
+    float gain = strtof(buf + 5, NULL);
+    app_set_gain(udp->ctx, gain);
+
   } else if (buf[0] != '\0') {
```

**File:** `cameras/src/input/keyboard.c`

Same addition in `on_stdin_ready()`:

```diff
   } else if (strcmp(line, "quit") == 0) {
     app_handle_command(ctx, APP_CMD_QUIT);

+  } else if (strncmp(line, "gain=", 5) == 0) {
+    float gain = strtof(line + 5, NULL);
+    app_set_gain(ctx, gain);
+
   } else if (line[0] != '\0') {
```

## Protocol
**New command:** `gain=<float>` — e.g., `gain=2.5`, `gain=1.0`

Send via UDP to `camera_control_port`, or type at stdin.
Works while pipeline is in any state (PLAYING, PAUSED, READY).

## libcamera / GStreamer Notes
- `analogue-gain` property on `libcamerasrc` is read/write, type `gfloat`.
- OV9281 sensor: valid range typically 1.0–16.0.
- Can be changed at any GStreamer state — hardware applies immediately.

## Files Touched
| File | Lines | Change |
|------|-------|--------|
| `cameras/src/streaming/streaming.c` | 1 | Add `name=src` |
| `cameras/src/app/app.h` | 2 | Add `source` field + `app_set_gain` decl |
| `cameras/src/app/app.c` | 5 | Cache source ref, new function, cleanup ref |
| `cameras/src/input/udp.c` | 3 | Parse `gain=<float>` |
| `cameras/src/input/keyboard.c` | 3 | Parse `gain=<float>` |

**Total:** 5 files, ~14 lines added, ~1 line changed.
