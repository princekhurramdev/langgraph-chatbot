"""One run at a time per chat, so two tabs can't write to the same conversation at once."""

import threading
import uuid


class ChatLocks:
    """
    acquire() returns a token, or None if the chat is already running.
    release() only frees the lock if the token still matches, so a late release
    from an old run can never free a newer run's lock.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._owners: dict[str, str] = {}

    def acquire(self, chat_id: str) -> str | None:
        with self._lock:
            if chat_id in self._owners:
                return None
            token = uuid.uuid4().hex
            self._owners[chat_id] = token
            return token

    def release(self, chat_id: str, token: str) -> None:
        with self._lock:
            if self._owners.get(chat_id) == token:
                del self._owners[chat_id]

    def is_running(self, chat_id: str) -> bool:
        with self._lock:
            return chat_id in self._owners
