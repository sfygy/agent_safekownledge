"""Personal Feishu demo. No project settings, database or SDK imports."""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from enum import Enum
from http.client import HTTPConnection
from threading import BoundedSemaphore, Lock
from typing import Callable

from .welcome import MENU_KEY, Welcome

DEMO_QUESTION = "水的化学式是什么？"
DEMO_ANSWER = "水的化学式是 H₂O。"
FIXED_REPLY = "公开演示：已收到单聊文本，未查询知识库。"
UNAVAILABLE = "公开演示暂不可用。"
QA_UNAVAILABLE = "知识库问答暂不可用，请稍后重试。"
QA_QUESTION_TOO_LONG = "问题过长，请精简至 500 字以内后重试。"
QA_TRUNCATION_SUFFIX = "\n\n（回答较长，已截断。）"
MAX_RESPONSE = 64 * 1024
MAX_QA_QUESTION_LENGTH = 500
MAX_QA_RESPONSE_BYTES = 256 * 1024
MAX_QA_REPLY_CHARS = 2000
DEFAULT_KB_HOST = "127.0.0.1"
DEFAULT_KB_PORT = 8000
DEFAULT_KB_TIMEOUT = 25.0
KB_QUERY_LIMIT = 5
VALID_QA_STATUSES = frozenset({"completed", "need_clarify"})
VALID_QA_ANSWER_STATUSES = frozenset({"answered", "conflict", "not_found", "out_of_scope", "need_clarify"})
DIAG_PREFIX = "[feishu_bot:diag]"


class DiagEvent(str, Enum):
    DIAGNOSTICS_ENABLED = "diagnostics_enabled"
    CALLBACK_ENTERED = "callback_entered"
    FILTER_INVALID_EVENT = "filter_invalid_event"
    FILTER_SENDER_TYPE = "filter_sender_type"
    FILTER_OWNER_MISSING = "filter_owner_missing"
    FILTER_OWNER_MISMATCH = "filter_owner_mismatch"
    FILTER_CHAT_TYPE = "filter_chat_type"
    FILTER_MESSAGE_TYPE = "filter_message_type"
    FILTER_MESSAGE_ID = "filter_message_id"
    FILTER_CONTENT_INVALID = "filter_content_invalid"
    FILTER_CONTENT_JSON = "filter_content_json"
    FILTER_EMPTY_TEXT = "filter_empty_text"
    FILTER_DUPLICATE_MESSAGE = "filter_duplicate_message"
    FILTER_SEEN_FULL = "filter_seen_full"
    FILTER_CAPACITY_FULL = "filter_capacity_full"
    FILTER_SHUTTING_DOWN = "filter_shutting_down"
    TASK_ENQUEUED = "task_enqueued"
    QA_STARTED = "qa_started"
    QA_SUCCEEDED = "qa_succeeded"
    QA_QUESTION_TOO_LONG = "qa_question_too_long"
    QA_FAILED_TIMEOUT = "qa_failed_timeout"
    QA_FAILED_NETWORK = "qa_failed_network"
    QA_FAILED_HTTP = "qa_failed_http"
    QA_FAILED_RESPONSE = "qa_failed_response"
    QA_FAILED_UNKNOWN = "qa_failed_unknown"
    REPLY_STARTED = "reply_started"
    REPLY_SUCCEEDED = "reply_succeeded"
    REPLY_FAILED_API = "reply_failed_api"
    REPLY_FAILED_TOKEN = "reply_failed_token"
    REPLY_FAILED_PROXY = "reply_failed_proxy"
    REPLY_FAILED_TLS = "reply_failed_tls"
    REPLY_FAILED_TIMEOUT = "reply_failed_timeout"
    REPLY_FAILED_NETWORK = "reply_failed_network"
    REPLY_FAILED_RESPONSE = "reply_failed_response"
    REPLY_FAILED_UNKNOWN = "reply_failed_unknown"


class ReplyFailure(RuntimeError):
    """Fixed-category reply failure without carrying sensitive exception details."""

    def __init__(self, reason: DiagEvent) -> None:
        if not isinstance(reason, DiagEvent):
            raise TypeError("失败类别必须为固定枚举")
        super().__init__("回复未确认")
        self.reason = reason


