#!/usr/bin/env bash
# Quick x264 A/B: baseline vs optionA.
# Baseline:  bitrate=6000, no intra-refresh, config-interval=1
# Option A:  bitrate=2500, intra-refresh=true, config-interval=10
# CPU/temp always measured. PSNR optional (skipped if ref.yuv absent).

set -u

PI="kevin@192.168.18.200"
REMOTE="/home/kevin"
DUR=60
WARMUP=5
RES_W=1280
RES_H=720
FPS=90
UDP_PORT=5000

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

DEV_IP="${DEV_IP:-$(ipconfig getifaddr en0 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}')}"
if [ -z "$DEV_IP" ]; then
  echo "ERROR: cannot determine dev machine IP. Set DEV_IP env var."
  exit 1
fi

REF="$SCRIPT_DIR/ref.yuv"

echo "== Pre-flight =="
echo "Dev IP: $DEV_IP"
echo "Pi:     $PI"

if ! ssh -o BatchMode=yes -o ConnectTimeout=5 "$PI" true 2>/dev/null; then
  echo "ERROR: cannot SSH $PI"
  exit 1
fi

if ! ssh "$PI" "rpicam-hello --list-cameras" >/dev/null 2>&1; then
  echo "ERROR: rpicam-hello failed on Pi"
  exit 1
fi

if ! command -v gst-launch-1.0 >/dev/null 2>&1; then
  echo "ERROR: gst-launch-1.0 not on PATH"
  exit 1
fi

run_x264() {
  local tag="$1"
  local enc_pipeline="$2"
  local rtph264_config_interval="$3"

  echo
  echo "== x264 ($tag) — ${DUR}s =="

  ssh "$PI" ": > $REMOTE/metrics_${tag}.csv"

  # Pi: encoder
  ssh "$PI" "gst-launch-1.0 \
    libcamerasrc name=src awb-enable=false ae-enable=false \
      exposure-time=1500 analogue-gain=1 \
    ! video/x-raw,format=NV12,width=${RES_W},height=${RES_H},framerate=${FPS}/1 \
    ! videoconvert \
    ! $enc_pipeline \
    ! rtph264pay config-interval=${rtph264_config_interval} pt=96 \
    ! udpsink host=${DEV_IP} port=${UDP_PORT} sync=false" \
    >/dev/null 2>"encode_${tag}.err" &
  local enc_pid=$!

  # Pi: CPU/temp logger
  ssh "$PI" "n=$((DUR + WARMUP)); \
    for i in \$(seq 1 \$n); do \
      CPU=\$(pgrep -af gst-launch-1.0 | awk '{print \$1}' | xargs -r ps -o %cpu= -p 2>/dev/null | awk '{s+=\$1} END {printf \"%.1f\", s+0}'); \
      TEMP=\$(vcgencmd measure_temp 2>/dev/null | grep -o '[0-9.]*'); \
      echo \"\$(date +%s.%N),\${CPU},\${TEMP}\" >> $REMOTE/metrics_${tag}.csv; \
      sleep 1; \
    done" >/dev/null 2>&1 &
  local log_pid=$!

  sleep "$WARMUP"

  # Dev: decode + capture
  local decoded="decoded_${tag}.yuv"
  rm -f "$decoded"
  gst-launch-1.0 \
    udpsrc port=${UDP_PORT} \
      caps="application/x-rtp,media=video,encoding-name=H264,clock-rate=90000" \
    ! rtph264depay ! h264parse ! avdec_h264 ! videoconvert \
    ! filesink location="$decoded" \
    >/dev/null 2>"decode_${tag}.stderr" &
  local dec_pid=$!

  sleep "$DUR"

  kill "$dec_pid" "$enc_pid" 2>/dev/null || true
  sleep 2
  ssh "$PI" "pkill -9 -f gst-launch-1.0 2>/dev/null; true"
  wait "$dec_pid" "$enc_pid" "$log_pid" 2>/dev/null || true

  scp -q "$PI:$REMOTE/metrics_${tag}.csv" . || echo "WARN: scp metrics_${tag} failed"

  # PSNR (optional — needs ref.yuv)
  if [ -f "$decoded" ] && [ -f "$REF" ] && command -v ffmpeg >/dev/null 2>&1; then
    local ref_fps
    ref_fps=$(awk 'NR>1 && $3!="" {fps=$3} END {print fps+0}' "$REF" 2>/dev/null || echo 10)
    ffmpeg -hide_banner -loglevel info \
      -f rawvideo -pix_fmt nv12 -s ${RES_W}x${RES_H} -r ${ref_fps} -i "$REF" \
      -f rawvideo -pix_fmt nv12 -s ${RES_W}x${RES_H} -r ${FPS} -i "$decoded" \
      -lavfi "[0:v][1:v]psnr=stats_file=psnr_${tag}.log" \
      -f null - 2>"ffmpeg_psnr_${tag}.err" || echo "WARN: ffmpeg PSNR failed for $tag"
  else
    echo "  (PSNR skipped — no ref.yuv or no ffmpeg)"
  fi
}

# ---------- main flow ----------

run_x264 baseline "x264enc tune=zerolatency speed-preset=ultrafast key-int-max=45 bframes=0 bitrate=6000"                        "1"
run_x264 optionA  "x264enc tune=zerolatency speed-preset=ultrafast key-int-max=45 bframes=0 bitrate=2500 intra-refresh=true"   "10"

# ---------- summary ----------

summarize() {
  local tag="$1"
  local psnr="N/A"
  if [ -f "psnr_${tag}.log" ]; then
    psnr=$(grep "psnr_avg" "psnr_${tag}.log" 2>/dev/null | tail -1 | sed -n 's/.*psnr_avg:\([0-9.]*\).*/\1/p')
    [ -z "$psnr" ] && psnr="N/A"
  fi

  local cpu_avg="N/A" cpu_max="N/A" temp_max="N/A"
  if [ -f "metrics_${tag}.csv" ]; then
    cpu_avg=$(awk -F, 'NR>1 && $2!="" {s+=$2; n++} END {if(n>0) printf "%.1f", s/n; else print "N/A"}' "metrics_${tag}.csv")
    cpu_max=$(awk -F, 'NR>1 && $2!="" {if($2+0>max) max=$2+0} END {if(max!="") printf "%.1f", max; else print "N/A"}' "metrics_${tag}.csv")
    temp_max=$(awk -F, 'NR>1 && $3!="" {if($3+0>max) max=$3+0} END {if(max!="") printf "%.1f", max; else print "N/A"}' "metrics_${tag}.csv")
  fi

  printf "%-12s %-12s %-11s%% %-11s%% %-11sC\n" "$tag" "$psnr" "$cpu_avg" "$cpu_max" "$temp_max"
}

echo
echo "== RESULTS =="
printf "%-12s %-12s %-12s %-12s %-12s\n" "config" "psnr_avg" "cpu_avg" "cpu_max" "temp_max"
printf "%-12s %-12s %-12s %-12s %-12s\n" "------------" "----------" "----------" "----------" "----------"
summarize baseline
summarize optionA

echo
echo "Logs in $SCRIPT_DIR:"
echo "  decoded_baseline.yuv, decoded_optionA.yuv  (decoded streams)"
echo "  psnr_baseline.log, psnr_optionA.log        (PSNR per-frame, only if ref.yuv present)"
echo "  metrics_baseline.csv, metrics_optionA.csv  (CPU%, temp)"
echo "  encode_*.err, decode_*.stderr              (diagnostic logs)"
echo "  ref.yuv                                    (optional, drop here to enable PSNR)"