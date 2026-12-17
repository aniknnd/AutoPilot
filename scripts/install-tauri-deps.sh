#!/usr/bin/env bash
# One-time Tauri 2 system dependencies for Ubuntu/Debian (needs sudo).
set -euo pipefail
sudo apt-get update
sudo apt-get install -y \
  build-essential curl wget file libssl-dev \
  libwebkit2gtk-4.1-dev libgtk-3-dev libsoup-3.0-dev \
  librsvg2-dev libayatana-appindicator3-dev libxdo-dev
echo "Tauri system dependencies installed."
