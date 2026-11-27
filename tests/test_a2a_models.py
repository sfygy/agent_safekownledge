"""Protocol objects use A2A 1.0 wire names."""

from __future__ import annotations

import base64
import unittest

from pydantic import ValidationError

from app.a2a.card import CARD_CACHE_CONTROL, build_agent_card
from app.a2a.errors import (
    content_type_not_supported,
    deadline_exceeded,
    internal_error,
    invalid_argument,
    task_not_cancelable,
    task_not_found,
    unauthenticated,
    unsupported_operation,
    version_not_supported,
)
from app.a2a.machine import TaskState
from app.a2a.models import (
    AgentCard,
    Artifact,
    InboundMessage,
    Message,
    Part,
    SendMessageRequest,
    StreamEvent,
    Task,
    TaskStatus,
    status_message,
    wire_dump,
)
from app.config import Settings


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_name": "lng-safety-kb",
        "app_env": "local",
        "llm_base_url": "",
        "llm_model": "",
        "llm_api_key": "",
        "bge_model_path": ".",
        "kingbase_url": "",
        "milvus_uri": "",
        "milvus_token": "",
        "a2a_public_url": "http://127.0.0.1:8000",
        "a2a_sqlite_path": "data/a2a_tasks.sqlite",
        "a2a_bearer_token": "",
        "a2a_send_wait_seconds": 90,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _user_message() -> dict[str, object]:
    return {
        "messageId": "msg-1",
        "role": "ROLE_USER",
        "parts": [
            {
                "data": {"schema": "lng.station.worker.input/v1"},
                "mediaType": "application/json",
            }
        ],
    }


