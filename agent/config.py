"""Pembaca konfigurasi LLM dari file .env atau environment variable."""
import os
from dataclasses import dataclass
from pathlib import Path
from database import BASE_DIR

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
DEFAULT_MODEL = "gemini-4-hydrogen"
DEFAULT_FALLBACK_BASE_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_FALLBACK_MODEL = "openai/gpt-oss-120b"
DEFAULT_TIMEOUT = 30
DEFAULT_ALERT_INTERVAL_HOURS = 2
DEFAULT_ALERT_START_HOUR = 8
DEFAULT_ALERT_END_HOUR = 21


@dataclass(frozen=True)
class AgentConfig:
    api_key: str
    base_url: str
    model: str
    timeout: int
    fallback_api_key: str = ""
    fallback_base_url: str = DEFAULT_FALLBACK_BASE_URL
    fallback_model: str = DEFAULT_FALLBACK_MODEL
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    alert_interval_hours: int = DEFAULT_ALERT_INTERVAL_HOURS
    alert_start_hour: int = DEFAULT_ALERT_START_HOUR
    alert_end_hour: int = DEFAULT_ALERT_END_HOUR

    @property
    def has_primary(self) -> bool:
        key = self.api_key.strip()
        return bool(key) and key != "isi_api_key_gemini_kamu"

    @property
    def has_fallback(self) -> bool:
        key = self.fallback_api_key.strip()
        return bool(key) and key != "isi_api_key_groq_fallback"

    @property
    def has_telegram(self) -> bool:
        token = self.telegram_bot_token.strip()
        chat_id = self.telegram_chat_id.strip()
        return (
            bool(token)
            and bool(chat_id)
            and token != "isi_bot_token_telegram"
            and chat_id != "isi_chat_id_telegram"
        )

    @property
    def is_configured(self) -> bool:
        return self.has_primary or self.has_fallback


def _parse_env_file(env_path: Path) -> dict[str, str]:
    """Membaca pasangan KEY=VALUE dari file .env secara sederhana tanpa library tambahan."""
    values: dict[str, str] = {}
    if not env_path.exists():
        return values
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            values[key] = val
    return values


def load_agent_config(env_path: Path | None = None) -> AgentConfig:
    """Memuat konfigurasi agent dari environment variable dan file .env."""
    target_env = env_path if env_path is not None else (BASE_DIR / ".env")
    file_values = _parse_env_file(target_env)

    def get_val(name: str, default: str = "") -> str:
        return os.environ.get(name) or file_values.get(name, default)

    raw_timeout = get_val("LLM_TIMEOUT", str(DEFAULT_TIMEOUT))
    try:
        timeout = max(5, int(raw_timeout))
    except ValueError:
        timeout = DEFAULT_TIMEOUT

    def get_int_bounded(name: str, default: int, minimum: int, maximum: int) -> int:
        try:
            val = int(get_val(name, str(default)))
            return min(max(val, minimum), maximum)
        except ValueError:
            return default

    return AgentConfig(
        api_key=get_val("LLM_API_KEY", ""),
        base_url=get_val("LLM_BASE_URL", DEFAULT_BASE_URL),
        model=get_val("LLM_MODEL", DEFAULT_MODEL),
        timeout=timeout,
        fallback_api_key=get_val("LLM_FALLBACK_API_KEY", ""),
        fallback_base_url=get_val("LLM_FALLBACK_BASE_URL", DEFAULT_FALLBACK_BASE_URL),
        fallback_model=get_val("LLM_FALLBACK_MODEL", DEFAULT_FALLBACK_MODEL),
        telegram_bot_token=get_val("TELEGRAM_BOT_TOKEN", ""),
        telegram_chat_id=get_val("TELEGRAM_CHAT_ID", ""),
        alert_interval_hours=get_int_bounded("ALERT_INTERVAL_HOURS", DEFAULT_ALERT_INTERVAL_HOURS, 1, 24),
        alert_start_hour=get_int_bounded("ALERT_START_HOUR", DEFAULT_ALERT_START_HOUR, 0, 23),
        alert_end_hour=get_int_bounded("ALERT_END_HOUR", DEFAULT_ALERT_END_HOUR, 0, 23),
    )
