# Sensor Clock Frame-Rate Fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** pi-camera-2 and pi-camera-3 deliver a real 60 fps despite their 12 MHz modules. The other four Pis stay exactly as they are.

**Architecture:** Each camera's entry in `cameras.json` gets an optional `sensor_clock_mhz` (default 24, the clock the OV9281 driver assumes).
- The camera app keeps one target rate, 60 fps. It is used as-is for the H.264 encoder.
- It is scaled by 24 / `sensor_clock_mhz` for the frame duration requested from libcamera, so a 12 MHz module is asked for 120 and really delivers 60.
- Today the sensor rate is hard-coded separately in `capture_device.cpp:101`. It becomes a constructor argument, so there is only one source of truth.

**Tech Stack:** C++17, libcamera, cJSON, FFmpeg (h264_v4l2m2m), off-Pi tests built with g++ against libcjson.

**Spec:** none written. This plan argues from:
- `docs/camera-settings.md`, section "Known issue: 12 MHz modules on pi-camera-2 and pi-camera-3";
- `cameras_cpp/README.md:10-12`;
- the user's request for the "cleaner fix": separate sensor and encoder rates, configured per Pi.

## Global Constraints

- **Value meanings:**
  - The key is `sensor_clock_mhz`, a number, set per camera entry in `cameras.json`.
  - If it is absent, the value is 24.
  - It describes the **module's** crystal, not the Pi. If a module is moved, the key moves with it.
- **Validation:** a value that is not a number greater than 0 (or outside 1–100) makes `parse_cameras_json` fail with the error `entry for <hostname>: sensor_clock_mhz must be a number from 1 to 100 (MHz)`.
- **Formula:** requested sensor fps = round(target_fps × 24 / sensor_clock_mhz).
  - Target 60 gives 60 at 24 MHz and 120 at 12 MHz.
  - The encoder always gets target_fps (60): framerate 60, GOP 30.
- **No regressions:** Pis without the key must behave byte-for-byte as today: sensor at 60, encoder at 60.
- **Python side:** `linecaller/core/rig.py` ignores unknown keys. Do not change Python code.
- **Isolation:** work in a git worktree on branch `fix/sensor-clock` from `master`, at `../tennis-line-caller-sensor-clock`.
  - The main tree is on `feat/speed-benchmark`, with a background benchmark importing from it. Never switch branches there.
- **User's README line:** the user's uncommitted edit to `cameras_cpp/README.md` (lines 10-12) in the main tree is their text. Task 3 rewrites it in the worktree. Leave the main-tree copy alone and tell the user.
- **Ask first:**
  - Deploying to the Pis and powering them on is the user's call.
  - Never merge or push without asking.
- **Tests:** the off-Pi config test command, from `cameras_cpp/`:
  `g++ -std=c++17 -Isrc tests/control_test.cpp src/command_listener.cpp src/system_config.cpp src/time_source.cpp $(pkg-config --cflags --libs libcjson) -pthread -o /tmp/control_test && /tmp/control_test`
  - `capture_device.cpp` and `main.cpp` only compile on a Pi, because libcamera is not installed on the dev box.

## Review Focus

1. **A Pi without the key must request exactly 16666 µs, as today.** `1000000 / 60` with integer maths; don't let a float path produce 16667. Task 1 test pins the fps; Task 2 keeps the integer division.
2. **Requested rate above the sensor mode's maximum.**
   - For example, `sensor_clock_mhz: 6` would ask for 240 fps. libcamera would quietly clamp it and the real rate would be 30 with no warning.
   - Expected: main logs a `warn:` line whenever the requested sensor fps is above 120 (the OV9281 1280×800 mode limit).
   - Covered by a Task 2 step and a Task 1 test of the value.
3. **A non-integer clock** such as 12.5: the rounding must stay sane (115). Covered by a Task 1 test.
4. **A module swapped without its key.** The Pi gives 30 fps again, silently. Expected: docs say "the key follows the module", and `fps_probe` is the check after any swap. Covered by Task 3's docs plus its verification step.
5. **Manual exposure later.** The commented-out `ExposureTime` code in `setCameraControls` would be off by 2× on 12 MHz modules. Expected: a comment there saying to scale it by sensor_clock_mhz / 24. Task 2.

