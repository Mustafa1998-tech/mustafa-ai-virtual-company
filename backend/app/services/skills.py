from __future__ import annotations

import re
from dataclasses import dataclass

from app.database.db import SessionLocal
from app.database.models import Skill


class SkillValidationError(ValueError):
    pass


@dataclass(frozen=True)
class SkillDraft:
    name: str
    description: str
    version: str
    category: str
    content: str


class SkillManager:
    MAX_BYTES = 512 * 1024

    @staticmethod
    def validate_markdown(filename: str, content: bytes) -> SkillDraft:
        if not filename.lower().endswith(".md"):
            raise SkillValidationError("Skill files must use the .md extension")
        if len(content) > SkillManager.MAX_BYTES:
            raise SkillValidationError("Skill file exceeds the 512 KB limit")
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SkillValidationError("Skill file must be UTF-8 Markdown") from exc
        if not text.startswith("---"):
            raise SkillValidationError("Skill metadata frontmatter is required")
        parts = text.split("---", 2)
        if len(parts) != 3:
            raise SkillValidationError("Skill metadata frontmatter is incomplete")
        metadata: dict[str, str] = {}
        for line in parts[1].splitlines():
            match = re.match(r"^([A-Za-z_][\w-]*):\s*(.*?)\s*$", line)
            if match:
                metadata[match.group(1)] = match.group(2).strip().strip('"\'')
        name = metadata.get("name", "")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,79}", name):
            raise SkillValidationError("Skill name must use lowercase letters, numbers, and hyphens")
        body = parts[2].strip()
        if len(body) < 8:
            raise SkillValidationError("Skill content is too short")
        return SkillDraft(
            name=name,
            description=metadata.get("description", "")[:300],
            version=metadata.get("version", "1.0.0")[:40],
            category=metadata.get("category", "general")[:80],
            content=text,
        )

    @staticmethod
    def save_skill(draft: SkillDraft) -> Skill:
        with SessionLocal() as db:
            skill = db.query(Skill).filter(Skill.name == draft.name).one_or_none()
            if skill is None:
                skill = Skill(name=draft.name)
                db.add(skill)
            skill.description = draft.description
            skill.version = draft.version
            skill.category = draft.category
            skill.content = draft.content
            db.commit()
            db.refresh(skill)
            return skill
