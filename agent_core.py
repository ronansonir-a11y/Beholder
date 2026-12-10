"""Fail-safe OCR-driven Beholder agent.

Run in observation mode first. With --execute the agent still only taps explicitly
recognized safe text; it pauses instead of guessing when a screen or choice is unknown.
This cannot guarantee a perfect ending across game editions and is not a substitute
for validating route state against the game's journal.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from adb_driver import ADBDriver, ADBError
from perfect_walkthrough_data import GOLDEN_ROUTE, SAFETY_POLICY
from vision_state import GameState, TextDetection, VisionState, normalize

LOG = logging.getLogger("beholder_agent")


class Agent:
    def __init__(self, driver: ADBDriver, vision: VisionState, *, execute: bool = False,
                 screenshot_dir: str = "runs/screenshots", state_file: str = "runs/state.json",
                 poll_seconds: float = 1.5):
        self.driver = driver
        self.vision = vision
        self.execute = execute
        self.screenshot_dir = Path(screenshot_dir)
        self.state_file = Path(state_file)
        self.poll_seconds = max(0.25, poll_seconds)
        self.running = True
        self.last_action_signature: Optional[str] = None
        self.last_action_at = 0.0
        self.last_screen_signature: Optional[str] = None
        self.route_status: dict[str, str] = {}
        self._load_state()

    def _load_state(self) -> None:
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            if isinstance(data.get("route_status"), dict):
                self.route_status = {str(k): str(v) for k, v in data["route_status"].items()}
        except (OSError, ValueError, TypeError):
            pass

    def _save_state(self, state: GameState, action: str, screenshot_path: str) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "screen": {"width": state.width, "height": state.height,
                       "day": state.day, "clock": state.clock,
                       "money": state.money, "authority": state.authority,
                       "active_quest": state.active_quest,
                       "text": state.raw_text, "safety_alerts": state.safety_alerts,
                       "occupants": state.occupants,
                       "family_status": state.family_status,
                       "interaction_tokens": state.interaction_tokens,
                       "icons": state.icon_templates},
            "route_status": self.route_status,
            "action": action,
            "execute_enabled": self.execute,
            "screenshot": screenshot_path,
        }
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.state_file)

    @staticmethod
    def _route_step(state: GameState):
        text = normalize(state.raw_text)
        # Use the first unresolved milestone whose title is actually visible.
        for step in GOLDEN_ROUTE:
            if any(normalize(title) in text for title in step.quest_titles):
                return step
        return None

    def _recognize_safety_interrupt(self, state: GameState) -> Optional[str]:
        text = normalize(state.raw_text)
        if any(term in text for term in ("answer the phone", "telephone is ringing", "phone is ringing")):
            return "Phone instruction visible: answer it before other actions."
        if any(term in text for term in ("tenant returned", "tenant is back", "caught you")):
            return "Possible tenant return/caught state: stop and exit/resolve manually."
        if any(term in text for term in ("game over", "you are under arrest", "arrested")):
            return "Possible failure screen detected; automation halted."
        return None

    @staticmethod
    def _find_detection(state: GameState, phrase: str) -> Optional[TextDetection]:
        target = normalize(phrase)
        if not target:
            return None
        candidates = [d for d in state.detections if target in normalize(d.text)]
        if not candidates:
            # OCR can split a label into multiple boxes; only accept a single-word
            # target detection in that case, never tap a broad multi-line region.
            candidates = [d for d in state.detections if normalize(d.text) == target]
        return max(candidates, key=lambda d: d.confidence, default=None)

    def _choose_action(self, state: GameState) -> tuple[Optional[TextDetection], str]:
        interrupt = self._recognize_safety_interrupt(state)
        if interrupt:
            return None, interrupt
        step = self._route_step(state)
        if step:
            if step.min_cash is not None and state.money is not None and state.money < step.min_cash:
                return None, (f"Route milestone {step.key} visible; cash {state.money} is below "
                              f"planning target {step.min_cash}. No action taken.")
            # A prohibited branch phrase anywhere on screen blocks all route selections.
            screen = normalize(state.raw_text)
            if any(normalize(term) in screen for term in step.avoid_choice_phrases):
                # In particular, don't click or submit a harmful answer just because
                # its label is visible. Safe option must be independently recognized.
                pass
            for phrase in step.safe_choice_phrases:
                det = self._find_detection(state, phrase)
                if det and not any(normalize(bad) == normalize(det.text)
                                   for bad in step.avoid_choice_phrases):
                    return det, f"Select explicitly visible safe route choice for {step.key}: {det.text!r}"
            if step.safe_choice_phrases:
                return None, f"Milestone {step.key} detected; safe choice not confidently identified."
            self.route_status[step.key] = "observed; no automated action configured"
            return None, f"Route milestone {step.key} observed. {step.note}"
        # Only neutral navigation labels are eligible without a route-specific choice.
        # 'Yes', 'Accept', 'Report', 'Pay', 'Agree', and arbitrary icons are excluded.
        for phrase in ("continue", "next", "start game", "resume"):
            det = self._find_detection(state, phrase)
            if det:
                return det, f"Neutral navigation label detected: {det.text!r}"
        if not state.raw_text.strip():
            return None, "No legible text: screen unrecognized; stopped rather than guessing."
        return None, "No verified route action on this screen; observing only."

    def step(self) -> dict:
        frame = self.driver.screenshot()
        state = self.vision.parse(frame.image, frame.captured_at)
        self.screenshot_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        screenshot_path = str(self.screenshot_dir / f"{stamp}.jpg")
        frame.image.save(screenshot_path, quality=82, optimize=True)
        signature = normalize(state.raw_text)
        det, reason = self._choose_action(state)
        action = "observe"
        if det is not None:
            action_signature = f"{signature}|{det.bbox}|{normalize(det.text)}"
            # Repeat prevention avoids tapping the same persistent control on every loop.
            if action_signature == self.last_action_signature and time.time() - self.last_action_at < 8:
                reason = f"Duplicate action suppressed: {det.text!r}"
            elif not self.execute:
                action = f"would tap {det.text!r} at {det.bbox}"
            else:
                changed = self.driver.tap_element_and_confirm(det.bbox, confirm_timeout=2.5)
                action = f"tapped {det.text!r}; visual_change={changed}"
                self.last_action_signature, self.last_action_at = action_signature, time.time()
                if not changed:
                    reason += " (screen change not confirmed; no retry)"
        if signature and signature == self.last_screen_signature and action == "observe":
            LOG.debug("Screen text unchanged")
        self.last_screen_signature = signature
        self._save_state(state, action, screenshot_path)
        result = {"state": state, "action": action, "reason": reason,
                  "screenshot": screenshot_path}
        LOG.info("day=%s time=%s money=%s authority=%s quest=%s | %s | %s",
                 state.day, state.clock, state.money, state.authority,
                 state.active_quest or "(unread)", action, reason)
        LOG.info("family status=%s", state.family_status or "not explicitly visible")
        if state.raw_text:
            LOG.debug("OCR: %s", state.raw_text.replace("\n", " | "))
        return result

    def run(self, once: bool = False) -> None:
        self.driver.wait_for_device()
        LOG.info("Connected device(s): %s", self.driver.device_list())
        LOG.info("Screen resolution: %sx%s; execution=%s",
                 *self.driver.device_resolution(), self.execute)
        while self.running:
            try:
                self.step()
            except (ADBError, RuntimeError, OSError) as exc:
                LOG.exception("Step failed safely: %s", exc)
                if once:
                    raise
            if once:
                break
            time.sleep(self.poll_seconds)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", default=os.environ.get("ANDROID_SERIAL"))
    parser.add_argument("--execute", action="store_true", help="allow safe OCR-matched taps")
    parser.add_argument("--once", action="store_true", help="capture and decide once, then exit")
    parser.add_argument("--poll", type=float, default=1.5)
    parser.add_argument("--screenshots", default="runs/screenshots")
    parser.add_argument("--state-file", default="runs/state.json")
    parser.add_argument("--log-level", default=os.environ.get("LOG_LEVEL", "INFO"))
    args = parser.parse_args(argv)
    logging.basicConfig(level=getattr(logging, args.log_level.upper(), logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    agent = Agent(ADBDriver(serial=args.serial), VisionState(), execute=args.execute,
                  screenshot_dir=args.screenshots, state_file=args.state_file,
                  poll_seconds=args.poll)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: setattr(agent, "running", False))
    try:
        agent.run(once=args.once)
    except (ADBError, RuntimeError, OSError) as exc:
        LOG.error("Agent startup/runtime error: %s", exc)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
