"""Versioned prompt files (baseline §6.6): prompts/<task>/<version>.md, registered by hash.

A version's text must never change once registered: a change is a new version, so every
ledger row points at the exact prompt that produced it.
"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from string import Template

from kshitij.llm.types import PromptError

PROMPTS_DIR = Path(__file__).with_name("prompts")
TASK = re.compile(r"^[a-z][a-z0-9_]*$")
VERSION = re.compile(r"^v[0-9]+$")


@dataclass(frozen=True)
class Prompt:
    task: str
    version: str
    template: str
    sha256: str

    def render(self, variables: dict[str, str]) -> str:
        """Fill $name placeholders; a missing or unused variable is an error, not a guess."""
        template = Template(self.template)
        expected = set(template.get_identifiers())
        if expected != set(variables):
            missing = sorted(expected - set(variables))
            unused = sorted(set(variables) - expected)
            raise PromptError(f"{self.task}/{self.version}: missing {missing}, unused {unused}")
        return template.substitute(variables)


def load_prompt(task: str, version: str, root: Path = PROMPTS_DIR) -> Prompt:
    if not TASK.match(task) or not VERSION.match(version):
        raise PromptError(f"invalid prompt name {task!r}/{version!r}")
    path = root / task / f"{version}.md"
    if not path.is_file():
        raise PromptError(f"no prompt {task}/{version}")
    text = path.read_text()
    return Prompt(task, version, text, hashlib.sha256(text.encode()).hexdigest())
