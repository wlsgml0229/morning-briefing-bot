"""
AI 리포트 생성 모듈
- Claude API를 통해 JIRA 티켓 데이터를 임원 보고용 문장으로 변환
- 프롬프트 템플릿 로드 및 동적 조합
- 0건 처리, 폴백 처리 포함
"""

import json
import os
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

import anthropic

logger = logging.getLogger(__name__)

# 설정 파일 경로
CONFIG_DIR = Path(__file__).parent / "config"
PROMPT_TEMPLATE_PATH = CONFIG_DIR / "prompt_template.txt"

# Claude API 설정
CLAUDE_MODEL = "claude-opus-4-6"
CLAUDE_MAX_TOKENS = 4096

# 0건 시 고정 메시지
NO_TICKETS_MESSAGE = "어제 새롭게 확인 요청된 기능이 없습니다. 평온한 아침입니다. ☀️"


def load_prompt_template() -> str:
    """프롬프트 템플릿 파일을 로드합니다.

    Returns:
        프롬프트 템플릿 문자열
    """
    if not PROMPT_TEMPLATE_PATH.exists():
        raise FileNotFoundError(
            f"프롬프트 템플릿을 찾을 수 없습니다: {PROMPT_TEMPLATE_PATH}"
        )

    with open(PROMPT_TEMPLATE_PATH, "r", encoding="utf-8") as f:
        template = f.read()

    logger.debug("프롬프트 템플릿 로드 완료")
    return template


