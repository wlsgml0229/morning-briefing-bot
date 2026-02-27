"""
Morning Briefing Bot - 메인 오케스트레이터
===========================================
JIRA → AI 가공 → Slack 전달 파이프라인 진입점

실행 흐름:
1. Time-Gate: 현재 시각이 발송 시각 범위 내인지 확인
2. JIRA 수집: 프론트엔드 팀원의 최근 24h 티켓 수집
3. AI 리포트: Claude API로 임원 보고용 문장 변환
4. Slack 전송: #morning-briefing 채널로 전달
"""

import os
import sys
import logging
from datetime import datetime, timedelta

import pytz
from dotenv import load_dotenv

import jira_fetcher
import ai_processor
import slack_sender

# ============================================
# 로깅 설정
# ============================================


def setup_logging() -> None:
    """로깅을 설정합니다.

    GitLab CI 파이프라인 로그로 자동 보존되므로
    stdout/stderr 출력을 기본으로 합니다.
    """
    log_level = os.environ.get("LOG_LEVEL", "INFO").upper()

    # Windows cp949 환경에서 이모지·한글 로그 출력을 위해 UTF-8 강제 설정
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    logging.basicConfig(
        level=getattr(logging, log_level, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
    )


# ============================================
# Time-Gate 로직
# ============================================


def is_briefing_time() -> bool:
    """현재 시각이 발송 시각 범위 내인지 확인합니다.

    환경변수:
        BRIEFING_TIME: 발송 시각 (HH:MM), 기본값 08:30
        BRIEFING_TIME_WINDOW: 허용 오차(분), 기본값 5
        TIMEZONE: 기준 타임존, 기본값 Asia/Seoul

    Returns:
        True이면 발송 시각 범위 내
    """
    logger = logging.getLogger(__name__)

    # 로컬 테스트용: FORCE_RUN=true 이면 시간 체크 건너뜀
    if os.environ.get("FORCE_RUN", "false").lower() == "true":
        logger.info("[FORCE_RUN] 시간 체크 건너뜀 (로컬 테스트 모드)")
        return True

    # 환경변수 로드
    briefing_time_str = os.environ.get("BRIEFING_TIME", "08:30")
    window_minutes = int(os.environ.get("BRIEFING_TIME_WINDOW", "5"))
    timezone_str = os.environ.get("TIMEZONE", "Asia/Seoul")

    # 타임존 적용 현재 시각
    try:
        tz = pytz.timezone(timezone_str)
    except pytz.exceptions.UnknownTimeZoneError:
        logger.error(f"알 수 없는 타임존: {timezone_str}. Asia/Seoul로 대체합니다.")
        tz = pytz.timezone("Asia/Seoul")

    now = datetime.now(tz)

    # 발송 목표 시각 파싱
    try:
        target_hour, target_minute = map(int, briefing_time_str.split(":"))
    except ValueError:
        logger.error(
            f"BRIEFING_TIME 형식 오류: '{briefing_time_str}'. "
            "HH:MM 형식이어야 합니다. 08:30으로 대체합니다."
        )
        target_hour, target_minute = 8, 30

    # 오늘 날짜 기준 목표 시각
    target_time = now.replace(
        hour=target_hour,
        minute=target_minute,
        second=0,
        microsecond=0,
    )

    # 차이 계산 (분 단위)
    diff = abs((now - target_time).total_seconds()) / 60

    current_time_str = now.strftime("%H:%M")
    target_time_str = f"{target_hour:02d}:{target_minute:02d}"

    if diff <= window_minutes:
        logger.info(
            f"[RUN] 발송 시각 범위 내 "
            f"(현재: {current_time_str}, 목표: {target_time_str}, "
            f"차이: {diff:.1f}분, 허용: {window_minutes}분)"
        )
        return True
    else:
        logger.info(
            f"[SKIP] 발송 시각 아님 "
            f"(현재: {current_time_str}, 목표: {target_time_str}, "
            f"차이: {diff:.1f}분, 허용: {window_minutes}분)"
        )
        return False


# ============================================
# 메인 실행
# ============================================


def main() -> None:
    """Morning Briefing Bot 메인 실행 함수"""
    logger = logging.getLogger(__name__)

    logger.info("=" * 50)
    logger.info("Morning Briefing Bot 시작")
    logger.info("=" * 50)

    # 1. Time-Gate 체크
    if not is_briefing_time():
        logger.info("발송 시각이 아닙니다. 종료합니다.")
        sys.exit(0)

    try:
        # 2. JIRA 티켓 수집
        logger.info("[Step 1/3] JIRA 티켓 수집 시작")
        tickets, team_config = jira_fetcher.fetch_tickets()
        logger.info(f"[Step 1/3] JIRA 티켓 수집 완료: {len(tickets)}건")

        # 3. AI 리포트 생성
        logger.info("[Step 2/3] AI 리포트 생성 시작")
        report = ai_processor.generate_report(tickets, team_config)
        logger.info("[Step 2/3] AI 리포트 생성 완료")
        logger.debug(f"리포트 내용:\n{report}")

        # 4. Slack 전송
        logger.info("[Step 3/3] Slack 전송 시작")
        slack_sender.send_to_slack(report)
        logger.info("[Step 3/3] Slack 전송 완료")

        logger.info("=" * 50)
        logger.info("✅ Morning Briefing Bot 정상 완료")
        logger.info("=" * 50)

    except FileNotFoundError as e:
        logger.error(f"설정 파일 오류: {e}")
        sys.exit(1)

    except EnvironmentError as e:
        logger.error(f"환경변수 오류: {e}")
        sys.exit(1)

    except PermissionError as e:
        logger.error(f"인증 오류: {e}")
        sys.exit(1)

    except RuntimeError as e:
        logger.error(f"실행 오류: {e}")
        sys.exit(1)

    except Exception as e:
        logger.error(f"예상치 못한 오류 발생: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    # 로컬 개발 시 .env 파일 로드
    load_dotenv()

    # 로깅 설정
    setup_logging()

    # 메인 실행
    main()
