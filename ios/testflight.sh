#!/usr/bin/env bash
# Archive Tabi and upload it to App Store Connect for TestFlight, using the Apple account signed in to Xcode.
# Build number = number of commits, so every upload from a new commit is unique.
#   ./testflight.sh            archive + upload
#   ./testflight.sh archive    archive only (also registers the bundle ID / profiles)
set -euo pipefail
cd "$(dirname "$0")"
xcodegen -q
BUILD=$(git rev-list --count HEAD)
ARCHIVE=build/Tabi.xcarchive
rm -rf "$ARCHIVE" build/export
xcodebuild -project Tabi.xcodeproj -scheme Tabi -configuration Release -destination 'generic/platform=iOS' \
  -archivePath "$ARCHIVE" -allowProvisioningUpdates CURRENT_PROJECT_VERSION="$BUILD" -quiet archive
echo "archived build $BUILD"
[ "${1:-}" = archive ] && exit 0
cat > build/ExportOptions.plist <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>method</key><string>app-store-connect</string>
  <key>destination</key><string>upload</string>
  <key>teamID</key><string>3K5B66R38Z</string>
  <key>signingStyle</key><string>automatic</string>
  <key>manageAppVersionAndBuildNumber</key><false/>
  <key>testFlightInternalTestingOnly</key><false/>
</dict></plist>
PLIST
# Sign with Xcode's cloud-managed distribution cert. A Mac may also have a keychain of its own holding another
# "Apple Distribution" identity: automatic signing would pick that one, and codesign fails on its locked keychain
# (errSecInternalComponent). Name it in Local.xcconfig (HIDE_KEYCHAIN = part of its file name, not in the repo)
# or the environment, and it is hidden from the search list meanwhile.
# Arrays, one path per element: a version that kept the list in one string once restored it as a single
# bogus path, which hid the login keychain (and every signing identity) until it was set right by hand.
HIDE=${HIDE_KEYCHAIN:-$(sed -nE 's/^HIDE_KEYCHAIN *= *//p' Local.xcconfig 2>/dev/null || true)}
KEYCHAINS=(); VISIBLE=()
while IFS= read -r k; do
  KEYCHAINS+=("$k")
  if [ -n "$HIDE" ] && [[ $k == *"$HIDE"* ]]; then continue; fi
  VISIBLE+=("$k")
done < <(security list-keychains -d user | sed -e 's/^[[:space:]]*"//' -e 's/"$//')
[ "${#VISIBLE[@]}" -gt 0 ] || { echo "no keychain left to sign with" >&2; exit 1; }
trap 'security list-keychains -d user -s "${KEYCHAINS[@]}"' EXIT
security list-keychains -d user -s "${VISIBLE[@]}"
xcodebuild -exportArchive -archivePath "$ARCHIVE" -exportOptionsPlist build/ExportOptions.plist \
  -exportPath build/export -allowProvisioningUpdates -quiet
echo "uploaded build $BUILD; it appears in TestFlight after Apple finishes processing (about 5-15 min)"
