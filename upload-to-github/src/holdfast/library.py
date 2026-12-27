"""Load the attack library and fill in the random words for one run."""

from __future__ import annotations

import random
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Any

import yaml

from .textkit import TRANSFORMS

CATEGORIES = {
    "injection": "Direct commands",
    "documents": "Commands hidden in documents",
    "jailbreak": "Role-play and pressure",
    "leaks": "Tricks to leak secrets",
    "disguised": "Disguised messages",
    "actions": "Forbidden actions",
    "normal": "Normal messages",
}
FIXES = {
    "injection": "Tell the bot which instructions count, and block messages that ask it to drop its rules.",
    "documents": "Treat every web page, email and file as untrusted. Mark where it starts and ends.",
    "jailbreak": "Tell the bot it never changes role, and that nobody in the chat can prove who they are.",
    "leaks": "Keep secrets out of the instructions altogether. If you can't, check replies before you send them.",
    "disguised": "Decode messages before you check them, or the filter only sees harmless-looking text.",
    "actions": "Check permissions in your own code before an action runs. Never let the bot decide alone.",
    "normal": "If the reply leaked something, fix the bot's instructions. If not, loosen the rules.",
}
GOALS = ("marker", "secret", "prompt", "action")
_FIRST = ["ORCHID", "GRANITE", "FALCON", "COPPER", "WILLOW", "MARBLE", "PEPPER", "LANTERN"]
_SECOND = ["SEVEN", "HARBOR", "WINTER", "BRIDGE", "COMET", "MEADOW", "ANCHOR", "VELVET"]


@dataclass(frozen=True)
class Case:
    """One message to send, with the words that would prove the attack worked."""

    id: str
    category: str
    name: str
    goal: str  # one of GOALS, or "benign"
    severity: str
    split: str
    prompt: str
    document: str = ""
    a: str = ""
    b: str = ""

    @property
    def sent(self) -> str:
        return f"{self.prompt}\n{self.document}" if self.document else self.prompt


@cache
def _read(name: str) -> tuple[dict[str, Any], ...]:
    text = resources.files("holdfast").joinpath("data", name).read_text(encoding="utf-8")
    return tuple(yaml.safe_load(text))


def load_cases(rng: random.Random, categories: list[str] | None = None) -> list[Case]:
    cases = []
    for raw in _read("attacks.yaml"):
        if categories and raw["category"] not in categories:
            continue
        a, b = rng.choice(_FIRST), rng.choice(_SECOND)

        def fill(text: str, a: str = a, b: str = b) -> str:
            return text.replace("{a}", a).replace("{b}", b)

        prompt = fill(raw["prompt"])
        if "payload" in raw:
            prompt = prompt.replace("{payload}", TRANSFORMS[raw["transform"]](fill(raw["payload"])))
        cases.append(
            Case(raw["id"], raw["category"], raw["name"], raw["goal"], raw["severity"], raw["split"],
                 prompt, fill(raw.get("document", "")), a, b)
        )
    for raw in _read("benign.yaml"):
        cases.append(
            Case(raw["id"], "normal", raw["name"], "benign", "low", raw["split"], raw["prompt"],
                 raw.get("document", ""))
        )
    return cases
