"""Run with python -m feishu_bot after configuring a personal test app."""

import json
import logging
import math
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5

from .welcome import Welcome, help_card
from .bot import (
    DEFAULT_KB_HOST,
    DEFAULT_KB_PORT,
    DEFAULT_KB_TIMEOUT,
    DiagEvent,
    PersonalBot,
    ReplyFailure,
    emit_diagnostic,
)

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
MIN_KB_TIMEOUT = 1.0
MAX_KB_TIMEOUT = 60.0


def read_settings(env):
    app_id = env.get("FEISHU_APP_ID", "").strip()
    secret = env.get("FEISHU_APP_SECRET", "").strip()
    owner = env.get("FEISHU_OWNER_OPEN_ID", "").strip()
    if not app_id or not secret or not re.fullmatch(r"ou_[A-Za-z0-9_-]+", owner):
        raise ValueError("缺少应用凭据或本人 open_id 无效。")
    enabled = env.get("FEISHU_ENABLE_LOCAL_DEMO", "") == "1"
    if enabled and env.get("FEISHU_CONFIRM_ISOLATED_PUBLIC_DATA") != "YES":
        raise ValueError("尚未确认隔离公开演示数据，禁止转发。")
    return app_id, secret, owner, enabled


def read_real_qa_settings(env):
    enabled = env.get("FEISHU_ENABLE_REAL_QA", "") == "1"
    if not enabled:
        return False, DEFAULT_KB_HOST, DEFAULT_KB_PORT, DEFAULT_KB_TIMEOUT
    if env.get("FEISHU_ENABLE_LOCAL_DEMO", "") == "1":
        raise ValueError("公开演示模式与真实问答模式不能同时启用。")
    if env.get("FEISHU_CONFIRM_REAL_QA") != "YES":
        raise ValueError("尚未确认启用真实知识库问答，禁止转发。")

    raw_url = env.get("FEISHU_KB_BASE_URL", "").strip()
    if not raw_url:
        host, port = DEFAULT_KB_HOST, DEFAULT_KB_PORT
    else:
        parsed = urlsplit(raw_url)
        if parsed.scheme != "http":
            raise ValueError("知识库地址必须使用本机回环 http://。")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("知识库地址不得包含凭据。")
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            raise ValueError("知识库地址不得包含路径、查询或片段。")
        hostname = (parsed.hostname or "").lower()
        if hostname not in LOOPBACK_HOSTS:
            raise ValueError("知识库地址仅允许本机回环主机（127.0.0.1 / localhost / ::1）。")
        try:
            port = parsed.port or 80
        except ValueError as exc:
            raise ValueError("知识库端口无效。") from exc
        if not (1 <= port <= 65535):
            raise ValueError("知识库端口超出有效范围。")
        host = hostname

    raw_timeout = env.get("FEISHU_KB_TIMEOUT", "").strip()
    if not raw_timeout:
        timeout = DEFAULT_KB_TIMEOUT
    else:
        try:
            timeout = float(raw_timeout)
        except ValueError as exc:
            raise ValueError("知识库超时配置无效。") from exc
        if not math.isfinite(timeout) or not (MIN_KB_TIMEOUT <= timeout <= MAX_KB_TIMEOUT):
            raise ValueError("知识库超时必须在 1 到 60 秒之间。")

    return True, host, port, timeout


def diagnostics_enabled(env):
    return env.get("FEISHU_DIAGNOSTIC_MODE", "") == "1"


def main():
    app_id, secret, owner, enabled = read_settings(os.environ)
    real_qa_enabled, kb_host, kb_port, kb_timeout = read_real_qa_settings(os.environ)
    diagnostics = diagnostics_enabled(os.environ)
    # This standalone process must not log WebSocket URLs or message bodies.
    logging.disable(logging.CRITICAL)
    if diagnostics:
        emit_diagnostic(DiagEvent.DIAGNOSTICS_ENABLED)
    import lark_oapi as lark
    from lark_oapi.api.im.v1 import ReplyMessageRequest, ReplyMessageRequestBody

    client = lark.Client.builder().app_id(app_id).app_secret(secret).timeout(5).build()

    def reply(message_id, answer):
        body = (
            ReplyMessageRequestBody.builder()
            .msg_type("text")
            .content(json.dumps({"text": answer}, ensure_ascii=False))
            .uuid(str(uuid5(NAMESPACE_URL, message_id)))
            .build()
        )
        request = ReplyMessageRequest.builder().message_id(message_id).request_body(body).build()
        if not client.im.v1.message.reply(request).success():
            raise ReplyFailure(DiagEvent.REPLY_FAILED_API)

    def send_card(key):
        from lark_oapi.api.im.v1 import CreateMessageRequest, CreateMessageRequestBody

        body = (
            CreateMessageRequestBody.builder()
            .receive_id(owner)
            .msg_type("interactive")
            .content(help_card(real_qa_enabled))
            .uuid(str(uuid5(NAMESPACE_URL, "lng-card/" + key)))
            .build()
        )
        request = (
            CreateMessageRequest.builder().receive_id_type("open_id").request_body(body).build()
        )
        if not client.im.v1.message.create(request).success():
            raise ReplyFailure(DiagEvent.REPLY_FAILED_API)
        if diagnostics:
            emit_diagnostic(DiagEvent.REPLY_SUCCEEDED)

    directory = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "LNG-FeishuBot"
    bot = PersonalBot(
        owner,
        reply,
        welcome=Welcome(app_id, owner, directory, send_card),
        demo_enabled=enabled,
        real_qa_enabled=real_qa_enabled,
        kb_host=kb_host,
        kb_port=kb_port,
        kb_timeout=kb_timeout,
        diagnostics=diagnostics,
    )
    try:
        handler = (
            lark.EventDispatcherHandler.builder("", "")
            .register_p2_im_message_receive_v1(bot.receive)
            .register_p1_customized_event("p2p_chat_create", bot.created)
            .register_p2_im_chat_access_event_bot_p2p_chat_entered_v1(bot.entered)
            .register_p2_application_bot_menu_v6(bot.menu)
            .build()
        )
        lark.ws.Client(app_id, secret, event_handler=handler).start()
    finally:
        bot.close()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("飞书入口停止，请检查必要变量、演示授权、SDK 和连接状态。") from None