def _group_tickets_by_assignee(
    tickets: list[dict[str, Any]],
    team_config: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    """티켓을 담당자별로 그룹핑합니다.

    team.yaml의 display_name 순서대로 정렬합니다.

    Args:
        tickets: 티켓 리스트
        team_config: 팀 설정 정보

    Returns:
        {담당자명: [티켓, ...]} 순서 보존 딕셔너리
    """
    members = team_config.get("members", [])
    member_order = [m["display_name"] for m in members]

    # 그룹핑
    grouped: dict[str, list[dict[str, Any]]] = {}
    for ticket in tickets:
        name = ticket.get("assignee_name", "알 수 없음")
        if name not in grouped:
            grouped[name] = []
        grouped[name].append(ticket)

    # team.yaml 순서대로 정렬 (등록되지 않은 이름은 마지막)
    sorted_grouped: dict[str, list[dict[str, Any]]] = {}
    for name in member_order:
        if name in grouped:
            sorted_grouped[name] = grouped.pop(name)
    # 나머지 (team.yaml에 없는 담당자)
    for name, tix in grouped.items():
        sorted_grouped[name] = tix

    return sorted_grouped


def _format_tickets_for_prompt(
    tickets: list[dict[str, Any]],
    team_config: dict[str, Any],
) -> str:
    """티켓 데이터를 프롬프트에 주입할 형태로 포맷합니다.

    Args:
        tickets: 티켓 리스트
        team_config: 팀 설정 정보

    Returns:
        포맷된 티켓 데이터 문자열
    """
    grouped = _group_tickets_by_assignee(tickets, team_config)

    lines = []
    for assignee_name, assignee_tickets in grouped.items():
        lines.append(f"### 담당자: {assignee_name} ({len(assignee_tickets)}건)")
        lines.append("")

        for i, ticket in enumerate(assignee_tickets, 1):
            lines.append(f"#### 티켓 {i}")
            lines.append(f"- 티켓 ID: {ticket['ticket_id']}")
            lines.append(f"- 제목: {ticket['summary']}")
            lines.append(f"- 프로젝트: {ticket['project_key']}")
            lines.append(f"- 상태: {ticket['status']}")
            lines.append(
                f"- 컴포넌트: {', '.join(ticket['components']) if ticket['components'] else '없음'}"
            )

            if ticket["has_detail"]:
                lines.append(f"- [보고] 상세 내역: {ticket['detail_field']}")
            else:
                lines.append("- [보고] 상세 내역: (미입력 — Summary/Description 기반으로 추측 작성 필요)")
                if ticket["description"]:
                    lines.append(f"- Description: {ticket['description'][:500]}")

            lines.append(f"- JIRA 링크: {ticket['link']}")
            lines.append("")

    return "\n".join(lines)


def build_prompt(
    tickets: list[dict[str, Any]],
    team_config: dict[str, Any],
) -> str:
    """프롬프트 템플릿에 데이터를 주입하여 최종 프롬프트를 생성합니다.

    Args:
        tickets: 티켓 리스트
        team_config: 팀 설정 정보

    Returns:
        최종 프롬프트 문자열
    """
    template = load_prompt_template()

    team_name = team_config.get("name", "프론트엔드팀")
    today = datetime.now().strftime("%Y-%m-%d")
    tickets_data = _format_tickets_for_prompt(tickets, team_config)

    prompt = template.replace("{team_name}", team_name)
    prompt = prompt.replace("{date}", today)
    prompt = prompt.replace("{tickets_data}", tickets_data)

    logger.debug(f"프롬프트 생성 완료 (길이: {len(prompt)}자)")
    return prompt


def _generate_fallback_report(
    tickets: list[dict[str, Any]],
    team_config: dict[str, Any],
) -> str:
    """Claude API 호출 실패 시 원본 데이터를 정형화한 폴백 리포트를 생성합니다.

    Args:
        tickets: 티켓 리스트
        team_config: 팀 설정 정보

    Returns:
        폴백 리포트 문자열
    """
    team_name = team_config.get("name", "프론트엔드팀")
    today = datetime.now().strftime("%Y-%m-%d")
    grouped = _group_tickets_by_assignee(tickets, team_config)

    lines = []
    lines.append(f"📢 [{today}] {team_name} 개발 현황   |  총 {len(tickets)}건")
    lines.append("")
    lines.append("⚠️ AI 요약 생성에 실패하여 원본 데이터를 정형화하여 전달합니다.")
    lines.append("")

    for assignee_name, assignee_tickets in grouped.items():
        lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
        lines.append(f"👤 {assignee_name}  ({len(assignee_tickets)}건)")
        lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
        lines.append("")

        for i, ticket in enumerate(assignee_tickets, 1):
            warning = "  ⚠️ 요약 확인 필요" if not ticket["has_detail"] else ""
            lines.append(f"{i}. {ticket['summary']}{warning}")

            if ticket["has_detail"]:
                lines.append(f"   내용: {ticket['detail_field'][:200]}")
            else:
                desc = ticket["description"][:200] if ticket["description"] else "내용 없음"
                lines.append(f"   내용: {desc}")

            lines.append(f"   🔗 {ticket['ticket_id']}")
            lines.append("")

    return "\n".join(lines)


def generate_report(
    tickets: list[dict[str, Any]],
    team_config: dict[str, Any],
) -> str:
    """티켓 데이터를 기반으로 AI 리포트를 생성합니다.

    Args:
        tickets: 수집된 티켓 리스트
        team_config: 팀 설정 정보

    Returns:
        생성된 리포트 텍스트
    """
    # F-15: 수집 티켓 0건 시 고정 메시지
    if not tickets:
        team_name = team_config.get("name", "프론트엔드팀")
        today = datetime.now().strftime("%Y-%m-%d")
        logger.info("수집 티켓 0건 - 고정 메시지 반환")
        return f"📢 [{today}] {team_name} 개발 현황\n\n{NO_TICKETS_MESSAGE}"

    # Claude API 키 확인
    api_key = os.environ.get("CLAUDE_API_KEY", "")
    if not api_key:
        logger.error(
            "CLAUDE_API_KEY가 설정되지 않았습니다. 폴백 리포트를 생성합니다."
        )
        return _generate_fallback_report(tickets, team_config)

    # 프롬프트 생성
    prompt = build_prompt(tickets, team_config)

    # Claude API 호출
    try:
        client = anthropic.Anthropic(api_key=api_key)

        logger.info(f"Claude API 호출 (model: {CLAUDE_MODEL})")

        # streaming + adaptive thinking 사용 (타임아웃 방지)
        with client.messages.stream(
            model=CLAUDE_MODEL,
            max_tokens=CLAUDE_MAX_TOKENS,
            thinking={"type": "adaptive"},
            messages=[
                {
                    "role": "user",
                    "content": prompt,
                }
            ],
        ) as stream:
            message = stream.get_final_message()

        # 응답 텍스트 추출 (thinking 블록 제외)
        report = ""
        for block in message.content:
            if block.type == "text":
                report += block.text

        if not report.strip():
            logger.warning("Claude API 응답이 비어있습니다. 폴백 리포트 생성.")
            return _generate_fallback_report(tickets, team_config)

        logger.info(
            f"리포트 생성 완료 "
            f"(입력 토큰: {message.usage.input_tokens}, "
            f"출력 토큰: {message.usage.output_tokens})"
        )
        return report.strip()

    except anthropic.APIError as e:
        logger.error(f"Claude API 호출 실패: {e}")
        logger.info("폴백 리포트를 생성합니다.")
        return _generate_fallback_report(tickets, team_config)
    except Exception as e:
        logger.error(f"리포트 생성 중 예상치 못한 오류: {e}")
        logger.info("폴백 리포트를 생성합니다.")
        return _generate_fallback_report(tickets, team_config)
