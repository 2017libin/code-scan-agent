"""Fake OpenAI SDK used by CLI and integration tests."""

from __future__ import annotations

import json


class OpenAI:
    def __init__(self, **kwargs: object) -> None:
        self.init_kwargs = dict(kwargs)
        self.responses = _ResponsesAPI()
        self.chat = _ChatAPI()


class _ResponsesAPI:
    def create(self, **kwargs: object) -> object:
        schema_name = (
            kwargs.get("text", {})
            .get("format", {})
            .get("name")
        )
        payload = json.loads(str(kwargs.get("input") or "{}"))

        if schema_name == "scanner_decisions":
            return _FakeResponse({"decisions": _build_scanner_decisions(payload)})
        if schema_name == "verifier_decision":
            return _FakeResponse({"decision": _build_verifier_decision(payload)})
        if schema_name == "provider_preflight":
            return _FakeResponse({"status": "ready"})
        if schema_name == "discovery_generation":
            return _FakeResponse(_build_discovery_generation(payload))
        if schema_name == "discovery_repair":
            return _FakeResponse(_build_discovery_repair(payload))
        if schema_name == "discovery_validation":
            return _FakeResponse(_build_discovery_validation(payload))
        if schema_name == "discovery_candidate_validation":
            return _FakeResponse(_build_discovery_candidate_validation(payload))
        raise AssertionError(f"unsupported fake OpenAI schema name: {schema_name}")


class _ChatAPI:
    def __init__(self) -> None:
        self.completions = _ChatCompletionsAPI()


class _ChatCompletionsAPI:
    def create(self, **kwargs: object) -> object:
        del kwargs
        raise AssertionError("chat fallback should not be used in fake OpenAI SDK")


class _FakeResponse:
    def __init__(self, parsed: dict[str, object]) -> None:
        self.output = [_FakeOutputItem([_FakeParsedContent(parsed)])]


class _FakeOutputItem:
    def __init__(self, content: list[object]) -> None:
        self.content = content


class _FakeParsedContent:
    type = "output_text"

    def __init__(self, parsed: dict[str, object]) -> None:
        self.parsed = parsed


def _build_scanner_decisions(payload: dict[str, object]) -> list[dict[str, object]]:
    task = payload.get("task") if isinstance(payload, dict) else {}
    facts = payload.get("facts") if isinstance(payload, dict) else {}
    scanner = payload.get("scanner") if isinstance(payload, dict) else {}
    if not isinstance(task, dict) or not isinstance(facts, dict) or not isinstance(scanner, dict):
        raise AssertionError("fake OpenAI scanner payload is malformed")

    if str(scanner.get("scanner_id") or "").strip() != "authorization":
        return [
            {
                "verdict": "none",
                "category": "authorization",
                "title": "未发现授权风险线索",
                "summary": "当前 fake SDK 仅实现 authorization scanner。",
                "confidence": "low",
                "referenced_evidence_ids": [],
                "rationale": ["fake SDK only handles authorization scanner"],
                "follow_up": None,
            }
        ]

    auth_facts = facts.get("facts", {})
    if not isinstance(auth_facts, dict):
        auth_facts = {}
    auth_facts = auth_facts.get("auth", {})
    if not isinstance(auth_facts, dict):
        auth_facts = {}

    principal_source = str(auth_facts.get("principal_source") or "").strip()
    auth_middleware = _normalise_list(auth_facts.get("auth_middleware"))
    client_id_sources = _normalise_list(auth_facts.get("client_id_sources"))
    ownership_check_found = bool(auth_facts.get("ownership_check_found"))

    evidence_refs = facts.get("evidence_refs", [])
    evidence_ids = []
    if isinstance(evidence_refs, list):
        for item in evidence_refs:
            if not isinstance(item, dict):
                continue
            evidence_id = str(item.get("evidence_id") or "").strip()
            if evidence_id:
                evidence_ids.append(evidence_id)

    target = task.get("target", {})
    if not isinstance(target, dict):
        target = {}
    route_label = f"{str(target.get('method') or '').strip()} {str(target.get('path') or '').strip()}".strip()

    if client_id_sources and principal_source and not ownership_check_found:
        client_ids = ", ".join(client_id_sources)
        return [
            {
                "verdict": "suspicious",
                "category": "authorization",
                "title": "接口缺少对象级授权校验",
                "summary": (
                    f"{route_label} 直接接收资源标识参数 {client_ids}，"
                    "但当前 facts 中未发现把调用主体与目标资源做归属比对的逻辑。"
                ),
                "confidence": "medium",
                "referenced_evidence_ids": evidence_ids[:3],
                "rationale": [
                    f"主体来源线索: {principal_source}",
                    f"客户端可控资源标识: {client_ids}",
                    "未发现 owner_id / current_user.id 等归属校验条件",
                ],
                "follow_up": "确认是否存在未纳入当前上下文的全局授权中间件。",
            }
        ]

    if client_id_sources and not principal_source:
        client_ids = ", ".join(client_id_sources)
        return [
            {
                "verdict": "confirmed",
                "category": "authorization",
                "title": "接口缺少主体校验线索",
                "summary": (
                    f"{route_label} 使用资源标识参数 {client_ids}，"
                    "但 facts 中没有发现可用于约束调用主体的依赖注入或主体来源。"
                ),
                "confidence": "medium",
                "referenced_evidence_ids": evidence_ids[:2],
                "rationale": [
                    f"客户端可控资源标识: {client_ids}",
                    "未发现 current_user / principal 等主体来源",
                ],
                "follow_up": "补充统一认证与主体注入链路后再做复核。",
            }
        ]

    if ownership_check_found:
        return [
            {
                "verdict": "none",
                "category": "authorization",
                "title": "发现资源归属校验线索",
                "summary": f"{route_label} 的 handler 或本地调用链中已出现主体与资源归属校验痕迹。",
                "confidence": "medium",
                "referenced_evidence_ids": evidence_ids[:2],
                "rationale": ["callgraph 或 auth checker 已识别 ownership 检查信号。"],
                "follow_up": None,
            }
        ]

    if auth_middleware:
        return [
            {
                "verdict": "none",
                "category": "authorization",
                "title": "已发现主体注入但未触发风险模式",
                "summary": f"{route_label} 存在主体注入线索，但未发现资源标识与越权模式的组合信号。",
                "confidence": "low",
                "referenced_evidence_ids": evidence_ids[:2],
                "rationale": [f"主体注入来源: {', '.join(auth_middleware)}"],
                "follow_up": None,
            }
        ]

    return [
        {
            "verdict": "none",
            "category": "authorization",
            "title": "未发现授权风险线索",
            "summary": f"{route_label} 当前 facts 未呈现主体注入、资源标识或归属校验缺失的明显信号。",
            "confidence": "low",
            "referenced_evidence_ids": evidence_ids[:1],
            "rationale": ["当前接口更像健康检查或无资源归属语义的简单处理器。"],
            "follow_up": None,
        }
    ]


