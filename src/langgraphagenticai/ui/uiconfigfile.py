from configparser import ConfigParser

from src.langgraphagenticai.paths import UI_CONFIG_FILE


class Config:
    def __init__(self, config_file=UI_CONFIG_FILE):
        self.config = ConfigParser()
        if not self.config.read(config_file, encoding="utf-8"):
            raise FileNotFoundError(f"UI config file not found: {config_file}")

    def _get_list(self, key):
        raw = self.config["DEFAULT"].get(key, "")
        return [item.strip() for item in raw.split(",") if item.strip()]

    def get_llm_options(self):
        return self._get_list("LLM_OPTIONS")

    def get_usecase_options(self):
        return self._get_list("USECASE_OPTIONS")

    def get_openai_model_options(self):
        return self._get_list("OPENAI_MODEL_OPTIONS")

    def get_embedding_model(self):
        return self.config["DEFAULT"].get("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")

    def get_page_title(self):
        return self.config["DEFAULT"].get("PAGE_TITLE")
