#!/bin/sh
# Regenerates the extension icons, extension/icons/icon-{16,32,48,128}.png.
# Requires ImageMagick 7 with librsvg (`magick -list format | grep -i rsvg`).
#
# 128 and 48 px come from the master drawing, icon.svg. At 32 and 16 px its fine stroke
# would blur, so those sizes are redrawn below on the pixel grid: same composition, a
# tail on whole pixel columns, a fuller drop, and no seal at 16 px, where it is a speck.
set -eu
cd "$(dirname "$0")/../extension/icons"

# render DPI OUT: rasterises the SVG read from stdin. 96 dpi is one pixel per SVG unit,
# so a lower DPI draws the vectors natively at a smaller size instead of resampling.
# The PNG is 8-bit RGBA with no ancillary chunks (timestamps, colour metadata).
render() {
  magick -background none -density "$1" rsvg:- \
    -define png:exclude-chunks=all -define png:compression-level=9 "png32:$2"
}

render 96 icon-128.png < icon.svg
render 36 icon-48.png < icon.svg # 96 dpi * 48/128

# Tail 2 px wide on columns 13-14; drop 8 px wide with its base on y = 26;
# seal at the master's position scaled by 1/4.
render 96 icon-32.png <<'SVG'
<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">
  <rect width="32" height="32" rx="6" fill="#47494B"/>
  <path fill="#F3EFE7" d="M13 7A1 1 0 0 1 15 7C15 16 18 17 18 22A4 4 0 0 1 10 22C10 17 13 16 13 7Z"/>
  <circle cx="22" cy="10" r="2" fill="#E58A73"/>
</svg>
SVG

# Tail 1 px wide on column 7; drop 5 px wide with its base on y = 13.
render 96 icon-16.png <<'SVG'
<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">
  <rect width="16" height="16" rx="3" fill="#47494B"/>
  <path fill="#F3EFE7" d="M7 3.5A.5 .5 0 0 1 8 3.5C8 7 10 8 10 10.5A2.5 2.5 0 0 1 5 10.5C5 8 7 7 7 3.5Z"/>
</svg>
SVG