class QAFailure(RuntimeError):
    """Fixed-category local KB query failure without carrying sensitive details."""

    def __init__(self, reason: DiagEvent) -> None:
        if not isinstance(reason, DiagEvent):
            raise TypeError("问答失败类别必须为固定枚举")
        super().__init__("知识库问答失败")
        self.reason = reason


def emit_diagnostic(event: DiagEvent) -> None:
    if not isinstance(event, DiagEvent):
        raise TypeError("诊断状态必须为固定枚举")
    print(f"{DIAG_PREFIX} {event.value}", flush=True)


def classify_reply_error(exc: BaseException) -> DiagEvent:
    if isinstance(exc, ReplyFailure):
        return exc.reason
    names = {cls.__name__ for cls in type(exc).__mro__}
    if "ProxyError" in names:
        return DiagEvent.REPLY_FAILED_PROXY
    if "SSLError" in names:
        return DiagEvent.REPLY_FAILED_TLS
    if isinstance(exc, TimeoutError) or bool(names & {"Timeout", "ConnectTimeout", "ReadTimeout"}):
        return DiagEvent.REPLY_FAILED_TIMEOUT
    if bool(names & {"ObtainAccessTokenException", "NoAuthorizationException", "ClientAssertionException"}):
        return DiagEvent.REPLY_FAILED_TOKEN
    if isinstance(exc, json.JSONDecodeError):
        return DiagEvent.REPLY_FAILED_RESPONSE
    if isinstance(exc, OSError) or bool(names & {"ConnectionError", "RequestException"}):
        return DiagEvent.REPLY_FAILED_NETWORK
    return DiagEvent.REPLY_FAILED_UNKNOWN


def classify_qa_error(exc: BaseException) -> DiagEvent:
    if isinstance(exc, QAFailure):
        return exc.reason
    if isinstance(exc, TimeoutError):
        return DiagEvent.QA_FAILED_TIMEOUT
    if isinstance(exc, json.JSONDecodeError):
        return DiagEvent.QA_FAILED_RESPONSE
    if isinstance(exc, OSError):
        return DiagEvent.QA_FAILED_NETWORK
    return DiagEvent.QA_FAILED_UNKNOWN


def _truncate_reply(text: str) -> str:
    if len(text) <= MAX_QA_REPLY_CHARS:
        return text
    keep = MAX_QA_REPLY_CHARS - len(QA_TRUNCATION_SUFFIX)
    return text[:keep].rstrip() + QA_TRUNCATION_SUFFIX


def query_knowledge_base(
    question: str,
    *,
    host: str = DEFAULT_KB_HOST,
    port: int = DEFAULT_KB_PORT,
    timeout: float = DEFAULT_KB_TIMEOUT,
) -> str:
    """Query the local loopback /v1/knowledge/query endpoint with strict bounds."""
    cleaned = question.strip()
    if not cleaned or len(cleaned) > MAX_QA_QUESTION_LENGTH:
        raise QAFailure(DiagEvent.QA_QUESTION_TOO_LONG)

    connection = HTTPConnection(host, port, timeout=timeout)
    try:
        body = json.dumps({"query": cleaned, "limit": KB_QUERY_LIMIT}, ensure_ascii=False).encode("utf-8")
        connection.request(
            "POST",
            "/v1/knowledge/query",
            body,
            {"Content-Type": "application/json; charset=utf-8"},
        )
        response = connection.getresponse()
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            raise QAFailure(DiagEvent.QA_FAILED_HTTP)
        raw = response.read(MAX_QA_RESPONSE_BYTES + 1)
        if len(raw) > MAX_QA_RESPONSE_BYTES:
            raise QAFailure(DiagEvent.QA_FAILED_RESPONSE)
        try:
            result = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise QAFailure(DiagEvent.QA_FAILED_RESPONSE) from None
        if not isinstance(result, dict) or result.get("status") not in VALID_QA_STATUSES:
            raise QAFailure(DiagEvent.QA_FAILED_RESPONSE)
        output = result.get("output")
        if not isinstance(output, dict) or output.get("answer_status") not in VALID_QA_ANSWER_STATUSES:
            raise QAFailure(DiagEvent.QA_FAILED_RESPONSE)
        speech = result.get("speech")
        if not isinstance(speech, str) or not speech.strip():
            raise QAFailure(DiagEvent.QA_FAILED_RESPONSE)
        return _truncate_reply(speech.strip())
    finally:
        connection.close()


