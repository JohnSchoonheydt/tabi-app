#!/bin/sh
# Xcode Cloud runs this after cloning: write the server address from the workflow's environment variable
# TABI_SERVER (https://…) into Local.xcconfig, which Tabi.xcconfig includes. Without it the build stops.
set -eu
if [ -z "${TABI_SERVER:-}" ]; then
  echo "error: set TABI_SERVER (the chat server's https address) in the Xcode Cloud workflow's environment variables" >&2
  exit 1
fi
printf 'TABI_SERVER = %s\n' "$(printf '%s' "$TABI_SERVER" | sed 's#//#/$()/#')" > "$(dirname "$0")/../Local.xcconfig"
echo "Local.xcconfig: TABI_SERVER set"
