#!/usr/bin/env bash
# Prepare a Colab Ubuntu 22.04 runtime, start a headless Android device, and install APK.
# Mount Google Drive in the notebook before running this script.
set -Eeuo pipefail

log() { printf '[setup] %s\n' "$*"; }
die() { printf '[setup] ERROR: %s\n' "$*" >&2; exit 1; }

if [[ -r /etc/os-release ]]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  if [[ "${ID:-}" != ubuntu || "${VERSION_ID:-}" != 22.04 ]]; then
    log "Detected ${PRETTY_NAME:-unknown}; continuing (Ubuntu 22.04 is the tested target)."
  fi
fi

export DEBIAN_FRONTEND=noninteractive
log "Installing system dependencies (QEMU, Xvfb, ADB, Tesseract, Python build tools)..."
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
  qemu-system-x86 qemu-utils xvfb x11-utils android-tools-adb \
  tesseract-ocr tesseract-ocr-eng python3 python3-pip python3-venv \
  python3-dev libgl1 libglib2.0-0 libsm6 libxext6 libxrender1 \
  ca-certificates curl unzip procps > /dev/null
# aapt is optional on minimal Ubuntu images; explicit GAME_PACKAGE remains supported.
apt-get install -y -qq --no-install-recommends aapt > /dev/null 2>&1 || \
  log "Optional aapt package unavailable; set GAME_PACKAGE to auto-launch the APK."

cd "$(dirname "$(realpath "$0")")"
log "Installing Python requirements..."
python3 -m pip install --upgrade pip
python3 -m pip install -r requirements.txt

# Keep Xvfb and its DISPLAY value available to this process. The notebook separately
# sets DISPLAY=:99 for its own Python kernel after invoking this script.
export DISPLAY="${DISPLAY:-:99}"
if ! pgrep -af 'Xvfb :99 ' >/dev/null; then
  nohup Xvfb :99 -screen 0 1280x720x24 -nolisten tcp \
    > /tmp/beholder-xvfb.log 2>&1 < /dev/null &
  echo $! > /tmp/beholder-xvfb.pid
fi
for _ in $(seq 1 40); do
  if xdpyinfo -display "$DISPLAY" >/dev/null 2>&1; then break; fi
  sleep 0.25
done
xdpyinfo -display "$DISPLAY" >/dev/null 2>&1 || die "Xvfb did not start; see /tmp/beholder-xvfb.log"
log "Virtual display ready at $DISPLAY (1280x720x24)."

APK_PATH="${APK_PATH:-/content/drive/MyDrive/Beholder_AI/Beholder.apk}"
[[ -f "$APK_PATH" ]] || die "Game APK not found at '$APK_PATH'. Mount Drive and put Beholder.apk there."

ANDROID_SERIAL="${ANDROID_SERIAL:-127.0.0.1:5555}"
export ANDROID_SERIAL

# Preferred option: an Android SDK emulator and an already-created AVD.
EMULATOR_BIN="${ANDROID_EMULATOR:-}"
if [[ -z "$EMULATOR_BIN" ]]; then
  for candidate in "${ANDROID_SDK_ROOT:-}/emulator/emulator" \
                   "${ANDROID_HOME:-}/emulator/emulator" \
                   "$(command -v emulator 2>/dev/null || true)"; do
    if [[ -n "$candidate" && -x "$candidate" ]]; then EMULATOR_BIN="$candidate"; break; fi
  done
fi

