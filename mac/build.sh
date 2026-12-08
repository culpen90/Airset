#!/bin/bash
set -euo pipefail
case "${1:-}" in
    "") archive_only=false ;;
    --archive-only) archive_only=true ;;
    *) echo "Usage: $0 [--archive-only]" >&2; exit 2 ;;
esac
project="$(cd "$(dirname "$0")/.." && pwd)"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
app="$stage/Airset.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$project/dist"
cp "$project/mac/Info.plist" "$app/Contents/Info.plist"
ditto "$project/web" "$app/Contents/Resources/web"
python3 "$project/mac/bundle_page.py" "$app/Contents/Resources/web"

for arch in arm64 x86_64; do
    xcrun swiftc -swift-version 6 -O -target "${arch}-apple-macosx12.3" "$project"/mac/*.swift -o "$stage/Airset-$arch"
done
xcrun lipo -create "$stage/Airset-arm64" "$stage/Airset-x86_64" -output "$app/Contents/MacOS/Airset"

# Cache and verify the standalone universal resolver, including its Python runtime.
version=2026.12.06
digest=c3cbf6c48e3bfcee55a645b4d801b3840641ba49e1223afc2c2db42e7d91f58a
cache="$HOME/Library/Caches/app.airset.build"
mkdir -p "$cache"
resolver="$cache/yt-dlp_macos-$version.zip"
if ! test -f "$resolver" || ! printf '%s  %s\n' "$digest" "$resolver" | shasum -a 256 -c - >/dev/null; then
    curl --fail --location --silent --show-error --retry 2 --max-time 180 \
        "https://github.com/yt-dlp/yt-dlp/releases/download/$version/yt-dlp_macos.zip" -o "$stage/resolver"
    printf '%s  %s\n' "$digest" "$stage/resolver" | shasum -a 256 -c -
    cp "$stage/resolver" "$resolver"
fi
unzip -qo "$resolver" -d "$app/Contents/Resources/Resolver"
"$project/mac/build_quickjs.sh" "$cache" "$app/Contents/Resources/Resolver"
ditto "$project/mac/licenses" "$app/Contents/Resources/Licenses"

icons="$stage/Airset.iconset"
mkdir -p "$icons"
for size in 16 32 128 256 512; do
    sips -s format png -z "$size" "$size" "$project/web/icon.png" --out "$icons/icon_${size}x${size}.png" >/dev/null
    double=$((size * 2))
    sips -s format png -z "$double" "$double" "$project/web/icon.png" --out "$icons/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$icons" -o "$app/Contents/Resources/Airset.icns"
find "$app" -type f \( -name '.DS_Store' -o -name '._*' \) -delete
codesign --force --sign - "$app"
codesign --verify --deep --strict "$app"
# Preserve app permissions and symlinks while omitting extended metadata and local ownership.
(cd "$stage" && /usr/bin/zip -X -r -y -q Airset-macOS.zip Airset.app)
if [[ "$archive_only" == false ]]; then
    rm -rf "$project/dist/Airset.app"
    mv "$app" "$project/dist/"
fi
mv "$stage/Airset-macOS.zip" "$project/dist/"
