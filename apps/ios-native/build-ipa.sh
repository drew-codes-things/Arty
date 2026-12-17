#!/bin/bash
set -euo pipefail

folder="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
requested_dir="${ARTY_BUILD_DIR:-$folder/build}"
mkdir -p "$requested_dir"
build_dir="$(cd "$requested_dir" && pwd)"
archive="$build_dir/Arty.xcarchive"
ipa="$build_dir/Arty-unsigned.ipa"

developer_dir="$(xcode-select -p 2>/dev/null || true)"
case "$developer_dir" in
  ""|*/CommandLineTools*)
    echo "Full Xcode is required. xcode-select -p points at '${developer_dir:-nothing}'." >&2
    echo "Install Xcode from the App Store, open it once, then run: sudo xcode-select -s /Applications/Xcode.app/Contents/Developer" >&2
    exit 1
    ;;
esac

if ! xcodebuild -version >/dev/null 2>&1; then
  echo "xcodebuild did not run. Open Xcode once and accept its licence (sudo xcodebuild -license accept)." >&2
  exit 1
fi

rm -rf "$archive" "$build_dir/Payload" "$ipa"
mkdir -p "$build_dir"

xcodebuild archive \
  -project "$folder/Arty.xcodeproj" \
  -scheme Arty \
  -configuration Release \
  -sdk iphoneos \
  -destination 'generic/platform=iOS' \
  -archivePath "$archive" \
  CODE_SIGNING_ALLOWED=NO \
  CODE_SIGNING_REQUIRED=NO \
  CODE_SIGN_IDENTITY=""

app="$archive/Products/Applications/Arty.app"
if [ ! -d "$app" ]; then
  echo "The archive has no Arty.app at $app." >&2
  exit 1
fi

mkdir -p "$build_dir/Payload"
cp -R "$app" "$build_dir/Payload/Arty.app"
(cd "$build_dir" && zip -qry "$ipa" Payload)
rm -rf "$build_dir/Payload"
echo "$ipa"
