"""Session turns share the task connection, lock and finish transaction."""
from __future__ import annotations

import json
import time
from collections import OrderedDict
from collections.abc import Callable

from app.a2a.session_memory import SessionKey
from app.configs.memory import MemorySettings

_DDL = """CREATE TABLE IF NOT EXISTS {table} (
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    turn_no BIGINT NOT NULL,
    source_message_id TEXT NOT NULL,
    turn_json TEXT NOT NULL,
    PRIMARY KEY (user_id, session_id, turn_no),
    UNIQUE (user_id, session_id, source_message_id)
)"""


class SessionTurns:
    def __init__(self, store, config: MemorySettings):
        self.store = store
        self.config = config
        self.cache: OrderedDict[SessionKey, tuple[float, tuple[dict, ...]]] = OrderedDict()
        prefix = getattr(store, "_prefix", "")
        self.table = prefix + "session_turns"
        with store._lock:
            if prefix:
                store._exec(f"SELECT turn_no, turn_json FROM {self.table} WHERE 1=0")
            else:
                store._exec(_DDL.format(table=self.table))

    def recent(self, key: SessionKey) -> tuple[dict, ...]:
        with self.store._lock:
            cached = self.cache.get(key)
            if cached and cached[0] > time.monotonic():
                self.cache.move_to_end(key)
                return cached[1]
            rows = self.store._exec(
                f"SELECT turn_json FROM {self.table} WHERE user_id=? AND session_id=? "
                "ORDER BY turn_no DESC LIMIT ?", (*key, self.config.window_turns),
            ).fetchall()
            turns = self._window(tuple(json.loads(row["turn_json"]) for row in rows))
            self._remember(key, turns)
            return turns

    def _remember(self, key: SessionKey, turns: tuple[dict, ...]) -> None:
        if not self.config.cache_enabled:
            return
        self.cache[key] = (time.monotonic() + self.config.cache_ttl_seconds, turns)
        self.cache.move_to_end(key)
        if len(self.cache) > self.config.cache_capacity:
            self.cache.popitem(last=False)

    def _window(self, turns: tuple[dict, ...]) -> tuple[dict, ...]:
        remaining = self.config.token_budget
        window = []
        for turn in turns[:self.config.window_turns]:
            # Conservative byte-count estimate, preserving whole turns.
            remaining -= len(_encode(turn).encode("utf-8"))
            if remaining < 0:
                break
            window.append(turn)
        return tuple(window)

    def append(self, key: SessionKey, message_id: str, turn: dict) -> Callable[[], None] | None:
        """Called under the task row lock. A rollback can only cause a cache miss."""
        previous = self.cache.pop(key, None)
        self.store._exec(
            f"INSERT INTO {self.table} (user_id, session_id, source_message_id, turn_json, turn_no) "
            f"SELECT ?, ?, ?, ?, COALESCE(MAX(turn_no), 0)+1 FROM {self.table} "
            "WHERE user_id=? AND session_id=?",
            (*key, message_id, _encode(turn), *key),
        )
        if previous and previous[0] > time.monotonic():
            updated = self._window((turn, *previous[1]))
            return lambda: self._remember(key, updated)
        return None


def _encode(turn: dict) -> str:
    return json.dumps(turn, ensure_ascii=False, separators=(",", ":"))
