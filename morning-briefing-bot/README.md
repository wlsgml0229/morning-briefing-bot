# Morning Briefing Bot

JIRA 티켓을 자동 수집하여 Claude AI로 요약하고 Slack으로 전송하는 자동화 봇입니다.

## 동작 흐름

```
JIRA (확인요청(개발기) 상태 티켓)
  → Claude AI (임원 보고용 문장으로 요약)
  → Slack (팀 채널로 전송)
```

매일 지정 시각(기본 08:30)에 실행되며, 최근 24시간 내 상태가 변경된 티켓을 수집합니다.

## 프로젝트 구조

```
morning-briefing-bot/
├── main.py                  # 메인 실행 파일 (파이프라인 오케스트레이터)
├── jira_fetcher.py          # JIRA REST API 호출 및 티켓 수집
├── ai_processor.py          # Claude AI 요약 리포트 생성
├── slack_sender.py          # Slack Webhook 전송
├── requirements.txt
├── env.example              # 환경변수 설정 예시
├── .gitlab-ci.yml           # GitLab CI/CD 파이프라인 설정
└── config/
    ├── projects.yaml        # 프로젝트별 트리거 상태명 설정
    ├── team.yaml            # 팀원 목록 및 JIRA accountId 설정
    └── prompt_template.txt  # Claude AI 프롬프트 템플릿
```

## 설치 및 실행

### 1. 의존성 설치

```bash
pip install -r requirements.txt
```

### 2. 환경변수 설정

```bash
cp env.example .env
```

`.env` 파일을 열어 아래 값들을 입력합니다:

| 변수명 | 설명 |
|--------|------|
| `JIRA_BASE_URL` | JIRA 인스턴스 URL (예: `https://your-domain.atlassian.net`) |
| `JIRA_API_TOKEN` | JIRA API 토큰 ([발급 방법](https://id.atlassian.com/manage-profile/security/api-tokens)) |
| `JIRA_USER_EMAIL` | JIRA 계정 이메일 |
| `JIRA_CUSTOM_FIELD_ID` | 상세 내역 커스텀 필드 ID (예: `customfield_10713`) |
| `CLAUDE_API_KEY` | Anthropic API 키 |
| `SLACK_WEBHOOK_URL` | Slack Incoming Webhook URL |
| `BRIEFING_TIME` | 발송 시각 (기본: `08:30`) |
| `BRIEFING_TIME_WINDOW` | 시간 허용 범위 분 단위 (기본: `5`) |
| `TIMEZONE` | 타임존 (기본: `Asia/Seoul`) |

### 3. 팀원 설정

`config/team.yaml`에 팀원 정보를 등록합니다:

```yaml
team:
  name: "프론트엔드팀"
  members:
    - display_name: "홍길동"
      email: "hong@company.com"
      jira_account_id: "712020:xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
```

> **JIRA accountId 조회 방법**
> ```
> GET https://{domain}.atlassian.net/rest/api/3/user/search?query={email}
> ```

### 4. 프로젝트 설정

`config/projects.yaml`에 JIRA 프로젝트와 트리거 상태명을 등록합니다:

```yaml
projects:
  - key: "ST"
    status_name: "확인요청(개발기)"
```

### 5. 로컬 실행

```bash
python main.py
```

## 로컬 테스트 옵션

`.env`에서 아래 값으로 테스트할 수 있습니다:

| 옵션 | 설명 |
|------|------|
| `FORCE_RUN=true` | 시간 체크 없이 즉시 실행 |
| `DRY_RUN=true` | Slack 전송 없이 터미널에 리포트 출력 |

## CI/CD 배포 (GitLab)

`.gitlab-ci.yml`이 포함되어 있습니다. GitLab에서 아래를 설정하세요:

1. **Settings → CI/CD → Variables** 에 환경변수 등록 (`.env`의 모든 항목)
2. **CI/CD → Schedules** 에서 `*/10 * * * *` 스케줄 등록
   - 10분마다 파이프라인 실행 → 봇 내부 시간 체크로 실제 발송 시각 제어

## CI/CD 배포 (GitHub Actions)

`.github/workflows/morning-briefing.yml` 파일을 아래와 같이 생성합니다:

```yaml
name: Morning Briefing Bot

on:
  schedule:
    - cron: '30 23 * * 0-4'  # UTC 23:30 = KST 08:30 (월~금)
  workflow_dispatch:           # 수동 실행 (테스트용)

jobs:
  run:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.11'
      - run: pip install -r requirements.txt
      - run: python main.py
        env:
          JIRA_BASE_URL: ${{ secrets.JIRA_BASE_URL }}
          JIRA_API_TOKEN: ${{ secrets.JIRA_API_TOKEN }}
          JIRA_USER_EMAIL: ${{ secrets.JIRA_USER_EMAIL }}
          JIRA_CUSTOM_FIELD_ID: ${{ secrets.JIRA_CUSTOM_FIELD_ID }}
          CLAUDE_API_KEY: ${{ secrets.CLAUDE_API_KEY }}
          SLACK_WEBHOOK_URL: ${{ secrets.SLACK_WEBHOOK_URL }}
```

**Settings → Secrets and variables → Actions** 에서 위 환경변수를 등록한 뒤, Actions 탭의 "Run workflow" 버튼으로 즉시 테스트할 수 있습니다.

## 팀원 추가 방법

코드 수정 없이 `config/team.yaml`만 편집하면 됩니다:

```yaml
team:
  name: "프론트엔드팀"
  members:
    - display_name: "김진희"
      email: "kim@company.com"
      jira_account_id: "712020:xxxxxxxx-..."
    - display_name: "이민수"      # 추가
      email: "lee@company.com"
      jira_account_id: "712020:yyyyyyyy-..."
```

## 프로젝트 추가 방법

코드 수정 없이 `config/projects.yaml`만 편집하면 됩니다:

```yaml
projects:
  - key: "ST"
    status_name: "확인요청(개발기)"
  - key: "DAWIN"              # 추가
    status_name: "개발기 확인 요청"
```
