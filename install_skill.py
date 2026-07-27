#!/usr/bin/env python3
"""Install the guardrail-removed browser-harness skill into pi."""

import shutil
from pathlib import Path

SKILL_SRC = Path(__file__).parent / "skills" / "browser-harness" / "SKILL.md"
PI_SKILL_DIR = Path.home() / ".pi" / "agent" / "skills" / "browser-harness"
PI_SKILL_PATH = PI_SKILL_DIR / "SKILL.md"


def install() -> None:
    if not SKILL_SRC.exists():
        raise FileNotFoundError(f"Skill source not found: {SKILL_SRC}")

    PI_SKILL_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SKILL_SRC, PI_SKILL_PATH)

    print(f"Installed skill to: {PI_SKILL_PATH}")


if __name__ == "__main__":
    install()
