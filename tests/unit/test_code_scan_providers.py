"""Unit tests for the OpenAI-only decision provider runtime."""

from __future__ import annotations

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from code_scan_agent.agents.providers import (
    OpenAIDecisionProvider,
    ProviderError,
    build_decision_provider,
    classify_provider_error,
)
from code_scan_agent.agents.observability import AgentRunLogger
from code_scan_agent.config import LlmSettings, Settings, resolve_settings_path
from code_scan_agent.models import (
    CandidateFinding,
    CodeSpan,
    EvidenceRef,
    ScannerDefinition,
    ScanTask,
    TaskFacts,
    TaskTarget,
)
from code_scan_agent.storage import ArtifactStore


class ProviderSelectionTests(unittest.TestCase):
    def test_build_decision_provider_uses_openai_env_key_and_base_url(self) -> None:
        fake_module = build_openai_module(FakeOpenAIClientFactory)
        settings = LlmSettings(
            provider="openai",
            model="glm-5",
            verifier_model="glm-5",
            base_url="https://example.invalid/v1",
        )

        with patch.dict(sys.modules, {"openai": fake_module}):
            with patch.dict(os.environ, {"OPENAI_API_KEY": "env-openai-key"}, clear=False):
                provider = build_decision_provider(settings)

        self.assertIsInstance(provider, OpenAIDecisionProvider)
        self.assertIsNotNone(FakeOpenAIClientFactory.last_instance)
        self.assertEqual(
            FakeOpenAIClientFactory.last_instance.init_kwargs,
            {
                "api_key": "env-openai-key",
                "base_url": "https://example.invalid/v1",
            },
        )

    def test_build_decision_provider_prefers_openai_explicit_key_over_env(self) -> None:
        fake_module = build_openai_module(FakeOpenAIClientFactory)
        settings = LlmSettings(
            provider="openai",
            model="glm-5",
            verifier_model="glm-5",
            api_key="settings-openai-key",
        )

        with patch.dict(sys.modules, {"openai": fake_module}):
            with patch.dict(os.environ, {"OPENAI_API_KEY": "env-openai-key"}, clear=False):
                provider = build_decision_provider(settings)

        self.assertIsInstance(provider, OpenAIDecisionProvider)
        self.assertIsNotNone(FakeOpenAIClientFactory.last_instance)
        self.assertEqual(
            FakeOpenAIClientFactory.last_instance.init_kwargs,
            {"api_key": "settings-openai-key"},
        )

    def test_build_decision_provider_rejects_mock_provider(self) -> None:
        settings = LlmSettings(provider="mock")

        with self.assertRaisesRegex(
            ProviderError,
            "llm.provider=mock has been removed; only openai is supported",
        ):
            build_decision_provider(settings)

    def test_build_decision_provider_rejects_anthropic_provider(self) -> None:
        settings = LlmSettings(provider="anthropic")

        with self.assertRaisesRegex(
            ProviderError,
            "llm.provider=anthropic has been removed; only openai is supported",
        ):
            build_decision_provider(settings)

    def test_build_decision_provider_rejects_dashscope_provider(self) -> None:
        settings = LlmSettings(provider="dashscope")

        with self.assertRaisesRegex(
            ProviderError,
            "llm.provider=dashscope has been removed; use provider=openai with llm.base_url",
        ):
            build_decision_provider(settings)

    def test_build_decision_provider_rejects_unknown_provider(self) -> None:
        settings = LlmSettings(provider="azure-openai")

        with self.assertRaisesRegex(
            ProviderError,
            "unsupported llm.provider: azure-openai; only openai is supported",
        ):
            build_decision_provider(settings)

    def test_build_decision_provider_requires_openai_key(self) -> None:
        settings = LlmSettings(
            provider="openai",
            model="glm-5",
            verifier_model="glm-5",
            api_key=None,
        )

        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}, clear=False):
            with self.assertRaisesRegex(
                ProviderError,
                "openai provider requires llm.api_key or OPENAI_API_KEY",
            ):
                build_decision_provider(settings)

    def test_build_decision_provider_requires_openai_dependency(self) -> None:
        settings = LlmSettings(
            provider="openai",
            model="glm-5",
            verifier_model="glm-5",
            api_key="test-openai-key",
        )

        with patch(
            "code_scan_agent.agents.providers.import_module",
            side_effect=ModuleNotFoundError("No module named 'openai'"),
        ):
            with self.assertRaisesRegex(
                ProviderError,
                "openai provider requires optional dependency 'openai'",
            ):
                build_decision_provider(settings)

    def test_build_decision_provider_wraps_client_init_failure(self) -> None:
        fake_module = build_openai_module(FailingOpenAIClientFactory)
        settings = LlmSettings(
            provider="openai",
            model="glm-5",
            verifier_model="glm-5",
            api_key="test-openai-key",
        )

        with patch.dict(sys.modules, {"openai": fake_module}):
            with self.assertRaisesRegex(
                ProviderError,
                "failed to initialize openai client: boom",
            ):
                build_decision_provider(settings)


