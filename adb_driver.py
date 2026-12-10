"""ADB input and screen capture helpers for the Beholder automation agent.

The driver deliberately contains no game-specific coordinates. Coordinates come from
OCR bounding boxes or an explicit calibration profile, which makes it resilient to
resolution changes and avoids blindly tapping an unknown screen.
"""
from __future__ import annotations

import io
import logging
import os
import subprocess
import time
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

LOG = logging.getLogger(__name__)
BBox = Tuple[int, int, int, int]


class ADBError(RuntimeError):
    """Raised when ADB is unavailable or a device command fails."""


@dataclass(frozen=True)
class ScreenFrame:
    image: Image.Image
    captured_at: float
    serial: str


class ADBDriver:
    """A small, timeout-protected ADB client. `serial` may be omitted for one device."""

    def __init__(self, serial: Optional[str] = None, adb_path: str = "adb",
                 command_timeout: float = 12.0, settle_seconds: float = 0.18):
        self.serial = serial or os.environ.get("ANDROID_SERIAL")
        self.adb_path = adb_path
        self.command_timeout = command_timeout
        self.settle_seconds = settle_seconds

    def _base(self) -> list[str]:
        args = [self.adb_path]
        if self.serial:
            args.extend(["-s", self.serial])
        return args

    def _run(self, args: Sequence[str], *, timeout: Optional[float] = None,
             check: bool = True, binary: bool = False):
        cmd = self._base() + list(args)
        try:
            result = subprocess.run(cmd, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE,
                                    timeout=timeout or self.command_timeout,
                                    check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ADBError(f"ADB command failed to run: {' '.join(cmd)}: {exc}") from exc
        if check and result.returncode:
            err = result.stderr.decode("utf-8", errors="replace").strip()
            raise ADBError(f"ADB returned {result.returncode}: {err or 'no error text'}")
        if binary:
            return result.stdout
        return result.stdout.decode("utf-8", errors="replace").strip()

    def wait_for_device(self, timeout: float = 120.0) -> None:
        self._run(["wait-for-device"], timeout=timeout)
        state = self._run(["get-state"])
        if state != "device":
            raise ADBError(f"ADB device is not ready (state={state!r})")

    def device_resolution(self) -> Tuple[int, int]:
        out = self._run(["shell", "wm", "size"])
        # `Physical size: 1280x720`; use the final match for override-aware output.
        import re
        matches = re.findall(r"(\d+)x(\d+)", out)
        if not matches:
            raise ADBError(f"Could not parse device resolution from {out!r}")
        return tuple(map(int, matches[-1]))  # type: ignore[return-value]

    def screenshot(self) -> ScreenFrame:
        """Capture PNG bytes directly through ADB's binary stdout (no temp file)."""
        raw = self._run(["exec-out", "screencap", "-p"], timeout=20.0, binary=True)
        try:
            image = Image.open(io.BytesIO(raw)).convert("RGB")
            image.load()
        except Exception as exc:
            raise ADBError(f"ADB screenshot was not a valid PNG ({len(raw)} bytes)") from exc
        return ScreenFrame(image=image, captured_at=time.time(), serial=self.serial or "default")

    @staticmethod
    def _coordinate(value: float, limit: int) -> int:
        value = int(round(value))
        if not 0 <= value < limit:
            raise ValueError(f"Tap coordinate {value} is outside [0, {limit})")
        return value

    def tap(self, x: int, y: int, *, wait: bool = True) -> None:
        width, height = self.device_resolution()
        x, y = self._coordinate(x, width), self._coordinate(y, height)
        self._run(["shell", "input", "tap", str(x), str(y)])
        if wait and self.settle_seconds:
            time.sleep(self.settle_seconds)

    def double_tap(self, x: int, y: int, interval: float = 0.10) -> None:
        self.tap(x, y, wait=False)
        time.sleep(max(0.04, interval))
        self.tap(x, y)

    def swipe(self, x1: int, y1: int, x2: int, y2: int,
              duration_ms: int = 350) -> None:
        width, height = self.device_resolution()
        coords = [self._coordinate(x1, width), self._coordinate(y1, height),
                  self._coordinate(x2, width), self._coordinate(y2, height)]
        self._run(["shell", "input", "swipe", *(str(v) for v in coords),
                   str(max(1, int(duration_ms)))])
        if self.settle_seconds:
            time.sleep(self.settle_seconds)

    def tap_element(self, bbox: BBox, *, inset: float = 0.5) -> None:
        """Tap the center of an (x1,y1,x2,y2) bounding box."""
        x1, y1, x2, y2 = bbox
        if x2 <= x1 or y2 <= y1:
            raise ValueError(f"Invalid bounding box: {bbox}")
        self.tap(round(x1 + (x2 - x1) * inset), round(y1 + (y2 - y1) * inset))

    def tap_and_confirm(self, x: int, y: int, *, confirm_timeout: float = 2.5,
                        change_threshold: float = 2.5) -> bool:
        """Tap and report whether the screen visibly changed; never retries blindly."""
        before = np.asarray(self.screenshot().image, dtype=np.int16)
        self.tap(x, y)
        deadline = time.monotonic() + confirm_timeout
        while time.monotonic() < deadline:
            time.sleep(0.25)
            after = np.asarray(self.screenshot().image, dtype=np.int16)
            if before.shape != after.shape:
                return True
            # Mean absolute RGB delta. This is confirmation, not semantic validation.
            if float(np.mean(np.abs(before - after))) >= change_threshold:
                return True
        return False

    def tap_element_and_confirm(self, bbox: BBox, **kwargs) -> bool:
        x1, y1, x2, y2 = bbox
        return self.tap_and_confirm(round((x1 + x2) / 2), round((y1 + y2) / 2), **kwargs)

    def keyevent(self, key: str) -> None:
        allowed = {"BACK", "HOME", "ENTER", "ESC"}
        normalized = key.upper()
        if normalized not in allowed:
            raise ValueError(f"Unsupported key event: {key}")
        self._run(["shell", "input", "keyevent", normalized])

    def type_text(self, text: str) -> None:
        """Type simple ASCII text using Android's input command."""
        safe = text.replace(" ", "%s")
        if any(ord(ch) > 127 for ch in safe):
            raise ValueError("ADB input text only supports ASCII; use the on-screen keyboard")
        self._run(["shell", "input", "text", safe])

    def install_apk(self, path: str) -> None:
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        self._run(["install", "-r", path], timeout=300.0)

    def launch_package(self, package: str) -> None:
        if not package or any(c.isspace() for c in package):
            raise ValueError("A valid Android package name is required")
        self._run(["shell", "monkey", "-p", package, "-c",
                   "android.intent.category.LAUNCHER", "1"], timeout=30.0)

    def device_list(self) -> str:
        return self._run(["devices", "-l"])
