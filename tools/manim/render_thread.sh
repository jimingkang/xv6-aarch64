#!/bin/sh
# Render the thread creation animation and join its two scenes:
#   tools/manim/render_thread.sh [quality: l|m|h]  -> doc/readme/videos/thread-create.mp4
set -e
cd "$(dirname "$0")/../.."
Q=${1:-m}
MEDIA=${MEDIA_DIR:-build/manim}/thread-$Q
manim -q$Q --media_dir "$MEDIA" tools/manim/thread_create_anim.py ThreadClone ThreadSwitch
dir=$(ls -d "$MEDIA"/videos/thread_create_anim/*/ | head -1)
mkdir -p doc/readme/videos
list="$MEDIA/concat.txt"
for s in ThreadClone ThreadSwitch; do
  case "$dir" in /*) echo "file '$dir$s.mp4'" ;; *) echo "file '$PWD/$dir$s.mp4'" ;; esac
done > "$list"
ffmpeg -v error -y -f concat -safe 0 -i "$list" -r 30 -c:v libx264 -crf 24 -preset slow -pix_fmt yuv420p \
  -movflags +faststart doc/readme/videos/thread-create.mp4
ls -la doc/readme/videos/thread-create.mp4