if [[ -n "$EMULATOR_BIN" ]]; then
  AVD_NAME="${BEHOLDER_AVD:-}"
  if [[ -z "$AVD_NAME" ]]; then
    AVD_NAME="$("$EMULATOR_BIN" -list-avds 2>/dev/null | head -n1 || true)"
  fi
  [[ -n "$AVD_NAME" ]] || die "Android SDK emulator found at $EMULATOR_BIN, but no AVD exists. Create an x86_64 AVD with a system image and set BEHOLDER_AVD."
  if ! pgrep -af "emulator.*-avd[[:space:]]+$AVD_NAME" >/dev/null; then
    log "Starting Android SDK AVD '$AVD_NAME' headlessly..."
    nohup "$EMULATOR_BIN" -avd "$AVD_NAME" -port 5554 \
      -no-window -no-audio -no-boot-anim -gpu swiftshader_indirect \
      -camera-back none -camera-front none -no-snapshot-save \
      > /tmp/beholder-emulator.log 2>&1 < /dev/null &
    echo $! > /tmp/beholder-emulator.pid
  else
    log "Android SDK AVD '$AVD_NAME' is already running."
  fi
  # Emulator console port 5554 exposes ADB on 5555; connect is idempotent.
  adb connect "$ANDROID_SERIAL" >/dev/null || true
else
  # QEMU fallback for Android-x86. Supply a bootable qcow2 disk in Drive or via
  # ANDROID_X86_IMAGE. The image must have ADB over TCP enabled on guest port 5555.
  ANDROID_X86_IMAGE="${ANDROID_X86_IMAGE:-/content/drive/MyDrive/Beholder_AI/android-x86.qcow2}"
  [[ -f "$ANDROID_X86_IMAGE" ]] || die "No Android SDK emulator/AVD was found and QEMU guest image is missing: '$ANDROID_X86_IMAGE'. Provide a bootable Android-x86 qcow2 with adbd listening on TCP 5555 (or configure Android SDK emulator + AVD)."
  QEMU_BIN="$(command -v qemu-system-x86_64 || command -v qemu-system-x86 || true)"
  [[ -n "$QEMU_BIN" ]] || die "QEMU x86 system emulator is unavailable."
  if ! pgrep -af 'qemu-system-x86.*beholder' >/dev/null; then
    log "Starting Android-x86 disk in headless QEMU with ADB port forwarding..."
    nohup "$QEMU_BIN" -name beholder-android -m "${ANDROID_RAM_MB:-4096}" \
      -smp "${ANDROID_CPUS:-2}" -accel tcg,thread=multi -cpu max \
      -drive "file=$ANDROID_X86_IMAGE,if=virtio,format=qcow2" \
      -netdev user,id=net0,hostfwd=tcp::5555-:5555 \
      -device virtio-net-pci,netdev=net0 -display none -serial none -monitor none \
      > /tmp/beholder-qemu.log 2>&1 < /dev/null &
    echo $! > /tmp/beholder-qemu.pid
  fi
  adb connect "$ANDROID_SERIAL" >/dev/null || true
fi

log "Waiting for Android device at $ANDROID_SERIAL..."
for _ in $(seq 1 120); do
  if adb connect "$ANDROID_SERIAL" >/dev/null 2>&1 && adb -s "$ANDROID_SERIAL" get-state 2>/dev/null | grep -qx device; then
    break
  fi
  sleep 2
done
adb -s "$ANDROID_SERIAL" get-state 2>/dev/null | grep -qx device \
  || die "Android did not become ADB-ready within 240 seconds. Inspect /tmp/beholder-emulator.log or /tmp/beholder-qemu.log."

log "Installing game APK: $APK_PATH"
adb -s "$ANDROID_SERIAL" install -r "$APK_PATH"
GAME_PACKAGE="${GAME_PACKAGE:-$(aapt dump badging "$APK_PATH" 2>/dev/null | awk -F"'" '/^package:/{print $2; exit}')}"
if [[ -n "$GAME_PACKAGE" ]]; then
  printf '%s\n' "$GAME_PACKAGE" > /tmp/beholder_game_package
  log "Launching installed game package '$GAME_PACKAGE'..."
  adb -s "$ANDROID_SERIAL" shell monkey -p "$GAME_PACKAGE" \
    -c android.intent.category.LAUNCHER 1 >/dev/null || \
    log "Automatic launch failed; start the game from Android's launcher."
else
  log "Could not read APK package name with aapt; game is installed but not launched."
fi
log "Setup complete. ADB device: $ANDROID_SERIAL"
adb -s "$ANDROID_SERIAL" shell wm size || true