def query_demo() -> str:
    """Never forward incoming text or accept arbitrary output from the service."""
    connection = HTTPConnection("127.0.0.1", 8000, timeout=3)
    try:
        body = json.dumps({"query": DEMO_QUESTION, "limit": 1}).encode()
        connection.request("POST", "/v1/knowledge/query", body,
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            return UNAVAILABLE
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            return UNAVAILABLE
        result = json.loads(raw)
        if not isinstance(result, dict) or result.get("status") != "completed":
            return UNAVAILABLE
        output = result.get("output")
        if not isinstance(output, dict) or output.get("answer_status") != "answered":
            return UNAVAILABLE
        if result.get("speech") != DEMO_ANSWER:
            return UNAVAILABLE
        return DEMO_ANSWER
    finally:
        connection.close()


class PersonalBot:
    def __init__(self, owner: str, reply: Callable[[str, str], None], *,
                 welcome: Welcome | None = None,
                 demo_enabled: bool = False,
                 real_qa_enabled: bool = False,
                 kb_host: str = DEFAULT_KB_HOST,
                 kb_port: int = DEFAULT_KB_PORT,
                 kb_timeout: float = DEFAULT_KB_TIMEOUT,
                 diagnostics: bool = False):
        if not re.fullmatch(r"ou_[A-Za-z0-9_-]+", owner):
            raise ValueError("必须指定本人 open_id")
        if demo_enabled and real_qa_enabled:
            raise ValueError("公开演示模式与真实问答模式不能同时启用")
        self.owner = owner
        self.reply = reply
        self.welcome = welcome
        self.demo_enabled = demo_enabled
        self.real_qa_enabled = real_qa_enabled
        self.kb_host = kb_host
        self.kb_port = kb_port
        self.kb_timeout = kb_timeout
        self.diagnostics = diagnostics
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.capacity = BoundedSemaphore(16)
        self.lock = Lock()
        self.seen: dict[str, float] = {}

    def _emit(self, status: DiagEvent) -> None:
        if self.diagnostics:
            emit_diagnostic(status)

    def created(self, data) -> None:
        event = getattr(data, "event", None)
        if not isinstance(event, dict) or event.get("type") != "p2p_chat_create":
            return
        # The initiator may be the bot. Check the actual chat participant.
        user = event.get("user")
        if isinstance(user, dict) and user.get("open_id") == self.owner:
            self._enqueue("created", daily=True)

    def entered(self, data) -> None:
        operator = getattr(getattr(data, "event", None), "operator_id", None)
        if getattr(operator, "open_id", None) == self.owner:
            self._enqueue("entered", daily=True)

    def menu(self, data) -> None:
        event = getattr(data, "event", None)
        operator = getattr(getattr(event, "operator", None), "operator_id", None)
        event_id = getattr(getattr(data, "header", None), "event_id", None)
        if (getattr(operator, "open_id", None) == self.owner
                and getattr(event, "event_key", None) == MENU_KEY
                and isinstance(event_id, str) and 0 < len(event_id) <= 128):
            self._enqueue("menu/" + event_id, help_requested=True)

    def receive(self, data) -> None:
        self._emit(DiagEvent.CALLBACK_ENTERED)
        try:
            event = data.event
            sender = event.sender
            message = event.message
            if sender.sender_type != "user":
                self._emit(DiagEvent.FILTER_SENDER_TYPE)
                return
            sender_id = sender.sender_id
            if sender_id is None or not isinstance(sender_id.open_id, str) or not sender_id.open_id:
                self._emit(DiagEvent.FILTER_OWNER_MISSING)
                return
            if sender_id.open_id != self.owner:
                self._emit(DiagEvent.FILTER_OWNER_MISMATCH)
                return
            if message.chat_type != "p2p":
                self._emit(DiagEvent.FILTER_CHAT_TYPE)
                return
            if message.message_type != "text":
                self._emit(DiagEvent.FILTER_MESSAGE_TYPE)
                return
            message_id = message.message_id
            if not isinstance(message_id, str) or not re.fullmatch(r"om_[A-Za-z0-9_-]{1,128}", message_id):
                self._emit(DiagEvent.FILTER_MESSAGE_ID)
                return
            if not isinstance(message.content, str) or len(message.content) > 4096:
                self._emit(DiagEvent.FILTER_CONTENT_INVALID)
                return
            try:
                content = json.loads(message.content)
            except (ValueError, RecursionError):
                self._emit(DiagEvent.FILTER_CONTENT_JSON)
                return
            if not isinstance(content, dict):
                self._emit(DiagEvent.FILTER_CONTENT_JSON)
                return
            text = content.get("text")
            if not isinstance(text, str) or not text.strip():
                self._emit(DiagEvent.FILTER_EMPTY_TEXT)
                return
        except (AttributeError, TypeError, ValueError, RecursionError):
            self._emit(DiagEvent.FILTER_INVALID_EVENT)
            return

        cleaned = text.strip()
        if self.welcome and cleaned == "帮助":
            self._enqueue(message_id, help_requested=True)
            return
        question = cleaned if self.real_qa_enabled else None
        is_demo_question = cleaned == DEMO_QUESTION
        self._enqueue(message_id, is_demo_question, question)

    def _enqueue(self, message_id, is_demo_question=False, question=None, *,
                 daily=False, help_requested=False):
        if (daily or help_requested) and not self.welcome:
            return
        with self.lock:
            now = time.monotonic()
            self.seen = {key: expiry for key, expiry in self.seen.items() if expiry > now}
            if not daily and message_id in self.seen:
                self._emit(DiagEvent.FILTER_DUPLICATE_MESSAGE)
                return
            if len(self.seen) >= 4096:
                self._emit(DiagEvent.FILTER_SEEN_FULL)
                return
            if not self.capacity.acquire(blocking=False):
                self._emit(DiagEvent.FILTER_CAPACITY_FULL)
                return
            if not daily:
                self.seen[message_id] = now + 3600
            try:
                if daily or help_requested:
                    self.worker.submit(self._welcome, message_id, daily)
                else:
                    self.worker.submit(self._respond, message_id, is_demo_question, question)
            except RuntimeError:
                self.capacity.release()
                self.seen.pop(message_id, None)
                self._emit(DiagEvent.FILTER_SHUTTING_DOWN)
                return
            self._emit(DiagEvent.TASK_ENQUEUED)

    def _welcome(self, key, daily):
        try:
            if daily:
                self.welcome.daily()
            else:
                self.welcome.send(key)
        except Exception as exc:
            self._emit(classify_reply_error(exc))
        finally:
            self.capacity.release()

    def _respond(self, message_id: str, is_demo_question: bool, question: str | None = None) -> None:
        try:
            if self.diagnostics:
                with self.lock:
                    pass
            if self.real_qa_enabled:
                if not question or len(question) > MAX_QA_QUESTION_LENGTH:
                    self._emit(DiagEvent.QA_QUESTION_TOO_LONG)
                    answer = QA_QUESTION_TOO_LONG
                else:
                    self._emit(DiagEvent.QA_STARTED)
                    try:
                        answer = query_knowledge_base(
                            question,
                            host=self.kb_host,
                            port=self.kb_port,
                            timeout=self.kb_timeout,
                        )
                    except Exception as exc:
                        self._emit(classify_qa_error(exc))
                        answer = QA_UNAVAILABLE
                    else:
                        self._emit(DiagEvent.QA_SUCCEEDED)
            elif self.demo_enabled and is_demo_question:
                try:
                    answer = query_demo()
                except Exception:
                    answer = UNAVAILABLE
            else:
                answer = FIXED_REPLY
            self._emit(DiagEvent.REPLY_STARTED)
            try:
                self.reply(message_id, answer)
            except Exception as exc:
                # Delivery may already have succeeded. Do not retry or log SDK payloads.
                self._emit(classify_reply_error(exc))
                print("单聊回复未确认，已停止重试。", flush=True)
            else:
                self._emit(DiagEvent.REPLY_SUCCEEDED)
        finally:
            self.capacity.release()

    def close(self) -> None:
        self.worker.shutdown(wait=True)