---

### Task 1: Parse `sensor_clock_mhz` and compute the sensor request

**Files:**
- Modify: `cameras_cpp/src/system_config.h` (struct and new function)
- Modify: `cameras_cpp/src/system_config.cpp` (parse plus function)
- Test: `cameras_cpp/tests/control_test.cpp`

**Interfaces:**
- Produces:
  - `SystemConfig::sensor_clock_mhz` (`double`, default `24.0`).
  - `int requested_sensor_fps(int target_fps, double sensor_clock_mhz)`, declared in `system_config.h`.

- [ ] **Step 1: Write the failing test.** Add `test_sensor_clock()` to `control_test.cpp` and call it from `main`:

```cpp
static void test_sensor_clock() {
  std::string err;
  SystemConfig def;  // key absent -> 24
  CHECK(parse_cameras_json(kCameras, "pi-camera-5", def, err));
  CHECK(def.sensor_clock_mhz == 24.0);

  SystemConfig slow;
  CHECK(parse_cameras_json(R"({"cameras":[{"hostname":"pi-camera-2","id":2,
      "position":"NET_NEAR_RIGHT","stream_port":5002,"sensor_clock_mhz":12}]})",
      "pi-camera-2", slow, err));
  CHECK(slow.sensor_clock_mhz == 12.0);

  SystemConfig bad;
  for (const char* v : {"0", "-12", "\"12\"", "null"}) {
    std::string j = std::string(R"({"cameras":[{"hostname":"pi-camera-2","id":2,)"
        R"("stream_port":5002,"sensor_clock_mhz":)") + v + "}]}";
    err.clear();
    CHECK(!parse_cameras_json(j, "pi-camera-2", bad, err));
    CHECK(err == "entry for pi-camera-2: sensor_clock_mhz must be a positive number");
  }

  CHECK(requested_sensor_fps(60, 24.0) == 60);
  CHECK(requested_sensor_fps(60, 12.0) == 120);
  CHECK(requested_sensor_fps(60, 12.5) == 115);
  CHECK(requested_sensor_fps(30, 12.0) == 60);
}
```

- [ ] **Step 2: Run it and watch it fail.** Run the Global Constraints test command.
  Expected: a compile error naming `sensor_clock_mhz` / `requested_sensor_fps`.

- [ ] **Step 3: Implement.**
  - Field `double sensor_clock_mhz = 24.0;` with a comment pointing to `docs/camera-settings.md` "Known issue: 12 MHz modules".
  - Parse it in the matched-entry branch of `parse_cameras_json`, after the `id`/`stream_port` check.
    - If the key is present and is not a number greater than 0: set the exact error string, `cJSON_Delete`, and return false.
    - Use `cJSON_GetObjectItemCaseSensitive`. `cJSON_IsNumber(null)` is false, so null is rejected.
  - `requested_sensor_fps` returns `static_cast<int>(std::lround(target_fps * 24.0 / sensor_clock_mhz))`.
  - Extend the struct's doc comment in `system_config.h` with the optional key.

- [ ] **Step 4: Run it and watch it pass.** Same command. Expected: `control_test: all passed`.

- [ ] **Step 5: Commit.**

```bash
git add cameras_cpp/src/system_config.h cameras_cpp/src/system_config.cpp cameras_cpp/tests/control_test.cpp
git commit -m "feat(cameras_cpp): per-camera sensor_clock_mhz in cameras.json"
```

### Task 2: Separate the sensor rate from the encoder rate

**Files:**
- Modify: `cameras_cpp/src/capture_device.h:21` and `cameras_cpp/src/capture_device.cpp:17-22,98-102`
- Modify: `cameras_cpp/src/main.cpp:35-57`

**Interfaces:**
- Consumes: `SystemConfig::sensor_clock_mhz` and `requested_sensor_fps` from Task 1.
- Produces: `explicit CaptureDevice(int sensor_fps)`.