class OpenAIDecisionProviderTests(unittest.TestCase):
    def test_openai_scanner_decisions_parse_structured_payload(self) -> None:
        provider = OpenAIDecisionProvider(
            client=FakeOpenAIClient(
                [
                    FakeOpenAIResponse(
                        output=[
                            FakeOpenAIOutputItem(
                                [
                                    FakeOpenAIParsedContent(
                                        {
                                            "decisions": [
                                                {
                                                    "verdict": "suspicious",
                                                    "category": "authorization",
                                                    "title": "接口缺少对象级授权校验",
                                                    "summary": "存在越权风险。",
                                                    "confidence": "medium",
                                                    "referenced_evidence_ids": ["ev-1"],
                                                    "rationale": ["缺少 owner 比对"],
                                                    "follow_up": "确认服务层是否已拦截。",
                                                }
                                            ]
                                        }
                                    )
                                ]
                            )
                        ]
                    )
                ]
            ),
            model="glm-5",
            verifier_model="glm-5",
        )

        decisions = provider.build_scanner_decisions(
            task=build_task(),
            facts=build_task_facts(),
            scanner=build_scanner_definition(),
            prompt="请输出 ScannerDecision。",
        )

        self.assertEqual(len(decisions), 1)
        self.assertEqual(decisions[0].verdict, "suspicious")
        self.assertEqual(decisions[0].referenced_evidence_ids, ["ev-1"])
        self.assertEqual(provider.client.responses.calls[0]["model"], "glm-5")
        self.assertEqual(
            provider.client.responses.calls[0]["text"]["format"]["type"],
            "json_schema",
        )

    def test_openai_verifier_decision_parse_structured_payload(self) -> None:
        provider = OpenAIDecisionProvider(
            client=FakeOpenAIClient(
                [
                    FakeOpenAIResponse(
                        output=[
                            FakeOpenAIOutputItem(
                                [
                                    FakeOpenAIParsedContent(
                                        {
                                            "decision": {
                                                "verdict": "confirmed",
                                                "final_severity": "high",
                                                "confidence": "medium-high",
                                                "title": "接口缺少对象级授权校验",
                                                "summary": "候选发现成立。",
                                                "recommendation": "补充 owner 校验。",
                                                "evidence_ids": ["ev-1"],
                                                "disagreement_note": "无",
                                            }
                                        }
                                    )
                                ]
                            )
                        ]
                    )
                ]
            ),
            model="glm-5",
            verifier_model="glm-5",
        )

        decision = provider.build_verifier_decision(
            candidate=build_candidate_finding(),
            raw_findings=[{"raw_finding_id": "raw-1", "verdict": "suspicious"}],
            prompt="请输出 VerifierDecision。",
        )

        self.assertEqual(decision.verdict, "confirmed")
        self.assertEqual(decision.evidence_ids, ["ev-1"])
        self.assertEqual(provider.client.responses.calls[0]["model"], "glm-5")

    def test_openai_scanner_decisions_normalise_live_scalar_sequence_fields(self) -> None:
        provider = OpenAIDecisionProvider(
            client=FakeOpenAIClient(
                [
                    FakeOpenAIResponse(
                        output=[
                            FakeOpenAIOutputItem(
                                [
                                    FakeOpenAIParsedContent(
                                        {
                                            "decisions": [
                                                {
                                                    "verdict": "suspicious",
                                                    "category": "authorization",
                                                    "title": "接口缺少对象级授权校验",
                                                    "summary": "存在越权风险。",
                                                    "confidence": "medium",
                                                    "referenced_evidence_ids": "ev-1",
                                                    "rationale": "缺少 owner 比对",
                                                    "follow_up": "确认服务层是否已拦截。",
                                                }
                                            ]
                                        }
                                    )
                                ]
                            )
                        ]
                    )
                ]
            ),
            model="glm-5",
            verifier_model="glm-5",
        )

        decisions = provider.build_scanner_decisions(
            task=build_task(),
            facts=build_task_facts(),
            scanner=build_scanner_definition(),
            prompt="请输出 ScannerDecision。",
        )

        self.assertEqual(decisions[0].referenced_evidence_ids, ["ev-1"])
        self.assertEqual(decisions[0].rationale, ["缺少 owner 比对"])

    def test_openai_verifier_decision_normalise_live_scalar_sequence_fields(self) -> None:
        provider = OpenAIDecisionProvider(
            client=FakeOpenAIClient(
                [
                    FakeOpenAIResponse(
                        output=[
                            FakeOpenAIOutputItem(
                                [
                                    FakeOpenAIParsedContent(
                                        {
                                            "decision": {
                                                "verdict": "confirmed",
                                                "final_severity": "high",
                                                "confidence": "medium-high",
                                                "title": "接口缺少对象级授权校验",
                                                "summary": "候选发现成立。",
                                                "recommendation": "补充 owner 校验。",
                                                "evidence_ids": "ev-1",
                                                "disagreement_note": "无",
                                            }
                                        }
                                    )
                                ]
                            )
                        ]
                    )
                ]
            ),
            model="glm-5",
            verifier_model="glm-5",
        )

        decision = provider.build_verifier_decision(
            candidate=build_candidate_finding(),
            raw_findings=[{"raw_finding_id": "raw-1", "verdict": "suspicious"}],
            prompt="请输出 VerifierDecision。",
        )

        self.assertEqual(decision.evidence_ids, ["ev-1"])

    def test_openai_provider_rejects_invalid_json_or_invalid_schema(self) -> None:
        provider_with_invalid_json = OpenAIDecisionProvider(
            client=FakeOpenAIClient([FakeOpenAIResponse(output_text="not-json")]),
            model="glm-5",
            verifier_model="glm-5",
        )

        with self.assertRaises(ProviderError):
            provider_with_invalid_json.build_scanner_decisions(
                task=build_task(),
                facts=build_task_facts(),
                scanner=build_scanner_definition(),
                prompt="请输出 ScannerDecision。",
            )

        provider_with_invalid_schema = OpenAIDecisionProvider(
            client=FakeOpenAIClient(
                [
                    FakeOpenAIResponse(
                        output=[
                            FakeOpenAIOutputItem(
                                [
                                    FakeOpenAIParsedContent(
                                        {
                                            "decision": {
                                                "verdict": "unsupported",
                                                "final_severity": "high",
                                                "confidence": "medium-high",
                                                "title": "接口缺少对象级授权校验",
                                                "summary": "候选发现成立。",
                                                "recommendation": "补充 owner 校验。",
                                                "evidence_ids": ["ev-1"],
                                                "disagreement_note": "无",
                                            }
                                        }
                                    )
                                ]
                            )
                        ]
                    )
                ]
            ),
            model="glm-5",
            verifier_model="glm-5",
        )

        with self.assertRaises(ProviderError):
            provider_with_invalid_schema.build_verifier_decision(
                candidate=build_candidate_finding(),
                raw_findings=[{"raw_finding_id": "raw-1", "verdict": "suspicious"}],
                prompt="请输出 VerifierDecision。",
            )

    def test_openai_scanner_decisions_parse_chat_completion_content(self) -> None:
        provider = OpenAIDecisionProvider(
            client=FakeOpenAIClient(
                [
                    FakeOpenAIResponse(
                        choices=[
                            FakeChoice(
                                FakeChoiceMessage(
                                    content=(
                                        '{"decisions":[{"verdict":"none","category":"authorization",'
                                        '"title":"已发现主体注入","summary":"没有发现越权风险。",'
                                        '"confidence":"low","referenced_evidence_ids":["ev-1"],'
                                        '"rationale":["已存在认证链路"],"follow_up":null}]}'
                                    )
                                )
                            )
                        ]
                    )
                ]
            ),
            model="glm-5",
            verifier_model="glm-5",
        )

        decisions = provider.build_scanner_decisions(
            task=build_task(),
            facts=build_task_facts(),
            scanner=build_scanner_definition(),
            prompt="请输出 ScannerDecision。",
        )

        self.assertEqual(len(decisions), 1)
        self.assertEqual(decisions[0].verdict, "none")

    def test_openai_provider_falls_back_to_chat_completions_when_responses_lacks_text(self) -> None:
        provider = OpenAIDecisionProvider(
            client=FakeOpenAIClient(
                [FakeOpenAIResponse()],
                chat_responses=[
                    FakeChatCompletionResponse(
                        [
                            FakeChoice(
                                FakeChoiceMessage(
                                    content=(
                                        '{"decision":{"verdict":"confirmed","final_severity":"high",'
                                        '"confidence":"medium-high","title":"接口缺少对象级授权校验",'
                                        '"summary":"候选发现成立。","recommendation":"补充 owner 校验。",'
                                        '"evidence_ids":["ev-1"],"disagreement_note":"无"}}'
                                    )
                                )
                            )
                        ]
                    )
                ],
            ),
            model="glm-5",
            verifier_model="glm-5",
        )

        decision = provider.build_verifier_decision(
            candidate=build_candidate_finding(),
            raw_findings=[{"raw_finding_id": "raw-1", "verdict": "suspicious"}],
            prompt="请输出 VerifierDecision。",
        )

        self.assertEqual(decision.verdict, "confirmed")
        self.assertEqual(provider.client.chat.completions.calls[0]["model"], "glm-5")

    def test_openai_provider_logs_tool_calls_into_transcript_when_logger_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = ArtifactStore(runs_dir=Path(tmp_dir) / "artifacts" / "runs")
            scan_dir = store.create_run_dir("scan-001")
            logger = AgentRunLogger(
                artifact_store=store,
                scan_dir=scan_dir,
                scan_id="scan-001",
                task_id="task-001",
                role="verifier",
                agent_name="verifier",
                model="glm-5",
                tool_profile="verifier/default",
                allowed_tools=["read_file"],
                context={"candidate_id": "cand-001"},
            )
            provider = OpenAIDecisionProvider(
                client=FakeOpenAIClient(
                    [
                        FakeOpenAIResponse(
                            choices=[
                                FakeChoice(
                                    FakeChoiceMessage(
                                        parsed={
                                            "decision": {
                                                "verdict": "confirmed",
                                                "final_severity": "high",
                                                "confidence": "medium-high",
                                                "title": "接口缺少对象级授权校验",
                                                "summary": "候选发现成立。",
                                                "recommendation": "补充 owner 校验。",
                                                "evidence_ids": ["ev-1"],
                                                "disagreement_note": "无",
                                            }
                                        },
                                        tool_calls=[
                                            {
                                                "id": "call-1",
                                                "function": {
                                                    "name": "read_file",
                                                    "arguments": '{"path":"app/routes.py"}',
                                                },
                                            }
                                        ],
                                    ),
                                    finish_reason="tool_calls",
                                )
                            ]
                        )
                    ]
                ),
                model="glm-5",
                verifier_model="glm-5",
            )

            decision = provider.build_verifier_decision(
                candidate=build_candidate_finding(),
                raw_findings=[{"raw_finding_id": "raw-1", "verdict": "suspicious"}],
                prompt="请输出 VerifierDecision。",
                logger=logger,
            )
            logger.finalize_success({"decision": decision})

            transcript = store.read_jsonl(logger.transcript_path)
            metrics = store.read_json(logger.metrics_path)

        event_types = [item["event_type"] for item in transcript]
        self.assertIn("llm_request", event_types)
        self.assertIn("llm_output", event_types)
        self.assertIn("tool_call", event_types)
        self.assertEqual(metrics["tool_call_count"], 1)

    def test_openai_preflight_returns_passed_report(self) -> None:
        provider = OpenAIDecisionProvider(
            client=FakeOpenAIClient(
                [
                    FakeOpenAIResponse(
                        output=[
                            FakeOpenAIOutputItem(
                                [
                                    FakeOpenAIParsedContent(
                                        {
                                            "status": "ready",
                                        }
                                    )
                                ]
                            )
                        ]
                    )
                ]
            ),
            model="glm-5",
            verifier_model="glm-5",
        )

        report = provider.run_preflight(models=["glm-5", "glm-5"])

        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["models"], ["glm-5"])
        self.assertEqual(len(provider.client.responses.calls), 1)

    def test_openai_provider_parses_nested_message_text_block(self) -> None:
        provider = OpenAIDecisionProvider(
            client=FakeOpenAIClient(
                [
                    FakeOpenAIResponse(
                        output=[
                            FakeOpenAIOutputItem(
                                [
                                    types.SimpleNamespace(
                                        type="message",
                                        text=types.SimpleNamespace(
                                            value=(
                                                '{"decision":{"verdict":"confirmed","final_severity":"high",'
                                                '"confidence":"medium-high","title":"接口缺少对象级授权校验",'
                                                '"summary":"候选发现成立。","recommendation":"补充 owner 校验。",'
                                                '"evidence_ids":["ev-1"],"disagreement_note":"无"}}'
                                            )
                                        ),
                                    )
                                ]
                            )
                        ]
                    )
                ]
            ),
            model="glm-5",
            verifier_model="glm-5",
        )

        decision = provider.build_verifier_decision(
            candidate=build_candidate_finding(),
            raw_findings=[{"raw_finding_id": "raw-1", "verdict": "suspicious"}],
            prompt="请输出 VerifierDecision。",
        )

        self.assertEqual(decision.verdict, "confirmed")

    def test_classify_provider_error_distinguishes_quota_and_schema(self) -> None:
        self.assertEqual(
            classify_provider_error("AllocationQuota.FreeTierOnly"),
            ("provider_quota", False),
        )
        self.assertEqual(
            classify_provider_error("openai response did not contain any text content"),
            ("provider_schema", False),
        )


