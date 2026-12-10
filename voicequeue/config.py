"""Settings: a JSON file for preferences, environment variables (or .env) for secrets."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Settings:
    persona: str = "一个普通人，在 X 上分享自己的想法。"
    language: str = "中文"
    premium: bool = False            # X Premium allows long posts (up to 25,000 chars)
    windows: list[list[str]] = field(default_factory=lambda: [["08:00", "10:00"], ["12:00", "14:00"], ["19:00", "23:00"]])
    daily_cap: int = 12              # hard ceiling on API posts per day
    min_gap_minutes: int = 25
    auto_floor: int = 0              # keep at least this many drafts waiting; 0 = only write on request
    auto_approve_hours: float = 0    # 0 = never; >0 = drafts nobody rejected go out after N hours
    timezone_offset_hours: float = 8
    banned: list[str] = field(default_factory=list)   # words a draft must never contain

    @classmethod
    def load(cls, path: Path) -> "Settings":
        if not path.is_file():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")

    def update(self, data: dict) -> None:
        for k, v in data.items():
            if k not in self.__dataclass_fields__:
                raise ValueError(f"unknown setting: {k}")
            setattr(self, k, type(getattr(self, k))(v) if not isinstance(getattr(self, k), list) else v)


def load_dotenv(path: Path) -> None:
    """Minimal .env reader: KEY=value lines, existing environment wins."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass
class Secrets:
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    x_api_key: str
    x_api_secret: str
    x_access_token: str
    x_access_secret: str

    @classmethod
    def from_env(cls) -> "Secrets":
        e = os.environ.get
        return cls(
            llm_base_url=e("VQ_LLM_BASE_URL", "https://api.deepseek.com"),
            llm_api_key=e("VQ_LLM_API_KEY", ""),
            llm_model=e("VQ_LLM_MODEL", "deepseek-chat"),
            x_api_key=e("X_API_KEY", ""),
            x_api_secret=e("X_API_SECRET", ""),
            x_access_token=e("X_ACCESS_TOKEN", ""),
            x_access_secret=e("X_ACCESS_SECRET", ""),
        )

    @property
    def has_llm(self) -> bool:
        return bool(self.llm_api_key)

    @property
    def has_x(self) -> bool:
        return all([self.x_api_key, self.x_api_secret, self.x_access_token, self.x_access_secret])