- [ ] **Step 1: Change `CaptureDevice`.**
  - Constructor: `explicit CaptureDevice(int sensor_fps)`, stored in a new member `int sensorFps_`.
  - In `setCameraControls`: `int64_t frame_time = 1000000 / sensorFps_;` keeps the integer division, so 60 gives 16666 as today.
  - Delete the `// TODO: fps settings should be set by consumer.` line, which is now done.
  - Above the commented-out `ExposureTime` lines, add: `// Manual exposure: on a 12 MHz module (sensor_clock_mhz) the real exposure is setting × 24 / sensor_clock_mhz; scale the value by sensor_clock_mhz / 24.`

- [ ] **Step 2: Change `main.cpp`.**
  - Replace `int fps = 60;` with `const int target_fps = 60;  // delivered frame rate, also the encoder's`.
  - Compute `const int sensor_fps = requested_sensor_fps(target_fps, config.sensor_clock_mhz);`.
  - When `config.sensor_clock_mhz != 24.0`, log:
    `info: sensor clock <mhz> MHz: requesting <sensor_fps> fps from the sensor for a real <target_fps>`
  - If `sensor_fps > 120`, log:
    `warn: requested sensor fps <n> is above the OV9281 limit (120); the real rate will be lower than <target_fps>`
  - Construct `CaptureDevice` with `sensor_fps` and `H264Encoder` with `target_fps`.
  - Keep the 90 fps encoder comment, now attached to `target_fps`.

- [ ] **Step 3: Check that the off-Pi test still passes.** Run the Global Constraints test command.
  Expected: `control_test: all passed`. The Pi build happens in Task 3.

- [ ] **Step 4: Commit.**

```bash
git add cameras_cpp/src/capture_device.h cameras_cpp/src/capture_device.cpp cameras_cpp/src/main.cpp
git commit -m "feat(cameras_cpp): sensor fps from sensor_clock_mhz, encoder stays at target fps"
```

### Task 3: Configure the two modules, document, deploy and verify

**Files:**
- Modify: `cameras.json`:
  - add `"sensor_clock_mhz": 12` to the pi-camera-2 and pi-camera-3 entries;
  - add one sentence to `_comment` about the key.
- Modify: `cameras_cpp/README.md`: the "Known issue" bullet now says the fix is in config (`sensor_clock_mhz: 12` in `cameras.json`), not a manual 120 fps request.
- Modify: `docs/camera-settings.md:174-204`:
  - workaround = the config key;
  - remove "Not yet verified inside `cameras_cpp`";
  - keep the 24 MHz replacement as the permanent fix, and when the modules are replaced, delete the key.

- [ ] **Step 1: Edit the three files as above.**
  - Run `python -c "import json; json.load(open('cameras.json'))"` and `~/.pyenv/versions/tennis-analysis-env/bin/python -m pytest tests -q -k rig`.
    Expected: no error, and the rig tests pass.
  - Run `scripts/check_docs.sh`. Expected: clean.

- [ ] **Step 2: Commit.**

```bash
git add cameras.json cameras_cpp/README.md docs/camera-settings.md
git commit -m "fix(cameras): 12 MHz modules on pi-camera-2/3 request 120 fps for a real 60"
```

- [ ] **Step 3: Ask the user to power on the six Pis, and ask to deploy.** Once they agree:
  - Run `./scripts/deploy_cameras_cpp.sh` from the worktree. It copies `cameras.json` and builds on every Pi.
  - Expected: the build succeeds on all six.
  - On pi-camera-2 and 3, the journal shows the `info: sensor clock 12 MHz` line. On the others it doesn't. Check with `ssh kevin@192.168.18.20N journalctl -u tennis-camera.service -n 30`.

- [ ] **Step 4: Verify.** Run `~/.pyenv/versions/tennis-analysis-env/bin/python linecaller/tools/fps_probe.py 200 201 202 203 204 205`.
  - Expected: all six cameras at 59–60 fps.
  - Expected: the status JSON's `fps` field shows about 60 on pi-camera-2 and 3.
  - If 2 or 3 still show 30, check the journal for the `warn:` line and stop: don't retune blindly.

- [ ] **Step 5: Record the verification.** Add the date and the measured fps per camera to `docs/camera-settings.md` under the known-issue section.

```bash
git add docs/camera-settings.md
git commit -m "docs: verify 12 MHz workaround in cameras_cpp (fps_probe)"
```
