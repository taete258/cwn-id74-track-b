#!/usr/bin/env bash
# Assemble timelapse frames (train_0001.jpg / eval_0001.jpg) into MP4 videos <= 10 MB.
set -Eeuo pipefail

TIMELAPSE_DIR=${1:-${TIMELAPSE_DIR:-$HOME/evidence/evidence/live/timelapse}}
FRAMES_DIR=${FRAMES_DIR:-$TIMELAPSE_DIR/frames}
MAX_BYTES=10000000

command -v ffmpeg >/dev/null || { echo "make_video.sh: ffmpeg is required" >&2; exit 1; }
[[ -d "$FRAMES_DIR" ]] || { echo "make_video.sh: frames dir not found: $FRAMES_DIR" >&2; exit 1; }

build_phase_video() {
  local phase=$1
  local first_frame
  first_frame=$(ls -1 "$FRAMES_DIR/${phase}_"*.jpg 2>/dev/null | head -n 1 || true)
  if [[ -z "$first_frame" ]]; then
    echo "make_video.sh: no frames for phase '$phase' in $FRAMES_DIR; skipping."
    return 0
  fi

  local out="$TIMELAPSE_DIR/${phase}.mp4"
  local tmp="$TIMELAPSE_DIR/.${phase}.tmp.$$.mp4"
  local crf=28

  ffmpeg -y -framerate 1 -pattern_type glob -i "$FRAMES_DIR/${phase}_*.jpg" \
    -vf "scale=1280:-2" -c:v libx264 -crf "$crf" -preset slow -pix_fmt yuv420p "$tmp"

  local size
  size=$(stat -c '%s' "$tmp" 2>/dev/null || stat -f '%z' "$tmp")
  if (( size > MAX_BYTES )); then
    echo "make_video.sh: $out is $size bytes (> 10 MB), re-encoding with -crf 32..."
    ffmpeg -y -framerate 1 -pattern_type glob -i "$FRAMES_DIR/${phase}_*.jpg" \
      -vf "scale=1280:-2" -c:v libx264 -crf 32 -preset slow -pix_fmt yuv420p "$tmp"
    size=$(stat -c '%s' "$tmp" 2>/dev/null || stat -f '%z' "$tmp")
  fi

  mv -f "$tmp" "$out"
  echo "make_video.sh: created $out ($size bytes)"
}

build_phase_video train
build_phase_video eval
