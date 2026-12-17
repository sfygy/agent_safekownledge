"""Verify the workbench route and exercise the real JS renderer in a browser."""

from __future__ import annotations

import html
import json
import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit

try:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    sync_playwright = None

from tests.a2a_fixtures import text_output

_HTML = (Path(__file__).resolve().parents[1] / "web" / "a2a.html").read_text(encoding="utf-8")
_BASE = "http://127.0.0.1:18643"
_IDENTITY = {"taskId": "a2a-local-task", "contextId": "local-context"}


def _console_page(a2a_base: str = "") -> str:
    """Inject the same config block that ``app.main`` writes when serving the page."""

    if not a2a_base:
        return _HTML
    config = html.escape(json.dumps({"a2aBase": a2a_base}, ensure_ascii=False), quote=True)
    meta = f'<meta name="a2a-ui-config" content="{config}">'
    return _HTML.replace("<!-- a2a-ui-config -->", meta)


def _meta_config(page: str) -> dict:
    match = re.search(r'<meta name="a2a-ui-config" content="([^"]*)">', page)
    return {} if match is None else json.loads(html.unescape(match.group(1)))


class A2APageTest(unittest.TestCase):
    def test_a2a_page_exposes_the_channel_workbench(self) -> None:
        from fastapi.testclient import TestClient

        from app.main import app, settings
        from app.a2a.router import mount_prefix

        with TestClient(app) as client:
            response = client.get("/a2a")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])
        self.assertIn("/message:stream", response.text)
        self.assertIn("lng.station.channel.input/v1", response.text)
        self.assertIn("lng.station.channel.output/v1", response.text)
        self.assertIn("原始响应 JSON", response.text)
        self.assertEqual(
            _meta_config(response.text),
            {"a2aBase": mount_prefix(settings.a2a_public_url)},
        )
        self.assertNotIn("<!-- a2a-ui-config -->", response.text)

    def test_console_injection_follows_the_public_url_prefix(self) -> None:
        from app.main import a2a_console_html

        for public_url, expected in (
            ("http://127.0.0.1:8000", ""),
            ("https://station.local/services/safety-kb/", "/services/safety-kb"),
        ):
            page = a2a_console_html(public_url)
            self.assertEqual(_meta_config(page), {"a2aBase": expected})
            self.assertNotIn("<!-- a2a-ui-config -->", page)

    def test_workbench_script_keeps_safe_display_and_repairs_known_faults(self) -> None:
        self.assertIn("payload.append === true || payload.lastChunk === false", _HTML)
        self.assertNotIn('"append" in payload', _HTML)
        self.assertIn("round.task = null", _HTML)
        self.assertIn("round.events = []", _HTML)
        self.assertIn("SSE 读取中断：", _HTML)
        self.assertIn("SSE 超过 90 秒没有新数据，已中断。", _HTML)
        self.assertIn("readStream(response, started, renewLease)", _HTML)
        self.assertIn('if (typeof onActivity === "function") onActivity();', _HTML)
        self.assertIn("(round.input?.task_id ?? null) !== null", _HTML)
        self.assertIn("card.json().catch", _HTML)
        self.assertIn('document.createElement("blockquote")', _HTML)
        self.assertIn("function a2aUrl(path)", _HTML)
        self.assertIn("element.textContent = text", _HTML)


def _snapshot(state: str, artifacts: list[dict], status: dict | None = None) -> dict:
    return {
        "id": _IDENTITY["taskId"],
        "contextId": _IDENTITY["contextId"],
        "status": status or {"state": state},
        "artifacts": artifacts,
    }


def _status(state: str, text: str, message_id: str) -> dict:
    return {
        "state": state,
        "message": {
            **_IDENTITY,
            "messageId": message_id,
            "role": "ROLE_AGENT",
            "parts": [{"mediaType": "application/json", "data": {"text": text}}],
        },
    }


def _artifact(artifact_id: str, data: dict) -> dict:
    return {"artifactId": artifact_id, "parts": [{"mediaType": "application/json", "data": data}]}


def _sse(frames: list[dict]) -> str:
    return ": ping\r\n\r\n" + "".join(
        "\r\n".join("data:" + line for line in json.dumps(frame, ensure_ascii=False, indent=2).split("\n"))
        + "\r\n\r\n"
        for frame in frames
    )