class ProtocolModelTest(unittest.TestCase):
    def test_part_keeps_one_content_field_and_drops_unknown_fields(self) -> None:
        part = Part.model_validate({"kind": "text", "text": "你好"})
        self.assertEqual(wire_dump(part), {"text": "你好"})

        with self.assertRaises(ValidationError):
            Part.model_validate({"kind": "text"})
        with self.assertRaises(ValidationError):
            Part.model_validate({"text": "你好", "data": {"schema": "x"}})

    def test_raw_must_be_base64_within_two_mebibytes(self) -> None:
        encoded = base64.b64encode(b"safe").decode()
        self.assertEqual(wire_dump(Part(raw=encoded)), {"raw": encoded})
        with self.assertRaises(ValidationError):
            Part(raw="????")
        too_large = base64.b64encode(b"a" * (2 * 1024 * 1024 + 1)).decode()
        with self.assertRaises(ValidationError):
            Part(raw=too_large)

    def test_short_enum_names_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            Message.model_validate({**_user_message(), "role": "user"})
        with self.assertRaises(ValidationError):
            TaskStatus.model_validate({"state": "working"})
        self.assertEqual(TaskStatus(state=TaskState.WORKING).state, TaskState.WORKING)

    def test_inbound_message_requires_json_data_and_rejects_card_reply(self) -> None:
        message = InboundMessage.model_validate(_user_message())
        self.assertIsNone(message.taskId)
        blank = _user_message()
        blank["taskId"] = ""
        self.assertIsNone(InboundMessage.model_validate(blank).taskId)

        missing_type = _user_message()
        missing_type["parts"] = [{"data": {"schema": "lng.station.worker.input/v1"}}]
        with self.assertRaises(ValidationError):
            InboundMessage.model_validate(missing_type)
        replied = _user_message()
        replied["parts"] = [
            {
                "data": {"schema": "lng.station.worker.input/v1", "card_reply": {"option_id": "a"}},
                "mediaType": "application/json",
            }
        ]
        with self.assertRaises(ValidationError):
            InboundMessage.model_validate(replied)

    def test_absent_return_immediately_stays_absent(self) -> None:
        request = SendMessageRequest.model_validate({"message": _user_message()})
        self.assertIsNone(request.configuration)
        explicit = SendMessageRequest.model_validate(
            {"message": _user_message(), "configuration": {"returnImmediately": True}}
        )
        self.assertIs(explicit.configuration.returnImmediately, True)

    def test_server_message_is_one_text_part(self) -> None:
        message = status_message(
            message_id="status-1",
            task_id="task-1",
            context_id="ctx-1",
            text="正在检索安全经验知识。",
        )
        self.assertEqual(message.role, "ROLE_AGENT")
        self.assertEqual(wire_dump(message)["parts"], [{"text": "正在检索安全经验知识。"}])
        with self.assertRaises(ValidationError):
            Message(
                messageId="status-1",
                role="ROLE_AGENT",
                taskId="task-1",
                parts=[Part(text="缺上下文")],
            )

    def test_task_hides_history_unless_requested(self) -> None:
        history = [
            status_message(
                message_id=message_id,
                task_id="task-1",
                context_id="ctx-1",
                text=message_id,
            )
            for message_id in ("m1", "m2", "m3")
        ]
        task = Task(
            id="task-1",
            contextId="ctx-1",
            status=TaskStatus(state=TaskState.WORKING, message=history[-1]),
            history=history,
        )
        self.assertNotIn("history", task.wire())
        self.assertNotIn("history", task.wire(history_length=0))
        recent = task.wire(history_length=2)["history"]
        self.assertEqual([item["messageId"] for item in recent], ["m2", "m3"])
        with self.assertRaises(ValueError):
            task.wire(history_length=-1)

    def test_stream_event_has_exactly_one_payload(self) -> None:
        event = StreamEvent.model_validate(
            {"task": {"id": "task-1", "contextId": "ctx-1", "status": {"state": "TASK_STATE_WORKING"}}}
        )
        dumped = wire_dump(event)
        self.assertEqual(set(dumped), {"task"})
        self.assertEqual(dumped["task"]["contextId"], "ctx-1")
        with self.assertRaises(ValidationError):
            StreamEvent.model_validate({"message": {"messageId": "msg-1", "role": "ROLE_AGENT"}})
        with self.assertRaises(ValidationError):
            StreamEvent.model_validate(
                {
                    "statusUpdate": {
                        "taskId": "task-1",
                        "contextId": "ctx-1",
                        "status": {"state": "TASK_STATE_COMPLETED"},
                    },
                    "artifactUpdate": {
                        "taskId": "task-1",
                        "contextId": "ctx-1",
                        "artifact": {"artifactId": "art-1", "parts": [{"text": "x"}]},
                    },
                }
            )

    def test_status_and_artifact_updates_serialize_alone(self) -> None:
        status = StreamEvent.model_validate(
            {
                "statusUpdate": {
                    "taskId": "task-1",
                    "contextId": "ctx-1",
                    "status": {
                        "state": "TASK_STATE_COMPLETED",
                        "message": {
                            "messageId": "status-1",
                            "role": "ROLE_AGENT",
                            "taskId": "task-1",
                            "contextId": "ctx-1",
                            "parts": [{"text": "按原文回答。"}],
                        },
                    },
                }
            }
        )
        status_dump = wire_dump(status)
        self.assertEqual(set(status_dump), {"statusUpdate"})
        self.assertEqual(status_dump["statusUpdate"]["taskId"], "task-1")
        self.assertEqual(status_dump["statusUpdate"]["contextId"], "ctx-1")
        self.assertEqual(status_dump["statusUpdate"]["status"]["message"]["messageId"], "status-1")
        self.assertEqual(status_dump["statusUpdate"]["status"]["message"]["role"], "ROLE_AGENT")

        artifact = StreamEvent.model_validate(
            {
                "artifactUpdate": {
                    "taskId": "task-1",
                    "contextId": "ctx-1",
                    "artifact": {
                        "artifactId": "art-1",
                        "parts": [
                            {"data": {"status": "completed"}, "mediaType": "application/json"}
                        ],
                    },
                }
            }
        )
        artifact_dump = wire_dump(artifact)
        self.assertEqual(set(artifact_dump), {"artifactUpdate"})
        self.assertEqual(artifact_dump["artifactUpdate"]["taskId"], "task-1")
        self.assertEqual(artifact_dump["artifactUpdate"]["contextId"], "ctx-1")
        self.assertEqual(artifact_dump["artifactUpdate"]["artifact"]["artifactId"], "art-1")
        self.assertEqual(
            artifact_dump["artifactUpdate"]["artifact"]["parts"][0]["mediaType"],
            "application/json",
        )

    def test_artifact_does_not_keep_chunk_flags(self) -> None:
        artifact = Artifact.model_validate(
            {
                "artifactId": "art-1",
                "append": True,
                "lastChunk": True,
                "parts": [{"data": {"status": "completed"}, "mediaType": "application/json"}],
            }
        )
        dumped = wire_dump(artifact)
        self.assertEqual(set(dumped), {"artifactId", "parts"})
        self.assertEqual(dumped["parts"][0]["data"]["status"], "completed")


