#!/bin/bash
# Prepare the recorder's own WSL distribution. Run as root inside it:
#   wsl -d recordsite -u root -- bash env/setup.sh
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -yq --no-install-recommends \
    ca-certificates curl gnupg xvfb x11-utils pulseaudio \
    pulseaudio-utils ffmpeg mkvtoolnix python3 fonts-liberation \
    fonts-noto-core fonts-noto-cjk dbus-x11
curl -fsSL https://dl.google.com/linux/linux_signing_key.pub \
    | gpg --dearmor --yes -o /usr/share/keyrings/google-chrome.gpg
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/google-chrome.gpg] https://dl.google.com/linux/chrome/deb/ stable main" \
    > /etc/apt/sources.list.d/google-chrome.list
apt-get update -q
apt-get install -yq google-chrome-stable
id recorder >/dev/null 2>&1 || useradd -m -s /bin/bash recorder
# Chrome's sign-ins live in this account's home, readable by it alone.
chmod 700 /home/recorder
printf '[user]\ndefault=recorder\n[boot]\nsystemd=false\n' > /etc/wsl.conf
google-chrome --version
echo "recordsite environment ready"
