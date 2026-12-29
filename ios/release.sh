#!/usr/bin/env bash
# Release Tabi to TestFlight: set the version, regenerate the committed Xcode project, commit, tag vX.Y.Z, push.
# The tag push starts the Xcode Cloud workflow "TestFlight", which archives the app and hands the build to the
# internal testers. Pushing to main alone builds nothing.
#   ./release.sh 1.0.1
# RELEASE_NOTE, if set, is added to the commit message as a second paragraph.
set -euo pipefail
cd "$(dirname "$0")"
V=${1:?usage: ./release.sh X.Y.Z}
[[ $V =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "version must look like 1.0.1" >&2; exit 1; }
[ "$(git branch --show-current)" = main ] || { echo "releases are tagged on main" >&2; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "commit or stash your changes first" >&2; exit 1; }
git fetch -q origin main --tags
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || { echo "main and origin/main differ: pull or push first" >&2; exit 1; }
if git rev-parse -q --verify "refs/tags/v$V" >/dev/null; then echo "tag v$V already exists" >&2; exit 1; fi
sed -i '' -E "s/^( *MARKETING_VERSION: ).*/\1\"$V\"/" project.yml
grep -q "MARKETING_VERSION: \"$V\"" project.yml || { echo "could not set the version in project.yml" >&2; exit 1; }
xcodegen -q
git add project.yml Tabi.xcodeproj Tabi/Info.plist
git commit -q -m "Tabi $V" ${RELEASE_NOTE:+-m "$RELEASE_NOTE"}
git tag "v$V"
git push -q origin main "v$V"
echo "pushed v$V: Xcode Cloud builds it now; it shows up in TestFlight a few minutes later."
