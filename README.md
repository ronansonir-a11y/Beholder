# Beholder Android automation (Colab / ADB)

This repository contains a conservative OCR-driven Python agent and a Colab setup path for the original **Beholder** game. It is not a verified speedrun or a guaranteed 100% perfect-playthrough bot. Editions, updates, device aspect ratios, quest timers and dialogue wording differ; there is no official machine-readable quest API. The agent therefore refuses unknown screens and uncertain choices rather than claiming success or making irreversible guesses.

## Files

- `setup_colab.sh` — installs Ubuntu dependencies (QEMU, Xvfb, ADB, Tesseract, OpenCV/EasyOCR Python packages), starts Xvfb, starts an Android SDK AVD or Android-x86 QEMU guest, installs the APK from Drive, and tries to launch it.
- `adb_driver.py` — ADB screenshot capture, validated touch/swipe/key input, package launch/install, and visual-change confirmation.
- `vision_state.py` — Tesseract OCR with screen-coordinate detections, HUD parsing, optional OpenCV icon template matching, and conservative state observations.
- `perfect_walkthrough_data.py` — an edition-aware, milestone-based route policy for protecting Martha, Anna and Patrick. It explicitly records where costs/branch outcomes vary.
- `agent_core.py` — polling state machine, logs, screenshot/state artifacts and safe OCR-matched actions.
- `Beholder_Colab.ipynb` — Drive mount, repository clone, setup, and live screenshot/log loop.

## Colab quick start

1. Upload the legally obtained APK to `MyDrive/Beholder_AI/Beholder.apk`.
2. Provide either an already configured Android SDK x86_64 AVD (`BEHOLDER_AVD` and `ANDROID_SDK_ROOT`) or a bootable Android-x86 qcow2 at `MyDrive/Beholder_AI/android-x86.qcow2`. The QEMU guest image must have `adbd` listening on TCP port 5555. Colab environments do not reliably provide KVM; QEMU TCG can be very slow.
3. Open `Beholder_Colab.ipynb` in Colab and run the cells in order. `BEHOLDER_REPO_URL` and `BEHOLDER_REPO_REF` can select a repository/ref. For nonstandard paths, set `APK_PATH`, `ANDROID_X86_IMAGE`, `ANDROID_SERIAL` or `GAME_PACKAGE` in the runtime environment before setup.
4. The agent cell defaults to `EXECUTE = False`. Verify the screenshot, OCR and device state before setting it to `True`. Interrupt the cell to stop. Artifacts are written under `runs/`.

The setup script does not download proprietary game files or an Android system image. Google Drive is used only for the user-provided APK and optional guest disk. If setup cannot identify the APK package, it installs the APK but leaves it at the launcher; set `GAME_PACKAGE` to launch it.

## Local use

Install Android platform-tools, Tesseract and Python requirements, connect an Android device/emulator, then:

```bash
python3 -m pip install -r requirements.txt
adb devices
python3 agent_core.py                 # observation-only, continuous
python3 agent_core.py --once          # one observation/decision
python3 agent_core.py --execute       # allow only the guarded OCR-based taps
```

Set `ANDROID_SERIAL` or pass `--serial`. `--execute` does not mean unrestricted play: only neutral navigation labels and explicit safe text in the route data can be selected. Reports, payment choices, apartment entry, ambiguous dialogues and unsupported screens require human handling. The current occupancy parser only trusts explicit textual occupancy; it does not infer absence from a room image. No unsafe search action is automatically issued.

## Route facts and limitations

The route data captures broad, cross-guide milestones: treat Martha promptly (guides report a first $20,000 treatment and a later medicine), preserve the doctor route where applicable, support Patrick's study/date and abroad branches, and do **not** tell Danton that Grubic is a government agent if preserving Anna. The amount and precise choice vary by edition; follow the active in-game task and journal over planning figures. The ending should be verified from the journal/epilogue, not inferred from a button tap.

Safe execution defaults are intentionally restrictive. OCR misspellings, localization, dynamic UI layout, phone calls and tenant-return events can defeat visual parsing. Game state cannot be reliably read from a screenshot alone. Save often and supervise every run. This code does not promise the requested 100% ending.