class OnlineProviderValidationTests(unittest.TestCase):
    TRANSIENT_ONLINE_ERRORS = (
        "Connection error.",
        "Request timed out.",
        "Server disconnected without sending a response.",
    )

    def _resolve_online_settings(self) -> LlmSettings:
        if str(os.environ.get("CODE_SCAN_RUN_ONLINE_PROVIDER_VALIDATION") or "").strip() == "1":
            settings = self._online_settings_from_env()
            if settings is None:
                self.fail("online provider validation requires OPENAI_API_KEY when forced via env flag")
            return settings

        settings = self._online_settings_from_repo_config()
        if settings is not None:
            return settings

        settings = self._online_settings_from_env()
        if settings is not None:
            return settings

        self.skipTest(
            "configure code-scan-agent/configs/settings.yaml or set "
            "CODE_SCAN_RUN_ONLINE_PROVIDER_VALIDATION=1 with OPENAI_API_KEY"
        )

    def _online_settings_from_env(self) -> LlmSettings | None:
        api_key = str(os.environ.get("OPENAI_API_KEY") or "").strip()
        if not api_key:
            return None

        base_url = os.environ.get("CODE_SCAN_OPENAI_BASE_URL")
        configured_model = os.environ.get("CODE_SCAN_OPENAI_MODEL")
        default_model = "glm-5" if base_url else "gpt-4.1-mini"
        model = configured_model or default_model
        verifier_model = os.environ.get("CODE_SCAN_OPENAI_VERIFIER_MODEL", model)
        return LlmSettings(
            provider="openai",
            model=model,
            verifier_model=verifier_model,
            base_url=base_url,
        )

    def _online_settings_from_repo_config(self) -> LlmSettings | None:
        settings_path = resolve_settings_path(root_dir=ROOT)
        if not settings_path.exists() or settings_path.name != "settings.yaml":
            return None

        settings = Settings.from_file(settings_path)
        api_key = str(settings.llm.api_key or "").strip()
        if not api_key:
            return None

        cleaned_provider = str(settings.llm.provider).strip().lower()
        if cleaned_provider not in {"openai", "dashscope"}:
            return None

        # Local test config may still use legacy dashscope naming; normalize it
        # to the OpenAI-compatible runtime shape for the online smoke request.
        return LlmSettings(
            provider="openai",
            model=settings.llm.model,
            verifier_model=settings.llm.verifier_model,
            api_key=api_key,
            base_url=settings.llm.base_url,
            temperature=settings.llm.temperature,
        )

    def _build_online_provider(self) -> OpenAIDecisionProvider:
        try:
            provider = build_decision_provider(self._resolve_online_settings())
        except ProviderError as exc:
            if "optional dependency 'openai'" in str(exc):
                self.skipTest("online provider validation requires optional dependency 'openai'")
            raise
        self.assertIsInstance(provider, OpenAIDecisionProvider)
        provider.request_max_output_tokens = 400
        if callable(getattr(provider.client, "with_options", None)):
            timeout_seconds = float(
                os.environ.get("CODE_SCAN_OPENAI_TEST_TIMEOUT_SECONDS", "120")
            )
            provider.client = provider.client.with_options(
                timeout=timeout_seconds,
                max_retries=0,
            )
        return provider

    def test_openai_online_provider_configuration_chain(self) -> None:
        settings = self._resolve_online_settings()

        try:
            provider = build_decision_provider(settings)
        except ProviderError as exc:
            if "optional dependency 'openai'" in str(exc):
                self.skipTest("online provider validation requires optional dependency 'openai'")
            raise

        self.assertIsInstance(provider, OpenAIDecisionProvider)
        self.assertEqual(provider.provider_name, "openai")

    def test_openai_online_verifier_smoke_request(self) -> None:
        last_error: Exception | None = None
        for attempt in range(2):
            provider = self._build_online_provider()
            try:
                decision = provider.build_verifier_decision(
                    candidate=build_candidate_finding(),
                    raw_findings=[
                        {
                            "raw_finding_id": "raw-1",
                            "verdict": "suspicious",
                            "category": "authorization",
                            "title": "接口缺少对象级授权校验",
                            "summary": "候选发现指向资源归属校验缺失。",
                            "evidence_ids": ["ev-1"],
                        }
                    ],
                    prompt=(
                        "输出一个 VerifierDecision JSON。"
                        "仅根据给定 candidate 和 raw_findings 给出最终裁决。"
                    ),
                )
                break
            except ProviderError as exc:
                last_error = exc
                message = str(exc)
                if attempt == 0 and any(token in message for token in self.TRANSIENT_ONLINE_ERRORS):
                    continue
                raise
        else:  # pragma: no cover - guarded by raise above
            if last_error is not None:
                raise last_error
            raise AssertionError("online verifier smoke request did not produce a result")

        self.assertIn(decision.verdict, {"confirmed", "discarded", "needs_review"})
        self.assertTrue(decision.title)
        self.assertTrue(decision.summary)
        self.assertTrue(decision.recommendation)