@unittest.skipUnless(sync_playwright, "browser contract needs Playwright")
class WorkbenchBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        try:
            cls.browser = playwright.chromium.launch()
        except PlaywrightError:
            try:
                cls.browser = playwright.chromium.launch(channel="msedge")
            except PlaywrightError as exc:
                raise unittest.SkipTest("Playwright Chromium and system Edge are unavailable") from exc
        cls.addClassCleanup(cls.browser.close)

    def setUp(self) -> None:
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)

    def _open(
        self,
        handle_a2a,
        *,
        a2a_base: str = "",
        seen: list[str] | None = None,
        card_body: str | None = None,
    ) -> None:
        def record(path: str) -> None:
            if seen is not None:
                seen.append(path)

        def route_request(route) -> None:
            path = urlsplit(route.request.url).path
            if path == "/a2a":
                route.fulfill(content_type="text/html; charset=utf-8", body=_console_page(a2a_base))
            elif path == a2a_base + "/health":
                record(path)
                route.fulfill(json={"status": "ok"})
            elif path == a2a_base + "/.well-known/agent-card.json":
                record(path)
                if card_body is None:
                    route.fulfill(json={"name": "本地测试名片"})
                else:
                    route.fulfill(status=200, content_type="application/json", body=card_body)
            else:
                record(path)
                handle_a2a(route, path)

        self.page.route("**/*", route_request)
        self.page.goto(f"{_BASE}/a2a")

    def test_renders_ordered_text_and_recovers_original_task_before_resuming(self) -> None:
        untrusted = '<img src="/invalid-image" onerror="window.a2aExecuted = true">'
        prompt = "请补充设备 <b>A</b>"
        progress = "检索中 <b>进度</b>"
        working = "TASK_STATE_WORKING"
        waiting = "TASK_STATE_INPUT_REQUIRED"
        completed = "TASK_STATE_COMPLETED"
        status = _status(waiting, prompt, "clarify")
        old = _artifact("answer-1", text_output("旧版本"))
        data = {
            "schema": "lng.station.channel.output/v1",
            "task_id": None,
            "text": "摘要留在 JSON",
            "blocks": [
                {"type": "text", "style": "body", "content": "第一块 " + untrusted},
                {"type": "text", "style": "bullets", "content": "- 要点甲\n- 要点乙"},
                {
                    "type": "text", "style": "numbered", "content": "按序查看",
                    "steps": [{"content": "检查资料", "risk": False}, {"content": "复核", "risk": True}],
                },
                {"type": "quote", "content": "条款正文", "citation": "出处：《规程》第三条"},
                {"type": "text", "style": "emphasis", "content": "最后一块"},
            ],
        }
        first = _artifact("answer-1", data)
        second = _artifact("answer-2", text_output("Get 补回的答复"))
        third = _artifact("answer-3", text_output("续跑答复"))
        posts, gets, paths = [], [], []
        waiting_task = _snapshot(waiting, [first, second], status)

        def handle(route, path: str) -> None:
            paths.append(path)
            if route.request.method == "GET":
                gets.append(route.request.url)
                route.fulfill(json=waiting_task)
                return
            posts.append((route.request.post_data_json, route.request.headers))
            if len(posts) == 1:
                frames = [
                    {"task": _snapshot(working, [old])},
                    {"statusUpdate": {**_IDENTITY, "status": _status(working, progress, "progress-1")}},
                    {"artifactUpdate": {**_IDENTITY, "artifact": first}},
                    {"artifactUpdate": {**_IDENTITY, "artifact": first}},
                    {"task": _snapshot(working, [first])},
                ]
            else:
                frames = [
                    {"task": _snapshot(working, [second])},
                    {"artifactUpdate": {**_IDENTITY, "artifact": third}},
                    {"statusUpdate": {**_IDENTITY, "status": {"state": completed}}},
                ]
            route.fulfill(content_type="text/event-stream", body=_sse(frames))

        self._open(handle)
        self.page.locator("#bearer-token").fill("fixture-token")
        self.page.locator("#request-json").fill(json.dumps({
            **json.loads(self.page.locator("#request-json").input_value()),
            "configuration": {"returnImmediately": True},
        }))
        self.page.locator("#send-request").click()
        expect(self.page.locator("#task-state")).to_have_text(waiting)
        expect(self.page.locator("#response-note")).to_contain_text("已更新原 Task")
        expect(self.page.locator("#process-output li")).to_have_text(progress)
        expect(self.page.get_by_text(prompt, exact=True)).to_be_visible()
        expect(self.page.locator("#business-output section[data-artifact-id]")).to_have_count(2)
        expect(self.page.locator("[data-artifact-id='answer-1'] .text-blocks > *")).to_have_text([
            "第一块 " + untrusted, "要点甲要点乙", "按序查看检查资料风险 复核", "条款正文出处：《规程》第三条", "最后一块",
        ])
        expect(self.page.locator(".risk-step")).to_have_text("风险 复核")
        expect(self.page.locator("#business-output img, #process-output b, #business-output b")).to_have_count(0)
        expect(self.page.locator("#business-output")).not_to_contain_text("摘要留在 JSON")
        self.assertFalse(self.page.evaluate("Boolean(window.a2aExecuted)"))

        self.page.locator("#get-task").click()
        expect(self.page.locator("#get-task")).to_be_enabled()
        expect(self.page.locator("#business-output section[data-artifact-id]")).to_have_count(2)

        self.page.locator("#quick-question").fill("补充了一句文字")
        self.page.locator("#generate-resume").click()
        self.page.locator("#send-request").click()
        expect(self.page.locator("#task-state")).to_have_text(completed)
        expect(self.page.locator("#business-output section[data-artifact-id]")).to_have_count(3)
        self.assertEqual(
            self.page.locator("#business-output section[data-artifact-id]").evaluate_all(
                "(items) => items.map(item => item.dataset.artifactId)"
            ),
            ["answer-1", "answer-2", "answer-3"],
        )

        initial, first_headers = posts[0]
        self.assertEqual(set(initial), {"message"})
        self.assertEqual(first_headers["accept"], "text/event-stream")
        self.assertEqual(first_headers["a2a-version"], "1.0")
        self.assertEqual(first_headers["authorization"], "Bearer fixture-token")
        self.assertNotIn("taskId", initial["message"])
        part, = initial["message"]["parts"]
        self.assertEqual(part["mediaType"], "application/json")
        self.assertEqual(part["data"]["schema"], "lng.station.channel.input/v1")
        self.assertIsNone(part["data"]["task_id"])
        resumed = posts[1][0]["message"]
        self.assertNotEqual(initial["message"]["messageId"], resumed["messageId"])
        self.assertTrue(part["data"]["session_id"].strip())
        self.assertEqual(resumed["parts"][0]["data"]["session_id"], part["data"]["session_id"])
        self.assertEqual((resumed["taskId"], resumed["contextId"]), tuple(_IDENTITY.values()))
        self.assertEqual(resumed["parts"][0]["data"]["text"], "补充了一句文字")
        self.assertEqual(gets, [f"{_BASE}/tasks/a2a-local-task?historyLength=0"] * 2)
        self.assertEqual(paths, ["/message:stream", "/tasks/a2a-local-task", "/tasks/a2a-local-task", "/message:stream"])

    def test_business_template_error_stays_on_original_http_response(self) -> None:
        paths = []

        def handle(route, path: str) -> None:
            paths.append(path)
            route.fulfill(status=400, json={"error": {
                "message": "This business task requires a registered task-view template",
                "details": [{"reason": "UNSUPPORTED_OPERATION"}],
            }})

        self._open(handle)
        body = json.loads(self.page.locator("#request-json").input_value())
        body["message"]["parts"][0]["data"]["task_id"] = "local-business-1"
        self.page.locator("#request-json").fill(json.dumps(body))
        self.page.locator("#send-request").click()
        expect(self.page.locator("#http-status")).to_have_text("HTTP 400")
        expect(self.page.locator("#business-output")).to_contain_text("registered task-view template")
        expect(self.page.locator("#get-task")).to_be_disabled()
        self.assertEqual(paths, ["/message:stream"])

    def test_foreign_blocks_remain_literal_beside_valid_text(self) -> None:
        untrusted = '<img src="/invalid-image" onerror="window.a2aExecuted = true">'
        data = {
            "schema": "lng.station.channel.output/v1",
            "task_id": None,
            "text": "摘要留在 JSON",
            "blocks": [
                {"type": "text", "style": "body", "content": "仍应可见的文字"},
                {"type": "table", "title": untrusted, "columns": [], "rows": []},
                {"type": "not-a-real-block", "mystery": untrusted},
            ],
        }

        def handle(route, path: str) -> None:
            frame = {"task": _snapshot("TASK_STATE_COMPLETED", [_artifact("mixed-1", data)])}
            route.fulfill(
                content_type="text/event-stream",
                body="data: " + json.dumps(frame, ensure_ascii=False) + "\n\n",
            )

        self._open(handle)
        self.page.locator("#send-request").click()
        expect(self.page.locator("#task-state")).to_have_text("TASK_STATE_COMPLETED")
        expect(self.page.locator("[data-artifact-id='mixed-1'] .speech")).to_have_text("仍应可见的文字")
        panel = self.page.locator("#business-output")
        expect(panel).to_contain_text("非文字块，已按 JSON 原文显示。")
        expect(panel).to_contain_text('"type":"table"')
        expect(panel).to_contain_text('"type":"not-a-real-block"')
        expect(panel).to_contain_text("window.a2aExecuted = true")
        expect(panel).not_to_contain_text("摘要留在 JSON")
        expect(self.page.locator("#business-output table, #business-output img, #business-output b")).to_have_count(0)
        self.assertFalse(self.page.evaluate("Boolean(window.a2aExecuted)"))

    def test_stream_accepts_lf_crlf_and_bare_cr(self) -> None:
        separators = {"帧 LF": "\n", "帧 CRLF": "\r\n", "帧 CR": "\r"}

        def handle(route, path: str) -> None:
            question = route.request.post_data_json["message"]["parts"][0]["data"]["text"]
            separator = separators[question]
            frame = {"task": _snapshot("TASK_STATE_COMPLETED", [_artifact("sep-1", text_output(question))])}
            route.fulfill(
                content_type="text/event-stream",
                body="data: " + json.dumps(frame, ensure_ascii=False) + separator + separator,
            )

        self._open(handle)
        for question in separators:
            self.page.locator("#quick-question").fill(question)
            self.page.locator("#generate-request").click()
            self.page.locator("#send-request").click()
            expect(self.page.locator("#task-state")).to_have_text("TASK_STATE_COMPLETED")
            expect(self.page.locator("[data-artifact-id='sep-1'] .speech")).to_have_text(question)

    def test_prefixed_deployment_routes_card_health_stream_and_get(self) -> None:
        base = "/services/safety-kb"
        waiting = "TASK_STATE_INPUT_REQUIRED"
        working = "TASK_STATE_WORKING"
        status = _status(waiting, "请补充设备。", "clarify")
        snapshot = _snapshot(waiting, [_artifact("answer-1", text_output("前缀部署答复"))], status)
        paths: list[str] = []

        def handle(route, path: str) -> None:
            if route.request.method == "GET":
                route.fulfill(json=snapshot)
                return
            frames = [
                {"task": _snapshot(working, [])},
                {"statusUpdate": {**_IDENTITY, "status": _status(working, "检索中", "progress-1")}},
            ]
            route.fulfill(content_type="text/event-stream", body=_sse(frames))

        self._open(handle, a2a_base=base, seen=paths)
        expect(self.page.locator("#service-pill")).to_have_text("服务在线")
        expect(self.page.locator("#agent-name")).to_contain_text("本地测试名片")
        self.page.locator("#bearer-token").fill("fixture-token")
        self.page.locator("#send-request").click()
        expect(self.page.locator("#task-state")).to_have_text(waiting)
        expect(self.page.locator("#response-note")).to_contain_text("已更新原 Task")
        expect(self.page.locator("[data-artifact-id='answer-1'] .speech")).to_have_text("前缀部署答复")

        self.assertIn(base + "/health", paths)
        self.assertIn(base + "/.well-known/agent-card.json", paths)
        self.assertEqual(
            paths[-2:],
            [base + "/message:stream", base + "/tasks/a2a-local-task"],
        )
        for site_root in ("/health", "/.well-known/agent-card.json", "/message:stream", "/tasks/a2a-local-task"):
            self.assertNotIn(site_root, paths)

    def test_prefixed_deployment_routes_send_fallback(self) -> None:
        base = "/services/safety-kb"
        completed = "TASK_STATE_COMPLETED"
        snapshot = _snapshot(completed, [_artifact("answer-1", text_output("Send 答复"))])
        paths: list[str] = []

        def handle(route, path: str) -> None:
            if route.request.method == "GET":
                route.fulfill(json=snapshot)
            elif path == base + "/message:stream":
                route.fulfill(status=405, json={"error": {"message": "stream unavailable"}})
            elif path == base + "/message:send":
                route.fulfill(json={"task": snapshot})
            else:
                route.fulfill(status=500)

        self._open(handle, a2a_base=base, seen=paths)
        expect(self.page.locator("#service-pill")).to_have_text("服务在线")
        self.page.locator("#send-request").click()
        expect(self.page.locator("#task-state")).to_have_text(completed)
        expect(self.page.locator("[data-artifact-id='answer-1'] .speech")).to_have_text("Send 答复")

        self.assertEqual(
            paths[-3:],
            [base + "/message:stream", base + "/message:send", base + "/tasks/a2a-local-task"],
        )
        self.assertNotIn("/message:send", paths)

    def test_expired_handle_drops_the_old_snapshot(self) -> None:
        answer = "过期答复不应继续显示"

        def handle(route, path: str) -> None:
            if route.request.method == "GET":
                route.fulfill(status=404, json={"error": {"message": "task missing"}})
                return
            frame = {"task": _snapshot("TASK_STATE_COMPLETED", [_artifact("old-1", text_output(answer))])}
            route.fulfill(content_type="text/event-stream", body=_sse([frame]))

        self._open(handle)
        self.page.locator("#send-request").click()
        expect(self.page.locator("[data-artifact-id='old-1'] .speech")).to_have_text(answer)
        self.page.locator("#get-task").click()
        expect(self.page.locator("#response-note")).to_have_text("原 Task 句柄已失效。")
        expect(self.page.locator("#task-state")).to_have_text("无 Task 快照")
        expect(self.page.locator("#http-status")).to_have_text("HTTP 404")
        expect(self.page.locator("#business-output")).not_to_contain_text(answer)
        expect(self.page.locator("#process-output")).not_to_contain_text(answer)
        expect(self.page.locator("#get-task")).to_be_disabled()

    def test_append_false_keeps_the_whole_artifact(self) -> None:
        methods: list[str] = []

        def handle(route, path: str) -> None:
            methods.append(route.request.method)
            if route.request.method == "GET":
                route.fulfill(status=500, json={"error": {"message": "should not query"}})
                return
            frames = [
                {"task": _snapshot("TASK_STATE_WORKING", [])},
                {"artifactUpdate": {
                    **_IDENTITY,
                    "append": False,
                    "lastChunk": True,
                    "artifact": _artifact("whole-1", text_output("完整产物")),
                }},
                {"statusUpdate": {**_IDENTITY, "status": {"state": "TASK_STATE_COMPLETED"}}},
            ]
            route.fulfill(content_type="text/event-stream", body=_sse(frames))

        self._open(handle)
        self.page.locator("#send-request").click()
        expect(self.page.locator("#task-state")).to_have_text("TASK_STATE_COMPLETED")
        expect(self.page.locator("[data-artifact-id='whole-1'] .speech")).to_have_text("完整产物")
        expect(self.page.locator("#response-note")).not_to_contain_text("SSE 必须发送完整 Artifact")
        self.assertEqual(methods, ["POST"])

    def test_protocol_error_is_not_reported_as_a_bare_disconnect(self) -> None:
        def handle(route, path: str) -> None:
            if route.request.method == "GET":
                route.fulfill(json=_snapshot("TASK_STATE_WORKING", []))
                return
            frames = [
                {"task": _snapshot("TASK_STATE_WORKING", [])},
                {"artifactUpdate": {
                    **_IDENTITY,
                    "append": True,
                    "artifact": _artifact("part-1", text_output("增量")),
                }},
            ]
            route.fulfill(content_type="text/event-stream", body=_sse(frames))

        self._open(handle)
        self.page.locator("#send-request").click()
        expect(self.page.locator("#response-note")).to_contain_text("SSE 读取中断：SSE 必须发送完整 Artifact。")
        expect(self.page.locator("#business-output")).not_to_contain_text("增量")

    def test_omitted_task_id_still_falls_back_to_send(self) -> None:
        paths: list[str] = []

        def handle(route, path: str) -> None:
            paths.append(path)
            if path == "/message:stream":
                route.fulfill(status=405, json={"error": {"message": "stream unavailable"}})
            elif path == "/message:send":
                route.fulfill(json={"task": _snapshot(
                    "TASK_STATE_COMPLETED",
                    [_artifact("send-1", text_output("回退答复"))],
                )})
            else:
                route.fulfill(json=_snapshot(
                    "TASK_STATE_COMPLETED",
                    [_artifact("send-1", text_output("回退答复"))],
                ))

        self._open(handle)
        body = json.loads(self.page.locator("#request-json").input_value())
        del body["message"]["parts"][0]["data"]["task_id"]
        self.page.locator("#request-json").fill(json.dumps(body))
        self.page.locator("#send-request").click()
        expect(self.page.locator("[data-artifact-id='send-1'] .speech")).to_have_text("回退答复")
        self.assertEqual(paths[:2], ["/message:stream", "/message:send"])

    def test_unreadable_card_leaves_the_health_pill_alone(self) -> None:
        self._open(lambda route, path: route.fulfill(status=404), card_body="{")
        expect(self.page.locator("#service-pill")).to_have_text("服务在线")
        expect(self.page.locator("#agent-name")).to_have_text("Agent Card 读取失败")

