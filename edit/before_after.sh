#!/usr/bin/env bash
# Before/After "computer editing" showcase.
#
# Usage: edit/before_after.sh <input.mp4> [output_dir]
#
# Produces in output_dir (default: ./output):
#   after_enhanced_1080p.mp4    full-length edited version (the "AFTER")
#   before_after_comparison.mp4 highlight reel with an animated wipe: BEFORE | AFTER
#   before_after_sidebyside.mp4 same highlights, original and edit side by side
#   before_after_still.jpg      single split-frame poster image
#
# Edits applied for the AFTER version:
#   video: temporal/spatial denoise -> Lanczos upscale 480p->1080p -> contrast,
#          saturation and gamma grade -> warm colour balance -> unsharp mask
#          -> subtle vignette
#   audio: high-pass rumble filter, FFT noise reduction, light compression,
#          EBU R128 loudness normalisation to -14 LUFS
set -euo pipefail

IN=${1:?usage: before_after.sh <input.mp4> [output_dir]}
OUT=${2:-output}
mkdir -p "$OUT"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

FONT=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf
W=1920; H=1080; FPS=30

GRADE="hqdn3d=2:1.5:3:3,scale=${W}:${H}:flags=lanczos,setsar=1,\
eq=contrast=1.08:brightness=0.01:saturation=1.22:gamma=0.97,\
colorbalance=rs=0.02:bs=-0.03:rm=0.03:bm=-0.02,\
unsharp=5:5:0.9:5:5:0,vignette=PI/7"
PLAIN="scale=${W}:${H}:flags=bicubic,setsar=1"
AUDIO="highpass=f=80,afftdn=nf=-25,acompressor=threshold=-20dB:ratio=3:attack=10:release=200,loudnorm=I=-14:TP=-1.5:LRA=11"
ENC=(-c:v libx264 -preset medium -crf 20 -pix_fmt yuv420p -r $FPS -c:a aac -b:a 192k -ar 48000 -ac 2)

DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$IN")
echo "Input duration: ${DUR}s"

label() { # text x y
  echo "drawtext=fontfile=$FONT:text='$1':x=$2:y=$3:fontsize=44:fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=18"
}

# ---------- Highlight segments ----------
SEG=10
N=6
mapfile -t STARTS < <(python3 -c "
d=$DUR; n=$N; s=$SEG
for i in range(n): print(round(15 + i*(d-30-s)/(n-1), 2))")

title_card() { # file line1 line2
  ffmpeg -v error -y -f lavfi -i "color=c=0x101826:s=${W}x${H}:r=$FPS:d=3" \
    -f lavfi -i "anullsrc=r=48000:cl=stereo" -t 3 \
    -vf "drawtext=fontfile=$FONT:text='$2':fontsize=96:fontcolor=white:x=(w-tw)/2:y=h/2-110,\
drawtext=fontfile=$FONT:text='$3':fontsize=44:fontcolor=0xF5C542:x=(w-tw)/2:y=h/2+40,\
fade=in:0:15,fade=out:st=2.5:d=0.5" "${ENC[@]}" "$1"
}

echo "[2/4] Rendering wipe comparison segments..."
title_card "$TMP/wipe_000.mp4" "BEFORE  vs  AFTER" "Computer editing: colour grade, 1080p upscale, sharpen, denoise, audio cleanup"
i=1
for s in "${STARTS[@]}"; do
  POS="(0.5+0.38*sin(2*PI*T/5))"
  ffmpeg -v error -y -ss "$s" -t $SEG -i "$IN" -filter_complex "\
[0:v]split[a][b];[a]$PLAIN[A];[b]$GRADE[B];\
[A][B]blend=all_expr='if(lt(X,W*${POS}),A,B)',\
drawbox=x='iw*(0.5+0.38*sin(2*PI*t/5))-3':y=0:w=6:h=ih:color=white@0.95:t=fill,\
$(label BEFORE 40 40),$(label AFTER 'w-tw-40' 40),\
fade=in:0:8,fade=out:st=$((SEG-1)).7:d=0.3[v];[0:a]$AUDIO[a2]" \
    -map "[v]" -map "[a2]" "${ENC[@]}" "$TMP/wipe_$(printf %03d $i).mp4"
  echo "  segment $i/$N (t=${s}s)"
  i=$((i+1))
done

echo "[3/4] Rendering side-by-side segments..."
title_card "$TMP/sbs_000.mp4" "SIDE BY SIDE" "Original (left)  |  Edited (right)"
HW=$((W/2)); HH=$((H/2))
i=1
for s in "${STARTS[@]}"; do
  ffmpeg -v error -y -ss "$s" -t $SEG -i "$IN" -filter_complex "\
[0:v]split[a][b];[a]$PLAIN,scale=${HW}:${HH}[A];[b]$GRADE,scale=${HW}:${HH}:flags=lanczos[B];\
[A][B]hstack,pad=${W}:${H}:0:(oh-ih)/2:color=0x101826,\
drawbox=x=$((HW-2)):y=(ih-${HH})/2:w=4:h=${HH}:color=white:t=fill,\
drawtext=fontfile=$FONT:text='BEFORE':fontsize=56:fontcolor=white:x=($HW-tw)/2:y=150,\
drawtext=fontfile=$FONT:text='AFTER':fontsize=56:fontcolor=0xF5C542:x=$HW+($HW-tw)/2:y=150,\
drawtext=fontfile=$FONT:text='480p original':fontsize=32:fontcolor=0xAAAAAA:x=($HW-tw)/2:y=h-200,\
drawtext=fontfile=$FONT:text='1080p graded + sharpened':fontsize=32:fontcolor=0xAAAAAA:x=$HW+($HW-tw)/2:y=h-200,\
fade=in:0:8,fade=out:st=$((SEG-1)).7:d=0.3[v];[0:a]$AUDIO[a2]" \
    -map "[v]" -map "[a2]" "${ENC[@]}" "$TMP/sbs_$(printf %03d $i).mp4"
  echo "  segment $i/$N (t=${s}s)"
  i=$((i+1))
done

concat() { # prefix outfile
  ls "$TMP"/$1_*.mp4 | sed "s/^/file '/; s/$/'/" > "$TMP/$1.txt"
  ffmpeg -v error -y -f concat -safe 0 -i "$TMP/$1.txt" -c copy -movflags +faststart "$2"
}
concat wipe "$OUT/before_after_comparison.mp4"
concat sbs  "$OUT/before_after_sidebyside.mp4"

echo "[4/4] Rendering poster still..."
ffmpeg -v error -y -ss "${STARTS[2]}" -i "$IN" -frames:v 1 -filter_complex "\
[0:v]split[a][b];[a]$PLAIN[A];[b]$GRADE[B];[A][B]blend=all_expr='if(lt(X,W/2),A,B)',\
drawbox=x=iw/2-3:y=0:w=6:h=ih:color=white:t=fill,\
$(label BEFORE 40 40),$(label AFTER 'w-tw-40' 40)" -q:v 2 "$OUT/before_after_still.jpg"

# ---------- Full-length AFTER version ----------
if [[ ! -f "$OUT/after_enhanced_1080p.mp4" ]]; then
  echo "[5/5] Rendering full enhanced video (slow)..."
  ffmpeg -v error -stats -y -i "$IN" -vf "$GRADE" -af "$AUDIO" "${ENC[@]}" \
    -movflags +faststart "$OUT/after_enhanced_1080p.mp4.part.mp4"
  mv "$OUT/after_enhanced_1080p.mp4.part.mp4" "$OUT/after_enhanced_1080p.mp4"
fi

echo "Done. Files in $OUT:"
ls -lh "$OUT"