class FakeOpenAIClientFactory:
    last_instance: "FakeOpenAIClientFactory | None" = None

    def __init__(self, **kwargs: object) -> None:
        self.init_kwargs = kwargs
        self.responses = types.SimpleNamespace(create=lambda **_: None)
        type(self).last_instance = self


class FailingOpenAIClientFactory:
    def __init__(self, **kwargs: object) -> None:
        del kwargs
        raise RuntimeError("boom")


def build_openai_module(client_factory: type[object]) -> types.ModuleType:
    module = types.ModuleType("openai")
    module.OpenAI = client_factory
    return module


class FakeOpenAIClient:
    def __init__(self, responses: list[object], chat_responses: list[object] | None = None) -> None:
        self.responses = FakeResponsesAPI(responses)
        self.chat = FakeChatAPI(chat_responses or [])


class FakeResponsesAPI:
    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, object]] = []

    def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        if not self._responses:
            raise AssertionError("no fake openai responses left")
        return self._responses.pop(0)


class FakeOpenAIResponse:
    def __init__(
        self,
        output: list[object] | None = None,
        output_text: str | None = None,
        choices: list[object] | None = None,
    ) -> None:
        self.output = output or []
        self.output_text = output_text
        self.choices = choices or []


class FakeOpenAIOutputItem:
    def __init__(self, content: list[object]) -> None:
        self.content = content


