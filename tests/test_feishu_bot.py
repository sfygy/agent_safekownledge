import json
import sys
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
from threading import Event
from types import SimpleNamespace as Obj
from unittest.mock import Mock, patch

from feishu_bot import __main__ as entry
from feishu_bot import bot
from feishu_bot.welcome import Welcome, help_card


OWNER = "ou_demo"
SETTINGS = {
    "FEISHU_APP_ID": "demo",
    "FEISHU_APP_SECRET": "offline-placeholder",
    "FEISHU_OWNER_OPEN_ID": OWNER,
}


def incoming(message_id="om_demo", text=bot.DEMO_QUESTION):
    sender = Obj(sender_type="user", sender_id=Obj(open_id=OWNER))
    message = Obj(chat_type="p2p", message_type="text", message_id=message_id,
                  content=json.dumps({"text": text}))
    return Obj(event=Obj(sender=sender, message=message))


class PersonalBotTests(unittest.TestCase):
    def test_daily_welcome_survives_restart_and_retries_after_failure(self):
        send = Mock(side_effect=[TimeoutError(), None, None])
        with TemporaryDirectory() as tmp, patch("feishu_bot.welcome.date") as clock:
            clock.today.return_value = date(2026, 12, 28)
            welcome = Welcome("demo", OWNER, Path(tmp), send)
            with self.assertRaises(TimeoutError):
                welcome.daily()
            welcome.daily()
            restarted = Welcome("demo", OWNER, Path(tmp), send)
            restarted.daily()
            self.assertEqual(send.call_count, 2)
            self.assertEqual(send.call_args_list[0], send.call_args_list[1])
            clock.today.return_value = date(2026, 12, 29)
            restarted.daily()
            self.assertEqual(send.call_count, 3)
            self.assertNotEqual(send.call_args_list[1], send.call_args_list[2])

    def test_owner_only_help_menu_and_daily_card_skip_qa(self):
        send = Mock()
        with TemporaryDirectory() as tmp:
            welcome = Welcome("demo", OWNER, Path(tmp), send)
            listener = bot.PersonalBot(OWNER, self.reply, welcome=welcome, real_qa_enabled=True)
            try:
                for owner in ["ou_other", OWNER]:
                    user = Obj(open_id=owner)
                    listener.created(Obj(event={"type": "p2p_chat_create", "user": {"open_id": owner},
                                                "operator": {"open_id": OWNER}}))
                    listener.worker.submit(lambda: None).result()
                    self.assertEqual(send.call_count, int(owner == OWNER))
                    listener.entered(Obj(event=Obj(operator_id=user)))
                    menu = Obj(header=Obj(event_id=owner), event=Obj(
                        operator=Obj(operator_id=user), event_key="lng_help"))
                    listener.menu(menu)
                    listener.menu(menu)
                    menu.event.event_key = "wrong"
                    menu.header.event_id = "different"
                    listener.menu(menu)
                    message = incoming("om_" + owner, " 帮助 ")
                    message.event.sender.sender_id = user
                    listener.receive(message)
                    listener.receive(message)
                    if owner != OWNER:
                        listener.worker.submit(lambda: None).result()
                        send.assert_not_called()
            finally:
                listener.close()
        self.assertEqual(send.call_count, 3)
        self.assertEqual(send.call_args_list[1].args, ("menu/" + OWNER,))
        self.assertEqual(send.call_args_list[2].args, ("om_" + OWNER,))
        self.assertIn("帮助", help_card(True))
        self.assertIn("演示模式", help_card(False))
        self.reply.assert_not_called()
        self.http.assert_not_called()

    def setUp(self):
        connection = patch.object(bot, "HTTPConnection")
        self.http = connection.start()
        self.addCleanup(connection.stop)
        self.reply = Mock()

    def create_bot(self, enabled=False):
        listener = bot.PersonalBot(OWNER, self.reply, demo_enabled=enabled)
        self.addCleanup(listener.close)
        return listener

    def test_configuration_fails_closed(self):
        for key in SETTINGS:
            with self.assertRaises(ValueError):
                entry.read_settings({**SETTINGS, key: " "})
        with self.assertRaises(ValueError):
            entry.read_settings({**SETTINGS, "FEISHU_OWNER_OPEN_ID": "*"})
        enabled = {**SETTINGS, "FEISHU_ENABLE_LOCAL_DEMO": "1"}
        confirmed = {**SETTINGS, "FEISHU_CONFIRM_ISOLATED_PUBLIC_DATA": "YES"}
        with self.assertRaises(ValueError):
            entry.read_settings(enabled)
        self.assertFalse(entry.read_settings(confirmed)[-1])
        self.assertTrue(entry.read_settings({**enabled, **confirmed})[-1])

    def test_filters_before_any_work(self):
        listener = self.create_bot(True)
        listener.receive(None)
        for field, value in [
            ("chat_type", "group"), ("message_type", "image"), ("message_id", ""),
            ("message_id", "om_../"), ("content", "[]"), ("content", "bad"),
            ("content", '{"text":123}'), ("content", "x" * 4097),
        ]:
            data = incoming()
            setattr(data.event.message, field, value)
            listener.receive(data)
        other = incoming()
        other.event.sender.sender_id.open_id = "ou_other"
        listener.receive(other)
        app = incoming()
        app.event.sender.sender_type = "app"
        listener.receive(app)
        listener.receive(incoming(text=" "))
        listener.close()
        self.reply.assert_not_called()
        self.http.assert_not_called()

    def test_default_is_async_and_deduplicates_concurrently(self):
        release = Event()
        started = Event()

        def slow_reply(*args):
            started.set()
            release.wait(5)

        self.reply.side_effect = slow_reply
        listener = self.create_bot()
        with ThreadPoolExecutor(max_workers=8) as pool:
            try:
                calls = [pool.submit(listener.receive, incoming()) for _ in range(50)]
                self.assertTrue(started.wait(2))
                for call in calls:
                    call.result(timeout=1)
            finally:
                release.set()
        listener.close()
        self.reply.assert_called_once_with("om_demo", bot.FIXED_REPLY)
        self.http.assert_not_called()

    def test_enabled_still_blocks_other_questions(self):
        listener = self.create_bot(True)
        listener.receive(incoming(text="你好"))
        listener.close()
        self.http.assert_not_called()
        self.reply.assert_called_once_with("om_demo", bot.FIXED_REPLY)

    def test_local_adapter_only_allows_exact_public_result(self):
        connection = self.http.return_value
        response = connection.getresponse.return_value
        valid = {"status": "completed", "output": {"answer_status": "answered"},
                 "speech": bot.DEMO_ANSWER, "cards": ["ignored"]}
        response.status = 200
        response.headers.get_content_type.return_value = "application/json"
        response.read.return_value = json.dumps(valid).encode()
        self.assertEqual(bot.query_demo(), bot.DEMO_ANSWER)
        self.http.assert_called_once_with("127.0.0.1", 8000, timeout=3)
        method, path, body, headers = connection.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/knowledge/query"))
        self.assertEqual(json.loads(body), {"query": bot.DEMO_QUESTION, "limit": 1})
        self.assertEqual(headers, {"Content-Type": "application/json"})
        for override in [{"status": "failed"}, {"output": None}, {"speech": "other"},
                         {"output": {"answer_status": "not_found"}}]:
            response.read.return_value = json.dumps({**valid, **override}).encode()
            self.assertEqual(bot.query_demo(), bot.UNAVAILABLE)
        for raw in [b"[]", b"x" * (bot.MAX_RESPONSE + 1)]:
            response.read.return_value = raw
            self.assertEqual(bot.query_demo(), bot.UNAVAILABLE)
        for response.status in (302, 503):
            self.assertEqual(bot.query_demo(), bot.UNAVAILABLE)

    def test_timeout_invalid_json_and_reply_failure_are_contained(self):
        listener = self.create_bot(True)
        connection = self.http.return_value
        response = Mock(status=200)
        response.headers.get_content_type.return_value = "application/json"
        response.read.return_value = b"bad"
        connection.getresponse.side_effect = [TimeoutError(), response, OSError()]
        self.reply.side_effect = [TimeoutError("hidden"), RuntimeError("hidden"), None]
        output = StringIO()
        with redirect_stdout(output):
            for index in range(3):
                listener.receive(incoming(f"om_{index}"))
            listener.close()
        self.assertNotIn("hidden", output.getvalue())
        self.assertEqual(connection.close.call_count, 3)
        self.assertEqual([call.args for call in self.reply.call_args_list],
                         [(f"om_{i}", bot.UNAVAILABLE) for i in range(3)])

    def test_fake_sdk_wiring(self):
        sdk = Mock()
        im = Mock()
        for model, methods in [
            (sdk.Client, ["app_id", "app_secret", "timeout"]),
            (im.ReplyMessageRequestBody, ["msg_type", "content", "uuid"]),
            (im.ReplyMessageRequest, ["message_id", "request_body"]),
        ]:
            builder = model.builder.return_value
            for method in methods:
                getattr(builder, method).return_value = builder
        dispatcher = sdk.EventDispatcherHandler.builder.return_value

        def simulate_event():
            callback = dispatcher.register_p2_im_message_receive_v1.call_args.args[0]
            callback(incoming())

        sdk.ws.Client.return_value.start.side_effect = simulate_event
        modules = {"lark_oapi": sdk, "lark_oapi.api.im.v1": im}
        with patch.dict(sys.modules, modules), patch.object(entry, "os", Obj(environ=SETTINGS)), \
                patch.object(entry.logging, "disable"):
            entry.main()
        im.ReplyMessageRequest.builder.return_value.message_id.assert_called_once_with("om_demo")
        content = im.ReplyMessageRequestBody.builder.return_value.content.call_args.args[0]
        self.assertEqual(json.loads(content), {"text": bot.FIXED_REPLY})
        sdk.Client.builder.return_value.build.return_value.im.v1.message.reply.assert_called_once()
        self.http.assert_not_called()

    def test_diagnostics_default_off_emits_no_diag_output(self):
        self.assertFalse(entry.diagnostics_enabled({}))
        self.assertFalse(entry.diagnostics_enabled({"FEISHU_DIAGNOSTIC_MODE": ""}))
        self.assertFalse(entry.diagnostics_enabled({"FEISHU_DIAGNOSTIC_MODE": "true"}))
        self.assertTrue(entry.diagnostics_enabled({"FEISHU_DIAGNOSTIC_MODE": "1"}))

        output = StringIO()
        listener = self.create_bot()
        with redirect_stdout(output):
            listener.receive(None)
            other = incoming()
            other.event.sender.sender_id.open_id = "ou_other"
            listener.receive(other)
            listener.receive(incoming("om_ok", "你好"))
            listener.close()
        self.assertEqual(output.getvalue(), "")
        self.reply.assert_called_once_with("om_ok", bot.FIXED_REPLY)

        fail_out = StringIO()
        fail_bot = bot.PersonalBot(OWNER, Mock(side_effect=bot.ReplyFailure(bot.DiagEvent.REPLY_FAILED_API)))
        with redirect_stdout(fail_out):
            fail_bot.receive(incoming("om_fail_default", "你好"))
            fail_bot.close()
        self.assertEqual(fail_out.getvalue(), "单聊回复未确认，已停止重试。\n")
        self.assertNotIn(bot.DIAG_PREFIX, fail_out.getvalue())

    def test_diagnostics_reports_all_filter_branches_without_leaks(self):
        secret_text = "SENSITIVE_MESSAGE_BODY_9988"
        other_owner = "ou_other_secret_user_12345"
        secret_msg_id = "om_secret_msg_67890"
        cases = []

        cases.append((None, bot.DiagEvent.FILTER_INVALID_EVENT))

        app_evt = incoming(secret_msg_id, secret_text)
        app_evt.event.sender.sender_type = "app"
        cases.append((app_evt, bot.DiagEvent.FILTER_SENDER_TYPE))

        missing_owner = incoming(secret_msg_id, secret_text)
        missing_owner.event.sender.sender_id = None
        cases.append((missing_owner, bot.DiagEvent.FILTER_OWNER_MISSING))

        empty_owner = incoming(secret_msg_id, secret_text)
        empty_owner.event.sender.sender_id.open_id = None
        cases.append((empty_owner, bot.DiagEvent.FILTER_OWNER_MISSING))

        wrong_owner = incoming(secret_msg_id, secret_text)
        wrong_owner.event.sender.sender_id.open_id = other_owner
        cases.append((wrong_owner, bot.DiagEvent.FILTER_OWNER_MISMATCH))

        group_evt = incoming(secret_msg_id, secret_text)
        group_evt.event.message.chat_type = "group"
        cases.append((group_evt, bot.DiagEvent.FILTER_CHAT_TYPE))

        img_evt = incoming(secret_msg_id, secret_text)
        img_evt.event.message.message_type = "image"
        cases.append((img_evt, bot.DiagEvent.FILTER_MESSAGE_TYPE))

        bad_mid = incoming("bad_id_secret", secret_text)
        cases.append((bad_mid, bot.DiagEvent.FILTER_MESSAGE_ID))

        long_content = incoming(secret_msg_id, secret_text)
        long_content.event.message.content = "x" * 4097
        cases.append((long_content, bot.DiagEvent.FILTER_CONTENT_INVALID))

        bad_json = incoming(secret_msg_id, secret_text)
        bad_json.event.message.content = "{not-json-" + secret_text
        cases.append((bad_json, bot.DiagEvent.FILTER_CONTENT_JSON))

        list_json = incoming(secret_msg_id, secret_text)
        list_json.event.message.content = json.dumps([secret_text])
        cases.append((list_json, bot.DiagEvent.FILTER_CONTENT_JSON))

        empty_text = incoming(secret_msg_id, "   ")
        cases.append((empty_text, bot.DiagEvent.FILTER_EMPTY_TEXT))

        listener = bot.PersonalBot(OWNER, self.reply, diagnostics=True)
        self.addCleanup(listener.close)
        allowed_lines = {f"{bot.DIAG_PREFIX} {e.value}" for e in bot.DiagEvent}

        for event_data, expected_reason in cases:
            output = StringIO()
            with redirect_stdout(output):
                listener.receive(event_data)
            lines = output.getvalue().splitlines()
            self.assertEqual(
                lines,
                [
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.CALLBACK_ENTERED.value}",
                    f"{bot.DIAG_PREFIX} {expected_reason.value}",
                ],
            )
            for line in lines:
                self.assertIn(line, allowed_lines)
            for secret in (OWNER, other_owner, secret_msg_id, secret_text, "bad_id_secret"):
                self.assertNotIn(secret, output.getvalue())

        self.reply.assert_not_called()
        self.http.assert_not_called()

    def test_diagnostics_dedup_capacity_seen_full_and_shutdown(self):
        release = Event()
        started = Event()

        def block_reply(*args):
            started.set()
            release.wait(5)

        self.reply.side_effect = block_reply
        listener = bot.PersonalBot(OWNER, self.reply, diagnostics=True)
        self.addCleanup(listener.close)

        output = StringIO()
        with redirect_stdout(output):
            try:
                listener.receive(incoming("om_first", "你好"))
                self.assertTrue(started.wait(2))
                listener.receive(incoming("om_first", "你好"))
                for idx in range(15):
                    listener.receive(incoming(f"om_cap_{idx}", "你好"))
                listener.receive(incoming("om_overflow", "你好"))
            finally:
                release.set()
                listener.close()

        lines = output.getvalue().splitlines()
        allowed_lines = {f"{bot.DIAG_PREFIX} {e.value}" for e in bot.DiagEvent}
        for line in lines:
            self.assertIn(line, allowed_lines)
        self.assertIn(f"{bot.DIAG_PREFIX} {bot.DiagEvent.FILTER_DUPLICATE_MESSAGE.value}", lines)
        self.assertIn(f"{bot.DIAG_PREFIX} {bot.DiagEvent.FILTER_CAPACITY_FULL.value}", lines)
        self.assertIn(f"{bot.DIAG_PREFIX} {bot.DiagEvent.TASK_ENQUEUED.value}", lines)

        after_close = StringIO()
        with redirect_stdout(after_close):
            listener.receive(incoming("om_after_close", "你好"))
        self.assertEqual(
            after_close.getvalue().splitlines(),
            [
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.CALLBACK_ENTERED.value}",
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.FILTER_SHUTTING_DOWN.value}",
            ],
        )

        seen_listener = bot.PersonalBot(OWNER, Mock(), diagnostics=True)
        self.addCleanup(seen_listener.close)
        future = 10**12
        seen_listener.seen = {f"om_seen_{i}": future for i in range(4096)}
        seen_out = StringIO()
        with redirect_stdout(seen_out):
            seen_listener.receive(incoming("om_seen_extra", "你好"))
        self.assertEqual(
            seen_out.getvalue().splitlines(),
            [
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.CALLBACK_ENTERED.value}",
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.FILTER_SEEN_FULL.value}",
            ],
        )

    def test_diagnostics_reply_lifecycle_and_failure_categories_without_leaks(self):
        class ProxyError(OSError):
            pass

        class SSLError(OSError):
            pass

        class ReadTimeout(Exception):
            pass

        class ObtainAccessTokenException(Exception):
            pass

        class ConnectionError(OSError):
            pass

        secret_url = "https://open.feishu.cn/secret-token-xyz?app_secret=TOPSECRET"
        failure_cases = [
            (bot.ReplyFailure(bot.DiagEvent.REPLY_FAILED_API), bot.DiagEvent.REPLY_FAILED_API),
            (ObtainAccessTokenException(secret_url), bot.DiagEvent.REPLY_FAILED_TOKEN),
            (ProxyError(secret_url), bot.DiagEvent.REPLY_FAILED_PROXY),
            (SSLError(secret_url), bot.DiagEvent.REPLY_FAILED_TLS),
            (ReadTimeout(secret_url), bot.DiagEvent.REPLY_FAILED_TIMEOUT),
            (TimeoutError(secret_url), bot.DiagEvent.REPLY_FAILED_TIMEOUT),
            (ConnectionError(secret_url), bot.DiagEvent.REPLY_FAILED_NETWORK),
            (json.JSONDecodeError(secret_url, "<html>", 0), bot.DiagEvent.REPLY_FAILED_RESPONSE),
            (RuntimeError(secret_url), bot.DiagEvent.REPLY_FAILED_UNKNOWN),
        ]

        # Success path
        ok_reply = Mock()
        ok_bot = bot.PersonalBot(OWNER, ok_reply, diagnostics=True)
        ok_out = StringIO()
        with redirect_stdout(ok_out):
            ok_bot.receive(incoming("om_diag_ok", "PRIVATE_USER_TEXT"))
            ok_bot.close()
        self.assertEqual(
            ok_out.getvalue().splitlines(),
            [
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.CALLBACK_ENTERED.value}",
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.TASK_ENQUEUED.value}",
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.REPLY_STARTED.value}",
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.REPLY_SUCCEEDED.value}",
            ],
        )
        for secret in (OWNER, "om_diag_ok", "PRIVATE_USER_TEXT"):
            self.assertNotIn(secret, ok_out.getvalue())

        # Failure paths
        for idx, (exc, expected_event) in enumerate(failure_cases):
            fail_reply = Mock(side_effect=exc)
            fail_bot = bot.PersonalBot(OWNER, fail_reply, diagnostics=True)
            out = StringIO()
            msg_id = f"om_fail_{idx}"
            with redirect_stdout(out):
                fail_bot.receive(incoming(msg_id, "PRIVATE_USER_TEXT"))
                fail_bot.close()
            self.assertEqual(
                out.getvalue().splitlines(),
                [
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.CALLBACK_ENTERED.value}",
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.TASK_ENQUEUED.value}",
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.REPLY_STARTED.value}",
                    f"{bot.DIAG_PREFIX} {expected_event.value}",
                    "单聊回复未确认，已停止重试。",
                ],
            )
            for secret in (OWNER, msg_id, "PRIVATE_USER_TEXT", secret_url, "TOPSECRET", "<html>"):
                self.assertNotIn(secret, out.getvalue())

    def test_fake_sdk_wiring_diagnostics_enabled_and_sdk_logging_stays_disabled(self):
        sdk = Mock()
        im = Mock()
        for model, methods in [
            (sdk.Client, ["app_id", "app_secret", "timeout"]),
            (im.ReplyMessageRequestBody, ["msg_type", "content", "uuid"]),
            (im.ReplyMessageRequest, ["message_id", "request_body"]),
        ]:
            builder = model.builder.return_value
            for method in methods:
                getattr(builder, method).return_value = builder
        sdk.Client.builder.return_value.build.return_value.im.v1.message.reply.return_value.success.return_value = False
        dispatcher = sdk.EventDispatcherHandler.builder.return_value

        def simulate_event():
            callback = dispatcher.register_p2_im_message_receive_v1.call_args.args[0]
            callback(incoming("om_api_fail_123", "SECRET_MSG_BODY"))

        sdk.ws.Client.return_value.start.side_effect = simulate_event
        modules = {"lark_oapi": sdk, "lark_oapi.api.im.v1": im}
        env = {**SETTINGS, "FEISHU_DIAGNOSTIC_MODE": "1"}
        output = StringIO()
        with patch.dict(sys.modules, modules), patch.object(entry, "os", Obj(environ=env)), \
                patch.object(entry.logging, "disable") as disable_log, redirect_stdout(output):
            entry.main()
        disable_log.assert_called_once_with(entry.logging.CRITICAL)
        self.assertEqual(
            output.getvalue().splitlines(),
            [
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.DIAGNOSTICS_ENABLED.value}",
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.CALLBACK_ENTERED.value}",
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.TASK_ENQUEUED.value}",
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.REPLY_STARTED.value}",
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.REPLY_FAILED_API.value}",
                "单聊回复未确认，已停止重试。",
            ],
        )
        for secret in (
            SETTINGS["FEISHU_APP_ID"],
            SETTINGS["FEISHU_APP_SECRET"],
            SETTINGS["FEISHU_OWNER_OPEN_ID"],
            "om_api_fail_123",
            "SECRET_MSG_BODY",
        ):
            self.assertNotIn(secret, output.getvalue())
        self.http.assert_not_called()

    def test_real_qa_settings_default_off_and_fail_closed(self):
        self.assertEqual(
            entry.read_real_qa_settings({}),
            (False, bot.DEFAULT_KB_HOST, bot.DEFAULT_KB_PORT, bot.DEFAULT_KB_TIMEOUT),
        )
        self.assertEqual(
            entry.read_real_qa_settings({"FEISHU_CONFIRM_REAL_QA": "YES"}),
            (False, bot.DEFAULT_KB_HOST, bot.DEFAULT_KB_PORT, bot.DEFAULT_KB_TIMEOUT),
        )
        with self.assertRaises(ValueError):
            entry.read_real_qa_settings({"FEISHU_ENABLE_REAL_QA": "1"})
        with self.assertRaises(ValueError):
            entry.read_real_qa_settings({
                "FEISHU_ENABLE_LOCAL_DEMO": "1",
                "FEISHU_ENABLE_REAL_QA": "1",
                "FEISHU_CONFIRM_REAL_QA": "YES",
            })
        valid = {"FEISHU_ENABLE_REAL_QA": "1", "FEISHU_CONFIRM_REAL_QA": "YES"}
        self.assertEqual(
            entry.read_real_qa_settings(valid),
            (True, "127.0.0.1", 8000, 25.0),
        )
        self.assertEqual(
            entry.read_real_qa_settings({
                **valid,
                "FEISHU_KB_BASE_URL": "http://localhost:8080",
                "FEISHU_KB_TIMEOUT": "15",
            }),
            (True, "localhost", 8080, 15.0),
        )
        for bad_url in (
            "https://127.0.0.1:8000",
            "http://example.com:8000",
            "http://192.168.1.10:8000",
            "http://127.0.0.1:8000/v1",
            "http://user:pass@127.0.0.1:8000",
            "http://127.0.0.1:8000?a=1",
        ):
            with self.assertRaises(ValueError):
                entry.read_real_qa_settings({**valid, "FEISHU_KB_BASE_URL": bad_url})
        for bad_timeout in ("0", "-1", "61", "nan", "inf", "abc"):
            with self.assertRaises(ValueError):
                entry.read_real_qa_settings({**valid, "FEISHU_KB_TIMEOUT": bad_timeout})
        with self.assertRaises(ValueError):
            bot.PersonalBot(OWNER, self.reply, demo_enabled=True, real_qa_enabled=True)

    def test_real_qa_queries_loopback_contract_truncates_and_replies_only_to_original_message(self):
        connection = self.http.return_value
        response = connection.getresponse.return_value
        response.status = 200
        response.headers.get_content_type.return_value = "application/json"

        # Normal answered / conflict / not_found / out_of_scope / need_clarify shapes
        samples = [
            ("completed", "answered", "严禁超温运行。\n出处：《示例细则》第一条。"),
            ("completed", "conflict", "存在较严条款，请对照原文判断。"),
            ("completed", "not_found", "库中没有找到与该问题对应的现行条款。"),
            ("completed", "out_of_scope", "本轮问题超出安全知识问答范围。"),
            ("need_clarify", "need_clarify", "请补充设备位号。"),
        ]
        listener = bot.PersonalBot(
            OWNER,
            self.reply,
            real_qa_enabled=True,
            kb_host="localhost",
            kb_port=8001,
            kb_timeout=18.0,
            diagnostics=True,
        )
        self.addCleanup(listener.close)

        for idx, (status, answer_status, speech) in enumerate(samples):
            payload = {
                "status": status,
                "speech": speech,
                "output": {"answer_status": answer_status, "citations": []},
                "cards": [{"ignored": True}],
            }
            response.read.return_value = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            out = StringIO()
            msg_id = f"om_qa_ok_{idx}"
            question = f"  测试安全规范问题 {idx}  "
            with redirect_stdout(out):
                listener.receive(incoming(msg_id, question))
                listener.close()
            # Re-open a fresh bot for remaining samples after close
            if idx < len(samples) - 1:
                listener = bot.PersonalBot(
                    OWNER,
                    self.reply,
                    real_qa_enabled=True,
                    kb_host="localhost",
                    kb_port=8001,
                    kb_timeout=18.0,
                    diagnostics=True,
                )
                self.addCleanup(listener.close)
            self.assertEqual(
                out.getvalue().splitlines(),
                [
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.CALLBACK_ENTERED.value}",
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.TASK_ENQUEUED.value}",
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.QA_STARTED.value}",
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.QA_SUCCEEDED.value}",
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.REPLY_STARTED.value}",
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.REPLY_SUCCEEDED.value}",
                ],
            )
            self.assertNotIn("测试安全规范问题", out.getvalue())
            self.assertNotIn(speech, out.getvalue())
            self.assertNotIn(OWNER, out.getvalue())
            self.assertNotIn(msg_id, out.getvalue())

        self.assertEqual(
            [call.args for call in self.reply.call_args_list],
            [(f"om_qa_ok_{idx}", speech) for idx, (_, _, speech) in enumerate(samples)],
        )
        self.http.assert_called_with("localhost", 8001, timeout=18.0)
        method, path, raw_body, headers = connection.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/knowledge/query"))
        self.assertEqual(
            json.loads(raw_body.decode("utf-8")),
            {"query": f"测试安全规范问题 {len(samples) - 1}", "limit": 5},
        )
        self.assertEqual(headers, {"Content-Type": "application/json; charset=utf-8"})

        # Long speech truncation bound
        long_speech = "规" * (bot.MAX_QA_REPLY_CHARS + 500)
        response.read.return_value = json.dumps(
            {"status": "completed", "speech": long_speech, "output": {"answer_status": "answered"}},
            ensure_ascii=False,
        ).encode("utf-8")
        truncated = bot.query_knowledge_base("截断测试")
        self.assertLessEqual(len(truncated), bot.MAX_QA_REPLY_CHARS)
        self.assertTrue(truncated.endswith(bot.QA_TRUNCATION_SUFFIX))

    def test_real_qa_bounds_timeouts_and_failure_fallbacks_without_leaks(self):
        connection = self.http.return_value
        response = connection.getresponse.return_value
        response.status = 200
        response.headers.get_content_type.return_value = "application/json"

        # Question > 500 chars: rejected before any HTTP call
        too_long = bot.PersonalBot(OWNER, self.reply, real_qa_enabled=True, diagnostics=True)
        out = StringIO()
        with redirect_stdout(out):
            too_long.receive(incoming("om_long_q", "问" * 501))
            too_long.close()
        self.http.assert_not_called()
        self.reply.assert_called_once_with("om_long_q", bot.QA_QUESTION_TOO_LONG)
        self.assertEqual(
            out.getvalue().splitlines(),
            [
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.CALLBACK_ENTERED.value}",
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.TASK_ENQUEUED.value}",
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.QA_QUESTION_TOO_LONG.value}",
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.REPLY_STARTED.value}",
                f"{bot.DIAG_PREFIX} {bot.DiagEvent.REPLY_SUCCEEDED.value}",
            ],
        )

        # Network / timeout / HTTP 503 / oversized / invalid JSON / failed status fallbacks
        secret_err = "SECRET_BACKEND_DSN_OR_TOKEN"
        cases = [
            (TimeoutError(secret_err), None, 200, bot.DiagEvent.QA_FAILED_TIMEOUT),
            (OSError(secret_err), None, 200, bot.DiagEvent.QA_FAILED_NETWORK),
            (None, b'{"status":"failed","speech":"err"}', 503, bot.DiagEvent.QA_FAILED_HTTP),
            (None, b"x" * (bot.MAX_QA_RESPONSE_BYTES + 1), 200, bot.DiagEvent.QA_FAILED_RESPONSE),
            (None, b"not-json", 200, bot.DiagEvent.QA_FAILED_RESPONSE),
            (None, b'{"status":"failed","speech":"x","output":{"answer_status":"not_found"}}', 200, bot.DiagEvent.QA_FAILED_RESPONSE),
            (None, b'{"status":"completed","speech":"   ","output":{"answer_status":"answered"}}', 200, bot.DiagEvent.QA_FAILED_RESPONSE),
            (None, b'{"status":"completed","speech":"ok","output":{"answer_status":"unknown"}}', 200, bot.DiagEvent.QA_FAILED_RESPONSE),
        ]
        self.reply.reset_mock()
        for idx, (side_effect, raw_bytes, status_code, expected_diag) in enumerate(cases):
            connection.getresponse.side_effect = side_effect
            if side_effect is None:
                connection.getresponse.return_value = response
                response.status = status_code
                response.read.return_value = raw_bytes
            listener = bot.PersonalBot(OWNER, self.reply, real_qa_enabled=True, diagnostics=True)
            diag_out = StringIO()
            msg_id = f"om_qa_fail_{idx}"
            with redirect_stdout(diag_out):
                listener.receive(incoming(msg_id, "PRIVATE_QUESTION_BODY"))
                listener.close()
            self.assertEqual(
                diag_out.getvalue().splitlines(),
                [
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.CALLBACK_ENTERED.value}",
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.TASK_ENQUEUED.value}",
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.QA_STARTED.value}",
                    f"{bot.DIAG_PREFIX} {expected_diag.value}",
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.REPLY_STARTED.value}",
                    f"{bot.DIAG_PREFIX} {bot.DiagEvent.REPLY_SUCCEEDED.value}",
                ],
            )
            for secret in (secret_err, "PRIVATE_QUESTION_BODY", OWNER, msg_id):
                self.assertNotIn(secret, diag_out.getvalue())

        self.assertEqual(
            [call.args for call in self.reply.call_args_list],
            [(f"om_qa_fail_{idx}", bot.QA_UNAVAILABLE) for idx in range(len(cases))],
        )

    def test_fake_sdk_wiring_real_qa_mode_and_owner_filter_intact(self):
        sdk = Mock()
        im = Mock()
        for model, methods in [
            (sdk.Client, ["app_id", "app_secret", "timeout"]),
            (im.ReplyMessageRequestBody, ["msg_type", "content", "uuid"]),
            (im.ReplyMessageRequest, ["message_id", "request_body"]),
        ]:
            builder = model.builder.return_value
            for method in methods:
                getattr(builder, method).return_value = builder
        sdk.Client.builder.return_value.build.return_value.im.v1.message.reply.return_value.success.return_value = True
        dispatcher = sdk.EventDispatcherHandler.builder.return_value

        connection = self.http.return_value
        response = connection.getresponse.return_value
        response.status = 200
        response.headers.get_content_type.return_value = "application/json"
        response.read.return_value = json.dumps(
            {"status": "completed", "speech": "模拟知识库答案。", "output": {"answer_status": "answered"}},
            ensure_ascii=False,
        ).encode("utf-8")

        def simulate_events():
            callback = dispatcher.register_p2_im_message_receive_v1.call_args.args[0]
            other = incoming("om_other_user", "其他用户的提问")
            other.event.sender.sender_id.open_id = "ou_other"
            callback(other)
            callback(incoming("om_owner_q", "氧含量要求是什么？"))
            callback(incoming("om_owner_q", "氧含量要求是什么？"))

        sdk.ws.Client.return_value.start.side_effect = simulate_events
        modules = {"lark_oapi": sdk, "lark_oapi.api.im.v1": im}
        env = {**SETTINGS, "FEISHU_ENABLE_REAL_QA": "1", "FEISHU_CONFIRM_REAL_QA": "YES"}
        output = StringIO()
        with patch.dict(sys.modules, modules), patch.object(entry, "os", Obj(environ=env)), \
                patch.object(entry.logging, "disable") as disable_log, redirect_stdout(output):
            entry.main()
        disable_log.assert_called_once_with(entry.logging.CRITICAL)
        self.assertEqual(output.getvalue(), "")
        self.http.assert_called_once_with("127.0.0.1", 8000, timeout=25.0)
        im.ReplyMessageRequest.builder.return_value.message_id.assert_called_once_with("om_owner_q")
        content = im.ReplyMessageRequestBody.builder.return_value.content.call_args.args[0]
        self.assertEqual(json.loads(content), {"text": "模拟知识库答案。"})
        sdk.Client.builder.return_value.build.return_value.im.v1.message.reply.assert_called_once()
