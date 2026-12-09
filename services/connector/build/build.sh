#!/usr/bin/env bash
# Builds the connector download for the computer it runs on (CI runs it on Windows, Mac and Linux).
#   services/connector/build/build.sh <platform id: windows | mac-arm64 | mac-x64 | linux-x64>
# Output: services/connector/dist/<the file named in manifest.json>
set -euo pipefail
P="$1"
cd "$(dirname "$0")/.."
rm -rf build/work dist
common=(--noconfirm --clean --log-level WARN --workpath build/work --specpath build/work --collect-submodules av --name DineCaptainConnector dcconnector.py)
case "$P" in
  windows)
    pyinstaller --onefile --noconsole "${common[@]}"
    mv dist/DineCaptainConnector.exe dist/DineCaptainConnector-windows-x64.exe
    dist/DineCaptainConnector-windows-x64.exe --version ;;
  linux-x64)
    pyinstaller --onefile "${common[@]}"
    mv dist/DineCaptainConnector dist/DineCaptainConnector-linux-x64
    dist/DineCaptainConnector-linux-x64 --version ;;
  mac-*)
    pyinstaller --windowed --osx-bundle-identifier com.dinecaptain.connector "${common[@]}"
    app="dist/DineCaptain Connector.app"
    mv dist/DineCaptainConnector.app "$app"
    # A background helper: no Dock icon that would look frozen while it runs.
    plutil -insert LSUIElement -bool true "$app/Contents/Info.plist"
    plutil -replace CFBundleName -string "DineCaptain Connector" "$app/Contents/Info.plist"
    codesign --force --deep --sign - "$app"   # ad-hoc: Apple chips refuse to run unsigned code
    "$app/Contents/MacOS/DineCaptainConnector" --version
    (cd dist && ditto -c -k --keepParent "DineCaptain Connector.app" "DineCaptainConnector-$P.zip")
    rm -rf "$app" dist/DineCaptainConnector ;;
  *) echo "unknown platform $P"; exit 2 ;;
esac
ls -la dist