class FakeOpenAIParsedContent:
    type = "output_text"

    def __init__(self, parsed: dict[str, object]) -> None:
        self.parsed = parsed


class FakeChatAPI:
    def __init__(self, responses: list[object]) -> None:
        self.completions = FakeChatCompletionsAPI(responses)


class FakeChatCompletionsAPI:
    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, object]] = []

    def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        if not self._responses:
            raise AssertionError("no fake openai chat responses left")
        return self._responses.pop(0)


class FakeChatCompletionResponse:
    def __init__(self, choices: list[object]) -> None:
        self.choices = choices


class FakeChoice:
    def __init__(self, message: object, finish_reason: str | None = None) -> None:
        self.message = message
        self.finish_reason = finish_reason


class FakeChoiceMessage:
    def __init__(
        self,
        content: str | None = None,
        parsed: dict[str, object] | None = None,
        tool_calls: list[object] | None = None,
    ) -> None:
        self.content = content
        self.parsed = parsed
        self.tool_calls = tool_calls or []


def build_task() -> ScanTask:
    return ScanTask(
        task_id="task-001",
        interface_id="iface-001",
        requested_categories=["authorization"],
        target=TaskTarget(
            method="GET",
            path="/users/{user_id}",
            file_path="app/routes.py",
            line=12,
        ),
        scanner_ids=["authorization"],
    )