def _build_verifier_decision(payload: dict[str, object]) -> dict[str, object]:
    candidate = payload.get("candidate") if isinstance(payload, dict) else {}
    raw_findings = payload.get("raw_findings") if isinstance(payload, dict) else []
    if not isinstance(candidate, dict) or not isinstance(raw_findings, list):
        raise AssertionError("fake OpenAI verifier payload is malformed")

    verdicts = {str(item).strip() for item in candidate.get("verdicts", []) if str(item).strip()}
    for raw in raw_findings:
        if not isinstance(raw, dict):
            continue
        verdict = str(raw.get("verdict") or "").strip()
        if verdict:
            verdicts.add(verdict)

    category = str(candidate.get("category") or "").strip()
    severity = str(candidate.get("severity") or "").strip()
    evidence_ids = _normalise_list(candidate.get("evidence_ids"))
    title = str(candidate.get("title") or "").strip() or "待验证安全发现"
    summary = str(candidate.get("summary") or "").strip() or "候选发现缺少摘要。"
    recommendation = _default_recommendation(category)

    if "confirmed" in verdicts:
        return {
            "verdict": "confirmed",
            "final_severity": severity or "high",
            "confidence": "medium-high",
            "title": title,
            "summary": summary,
            "recommendation": recommendation,
            "evidence_ids": evidence_ids,
            "disagreement_note": None,
        }

    if "suspicious" in verdicts:
        return {
            "verdict": "confirmed",
            "final_severity": severity or ("high" if category == "authorization" else "medium"),
            "confidence": "medium",
            "title": title,
            "summary": summary,
            "recommendation": recommendation,
            "evidence_ids": evidence_ids,
            "disagreement_note": "fake verifier 基于聚合后的 facts 将 suspicious 提升为 confirmed。",
        }

    return {
        "verdict": "discarded",
        "final_severity": "info",
        "confidence": "low",
        "title": title,
        "summary": summary,
        "recommendation": recommendation,
        "evidence_ids": evidence_ids,
        "disagreement_note": "未看到足够的正向风险信号。",
    }


def _default_recommendation(category: str) -> str:
    if category == "authorization":
        return "在接口或服务层补充调用主体与目标资源的归属校验，避免仅信任客户端传入的资源标识。"
    return "补充更明确的安全约束，并在验证后重新扫描。"


def _build_discovery_generation(payload: dict[str, object]) -> dict[str, object]:
    architecture = payload.get("architecture_summary", {})
    frameworks = _normalise_list(architecture.get("frameworks")) if isinstance(architecture, dict) else []
    route_styles = _normalise_list(architecture.get("route_styles")) if isinstance(architecture, dict) else []
    return {
        "script_text": _discovery_script_text(),
        "summary": "Generated fallback discovery script from fake OpenAI SDK.",
        "meta": {
            "kind": "discovery",
            "input_mode": "source_scan",
            "languages": ["python"],
            "frameworks": frameworks or ["fastapi", "flask", "django", "drf"],
            "route_styles": route_styles or ["decorator", "urlpatterns", "router"],
        },
    }


