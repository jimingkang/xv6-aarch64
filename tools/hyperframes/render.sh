#!/bin/sh
# 用 HyperFrames 把 doc/readme 的文档渲染成视频。
#   tools/hyperframes/render.sh [项目名，默认 thread]
# 输出 doc/readme/videos/<项目>-readme.mp4；assets/、node_modules/ 和视频都不入库。
set -e
NAME=${1:-thread}
TOP=$(cd "$(dirname "$0")/../.." && pwd)
PROJ=$TOP/tools/hyperframes/$NAME
cd "$PROJ"
mkdir -p assets "$TOP/doc/readme/videos"
# 文档里的图拷进项目，HyperFrames 只服务项目目录内的文件
for f in $(grep -o 'assets/[A-Za-z0-9_.-]*\.svg' index.html | sort -u); do
  cp "$TOP/doc/readme/images/${f#assets/}" "$f"
done
# 中文和等宽字体：渲染器自带 Chrome，必须用 @font-face 给文件
cp "/System/Library/Fonts/Hiragino Sans GB.ttc" assets/hiragino-gb.ttc
cp /System/Library/Fonts/Menlo.ttc assets/menlo.ttc
[ -f node_modules/gsap/dist/gsap.min.js ] || npm install --no-audit --no-fund
export HYPERFRAMES_NO_TELEMETRY=1 DO_NOT_TRACK=1
npx --yes hyperframes@0.10.42 check
npx --yes hyperframes@0.10.42 render -o "$TOP/doc/readme/videos/$NAME-readme.mp4"
