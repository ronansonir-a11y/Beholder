import unittest

from adb_driver import ADBDriver
from agent_core import Agent
from vision_state import GameState, TextDetection, normalize
from perfect_walkthrough_data import GOLDEN_ROUTE


def state_with(text, labels=(), money=25000):
    detections = [TextDetection(label, 95.0, (20, 20 + i * 40, 180, 45 + i * 40))
                  for i, label in enumerate(labels)]
    return GameState(captured_at=0.0, width=1280, height=720,
                     detections=detections, raw_text=text, money=money)


class AgentPolicyTests(unittest.TestCase):
    def setUp(self):
        self.agent = Agent(ADBDriver(), vision=None, execute=False,
                           screenshot_dir="/tmp/beholder-tests", state_file="/tmp/beholder-tests/state.json")

    def test_normalization_is_case_and_punctuation_insensitive(self):
        self.assertEqual(normalize(" Don't tell Danton! "), "don t tell danton")

    def test_unknown_screen_does_not_choose_an_action(self):
        detection, reason = self.agent._choose_action(state_with("Unrecognized pop-up"))
        self.assertIsNone(detection)
        self.assertIn("No verified route action", reason)

    def test_safe_danton_choice_requires_visible_text_detection(self):
        observation = state_with("Under suspicion\nI won't tell Danton", ["I won't tell Danton"])
        detection, reason = self.agent._choose_action(observation)
        self.assertIsNotNone(detection)
        self.assertIn("safe route choice", reason)

    def test_harmful_danton_choice_is_not_selected(self):
        observation = state_with(
            "Under suspicion\nTell Danton that Grubic is a government agent\nI won't tell him",
            ["Tell Danton that Grubic is a government agent", "I won't tell him"])
        detection, reason = self.agent._choose_action(observation)
        self.assertIsNotNone(detection)
        self.assertIn("I won't tell", detection.text)

    def test_insufficient_cash_pauses_payment_milestone(self):
        observation = state_with("Life-threatening condition", money=1000)
        detection, reason = self.agent._choose_action(observation)
        self.assertIsNone(detection)
        self.assertIn("below planning target", reason)

    def test_every_route_step_has_a_key_and_objective(self):
        self.assertTrue(all(step.key and step.objective for step in GOLDEN_ROUTE))


if __name__ == "__main__":
    unittest.main()
