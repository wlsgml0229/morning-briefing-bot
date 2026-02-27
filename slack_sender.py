"""
Slack 전송 모듈
- Slack Incoming Webhook으로 리포트 메시지 전송
- 재시도 로직 (1회) 포함
- 전송 실패 시 예외 발생으로 파이프라인 실패 처리
"""

import os
import sys
import time
import logging
from typing import Any

import requests

logger = logging.getLogger(__name__)

# 재시도 설정
MAX_RETRIES = 1
RETRY_DELAY_SECONDS = 3


def format_slack_message(report: str) -> dict[str, Any]:
    """리포트 텍스트를 Slack 메시지 페이로드로 변환합니다.

    Slack mrkdwn 포맷을 사용합니다.

    Args:
        report: 리포트 텍스트

    Returns:
        Slack Webhook 페이로드 딕셔너리
    """
    payload = {
        "text": report,
        "unfurl_links": False,
        "unfurl_media": False,
    }

    logger.debug(f"Slack 메시지 포맷 완료 (길이: {len(report)}자)")
    return payload


def send_to_slack(report: str, webhook_url: str | None = None) -> bool:
    """Slack Incoming Webhook으로 리포트를 전송합니다.

    DRY_RUN=true 설정 시 Slack 전송 없이 터미널에 출력합니다.

    Args:
        report: 전송할 리포트 텍스트
        webhook_url: Slack Webhook URL (None이면 환경변수에서 로드)

    Returns:
        True (성공 시)

    Raises:
        RuntimeError: 재시도 후에도 전송 실패 시
        EnvironmentError: Webhook URL 미설정 시 (DRY_RUN=false일 때만)
    """
    # DRY_RUN 모드: Slack 전송 없이 터미널 출력
    if os.environ.get("DRY_RUN", "false").lower() == "true":
        logger.info("[DRY_RUN] Slack 전송 건너뜀 - 리포트를 터미널에 출력합니다.")
        separator = "=" * 60
        output = f"\n{separator}\n[DRY_RUN] 생성된 리포트 미리보기\n{separator}\n{report}\n{separator}\n"
        # Windows cp949 환경에서 이모지 출력을 위해 UTF-8로 직접 쓰기
        sys.stdout.buffer.write(output.encode("utf-8", errors="replace"))
        sys.stdout.buffer.flush()
        return True

    if webhook_url is None:
        webhook_url = os.environ.get("SLACK_WEBHOOK_URL", "")

    if not webhook_url:
        raise EnvironmentError(
            "SLACK_WEBHOOK_URL이 설정되지 않았습니다. "
            "환경변수 또는 GitLab CI/CD Variables를 확인하세요."
        )

    payload = format_slack_message(report)
    last_error = None

    for attempt in range(MAX_RETRIES + 1):
        try:
            if attempt > 0:
                logger.info(
                    f"Slack 전송 재시도 ({attempt}/{MAX_RETRIES}) - "
                    f"{RETRY_DELAY_SECONDS}초 대기 후 재시도"
                )
                time.sleep(RETRY_DELAY_SECONDS)

            logger.info(
                f"Slack 메시지 전송 중... "
                f"(시도: {attempt + 1}/{MAX_RETRIES + 1})"
            )

            response = requests.post(
                webhook_url,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=10,
            )
            response.raise_for_status()

            # Slack Webhook은 성공 시 "ok" 텍스트를 반환
            if response.text == "ok":
                logger.info("✅ Slack 메시지 전송 성공")
                return True
            else:
                raise RuntimeError(
                    f"Slack Webhook 응답 이상: {response.text}"
                )

        except requests.exceptions.RequestException as e:
            last_error = e
            logger.warning(f"Slack 전송 실패 (시도 {attempt + 1}): {e}")
        except RuntimeError as e:
            last_error = e
            logger.warning(f"Slack 전송 실패 (시도 {attempt + 1}): {e}")

    # 모든 재시도 실패
    error_msg = (
        f"Slack 메시지 전송 최종 실패 "
        f"({MAX_RETRIES + 1}회 시도). "
        f"마지막 오류: {last_error}"
    )
    logger.error(error_msg)
    raise RuntimeError(error_msg)
