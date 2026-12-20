#!/bin/bash
# Turn the daily run on or off (macOS launchd).
#   scripts/daily.sh on [HH:MM]   run every day at that time (default 09:00), then notify you
#   scripts/daily.sh off          stop the daily run
#   scripts/daily.sh status
# Run "on" again after moving this folder, so the schedule points at the new place.
set -euo pipefail

LABEL="local.internship-finder.daily"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

case "${1:-status}" in
  on)
    TIME="${2:-09:00}"
    HOUR=$((10#${TIME%%:*})); MIN=$((10#${TIME##*:}))
    mkdir -p "$HOME/Library/LaunchAgents" "$ROOT/data"
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$ROOT/.venv/bin/python</string>
    <string>-m</string><string>finder</string><string>run</string><string>--digest</string>
  </array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>$HOUR</integer><key>Minute</key><integer>$MIN</integer></dict>
  <key>StandardOutPath</key><string>$ROOT/data/daily.log</string>
  <key>StandardErrorPath</key><string>$ROOT/data/daily.log</string>
</dict>
</plist>
EOF
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    printf 'Daily run on at %02d:%02d. Digests: %s/data/profiles/<name>/digest.md\n' "$HOUR" "$MIN" "$ROOT"
    ;;
  off)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "Daily run off."
    ;;
  status)
    if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then echo "Daily run is on ($PLIST)"; else echo "Daily run is off."; fi
    ;;
  *) echo "usage: $0 on [HH:MM] | off | status"; exit 1 ;;
esac
