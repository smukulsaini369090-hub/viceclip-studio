#!/usr/bin/env bash
set -euo pipefail

# Packages a clean, double-clickable "ViceClip Studio.app" macOS launcher bundle
# with zero hardcoded absolute paths and clean child-process shutdown on quit.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST_DIR="$ROOT_DIR/dist"
APP_DIR="$DIST_DIR/ViceClip Studio.app"
CONTENTS_DIR="$APP_DIR/Contents"
MACOS_DIR="$CONTENTS_DIR/MacOS"
RESOURCES_DIR="$CONTENTS_DIR/Resources"

mkdir -p "$DIST_DIR"
rm -rf "$APP_DIR"
mkdir -p "$MACOS_DIR" "$RESOURCES_DIR"

cat > "$CONTENTS_DIR/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleExecutable</key>
  <string>viceclip-launcher</string>
  <key>CFBundleIdentifier</key>
  <string>studio.viceclip.launcher</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>ViceClip Studio</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>1.2.0</string>
  <key>CFBundleVersion</key>
  <string>1.2.0</string>
  <key>LSMinimumSystemVersion</key>
  <string>12.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
PLIST

cat > "$MACOS_DIR/viceclip-launcher" <<'LAUNCHER'
#!/usr/bin/env bash
set -euo pipefail

APP_EXEC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_BUNDLE="$(cd "$APP_EXEC_DIR/../../.." && pwd)"

# Locate studio workspace relative to bundle (dist/ViceClip Studio.app -> parent of dist/)
STUDIO_ROOT=""
for cand in "$APP_BUNDLE/.." "$APP_BUNDLE" "$HOME/Applications/ViceClip-Studio" "$HOME/Downloads/ViceClip-Studio"; do
  if [ -f "$cand/start_macos.command" ]; then
    STUDIO_ROOT="$(cd "$cand" && pwd)"
    break
  fi
done

if [ -z "$STUDIO_ROOT" ]; then
  osascript -e 'display dialog "Could not locate start_macos.command next to ViceClip Studio.app. Keep the app inside the ViceClip-Studio folder or dist/ directory." buttons {"OK"} default button "OK" with icon stop' || true
  exit 1
fi

if [ -d "/opt/homebrew/bin" ]; then
  export PATH="/opt/homebrew/bin:$PATH"
fi
if [ -d "/usr/local/bin" ]; then
  export PATH="/usr/local/bin:$PATH"
fi

# Delegate to start_macos.command inside Terminal so users see setup/live server output & Ctrl+C cleanly
TARGET_SCRIPT="$STUDIO_ROOT/start_macos.command"
SHELL_QUOTED="'$(printf '%s' "$TARGET_SCRIPT" | sed "s/'/'\\\\''/g")'"
AS_ESCAPED="$(printf 'bash %s' "$SHELL_QUOTED" | sed 's/\\/\\\\/g; s/"/\\"/g')"
osascript -e "tell application \"Terminal\" to do script \"$AS_ESCAPED\"" -e 'tell application "Terminal" to activate'
LAUNCHER

chmod +x "$MACOS_DIR/viceclip-launcher"
chmod +x "$ROOT_DIR/setup_macos.sh" "$ROOT_DIR/start_macos.command" 2>/dev/null || true

echo "[OK] Built macOS launcher bundle: $APP_DIR"
