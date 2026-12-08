#!/bin/bash
# Build the provider helper's JavaScript runtime for both supported Mac architectures.
set -euo pipefail
cache="$1"
target="$2"
version=0.18.0
archive="$cache/quickjs-v$version.tar.gz"
digest=28bcd89aa3683fd2a946537e5ce3f11cc46b5cbf3383c7561aaef3df5ff9f1dd
if ! test -f "$archive" || ! printf '%s  %s\n' "$digest" "$archive" | shasum -a 256 -c - >/dev/null; then
    curl --fail --location --silent --show-error --retry 2 --max-time 120 \
        "https://codeload.github.com/quickjs-ng/quickjs/tar.gz/refs/tags/v$version" -o "$archive.part"
    printf '%s  %s\n' "$digest" "$archive.part" | shasum -a 256 -c -
    mv "$archive.part" "$archive"
fi
build="$cache/qjs-build-$version"
if ! test -x "$build/qjs"; then
    tar -xzf "$archive" -C "$cache"
    cmake -S "$cache/quickjs-$version" -B "$build" -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_OSX_DEPLOYMENT_TARGET=12.3 '-DCMAKE_OSX_ARCHITECTURES=arm64;x86_64'
    cmake --build "$build" --target qjs_exe --parallel 2
fi
install -m 755 "$build/qjs" "$target/qjs"
