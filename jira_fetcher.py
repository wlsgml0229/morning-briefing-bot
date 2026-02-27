"""
JIRA 데이터 수집 모듈
- config/projects.yaml에서 프로젝트별 상태명 로드
- config/team.yaml에서 팀원 목록 로드
- JQL 동적 생성 → JIRA REST API 호출 → 티켓 데이터 반환
"""

import os
import logging
from pathlib import Path
from typing import Any

import yaml
import requests

logger = logging.getLogger(__name__)

# 설정 파일 경로
CONFIG_DIR = Path(__file__).parent / "config"
PROJECTS_CONFIG = CONFIG_DIR / "projects.yaml"
TEAM_CONFIG = CONFIG_DIR / "team.yaml"


def load_projects_config() -> list[dict[str, str]]:
    """프로젝트별 상태명 매핑 설정을 로드합니다.

    Returns:
        [{"key": "PROJ-A", "status_name": "개발기 확인 요청"}, ...]
    """
    if not PROJECTS_CONFIG.exists():
        raise FileNotFoundError(
            f"프로젝트 설정 파일을 찾을 수 없습니다: {PROJECTS_CONFIG}"
        )

    with open(PROJECTS_CONFIG, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    projects = data.get("projects", [])
    if not projects:
        raise ValueError("projects.yaml에 프로젝트가 정의되어 있지 않습니다.")

    logger.info(f"프로젝트 설정 로드 완료: {len(projects)}개 프로젝트")
    for proj in projects:
        logger.debug(f"  - {proj['key']}: 상태명 '{proj['status_name']}'")

    return projects


def load_team_config() -> dict[str, Any]:
    """팀원 목록 설정을 로드합니다.

    Returns:
        {"name": "프론트엔드팀", "members": [{"display_name": ..., "jira_account_id": ...}, ...]}
    """
    if not TEAM_CONFIG.exists():
        raise FileNotFoundError(
            f"팀원 설정 파일을 찾을 수 없습니다: {TEAM_CONFIG}\n"
            "팀원 설정 파일 오류 - config/team.yaml 파일을 확인하세요."
        )

    with open(TEAM_CONFIG, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    team = data.get("team", {})
    if not team:
        raise ValueError("team.yaml에 팀 정보가 정의되어 있지 않습니다.")

    members = team.get("members", [])
    if not members:
        raise ValueError("team.yaml에 팀원이 정의되어 있지 않습니다.")

    # account_id가 비어있는 팀원 경고
    for member in members:
        if not member.get("jira_account_id"):
            logger.warning(
                f"팀원 '{member['display_name']}'의 jira_account_id가 비어있습니다. "
                "JIRA API로 조회하여 team.yaml에 입력하세요."
            )

    logger.info(f"팀 설정 로드 완료: {team['name']} ({len(members)}명)")
    return team


def build_jql(
    projects: list[dict[str, str]],
    team_members: list[dict[str, str]],
) -> str:
    """프로젝트 설정과 팀원 목록으로 JQL을 동적 생성합니다.

    Args:
        projects: 프로젝트 설정 리스트
        team_members: 팀원 리스트 (jira_account_id 포함)

    Returns:
        JQL 쿼리 문자열
    """
    # 프로젝트 키 목록
    project_keys = [p["key"] for p in projects]
    project_clause = f"project in ({', '.join(project_keys)})"

    # 상태명 목록 (중복 제거)
    status_names = list(set(p["status_name"] for p in projects))
    status_clause = "status in ({})".format(
        ", ".join(f'"{s}"' for s in status_names)
    )

    # 팀원 account_id 목록 (빈 값 제외)
    account_ids = [
        m["jira_account_id"]
        for m in team_members
        if m.get("jira_account_id")
    ]

    if account_ids:
        assignee_clause = "assignee in ({})".format(
            ", ".join(f'"{aid}"' for aid in account_ids)
        )
    else:
        logger.warning(
            "유효한 jira_account_id가 없습니다. "
            "assignee 필터 없이 전체 조회합니다."
        )
        assignee_clause = None

    # 최근 24시간 상태 변경
    time_clause = "status changed AFTER -24h"

    # JQL 조합
    clauses = [project_clause, status_clause]
    if assignee_clause:
        clauses.append(assignee_clause)
    clauses.append(time_clause)

    jql = " AND ".join(clauses)
    logger.info(f"생성된 JQL: {jql}")
    return jql


def fetch_tickets() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """JIRA REST API로 티켓을 수집합니다.

    Returns:
        (tickets, team_config) 튜플
        tickets: 수집된 티켓 리스트
        team_config: 팀 설정 정보
    """
    # 환경변수 로드
    jira_base_url = os.environ.get("JIRA_BASE_URL", "").rstrip("/")
    jira_api_token = os.environ.get("JIRA_API_TOKEN", "")
    jira_user_email = os.environ.get("JIRA_USER_EMAIL", "")
    custom_field_id = os.environ.get("JIRA_CUSTOM_FIELD_ID", "")

    if not all([jira_base_url, jira_api_token, jira_user_email]):
        raise EnvironmentError(
            "JIRA 환경변수가 설정되지 않았습니다. "
            "JIRA_BASE_URL, JIRA_API_TOKEN, JIRA_USER_EMAIL을 확인하세요."
        )

    # placeholder 값 방어 (customfield_XXXXX 등 숫자가 아닌 경우 무시)
    if custom_field_id and not custom_field_id.replace("customfield_", "").isdigit():
        logger.warning(
            f"JIRA_CUSTOM_FIELD_ID='{custom_field_id}'가 유효하지 않습니다 (placeholder). "
            "실제 커스텀 필드 ID를 설정하거나 비워두세요."
        )
        custom_field_id = ""

    if not custom_field_id:
        logger.warning(
            "JIRA_CUSTOM_FIELD_ID가 설정되지 않았습니다. "
            "[보고] 상세 내역 필드를 읽을 수 없습니다."
        )

    # 설정 로드
    projects = load_projects_config()
    team_config = load_team_config()
    team_members = team_config.get("members", [])

    # JQL 생성
    jql = build_jql(projects, team_members)

    # JIRA API 호출 (POST /rest/api/3/search/jql — GET /rest/api/3/search 대체)
    url = f"{jira_base_url}/rest/api/3/search/jql"
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    auth = (jira_user_email, jira_api_token)

    # 수집 필드 정의
    fields = [
        "summary",
        "description",
        "assignee",
        "project",
        "components",
        "status",
    ]
    if custom_field_id:
        fields.append(custom_field_id)

    body = {
        "jql": jql,
        "fields": fields,
        "maxResults": 100,
    }

    logger.info(f"JIRA API 호출: POST {url}")
    logger.debug(f"JQL: {jql}")

    try:
        response = requests.post(
            url, headers=headers, auth=auth, json=body, timeout=30
        )
        response.raise_for_status()
    except requests.exceptions.HTTPError as e:
        if response.status_code == 401:
            raise PermissionError(
                "JIRA API 인증 실패. API 토큰과 이메일을 확인하세요."
            ) from e
        raise RuntimeError(f"JIRA API 호출 실패: {e}") from e
    except requests.exceptions.RequestException as e:
        raise RuntimeError(f"JIRA API 연결 오류: {e}") from e

    data = response.json()
    issues = data.get("issues", [])
    logger.info(f"수집된 티켓 수: {len(issues)}건")

    # 티켓 데이터 파싱
    tickets = []
    for issue in issues:
        fields_data = issue.get("fields", {})

        # 담당자 정보
        assignee = fields_data.get("assignee") or {}
        assignee_id = assignee.get("accountId", "")
        assignee_name = assignee.get("displayName", "알 수 없음")

        # team.yaml의 display_name으로 매칭 (있으면 사용)
        for member in team_members:
            if member.get("jira_account_id") == assignee_id:
                assignee_name = member["display_name"]
                break

        # [보고] 상세 내역 필드 (문자열 또는 ADF dict 모두 처리)
        detail_field = ""
        has_detail = False
        if custom_field_id:
            detail_field_raw = fields_data.get(custom_field_id)
            if isinstance(detail_field_raw, dict):
                detail_field = _extract_text_from_adf(detail_field_raw)
            elif isinstance(detail_field_raw, str):
                detail_field = detail_field_raw
            has_detail = bool(detail_field.strip()) if detail_field else False

        # Description 텍스트 추출 (Atlassian Document Format → 평문)
        description_raw = fields_data.get("description") or {}
        description_text = _extract_text_from_adf(description_raw)

        # 컴포넌트
        components = fields_data.get("components", [])
        component_names = [c.get("name", "") for c in components]

        ticket = {
            "ticket_id": issue.get("key", ""),
            "summary": fields_data.get("summary", ""),
            "description": description_text,
            "detail_field": detail_field,
            "has_detail": has_detail,
            "assignee_id": assignee_id,
            "assignee_name": assignee_name,
            "project_key": fields_data.get("project", {}).get("key", ""),
            "components": component_names,
            "status": fields_data.get("status", {}).get("name", ""),
            "link": f"{jira_base_url}/browse/{issue.get('key', '')}",
        }
        tickets.append(ticket)

    return tickets, team_config


def _extract_text_from_adf(adf_doc: dict | str) -> str:
    """Atlassian Document Format(ADF) JSON에서 평문 텍스트를 추출합니다.

    JIRA Cloud의 description 필드는 ADF 형식이므로
    재귀적으로 텍스트 노드를 추출합니다.

    Args:
        adf_doc: ADF JSON 객체 또는 문자열

    Returns:
        추출된 평문 텍스트
    """
    if isinstance(adf_doc, str):
        return adf_doc

    if not isinstance(adf_doc, dict):
        return ""

    texts = []

    # 텍스트 노드인 경우
    if adf_doc.get("type") == "text":
        texts.append(adf_doc.get("text", ""))

    # 하위 content 재귀 탐색
    for child in adf_doc.get("content", []):
        texts.append(_extract_text_from_adf(child))

    return " ".join(filter(None, texts))
