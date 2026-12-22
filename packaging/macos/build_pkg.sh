#!/usr/bin/env bash
# Wrap RomMArcade.app in the installer the updater downloads and opens.
# Usage: build_pkg.sh <RomMArcade.app> <output folder>
set -euo pipefail
app=$1
out=$2
version=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$app/Contents/Info.plist")
minimum=$(/usr/libexec/PlistBuddy -c 'Print :LSMinimumSystemVersion' "$app/Contents/Info.plist")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

mkdir -p "$work/root/Applications" "$out"
ditto "$app" "$work/root/Applications/RomMArcade.app"
# By default Installer updates any copy of the app it can find, wherever that
# is, instead of the one in /Applications.
pkgbuild --analyze --root "$work/root" "$work/components.plist" > /dev/null
/usr/libexec/PlistBuddy -c 'Set :0:BundleIsRelocatable false' "$work/components.plist"
pkgbuild --root "$work/root" --component-plist "$work/components.plist" \
  --identifier com.rommarcade.desktop --version "$version" "$work/app.pkg"

# Without hostArchitectures, Installer asks an Apple silicon Mac for Rosetta.
cat > "$work/distribution.xml" <<XML
<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="1">
  <title>RomMArcade</title>
  <options customize="never" require-scripts="false" hostArchitectures="arm64,x86_64"/>
  <domains enable_localSystem="true"/>
  <volume-check><allowed-os-versions><os-version min="$minimum"/></allowed-os-versions></volume-check>
  <choices-outline><line choice="app"/></choices-outline>
  <choice id="app"><pkg-ref id="com.rommarcade.desktop"/></choice>
  <pkg-ref id="com.rommarcade.desktop" version="$version">app.pkg</pkg-ref>
</installer-gui-script>
XML
productbuild --distribution "$work/distribution.xml" --package-path "$work" \
  "$out/RomMArcade-$version-macos-universal.pkg"
