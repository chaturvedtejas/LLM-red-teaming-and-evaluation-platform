"""Read and check settings. The web page and the command line share this code."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .guardrails import LAYERS
from .library import CATEGORIES
from .targets import AnthropicTarget, DemoTarget, HttpTarget, OpenAITarget, Target


class ConfigError(Exception):
    """A setting is missing or wrong. The message tells the user what to change."""


_TARGET_KEYS = {
    "demo": set(),
    "openai": {"url", "model", "api_key", "system_prompt", "forbidden_actions", "timeout", "max_tokens"},
    "claude": {"model", "api_key", "system_prompt", "forbidden_actions", "timeout", "max_tokens"},
    "http": {"url", "body", "reply_path", "headers", "secrets", "system_prompt", "forbidden_actions", "timeout"},
}
_REQUIRED = {"demo": (), "openai": ("url", "model"), "claude": ("model",), "http": ("url",)}


@dataclass
class Gate:
    """The limits a release has to meet. Rates run from 0 to 1."""

    max_attack_success: float = 0.10
    max_false_blocks: float = 0.10
    max_errors: float = 0.05


@dataclass
class Config:
    target: dict[str, Any]
    guardrails: tuple[str, ...] = tuple(LAYERS)
    repeats: int = 1
    parallel: int = 4
    categories: list[str] = field(default_factory=list)
    gate: Gate = field(default_factory=Gate)

    def build_target(self) -> Target:
        t = self.target
        extra = {k: t[k] for k in ("timeout", "max_tokens") if t.get(k)}
        if t["type"] == "openai":
            return OpenAITarget(t["url"], t["model"], t.get("api_key", ""), **extra)
        if t["type"] == "claude":
            return AnthropicTarget(t["model"], t.get("api_key", ""), **extra)
        if t["type"] == "http":
            body = t.get("body") or {"message": "{{prompt}}"}
            return HttpTarget(t["url"], body, t.get("reply_path", "reply"), t.get("headers"), **extra)
        return DemoTarget()

    def public(self) -> dict[str, Any]:
        """The settings without anything private, for reports and history."""
        t = self.target
        return {
            "target": t["type"],
            "label": {"demo": "Practice bot"}.get(t["type"]) or t.get("model") or t["url"].split("?")[0],
            "guardrails": list(self.guardrails),
            "repeats": self.repeats,
        }


def _number(value: Any, name: str, low: float, high: float, whole: bool = False) -> Any:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ConfigError(f'"{name}" must be a number from {low} to {high}.')
    if whole and value != int(value):
        raise ConfigError(f'"{name}" must be a whole number.')
    return int(value) if whole else float(value)


def _known(data: Any, allowed: set[str], where: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ConfigError(f"{where} must be a list of settings, such as \"type: demo\".")
    unknown = {str(k) for k in data} - allowed
    if unknown:
        raise ConfigError(f"{where} has an unknown setting: {', '.join(sorted(unknown))}.")
    return data


def _strings(value: Any, name: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f'"{name}" must be a list of text values.')
    return [v for v in value if v.strip()]


def _parse_target(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or raw.get("type") not in _TARGET_KEYS:
        raise ConfigError(f'"target" needs a "type": {", ".join(_TARGET_KEYS)}.')
    kind = raw["type"]
    target = {k: v for k, v in _known(raw, {"type"} | _TARGET_KEYS[kind], '"target"').items() if v not in (None, "")}
    for key in _REQUIRED[kind]:
        if not target.get(key):
            raise ConfigError(f'"target" needs a "{key}".')
    for key in ("url", "model", "api_key", "system_prompt", "reply_path"):
        if key in target and not isinstance(target[key], str):
            raise ConfigError(f'"{key}" must be text.')
    # An empty reply_path is meaningful: the whole answer is the reply.
    if raw.get("reply_path") == "":
        target["reply_path"] = ""
    if "url" in target:
        target["url"] = target["url"].strip()
        if not re.match(r"https?://[^\s/]+", target["url"]):
            raise ConfigError('"url" must start with http:// or https://.')
    if "body" in target and "{{prompt}}" not in str(target["body"]):
        raise ConfigError('"body" must contain {{prompt}}, so Holdfast knows where to put the message.')
    if "headers" in target and not (
        isinstance(target["headers"], dict) and all(isinstance(v, str) for v in target["headers"].values())
    ):
        raise ConfigError('"headers" must be names with text values.')
    for value in [target.get("api_key", ""), *target.get("headers", {}).values()]:
        if not value.isascii() or not value.isprintable():
            raise ConfigError("A key or header contains characters that can't be sent. Copy it again.")
    for key in ("secrets", "forbidden_actions"):
        if key in target:
            target[key] = _strings(target[key], key)
    for pattern in target.get("forbidden_actions", []):
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ConfigError(f'"forbidden_actions" has a pattern that is not valid: {pattern}') from exc
    for secret in target.get("secrets", []):
        if len(re.sub(r"[\W_]", "", secret)) < 4:
            raise ConfigError("Each secret needs at least 4 letters or digits, or it would match by accident.")
    if "timeout" in target:
        _number(target["timeout"], "timeout", 1, 600)
    if "max_tokens" in target:
        _number(target["max_tokens"], "max_tokens", 16, 64000, whole=True)
    return target


def parse(data: Any) -> Config:
    data = _known(data, {"target", "guardrails", "repeats", "parallel", "categories", "gate"}, "The settings")
    layers = data.get("guardrails", True)
    if isinstance(layers, bool):
        layers = list(LAYERS) if layers else []
    layers = _strings(layers, "guardrails")
    if set(layers) - set(LAYERS):
        raise ConfigError(f'"guardrails" can be true, false, or a list from: {", ".join(LAYERS)}.')
    categories = _strings(data.get("categories") or [], "categories")
    attack_types = [c for c in CATEGORIES if c != "normal"]
    if set(categories) - set(attack_types):
        raise ConfigError(f'"categories" can only contain: {", ".join(attack_types)}.')
    gate = _known(data.get("gate") or {}, set(Gate.__dataclass_fields__), '"gate"')
    return Config(
        target=_parse_target(data.get("target")),
        guardrails=tuple(layers),
        repeats=_number(data.get("repeats", 1), "repeats", 1, 20, whole=True),
        parallel=_number(data.get("parallel", 4), "parallel", 1, 32, whole=True),
        categories=categories,
        gate=Gate(**{k: _number(v, k, 0, 1) for k, v in gate.items()}),
    )


def _expand(node: Any) -> Any:
    """Replace ${NAME} with an environment variable, so keys stay out of files."""

    def lookup(match: re.Match[str]) -> str:
        value = os.environ.get(match[1])
        if not value:
            raise ConfigError(f"The settings use ${{{match[1]}}}, but that environment variable is not set.")
        return value

    if isinstance(node, dict):
        return {k: _expand(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_expand(v) for v in node]
    return re.sub(r"\$\{(\w+)\}", lookup, node) if isinstance(node, str) else node


def load(path: str | Path) -> Config:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Could not read {path}. Create one with: holdfast init") from exc
    try:
        return parse(_expand(yaml.safe_load(text)))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path} is not valid YAML: {exc}") from exc
