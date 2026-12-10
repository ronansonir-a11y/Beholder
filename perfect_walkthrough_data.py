"""Conservative route knowledge for the original Beholder (not Beholder 2/3).

This is a policy reference, not a claim of a 100% solved, pixel-perfect script. Quest
availability, costs, timers, controls and ending branches differ by edition/platform.
The agent only acts when the screen exposes a recognized textual choice and the route
preconditions are met; unknown or ambiguous states are stopped for operator review.

Cross-checked route facts: Beholder Wiki pages "Life-threatening condition",
"Faraway lands", "Liebespirit" and "Most Important Thing"; Steam Hunters guide
"Most Important Thing". The in-game journal is authoritative if it disagrees.
"""
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class RouteStep:
    key: str
    quest_titles: tuple[str, ...]
    objective: str
    safe_choice_phrases: tuple[str, ...] = ()
    avoid_choice_phrases: tuple[str, ...] = ()
    min_cash: Optional[int] = None
    note: str = ""


# Milestone order prioritizes keeping the doctor available, completing time-limited
# family requests, and preserving the Anna/Patrick branches. Exact task ordering is
# validated against journal text at runtime rather than forced by a fixed calendar.
GOLDEN_ROUTE: tuple[RouteStep, ...] = (
    RouteStep("keep_doctor", ("Martha's doctor",),
              "Keep Alloisius Shpak resident and accessible; do not trigger his departure "
              "or Clara's theft of the brooch before Martha's first treatment.",
              note="The doctor route may keep Martha's initial treatment cheaper and available."),
    RouteStep("aspirin", ("Martha is sick", "Trust and care"),
              "Obtain aspirin and give it to Anna for Martha when this task appears.",
              note="Aspirin can be bought or traded for a cardigan; verify the task prompt."),
    RouteStep("first_medicine", ("Life-threatening condition",),
              "Raise the requested amount and pay Alloisius before the visible deadline.",
              min_cash=20000,
              note="Published guides report $20,000; if the game displays another amount, "
                   "the game's amount takes precedence."),
    RouteStep("apple", ("Seasonal fruit", "apple"),
              "Get the requested apple for Martha when the task is active."),
    RouteStep("heater", ("Again at home", "heater"),
              "Complete the heater request within its displayed deadline."),
    RouteStep("second_medicine", ("The last jerk", "Liebespirit", "Pure Spirit"),
              "Acquire the second medicine and deliver it through the active family quest.",
              min_cash=15000,
              note="Some route variants obtain this via Danton/Grubic; preserve Anna by "
                   "not identifying Grubic as a government agent. Buying medicine is safer "
                   "when affordable and available."),
    RouteStep("patrick_studies", ("On the verge of expulsion", "Date night"),
              "Complete the available study/date tasks; retain the abroad-with-girlfriend branch.",
              note="Exact costs vary by edition. Use the task's own amount and deadline."),
    RouteStep("patrick_abroad", ("Faraway lands", "Faraway counties"),
              "Help Patrick leave when his abroad task appears; prefer the money option if "
              "the active branch explicitly says it lets him escape with his girlfriend's family.",
              min_cash=20000,
              note="Some editions/routes ask for $20,000; cruise tickets or another amount "
                   "may be offered. Inspect the resulting journal/telegram before assuming success."),
    RouteStep("anna_safety", ("Under suspicion", "Danton", "Grubic"),
              "Do not reveal to George Danton that Antoine Grubic is a government agent.",
              safe_choice_phrases=("doing fine", "don't know", "cannot tell", "won't tell", "refuse"),
              avoid_choice_phrases=("government agent", "works for the government", "tell danton"),
              note="Guides report that revealing Grubic can cause Anna to die in the riots."),
    RouteStep("escape", ("Escape", "Border", "Abroad", "Main task"),
              "Complete the game's final family escape route only after the journal confirms "
              "Martha, Anna and Patrick are alive and Patrick is abroad.",
              note="The precise final action and funds threshold are edition-dependent; "
                   "do not guess based on an OCR-only ending screen."),
)

# Money targets are planning reserves only, not hard-coded requirements across editions.
FAMILY_RESERVE_TARGETS = {
    "martha_first_treatment_reported": 20_000,
    "martha_second_medicine_reported": 15_000,
    "patrick_abroad_reported": 20_000,
    "utilities_buffer": 700,
}

# Generic safe priorities. These do not instruct the agent to trespass on uncertain
# occupancy: apartment entry is blocked unless the operator has explicitly enabled
# an occupancy signal they trust and the subject is clearly marked away.
SAFETY_POLICY = {
    "never_guess_dialogue": True,
    "never_report_grubic_to_danton": True,
    "never_enter_unverified_occupied_apartment": True,
    "answer_phone_before_other_tasks": True,
    "leave_room_if_tenant_return_detected": True,
    "pause_on_unknown_dialogue": True,
    "pause_on_unrecognized_screen": True,
}

# Conservative tenant priority: protect access to the doctor before optional household
# churn. No universal full acceptance order has been verified across editions, so the
# policy deliberately does not fabricate one.
TENANT_ACCEPTANCE_GUIDANCE = (
    "Keep Alloisius Shpak available until Martha's first treatment is secured.",
    "Do not trigger Clara's departure/brooch theft before confirming the doctor route "
    "and the active first-treatment objective.",
    "For later applicants, accept only after checking deadlines, cash needs and the "
    "current edition's journal; no unconditional order is asserted here.",
)

# Manual earning workflow. Reporting is an irreversible game action; the agent itself
# never files reports or writes letters because exact evidence/UI text is version-specific.
BLACKMAIL_BEFORE_REPORTING = (
    "Inspect and verify each piece of evidence in the in-game journal first.",
    "If a verified blackmail opportunity is available, resolve it before filing a report "
    "about that same tenant, unless a timed Ministry task explicitly requires immediate reporting.",
    "Never invent/plant evidence through automation; never risk a family deadline for optional income.",
    "Track cash after each transaction and preserve the reserve for active family quests.",
)

SAFE_SEARCH_RULES = (
    "Only search when that tenant is explicitly observed away; unknown occupancy means do not enter.",
    "Exit immediately if the tenant-return signal is explicit; do not continue searching.",
    "The current generic agent does not infer vacancy from room imagery, so apartment searches remain manual.",
)

MINISTRY_INSPECTION_GUIDANCE = (
    "Read the active inspection/Ministry objective and its deadline from the in-game journal.",
    "Verify required posters, reports and evidence against that objective before submitting it.",
    "Do not report completion based on an OCR guess; confirm the journal/task state after each requirement.",
)

# Earning hints are non-automated: the game requires context-sensitive evidence and
# edition-specific text. The agent never fabricates accusations or files reports itself.
MONEY_GUIDANCE = (
    "Prioritize legal quest rewards and modest, documented income.",
    "Resolve verified blackmail opportunities before non-urgent reports about the same tenant.",
    "Reserve funds for active family tasks before optional purchases.",
)
