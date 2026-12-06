"""Reads config/app_config.ini: model list, embedding model and history limit."""

from configparser import ConfigParser

from src.langgraphagenticai.paths import APP_CONFIG_FILE

DEFAULT_MAX_HISTORY_TOKENS = 12000


class Config:
    def __init__(self, config_file=APP_CONFIG_FILE):
        self.config = ConfigParser()
        if not self.config.read(config_file, encoding="utf-8"):
            raise FileNotFoundError(f"App config file not found: {config_file}")

    def _get_list(self, key):
        raw = self.config["DEFAULT"].get(key, "")
        return [item.strip() for item in raw.split(",") if item.strip()]

    def get_openai_model_options(self):
        return self._get_list("OPENAI_MODEL_OPTIONS")

    def get_embedding_model(self):
        return self.config["DEFAULT"].get("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")

    def get_max_history_tokens(self):
        return self.config["DEFAULT"].getint("MAX_HISTORY_TOKENS", DEFAULT_MAX_HISTORY_TOKENS)
