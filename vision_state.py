"""OCR and lightweight visual feature extraction for Beholder screens.

OCR detections are retained with coordinates. Game state is intentionally represented
as observations rather than guesses; unknown screens never imply an action.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

import numpy as np
from PIL import Image, ImageOps, ImageEnhance

LOG = logging.getLogger(__name__)

try:
    import pytesseract
    from pytesseract import Output
except ImportError:  # The error is surfaced cleanly when OCR is requested.
    pytesseract = None
    Output = None


@dataclass(frozen=True)
class TextDetection:
    text: str
    confidence: float
    bbox: tuple[int, int, int, int]


@dataclass
class GameState:
    captured_at: float
    width: int
    height: int
    detections: list[TextDetection] = field(default_factory=list)
    raw_text: str = ""
    day: Optional[int] = None
    clock: Optional[str] = None
    money: Optional[int] = None
    authority: Optional[int] = None
    active_quest: Optional[str] = None
    dialogue_choices: list[TextDetection] = field(default_factory=list)
    occupants: dict[str, Optional[bool]] = field(default_factory=dict)
    family_status: dict[str, str] = field(default_factory=dict)
    interaction_tokens: list[str] = field(default_factory=list)
    icon_templates: dict[str, Optional[tuple[int, int, int, int]]] = field(default_factory=dict)
    safety_alerts: list[str] = field(default_factory=list)

    def contains(self, phrase: str) -> bool:
        return normalize(self.raw_text).find(normalize(phrase)) >= 0


def normalize(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w$:/.-]+", " ", value.casefold())).strip()


class VisionState:
    """Build a structured observation. Tesseract is the default OCR backend."""
    def __init__(self, language: str = "eng", min_confidence: float = 22.0,
                 templates_dir: str = "assets/templates"):
        self.language = language
        self.min_confidence = min_confidence
        self.templates_dir = Path(templates_dir)
        self.templates = self._load_templates()

    def _load_templates(self) -> dict[str, np.ndarray]:
        templates: dict[str, np.ndarray] = {}
        if not self.templates_dir.is_dir():
            return templates
        for path in self.templates_dir.glob("*.png"):
            try:
                templates[path.stem.lower()] = np.asarray(
                    Image.open(path).convert("L"), dtype=np.uint8)
            except OSError as exc:
                LOG.warning("Skipping unreadable icon template %s: %s", path, exc)
        return templates

    @staticmethod
    def _preprocess(image: Image.Image) -> Image.Image:
        # Preserve dimensions so detections map back to ADB input coordinates.
        gray = ImageOps.grayscale(image)
        gray = ImageEnhance.Contrast(gray).enhance(1.8)
        return ImageEnhance.Sharpness(gray).enhance(1.4)

    def _ocr(self, image: Image.Image) -> list[TextDetection]:
        if pytesseract is None:
            raise RuntimeError("pytesseract is not installed; install requirements.txt")
        data = pytesseract.image_to_data(self._preprocess(image), lang=self.language,
                                         config="--oem 3 --psm 11",
                                         output_type=Output.DICT)
        items: list[TextDetection] = []
        for i, value in enumerate(data["text"]):
            text = str(value).strip()
            try:
                conf = float(data["conf"][i])
            except (TypeError, ValueError):
                conf = -1.0
            if text and conf >= self.min_confidence:
                x, y = int(data["left"][i]), int(data["top"][i])
                w, h = int(data["width"][i]), int(data["height"][i])
                items.append(TextDetection(text, conf, (x, y, x + w, y + h)))
        return items

    def _match_icons(self, image: Image.Image) -> dict[str, Optional[tuple[int, int, int, int]]]:
        """Optional OpenCV template matching; templates must be PNGs in templates_dir."""
        names = ("eye", "talk", "search", "camera")
        result: dict[str, Optional[tuple[int, int, int, int]]] = {name: None for name in names}
        if not self.templates:
            return result
        try:
            import cv2
        except ImportError:
            LOG.debug("OpenCV not installed; skipping icon template matching")
            return result
        gray = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2GRAY)
        for name in names:
            template = self.templates.get(name)
            if template is None or template.size == 0:
                continue
            h, w = template.shape[:2]
            if h > gray.shape[0] or w > gray.shape[1]:
                continue
            scores = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
            _, score, _, loc = cv2.minMaxLoc(scores)
            if score >= 0.82:
                x, y = loc
                result[name] = (x, y, x + w, y + h)
        return result

    @staticmethod
    def _parse_resources(text: str) -> tuple[Optional[int], Optional[int]]:
        lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
        money, authority = None, None
        # Restrict parsing to labeled values: don't mistake dates or quest amounts.
        for line in lines:
            low = line.casefold()
            nums = re.findall(r"(?<!\w)\$?\s*([\d][\d,]*)", line)
            if not nums:
                continue
            number = int(nums[-1].replace(",", ""))
            if any(word in low for word in ("money", "cash", "funds", "$")):
                money = number
            if any(word in low for word in ("authority", "reputation")):
                authority = number
        return money, authority

    @staticmethod
    def _parse_time(text: str) -> tuple[Optional[int], Optional[str]]:
        day = None
        clock = None
        # Common game HUD formats include `Day 3` and 09:30 / 9.30.
        match = re.search(r"\bday\s*#?\s*(\d{1,3})\b", text, re.I)
        if match:
            day = int(match.group(1))
        time_match = re.search(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\b", text)
        if time_match:
            clock = f"{int(time_match.group(1)):02d}:{time_match.group(2)}"
        return day, clock

    @staticmethod
    def _occupancy(text: str) -> dict[str, Optional[bool]]:
        # Only explicit OCR statements are returned; visual room occupancy requires
        # localization/game-specific assets, so absence of a phrase remains unknown.
        result: dict[str, Optional[bool]] = {}
        for apt, status in re.findall(
                r"(?:apartment|apt\.?|room)\s*(\d+)\s*[:\-]?\s*(absent|away|inside|home|present)",
                text, re.I):
            result[apt] = status.casefold() in ("inside", "home", "present")
        return result

    @staticmethod
    def _family_status(text: str) -> dict[str, str]:
        result = {}
        for person in ("Martha", "Patrick", "Anna"):
            matches = re.findall(
                rf"\b{person}\b.{{0,32}}\b(alive|dead|died|saved|killed|ill|sick|hospital)\b|"
                rf"\b(alive|dead|died|saved|killed|ill|sick|hospital).{{0,32}}\b{person}\b",
                text, re.I)
            if matches:
                values = [item.casefold() for pair in matches for item in pair if item]
                result[person.lower()] = values[-1]
        return result

    @staticmethod
    def _quest_and_choices(detections: list[TextDetection], raw: str):
        # Dialogue/quest panel is inferred from visible task language. Keep the exact
        # OCR phrase and all detections so the policy can choose only explicit text.
        quest_lines = [line.strip() for line in raw.splitlines() if line.strip()]
        active = next((line for line in quest_lines
                       if re.search(r"\b(quest|task|objective|mission)\b", line, re.I)), None)
        choices = [d for d in detections if len(d.text) >= 3]
        return active, choices

    @staticmethod
    def _group_lines(detections: list[TextDetection]) -> list[TextDetection]:
        """Merge OCR words into line-level detections while retaining click bounds."""
        ordered = sorted(detections, key=lambda d: (d.bbox[1], d.bbox[0]))
        groups: list[list[TextDetection]] = []
        for det in ordered:
            y_mid = (det.bbox[1] + det.bbox[3]) / 2
            target = None
            for group in reversed(groups[-3:]):
                gy = sum((item.bbox[1] + item.bbox[3]) / 2 for item in group) / len(group)
                gh = max(item.bbox[3] - item.bbox[1] for item in group)
                det_height = det.bbox[3] - det.bbox[1]
                near_baseline = abs(y_mid - gy) <= max(8, 0.65 * max(gh, det_height))
                group_left = min(item.bbox[0] for item in group)
                group_right = max(item.bbox[2] for item in group)
                horizontal_gap = max(0, group_left - det.bbox[2], det.bbox[0] - group_right)
                # Do not merge separate side-by-side options into one large clickable box.
                near_neighbor = horizontal_gap <= max(28, 1.35 * max(gh, det_height))
                if near_baseline and near_neighbor:
                    target = group
                    break
            if target is None:
                groups.append([det])
            else:
                target.append(det)
        result = []
        for group in groups:
            group.sort(key=lambda d: d.bbox[0])
            result.append(TextDetection(
                text=" ".join(d.text for d in group),
                confidence=sum(d.confidence for d in group) / len(group),
                bbox=(min(d.bbox[0] for d in group), min(d.bbox[1] for d in group),
                      max(d.bbox[2] for d in group), max(d.bbox[3] for d in group))))
        return result

    def parse(self, image: Image.Image, captured_at: float = 0.0) -> GameState:
        word_detections = self._ocr(image)
        line_detections = self._group_lines(word_detections)
        detections = word_detections + line_detections
        raw_text = "\n".join(d.text for d in line_detections)
        money, authority = self._parse_resources(raw_text)
        day, clock = self._parse_time(raw_text)
        quest, choices = self._quest_and_choices(detections, raw_text)
        tokens = sorted({token for token in ("eye", "talk", "search", "camera")
                         if re.search(rf"\b{token}\b", raw_text, re.I)})
        alerts = []
        for phrase in ("phone", "telephone", "ringing", "tenant returned", "alarm"):
            if re.search(rf"\b{phrase}\b", raw_text, re.I):
                alerts.append(phrase)
        return GameState(captured_at=captured_at, width=image.width, height=image.height,
                         detections=detections, raw_text=raw_text, day=day, clock=clock,
                         money=money, authority=authority, active_quest=quest,
                         dialogue_choices=choices, occupants=self._occupancy(raw_text),
                         family_status=self._family_status(raw_text),
                         interaction_tokens=tokens, icon_templates=self._match_icons(image),
                         safety_alerts=alerts)