class AgentCardTest(unittest.TestCase):
    def test_card_uses_supported_interfaces_and_hides_security_without_a_token(self) -> None:
        card = build_agent_card(_settings(a2a_public_url="http://127.0.0.1:8000/")).wire()
        self.assertEqual(CARD_CACHE_CONTROL, "no-store")
        self.assertNotIn("url", card)
        self.assertNotIn("protocolVersion", card)
        self.assertEqual(card["supportedInterfaces"][0]["url"], "http://127.0.0.1:8000")
        self.assertEqual(card["supportedInterfaces"][0]["protocolBinding"], "HTTP+JSON")
        self.assertEqual(card["supportedInterfaces"][0]["protocolVersion"], "1.0")
        self.assertIs(card["capabilities"]["streaming"], True)
        self.assertIs(card["capabilities"]["pushNotifications"], False)
        self.assertIs(card["capabilities"]["extendedAgentCard"], False)
        self.assertTrue(card["skills"][0]["description"])
        self.assertNotIn("securitySchemes", card)
        self.assertNotIn("securityRequirements", card)

    def test_configured_bearer_uses_schemes_and_does_not_copy_the_token(self) -> None:
        card = build_agent_card(_settings(a2a_bearer_token="super-secret")).wire()
        self.assertEqual(
            card["securitySchemes"]["bearer"]["httpAuthSecurityScheme"]["scheme"],
            "Bearer",
        )
        self.assertEqual(card["securityRequirements"], [{"schemes": {"bearer": {"list": []}}}])
        self.assertNotIn("super-secret", str(card))

    def test_card_rejects_a_top_level_url(self) -> None:
        payload = build_agent_card(_settings()).wire()
        payload["url"] = "http://127.0.0.1:8000"
        with self.assertRaises(ValidationError):
            AgentCard.model_validate(payload)


class ErrorBodyTest(unittest.TestCase):
    def test_error_constructors_use_http_codes_and_reasons_without_the_error_suffix(self) -> None:
        cases = (
            (task_not_found("task-1"), 404, "NOT_FOUND", "TASK_NOT_FOUND", {"taskId": "task-1"}),
            (
                task_not_cancelable("task-1"),
                400,
                "FAILED_PRECONDITION",
                "TASK_NOT_CANCELABLE",
                {"taskId": "task-1"},
            ),
            (version_not_supported(), 400, "FAILED_PRECONDITION", "VERSION_NOT_SUPPORTED", None),
            (content_type_not_supported(), 400, "INVALID_ARGUMENT", "CONTENT_TYPE_NOT_SUPPORTED", None),
            (invalid_argument(), 400, "INVALID_ARGUMENT", "INVALID_ARGUMENT", None),
            (unsupported_operation(), 400, "FAILED_PRECONDITION", "UNSUPPORTED_OPERATION", None),
            (unauthenticated(), 401, "UNAUTHENTICATED", "UNAUTHENTICATED", None),
            (deadline_exceeded(), 504, "DEADLINE_EXCEEDED", "DEADLINE_EXCEEDED", None),
            (internal_error(), 500, "INTERNAL", "INTERNAL", None),
        )
        for body, code, status, reason, metadata in cases:
            with self.subTest(reason=reason):
                error = body["error"]
                self.assertEqual(error["code"], code)
                self.assertEqual(error["status"], status)
                self.assertTrue(error["message"])
                info = error["details"][0]
                self.assertEqual(info["@type"], "type.googleapis.com/google.rpc.ErrorInfo")
                self.assertEqual(info["reason"], reason)
                self.assertEqual(info["domain"], "a2a-protocol.org")
                self.assertFalse(reason.endswith("Error"))
                if metadata is None:
                    self.assertNotIn("metadata", info)
                else:
                    self.assertEqual(info["metadata"], metadata)
        self.assertEqual(
            task_not_found("task-1")["error"]["message"],
            "The specified task ID does not exist or is not accessible",
        )
        self.assertNotIn("taskId", str(unauthenticated()))


if __name__ == "__main__":
    unittest.main()
