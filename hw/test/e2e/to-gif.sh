#!/usr/bin/env bash
# videos/TC-*.webm (or only the TC ids given as args) -> ../../evidence/gif/TC-*.gif  (cap: <= 20 s, <= 3 MB; long runs are sped up, not cut)
set -euo pipefail
cd "$(dirname "$0")"
OUT=${GIF_OUT:-../../evidence/gif}
mkdir -p "$OUT"
LIST=("$@"); [ ${#LIST[@]} -eq 0 ] && LIST=($(ls videos/TC-*.webm | xargs -n1 basename | sed "s/.webm$//"))
for tc in "${LIST[@]}"; do
  v="videos/$tc.webm"; g="$OUT/$tc.gif"
  dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$v")
  speed=$(python3 -c "d=float('$dur'); print(max(1.0, d/19.0))")
  for opt in "6 800" "5 700" "4 560" "3 480"; do
    set -- $opt
    ffmpeg -loglevel error -y -i "$v" -vf "setpts=PTS/$speed,fps=$1,scale=$2:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=bayer" "$g"
    [ "$(stat -f%z "$g")" -le 3000000 ] && break
  done
  printf '%s %.1fs x%.2f %s\n' "$tc" "$dur" "$speed" "$(stat -f%z "$g")"
done