def _build_discovery_repair(payload: dict[str, object]) -> dict[str, object]:
    architecture = payload.get("architecture_summary", {})
    frameworks = _normalise_list(architecture.get("frameworks")) if isinstance(architecture, dict) else []
    route_styles = _normalise_list(architecture.get("route_styles")) if isinstance(architecture, dict) else []
    return {
        "script_text": _discovery_script_text(),
        "summary": "Repaired discovery script from fake OpenAI SDK.",
        "meta": {
            "kind": "discovery",
            "input_mode": "source_scan",
            "languages": ["python"],
            "frameworks": frameworks or ["fastapi", "flask", "django", "drf"],
            "route_styles": route_styles or ["decorator", "urlpatterns", "router"],
        },
    }


def _build_discovery_validation(payload: dict[str, object]) -> dict[str, object]:
    trigger = str(payload.get("trigger") or "").strip() or "unknown"
    runner_error = str(payload.get("runner_error") or "").strip()
    validation = payload.get("validation")
    evidence = [f"trigger={trigger}"]
    likely_causes: list[str] = []
    if runner_error:
        evidence.append(runner_error)
        likely_causes.append("脚本执行失败，候选脚本需要修补。")
    if isinstance(validation, dict):
        missing = int(validation.get("missing") or 0)
        mismatched = int(validation.get("mismatched") or 0)
        extra = int(validation.get("extra") or 0)
        evidence.append(f"missing={missing}, mismatched={mismatched}, extra={extra}")
        if missing:
            likely_causes.append("存在漏报接口。")
        if mismatched:
            likely_causes.append("接口文件位置或行号不稳定。")
        if extra:
            likely_causes.append("脚本产生了多余接口。")
    if not likely_causes:
        likely_causes.append("当前 Discovery 候选脚本与仓库画像不完全匹配。")
    return {
        "verdict": "repair_recommended",
        "summary": "Discovery 候选脚本未通过当前复验，建议进入修补分支。",
        "likely_causes": likely_causes,
        "evidence": evidence,
        "recommended_action": "修补脚本后重新执行 runner 和 validator。",
        "needs_regeneration": True,
    }


def _build_discovery_candidate_validation(payload: dict[str, object]) -> dict[str, object]:
    validation = payload.get("validation")
    script_path = str(payload.get("script_path") or "").strip()
    needs_regeneration = "reject-by-llm" in script_path
    likely_causes: list[str] = []
    evidence: list[str] = [f"script_path={script_path}"]
    if isinstance(validation, dict):
        missing = int(validation.get("missing") or 0)
        mismatched = int(validation.get("mismatched") or 0)
        extra = int(validation.get("extra") or 0)
        evidence.append(f"missing={missing}, mismatched={mismatched}, extra={extra}")
        if missing:
            likely_causes.append("静态验证已发现遗漏接口。")
        if mismatched:
            likely_causes.append("静态验证已发现接口定位不稳定。")
        if extra:
            likely_causes.append("静态验证已发现多余接口。")
    if needs_regeneration:
        likely_causes.append("LLM 复核认为该候选脚本命名表明应继续重生成。")
    if not likely_causes:
        likely_causes.append("当前候选脚本与抽样源码基本一致。")
    return {
        "verdict": "accepted" if not needs_regeneration else "repair_recommended",
        "summary": "LLM 已完成 Discovery 候选结果复核。",
        "likely_causes": likely_causes,
        "evidence": evidence,
        "recommended_action": (
            "继续进入 planning。"
            if not needs_regeneration
            else "继续修补脚本后重新执行 runner 和 validator。"
        ),
        "needs_regeneration": needs_regeneration,
    }


def _discovery_script_text() -> str:
    return """#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path.cwd().resolve()
SRC_ROOT = REPO_ROOT / "src"
if SRC_ROOT.exists():
    sys.path.insert(0, str(SRC_ROOT))

from code_scan_agent.discovery.source_inspector import discover_interfaces


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Discover HTTP interfaces from Python source files.")
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--interfaces", "--output", dest="interfaces_path", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    project_root = Path(args.project_root).expanduser().resolve()
    interfaces_path = Path(args.interfaces_path).expanduser().resolve()
    payload = [item.as_dict() for item in discover_interfaces(project_root)]
    interfaces_path.parent.mkdir(parents=True, exist_ok=True)
    interfaces_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
"""


def _normalise_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    items: list[str] = []
    seen: set[str] = set()
    for item in value:
        cleaned = str(item).strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        items.append(cleaned)
    return items
