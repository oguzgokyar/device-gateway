"""SkillRegistry — kayıtlı uygulama becerilerinin merkezi deposu ve şema doğrulayıcısı."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel

from gateway.skills.base import ActionSpec, Skill


class SkillNotFound(KeyError):
    pass


class ActionNotFound(KeyError):
    pass


class SkillRegistry:
    def __init__(self) -> None:
        self._skills: dict[str, Skill] = {}

    def register(self, skill: Skill) -> None:
        if not skill.name:
            raise ValueError("Skill.name boş olamaz")
        self._skills[skill.name] = skill

    def get(self, name: str) -> Optional[Skill]:
        return self._skills.get(name)

    def names(self) -> list[str]:
        return sorted(self._skills.keys())

    def list_skills(self) -> list[dict[str, Any]]:
        return [self._skills[k].describe() for k in self.names()]

    def validate(self, skill_name: str, action: str, raw_params: dict[str, Any]) -> tuple[Skill, ActionSpec, BaseModel]:
        skill = self._skills.get(skill_name)
        if skill is None:
            raise SkillNotFound(f"Beceri bulunamadı: {skill_name}")
        spec = skill.actions.get(action)
        if spec is None:
            raise ActionNotFound(f"Aksiyon bulunamadı: {skill_name}.{action}")
        parsed = spec.params_model.model_validate(raw_params or {})
        return skill, spec, parsed
