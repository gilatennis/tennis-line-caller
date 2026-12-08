# cameras — legacy C camera app

Replaced by [`cameras_cpp/`](../cameras_cpp/README.md). This C + GStreamer (`libcamerasrc`) app
streamed at 90 fps with a software encoder and is kept because it is the only one with runtime
gain/exposure control (`docs/camera-settings.md`). Deploy: `./scripts/deploy_cameras.sh`.

Design: `[input] -> [app commands] -> [streaming]`.
