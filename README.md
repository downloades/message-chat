# 🏫 Telegram School & Life Info Bot (`message-chat`)

> **A personal, all-in-one Korean school & daily-life assistant bot built with Python and `python-telegram-bot`.**  
> Delivers real-time weather forecasts, air quality, school timetables, meal menus with allergy info, live bus arrivals with stop-by-stop tracking, academic/custom D-DAYs, and automated morning/evening briefings.

[🇺🇸 English Documentation](#-english-documentation) · [🇰🇷 한국어 문서 (Korean)](#-한국어-문서-korean-documentation)

---

<a id="-english-documentation"></a>
## 🇺🇸 English Documentation

### 1. Overview & Key Features

> **Language & Localization:** This system is built natively in **Korean (`ko-KR`)** — all Telegram bot UI menus, ReplyKeyboards, inline buttons, formatted messages, runtime logs, and source code comments/docstrings are written in Korean and tailored for South Korean public APIs (KMA, AirKorea, NEIS, and TAGO).  
> **Development:** This system was developed and documented with **Google Antigravity** (AI agent).

| Feature | Data Source / Module | Description |
| :--- | :--- | :--- |
| **🌤 Weather Forecast** | KMA Short-Term Forecast (`app/services/kma.py`) | Converts WGS84 GPS coordinates to KMA grid `(nx, ny)` (`app/utils/weather_grid.py`), shows min/max temperatures, hourly sky/precipitation icons, and umbrella alerts. |
| **🌫 Air Quality** | AirKorea (`app/services/airkorea.py`) | Converts coordinates to TM coordinates (`app/utils/tm_coord.py`) to locate the nearest monitoring station and fetch real-time PM10, PM2.5, and O3 levels. |
| **📚 School Timetable** | NEIS Open API + Local JSON (`app/services/neis.py`, `timetable_provider.py`) | Fetches official class timetables from NEIS; automatically falls back to `data/my_timetable.json` when NEIS data is unavailable. |
| **🍚 School Meals** | NEIS Open API (`app/services/neis.py`, `app/handlers/meal.py`) | Displays today's/tomorrow's lunch menu, calorie info, holiday detection, and interactive inline allergy-info toggle. |
| **🚌 Real-Time Bus & Tracking** | TAGO Bus API (`app/services/bus.py`, `bus_tracker.py`) | Supports up to 5 favorite buses (`go` / `back` directions), route number & stop search, one-tap refresh, and live stop-by-stop arrival notifications. |
| **📅 Academic & Custom D-DAY** | NEIS Academic Calendar + SQLite (`app/handlers/dday.py`) | Merges official school events with user-added D-DAYs (`/dday_add`, `/dday_del`) sorted chronologically. |
| **⏰ Automated Briefings** | APScheduler (`app/services/scheduler.py`) | Runs in `Asia/Seoul` timezone; sends customizable morning (`07:10` default) and evening (`21:30` default) briefings based on user preferences. |
| **🔒 Personal Access Guard** | `@restricted` decorator (`app/handlers/auth.py`) | Restricts all commands, callbacks, and messages strictly to `TELEGRAM_ALLOWED_USER_ID` defined in `.env`. |

---

### 2. Verified Local Environment & Versions

This project was locally set up, executed, and verified on the following environment:

| Component | Exact Version | Notes |
| :--- | :--- | :--- |
| **Operating System** | `Microsoft Windows NT 10.0.26200.0` (Windows 11, Build 26200) | 64-bit host |
| **Python** | `Python 3.13.9` (64-bit) | Virtual environment (`.venv`) |
| **pip** | `pip 26.2.1` | Package manager |
| **Git** | `git version 2.56.1.windows.2` | Version control |
| **python-telegram-bot** | `21.5` | Async Telegram Bot API framework (Long Polling) |
| **APScheduler** | `3.10.4` | Background cron scheduler (`Asia/Seoul`) |
| **httpx** | `0.27.0` | Async HTTP client for KMA / AirKorea / NEIS / TAGO |
| **python-dotenv** | `1.0.1` | `.env` configuration loader |
| **pytz** | `2024.1` | Timezone handling |
| **Database** | `SQLite 3` (Python built-in `sqlite3`) | Stored at `data/bot.db` |

---

### 3. Local Execution Screenshots

#### 3.1 Local Startup & Environment Check (`python main.py`)
Shows the verified Windows 11 / Python 3.13.9 environment, `.venv` packages, SQLite initialization, handler registration, APScheduler startup, and active Telegram Long Polling.

![Local Startup and Environment Verification](docs/images/01-local-startup.png)

#### 3.2 Telegram Bot UI & Live Formatted Responses
Shows the 2-column ReplyKeyboard main menu, live KMA weather & AirKorea responses, local timetable fallback (`data/my_timetable.json`), real-time bus inline controls, and settings summary.

![Telegram Bot Live UI and Output Preview](docs/images/02-telegram-bot-ui.png)

#### 3.3 SQLite Database Schema & Live API Verification
Shows all 5 SQLite tables (`settings`, `notification_preferences`, `manual_dday`, `bus_favorites`, `api_cache`) and live API parsing results verified locally.

![SQLite Schema and Live API Verification](docs/images/03-settings-and-db.png)

---

### 4. System Architecture & Data Flow

```mermaid
flowchart TD
    U["Telegram User (Allowed ID)"] -->|Long Polling| BOT["app/bot.py (Application)"]
    BOT --> AUTH["@restricted Auth Guard (app/handlers/auth.py)"]
    AUTH --> H["Command / Callback / Message Handlers"]

    H --> KMA["KMA Weather API (kma.py)"]
    H --> AIR["AirKorea API (airkorea.py)"]
    H --> NEIS["NEIS School API (neis.py)"]
    H --> BUS["TAGO Bus API (bus.py / bus_tracker.py)"]

    H <--> DB[("SQLite DB: data/bot.db")]
    SCH["APScheduler (scheduler.py, Asia/Seoul)"] <--> DB
    SCH -->|Morning / Evening Briefing| BOT
    NEIS -->|Fallback| TT["data/my_timetable.json"]
```

---

### 5. Project Structure

```text
message-chat/
├── main.py                        # Entry point: logging setup, DB init, scheduler & polling startup
├── requirements.txt               # Pinned Python dependencies
├── .env.example                   # Environment variable template
├── .gitignore                     # Excludes .env, .venv, data/, logs/, __pycache__/
├── school-bot.service             # Linux systemd service unit file for VPS deployment
├── docs/
│   └── images/                    # Local execution & UI preview screenshots
│       ├── 01-local-startup.png
│       ├── 02-telegram-bot-ui.png
│       └── 03-settings-and-db.png
├── data/
│   ├── bot.db                     # Auto-created SQLite database (gitignored)
│   └── my_timetable.json          # Local fallback timetable by weekday
├── logs/
│   └── bot.log                    # Rotating log file (5 MB × 5 backups, gitignored)
└── app/
    ├── bot.py                     # Application builder, handler registration & global error handler
    ├── config.py                  # Loads .env settings and ensures data/ & logs/ directories exist
    ├── database.py                # SQLite schema initialization, migrations & CRUD helpers
    ├── handlers/
    │   ├── auth.py                # @restricted decorator checking TELEGRAM_ALLOWED_USER_ID
    │   ├── start.py               # /start setup wizard, main menu ReplyKeyboard & text router
    │   ├── weather.py             # /weather handler (today / tomorrow)
    │   ├── air.py                 # /air handler (PM10 / PM2.5 / O3)
    │   ├── timetable.py           # /timetable handler
    │   ├── meal.py                # /meal handler & allergy info inline callback
    │   ├── bus.py                 # /bus handler, route search, direction toggle & tracker callbacks
    │   ├── dday.py                # /dday, /dday_add, /dday_del handlers
    │   ├── school.py              # School search, grade & class inline selection callbacks
    │   └── settings.py            # /settings menu, notification toggles & briefing time config
    ├── services/
    │   ├── kma.py                 # KMA short-term forecast fetcher & analyzer
    │   ├── airkorea.py            # AirKorea nearby station & air quality fetcher
    │   ├── location.py            # Address geocoding & reverse geocoding
    │   ├── neis.py                # NEIS school search, meal, timetable, holiday & schedule APIs
    │   ├── timetable_provider.py  # Abstract TimetableProvider & local JSON fallback loader
    │   ├── bus.py                 # TAGO bus stop/route search & arrival API client
    │   ├── bus_tracker.py         # Background stop-by-stop bus tracking task
    │   └── scheduler.py           # APScheduler morning/evening briefing job manager
    └── utils/
        ├── formatter.py           # Telegram HTML message formatters & HTML escaping
        ├── time.py                # Asia/Seoul timezone helpers
        ├── tm_coord.py            # WGS84 to TM coordinate converter (for AirKorea)
        └── weather_grid.py        # WGS84 to KMA DFS grid (nx, ny) converter
```

---

### 6. Commands & Interactive UI

#### Slash Commands
| Command | Arguments | Description |
| :--- | :--- | :--- |
| `/start` | — | Launches the 7-step initial setup wizard (location → school → grade/class → notifications) or opens the Main Menu. |
| `/weather` | `[today \| tomorrow]` | Fetches today's or tomorrow's KMA forecast for your configured location. |
| `/air` | `[today \| tomorrow]` | Fetches real-time PM10, PM2.5, and O3 readings from the nearest AirKorea station. |
| `/timetable` | `[today \| tomorrow]` | Shows class periods from NEIS or `data/my_timetable.json` fallback. |
| `/meal` | `[today \| tomorrow]` | Shows school lunch menu, calories, and an interactive allergy toggle button. |
| `/bus` | — | Shows real-time arrival info for favorite buses with direction (`go`/`back`), search, refresh, and stop-by-stop alert buttons. |
| `/dday` | — | Lists the top 5 upcoming NEIS academic events and custom D-DAYs. |
| `/dday_add` | `<YYYY-MM-DD> <Title>` | Adds a custom D-DAY event to SQLite. |
| `/dday_del` | `<ID>` | Deletes a custom D-DAY event by its ID. |
| `/settings` | — | Opens the interactive settings menu (school, preferences, bus, location, morning/evening alerts, reset). |

#### Main Menu Keyboard
The persistent 2-column ReplyKeyboard provides one-tap access to:
- `🌤 날씨` · `🌫 대기질`
- `📚 시간표` · `🍚 급식`
- `🚌 버스` · `📅 D-DAY`
- `☀️ 오늘 정보` · `🌙 내일 정보` (runs all enabled daily modules sequentially)
- `⚙️ 설정`

---

### 7. SQLite Database Schema (`data/bot.db`)

Automatically initialized on startup by `init_db()` in `app/database.py`:

1. **`settings`**: Stores `telegram_user_id` (PK), `setup_step`, school metadata (`school_name`, `office_code`, `school_code`, `grade`, `class_no`), coordinates (`latitude`, `longitude`, `weather_nx`, `weather_ny`, `air_station`), and briefing schedule (`morning_enabled`, `morning_time`, `evening_enabled`, `evening_time`).
2. **`notification_preferences`**: Per-user toggles (`1`/`0`) for `weather`, `air_quality`, `timetable`, `meal`, `dday`, and `bus`.
3. **`manual_dday`**: Custom D-DAY entries (`id`, `telegram_user_id`, `title`, `date`, `category`).
4. **`bus_favorites`**: Up to 5 saved bus routes per user (`provider`, `direction`, `city_code`, `node_id`, `node_name`, `node_no`, `route_id`, `route_no`, `route_type`).
5. **`api_cache`**: Caches external API responses (`cache_key`, `response_json`, `updated_at`) to minimize redundant API calls.

---

### 8. Quick Start & Local Setup

#### Step 1: Clone & Create Virtual Environment

**Windows (PowerShell):**
```powershell
git clone https://github.com/downloades/message-chat.git
cd message-chat
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**Linux / macOS (Bash):**
```bash
git clone https://github.com/downloades/message-chat.git
cd message-chat
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

#### Step 2: Configure Environment Variables (`.env`)
Copy `.env.example` to `.env` and fill in your keys:

```bash
cp .env.example .env
```

| Variable | Required | Description |
| :--- | :---: | :--- |
| `TELEGRAM_BOT_TOKEN` | ✅ | Bot token issued by [@BotFather](https://t.me/BotFather). |
| `TELEGRAM_ALLOWED_USER_ID` | ✅ | Numeric Telegram User ID allowed to use the bot (security whitelist). |
| `KMA_SERVICE_KEY` | ✅ | Public Data Portal (`data.go.kr`) service key (decoding key recommended) for KMA & AirKorea. |
| `NEIS_API_KEY` | ✅ | NEIS Open API key (`open.neis.go.kr`) for school search, meals, timetables & academic calendar. |
| `BUS_API_KEY` | ⬜ | TAGO Bus API key (`data.go.kr`). If omitted, falls back to `KMA_SERVICE_KEY`. |
| `DATABASE_PATH` | ⬜ | SQLite file path (default: `data/bot.db`). |
| `LOG_LEVEL` | ⬜ | Logging verbosity: `DEBUG`, `INFO`, `WARNING`, `ERROR` (default: `INFO`). |

#### Step 3: Run the Bot Locally
```powershell
python main.py
```
Logs are printed to stdout and written to `logs/bot.log` with automatic rotation (5 MB per file, up to 5 backups).

---

### 9. Production Deployment (`systemd` on Linux VPS)

A sample unit file is provided in `school-bot.service`:

```bash
sudo cp school-bot.service /etc/systemd/system/school-bot.service
# Edit WorkingDirectory, User, and ExecStart if your path differs
sudo systemctl daemon-reload
sudo systemctl enable school-bot
sudo systemctl start school-bot
sudo systemctl status school-bot
```

---

<a id="-한국어-문서-korean-documentation"></a>
## 🇰🇷 한국어 문서 (Korean Documentation)

### 1. 프로젝트 개요 및 주요 기능

> **시스템 언어:** 이 시스템은 **한국어(`ko-KR`) 기반**으로 개발되었습니다. 모든 텔레그램 봇 UI 메뉴, 키보드 버튼, 인라인 버튼, 응답 메시지, 실행 로그 및 소스 코드 주석·독스트링이 한국어로 작성되어 있으며, 대한민국 공공 API(기상청·에어코리아·NEIS·TAGO)에 최적화되어 있습니다.  
> **개발 안내:** 이 시스템은 AI 에이전트 **Google Antigravity**를 통해 개발 및 문서화되었습니다.

`message-chat`은 Python과 `python-telegram-bot` 기반으로 제작된 **개인용 한국 학교·생활 정보 올인원 텔레그램 봇**입니다.  
기상청 날씨, 에어코리아 대기질, 나이스(NEIS) 시간표·급식·학사일정, 국토교통부(TAGO) 실시간 버스 도착 및 정거장별 추적 알림, 그리고 자동 아침/저녁 브리핑까지 하나의 텔레그램 채팅방에서 제공합니다.

| 기능 | 연동 API / 모듈 | 상세 설명 |
| :--- | :--- | :--- |
| **🌤 날씨 예보** | 기상청 단기예보 (`app/services/kma.py`) | WGS84 좌표를 기상청 격자 `(nx, ny)`로 변환(`weather_grid.py`)하여 최저/최고 기온, 시간대별 하늘/강수 상태, 우산 지참 안내를 제공합니다. |
| **🌫 실시간 대기질** | 에어코리아 (`app/services/airkorea.py`) | 좌표를 TM 좌표로 변환(`tm_coord.py`)해 가장 가까운 측정소를 찾고 PM10, PM2.5, O3 농도와 등급을 출력합니다. |
| **📚 학교 시간표** | 나이스(NEIS) + 로컬 JSON (`neis.py`, `timetable_provider.py`) | NEIS 공식 학급 시간표를 조회하며, 데이터가 없을 경우 `data/my_timetable.json` 로컬 시간표로 자동 폴백합니다. |
| **🍚 급식 및 알레르기** | 나이스(NEIS) (`neis.py`, `app/handlers/meal.py`) | 오늘/내일 급식 식단과 칼로리, 휴일(수업 없는 날) 여부를 판별하고 인라인 버튼으로 알레르기 정보를 토글할 수 있습니다. |
| **🚌 실시간 버스 & 추적** | 국토교통부 TAGO (`bus.py`, `bus_tracker.py`) | 등교(`go`)/하교(`back`) 방향별 즐겨찾기(최대 5개), 버스 번호·정류장 검색, 원터치 새로고침, **정거장마다 알림** 백그라운드 추적을 지원합니다. |
| **📅 학사일정 & D-DAY** | NEIS 학사일정 + SQLite (`app/handlers/dday.py`) | 학교 공식 일정과 사용자가 직접 추가한 일정(`/dday_add`, `/dday_del`)을 합쳐 남은 일수 순으로 상위 5개를 보여줍니다. |
| **⏰ 자동 브리핑 스케줄러** | APScheduler (`app/services/scheduler.py`) | `Asia/Seoul` 시간대 기준으로 아침(`07:10` 기본) 및 전날 저녁(`21:30` 기본) 브리핑을 설정된 항목만 골라 자동 발송합니다. |
| **🔒 개인 보안 접근 제어** | `@restricted` 데코레이터 (`app/handlers/auth.py`) | `.env`의 `TELEGRAM_ALLOWED_USER_ID`와 일치하는 본인 계정만 봇 명령어·버튼·메시지를 사용할 수 있습니다. |

---

### 2. 검증된 로컬 실행 환경 및 버전

이 저장소는 아래 실제 컴퓨터 환경에서 가상환경 구성, DB 초기화, 실시간 API 연동 및 봇 구동 테스트를 완료했습니다.

| 구성 요소 | 확인된 실제 버전 | 비고 |
| :--- | :--- | :--- |
| **운영체제 (OS)** | `Microsoft Windows NT 10.0.26200.0` (Windows 11, Build 26200) | 64-bit 환경 |
| **Python** | `Python 3.13.9` (64-bit) | `.venv` 가상환경 구동 |
| **pip** | `pip 26.2.1` | 패키지 관리자 |
| **Git** | `git version 2.56.1.windows.2` | 버전 관리 |
| **python-telegram-bot** | `21.5` | 비동기 Telegram Bot 프레임워크 (Long Polling) |
| **APScheduler** | `3.10.4` | 백그라운드 Cron 스케줄러 (`Asia/Seoul`) |
| **httpx** | `0.27.0` | 비동기 공공 API HTTP 클라이언트 |
| **python-dotenv** | `1.0.1` | `.env` 환경변수 로더 |
| **pytz** | `2024.1` | 시간대 처리 |
| **데이터베이스** | `SQLite 3` (Python 내장 `sqlite3`) | `data/bot.db` 자동 생성 |

---

### 3. 로컬 실행 및 동작 스크린샷

#### 3.1 로컬 봇 실행 및 환경 확인 (`python main.py`)
Windows 11 / Python 3.13.9 환경에서 `.venv` 패키지 목록 확인 후 `main.py`를 실행하여 로깅 시스템, SQLite DB, 텔레그램 핸들러, APScheduler, Long Polling이 정상 기동된 실제 화면입니다.

![로컬 실행 및 환경 확인](docs/images/01-local-startup.png)

#### 3.2 텔레그램 봇 UI 및 실시간 API 응답 프리뷰
2열 메인 메뉴 키보드, 기상청·에어코리아 실시간 API 응답, `data/my_timetable.json` 시간표 폴백, 버스 인라인 제어 버튼, 설정 메뉴 구성을 보여줍니다.

![텔레그램 봇 UI 및 출력 프리뷰](docs/images/02-telegram-bot-ui.png)

#### 3.3 SQLite 스키마 및 실시간 공공 API 검증
`data/bot.db`의 5개 테이블 생성 확인, 로컬 시간표 로드, 기상청 및 에어코리아 실시간 API 파싱 검증 결과입니다.

![SQLite 스키마 및 실시간 API 검증](docs/images/03-settings-and-db.png)

---

### 4. 시스템 아키텍처 및 데이터 흐름

```mermaid
flowchart TD
    U["허용된 텔레그램 사용자"] -->|Long Polling| BOT["app/bot.py (Application)"]
    BOT --> AUTH["@restricted 인증 가드 (app/handlers/auth.py)"]
    AUTH --> H["명령어 / 콜백 / 메시지 핸들러"]

    H --> KMA["기상청 단기예보 API (kma.py)"]
    H --> AIR["에어코리아 대기질 API (airkorea.py)"]
    H --> NEIS["나이스 교육정보 API (neis.py)"]
    H --> BUS["국토교통부 TAGO 버스 API (bus.py / bus_tracker.py)"]

    H <--> DB[("SQLite DB: data/bot.db")]
    SCH["APScheduler (scheduler.py, Asia/Seoul)"] <--> DB
    SCH -->|아침 / 전날 자동 브리핑| BOT
    NEIS -->|폴백| TT["data/my_timetable.json"]
```

---

### 5. 디렉토리 및 파일 구조

```text
message-chat/
├── main.py                        # 진입점: 로깅 설정, DB 초기화, 스케줄러 및 Long Polling 시작
├── requirements.txt               # Python 의존성 패키지 목록
├── .env.example                   # 환경변수 설정 템플릿
├── .gitignore                     # .env, .venv, data/, logs/, __pycache__/ 제외
├── school-bot.service             # Linux VPS 배포용 systemd 서비스 파일
├── docs/
│   └── images/                    # 로컬 실행 및 UI 프리뷰 스크린샷
│       ├── 01-local-startup.png
│       ├── 02-telegram-bot-ui.png
│       └── 03-settings-and-db.png
├── data/
│   ├── bot.db                     # 자동 생성되는 SQLite DB (git 제외)
│   └── my_timetable.json          # 요일별 로컬 시간표 폴백 파일
├── logs/
│   └── bot.log                    # 로테이팅 로그 파일 (5MB 단위 최대 5개 보관, git 제외)
└── app/
    ├── bot.py                     # Application 빌드, 핸들러 등록 및 전역 에러 핸들러
    ├── config.py                  # .env 로드 및 data/, logs/ 폴더 자동 생성
    ├── database.py                # SQLite 테이블 생성, 마이그레이션 및 CRUD 함수
    ├── handlers/
    │   ├── auth.py                # TELEGRAM_ALLOWED_USER_ID 기반 @restricted 접근 제어
    │   ├── start.py               # /start 최초 설정 마법사, 메인 메뉴 키보드, 텍스트 라우팅
    │   ├── weather.py             # /weather 오늘·내일 날씨 조회 핸들러
    │   ├── air.py                 # /air 대기질 조회 핸들러
    │   ├── timetable.py           # /timetable 시간표 조회 핸들러
    │   ├── meal.py                # /meal 급식 조회 및 알레르기 인라인 콜백
    │   ├── bus.py                 # /bus 버스 도착 조회, 노선 검색, 방향 전환, 추적 콜백
    │   ├── dday.py                # /dday, /dday_add, /dday_del 핸들러
    │   ├── school.py              # 학교 검색, 학년/반 선택 인라인 콜백
    │   └── settings.py            # /settings 설정 메뉴, 수신 항목 토글, 브리핑 시각 설정
    ├── services/
    │   ├── kma.py                 # 기상청 단기예보 API 연동 및 날씨 분석
    │   ├── airkorea.py            # 에어코리아 근접 측정소 탐색 및 대기질 조회
    │   ├── location.py            # 주소 ↔ 좌표 변환(지오코딩/역지오코딩)
    │   ├── neis.py                # 나이스 학교 검색, 급식, 시간표, 휴일, 학사일정 연동
    │   ├── timetable_provider.py  # 시간표 추상 인터페이스 및 로컬 JSON 폴백 로더
    │   ├── bus.py                 # TAGO 정류장·노선 검색 및 실시간 도착 정보 조회
    │   ├── bus_tracker.py         # 백그라운드 정거장별 버스 실시간 추적 태스크
    │   └── scheduler.py           # APScheduler 아침/저녁 자동 브리핑 관리
    └── utils/
        ├── formatter.py           # Telegram HTML 메시지 포맷터 및 이스케이프 유틸
        ├── time.py                # Asia/Seoul 타임존 시간 헬퍼
        ├── tm_coord.py            # WGS84 → TM 좌표 변환 (에어코리아용)
        └── weather_grid.py        # WGS84 → 기상청 DFS 격자 (nx, ny) 변환
```

---

### 6. 지원 명령어 및 메뉴 구성

#### 슬래시 명령어
| 명령어 | 인자 | 설명 |
| :--- | :--- | :--- |
| `/start` | — | 최초 7단계 설정 마법사(위치 → 학교 → 학년/반 → 알림)를 시작하거나 메인 메뉴를 엽니다. |
| `/weather` | `[today \| tomorrow]` | 설정된 위치의 오늘 또는 내일 기상청 날씨를 조회합니다. |
| `/air` | `[today \| tomorrow]` | 가장 가까운 에어코리아 측정소의 미세먼지(PM10), 초미세먼지(PM2.5), 오존(O3)을 조회합니다. |
| `/timetable` | `[today \| tomorrow]` | NEIS 또는 `data/my_timetable.json` 기준 시간표를 출력합니다. |
| `/meal` | `[today \| tomorrow]` | 급식 메뉴, 칼로리, 알레르기 보기 인라인 버튼을 전송합니다. |
| `/bus` | — | 즐겨찾기 버스 도착 정보, 등교/하교 전환, 버스 번호 검색, 새로고침, 정거장마다 알림 버튼을 표시합니다. |
| `/dday` | — | NEIS 학사일정과 수동 등록 일정을 합쳐 가까운 순 상위 5개를 보여줍니다. |
| `/dday_add` | `<YYYY-MM-DD> <제목>` | 개인 D-DAY 일정을 추가합니다. |
| `/dday_del` | `<ID>` | 등록된 개인 D-DAY 일정을 ID로 삭제합니다. |
| `/settings` | — | 학교/학년/반 변경, 받을 정보 선택, 버스 설정, 위치 변경, 아침/전날 알림 설정, 초기화를 제공합니다. |

#### 메인 메뉴 키보드
- `🌤 날씨` · `🌫 대기질`
- `📚 시간표` · `🍚 급식`
- `🚌 버스` · `📅 D-DAY`
- `☀️ 오늘 정보` · `🌙 내일 정보` (활성화된 모든 모듈을 순차 조회)
- `⚙️ 설정`

---

### 7. SQLite 데이터베이스 구조 (`data/bot.db`)

`app/database.py`의 `init_db()`가 봇 시작 시 자동으로 테이블을 생성 및 마이그레이션합니다.

1. **`settings`**: 사용자 ID(`telegram_user_id`), 설정 단계(`setup_step`), 학교 정보(`school_name`, `office_code`, `school_code`, `grade`, `class_no`), 위치/격자/측정소(`latitude`, `longitude`, `weather_nx`, `weather_ny`, `air_station`), 알림 스케줄(`morning_enabled`, `morning_time`, `evening_enabled`, `evening_time`) 저장.
2. **`notification_preferences`**: `weather`, `air_quality`, `timetable`, `meal`, `dday`, `bus` 항목별 수신 여부(`1`/`0`) 저장.
3. **`manual_dday`**: 사용자가 수동 등록한 D-DAY 목록(`id`, `telegram_user_id`, `title`, `date`, `category`).
4. **`bus_favorites`**: 사용자당 최대 5개의 즐겨찾기 버스(`provider`, `direction`, `city_code`, `node_id`, `node_name`, `node_no`, `route_id`, `route_no`, `route_type`).
5. **`api_cache`**: 외부 공공 API 응답 캐시(`cache_key`, `response_json`, `updated_at`)로 불필요한 호출 최소화.

---

### 8. 로컬 설치 및 실행 가이드

#### 1단계: 저장소 클론 및 가상환경 생성

**Windows (PowerShell):**
```powershell
git clone https://github.com/downloades/message-chat.git
cd message-chat
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**Linux / macOS (Bash):**
```bash
git clone https://github.com/downloades/message-chat.git
cd message-chat
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

#### 2단계: 환경변수(`.env`) 설정
`.env.example`을 복사해 `.env`를 만들고 발급받은 API 키와 사용자 ID를 입력합니다.

```bash
cp .env.example .env
```

| 환경변수 | 필수 여부 | 설명 |
| :--- | :---: | :--- |
| `TELEGRAM_BOT_TOKEN` | ✅ | [@BotFather](https://t.me/BotFather)에서 발급받은 텔레그램 봇 토큰 |
| `TELEGRAM_ALLOWED_USER_ID` | ✅ | 봇 사용을 허용할 본인 텔레그램 숫자 User ID |
| `KMA_SERVICE_KEY` | ✅ | 공공데이터포털(`data.go.kr`) 기상청·에어코리아 인증키 (Decoding 키 권장) |
| `NEIS_API_KEY` | ✅ | 나이스 교육정보 개방 포털(`open.neis.go.kr`) 인증키 |
| `BUS_API_KEY` | ⬜ | 국토교통부 TAGO 버스 API 키 (미설정 시 `KMA_SERVICE_KEY` 자동 사용) |
| `DATABASE_PATH` | ⬜ | SQLite DB 파일 경로 (기본값: `data/bot.db`) |
| `LOG_LEVEL` | ⬜ | 로그 레벨: `DEBUG`, `INFO`, `WARNING`, `ERROR` (기본값: `INFO`) |

#### 3단계: 봇 실행
```powershell
python main.py
```
실행 시 콘솔과 `logs/bot.log`에 로그가 동시에 기록됩니다 (5MB 단위 최대 5개 파일 로테이션).

---

### 9. 서버 상시 구동 (`systemd` 배포)

리눅스 VPS 환경에서는 포함된 `school-bot.service` 유닛 파일을 활용해 백그라운드 상시 실행 및 장애 시 자동 재시작을 구성할 수 있습니다.

```bash
sudo cp school-bot.service /etc/systemd/system/school-bot.service
# 환경에 맞게 WorkingDirectory, User, ExecStart 경로 수정
sudo systemctl daemon-reload
sudo systemctl enable school-bot
sudo systemctl start school-bot
sudo systemctl status school-bot
```
