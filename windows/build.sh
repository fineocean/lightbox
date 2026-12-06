#!/usr/bin/env bash
# Windows build. Runs in an MSYS2 UCRT64 shell (see .github/workflows/windows.yml
# for the packages it needs).
# Output: dist/Lightbox/ (the app folder) and dist/VERSION.
set -euo pipefail
cd "$(dirname "$0")/.."

version=$(sed -n "s/^  version: '\([^']*\)',.*/\1/p" meson.build)

# Which build this is (meson writes this file on Linux). No built-in video
# player: GStreamer stays out, and videos open in the system's video player.
# Removed afterwards, so a source checkout runs as the full app again.
trap 'rm -f lightbox/_build.py' EXIT
cat > lightbox/_build.py <<EOF
PLAYBACK = False
APP_ID = "io.github.fineocean.Lightbox"
APP_NAME = "Lightbox"
DATA_NAME = "lightbox"
VERSION = "$version"
EOF

# The app icon for Lightbox.exe and the installer.
mkdir -p build/icon
rsvg-convert -w 256 -h 256 -o build/icon/lightbox.png \
    data/icons/hicolor/scalable/apps/io.github.fineocean.Lightbox.svg
python -c "from PIL import Image; Image.open('build/icon/lightbox.png').save('build/icon/lightbox.ico', sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])"

pyinstaller --noconfirm --clean windows/lightbox.spec

# ffmpeg and ffprobe for video thumbnails: a static build, next to Lightbox.exe.
curl -fsSL -o build/ffmpeg.zip https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip
rm -rf build/ffmpeg
unzip -q build/ffmpeg.zip -d build/ffmpeg
cp build/ffmpeg/*/bin/ffmpeg.exe build/ffmpeg/*/bin/ffprobe.exe dist/Lightbox/
cp build/ffmpeg/*/LICENSE dist/Lightbox/ffmpeg-LICENSE.txt

echo "$version" > dist/VERSION
