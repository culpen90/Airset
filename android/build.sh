#!/bin/bash
# Build the sideloadable APK using a persistent, private local signing identity.
set -euo pipefail
cd "$(dirname "$0")"
if [[ -z "${JAVA_HOME:-}" ]]; then
    for jdk in "$HOME"/.gradle/jdks/*/jdk-17*/Contents/Home; do
        if [[ -x "$jdk/bin/java" ]]; then export JAVA_HOME="$jdk"; break; fi
    done
fi
export ANDROID_HOME="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}}"
if [[ ! -f ../web/index.html ]]; then
    echo "Missing shared interface at web/index.html." >&2
    exit 1
fi
if [[ -z "${AIRSET_KEYSTORE:-}" ]]; then
    signing_dir="${ANDROID_USER_HOME:-$HOME/.android}/airset-signing"
    mkdir -p -m 700 "$signing_dir"
    export AIRSET_KEYSTORE="$signing_dir/airset.p12"
    if [[ ! -e "$signing_dir/password" ]]; then
        (umask 077; openssl rand -hex 32 > "$signing_dir/password")
    fi
    AIRSET_STORE_PASSWORD="$(cat "$signing_dir/password")"
    export AIRSET_STORE_PASSWORD
    if [[ ! -f "$AIRSET_KEYSTORE" ]]; then
        (umask 077; "${JAVA_HOME:+$JAVA_HOME/bin/}keytool" -genkeypair -keystore "$AIRSET_KEYSTORE" -storetype PKCS12 \
            -storepass:env AIRSET_STORE_PASSWORD -alias airset -keyalg RSA -keysize 3072 \
            -validity 10000 -dname "CN=Airset")
    fi
fi
./gradlew --console=plain :app:assembleRelease "$@"
mkdir -p ../dist
cp app/build/outputs/apk/release/app-release.apk ../dist/Airset.apk