def build_task_facts() -> TaskFacts:
    return TaskFacts(
        task_id="task-001",
        interface_id="iface-001",
        checker_version="tests",
        facts={
            "auth": {
                "principal_source": "Depends(get_current_user)",
                "client_id_sources": ["user_id"],
                "ownership_check_found": False,
            }
        },
        relevant_files=["app/routes.py:12"],
        evidence_refs=[
            EvidenceRef(
                evidence_id="ev-1",
                kind="source",
                span=CodeSpan(file_path="app/routes.py", start_line=12, end_line=20),
                source="auth_checker",
                reason="handler 接收 user_id 但未发现 owner 比对",
            )
        ],
    )


def build_scanner_definition() -> ScannerDefinition:
    return ScannerDefinition(
        scanner_id="authorization",
        name="Authorization Scanner",
        description="Checks for authz gaps.",
        prompt_path=str(ROOT / "prompts" / "scanners" / "authorization.md"),
    )


def build_candidate_finding() -> CandidateFinding:
    return CandidateFinding(
        candidate_id="cand-001",
        scan_id="scan-001",
        interface_id="iface-001",
        category="authorization",
        normalized_title="authorization-gap",
        scanner_ids=["authorization"],
        raw_finding_ids=["raw-1"],
        evidence_ids=["ev-1"],
        title="接口缺少对象级授权校验",
        summary="候选发现指向资源归属校验缺失。",
        severity="high",
        verdicts=["suspicious"],
        evidence=["handler 接收 user_id 但未发现 owner 比对"],
        source_files=["app/routes.py:12"],
    )


if __name__ == "__main__":
    unittest.main()
