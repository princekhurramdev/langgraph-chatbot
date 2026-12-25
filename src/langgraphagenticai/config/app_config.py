"""Reads config/app_config.ini: model list, embedding model and history limit."""

from configparser import ConfigParser

from src.langgraphagenticai.api.limits import Limits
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

    def get_title_model(self):
        """The model that writes chat titles: TITLE_MODEL, or else the last (cheapest) model in the list."""
        configured = self.config["DEFAULT"].get("TITLE_MODEL", "").strip()
        models = self.get_openai_model_options()
        return configured or (models[-1] if models else None)

    def get_model_prices(self):
        """MODEL_PRICES = model: input/output, ... (USD per 1M tokens) -> {model: (input, output)}."""
        prices = {}
        for item in self._get_list("MODEL_PRICES"):
            name, _, pair = item.partition(":")
            try:
                input_price, output_price = (float(value) for value in pair.split("/"))
            except ValueError as error:
                raise ValueError(f"MODEL_PRICES entry must look like 'model: 0.25/2.00', got {item!r}") from error
            prices[name.strip()] = (input_price, output_price)
        return prices

    def get_limits(self):
        def number(key):
            return self.config["DEFAULT"].getint(key, 0)

        return Limits(
            chat=number("LIMIT_CHAT_PER_DAY"),
            web=number("LIMIT_WEB_PER_DAY"),
            docs=number("LIMIT_DOCS_PER_DAY"),
            uploads=number("LIMIT_UPLOAD_FILES_PER_DAY"),
            news=number("LIMIT_NEWS_PER_DAY"),
            message_chars=number("LIMIT_MESSAGE_CHARS"),
            upload_mb=number("LIMIT_UPLOAD_MB"),
            upload_pages=number("LIMIT_UPLOAD_PAGES"),
            searches=number("LIMIT_SEARCHES_PER_DAY"),
            signups=number("LIMIT_SIGNUPS_PER_DAY"),
            utc_offset_hours=self.config["DEFAULT"].getfloat("LIMIT_UTC_OFFSET_HOURS", 0),
        )

    def get_max_history_tokens(self):
        return self.config["DEFAULT"].getint("MAX_HISTORY_TOKENS", DEFAULT_MAX_HISTORY_TOKENS)
