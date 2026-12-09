import os
from pathlib import Path
from dotenv import load_dotenv

# .env 파일 로드 (상위 폴더에 있는 .env)
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# Telegram Configuration
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
ALLOWED_USER_ID_STR = os.getenv("TELEGRAM_ALLOWED_USER_ID")
try:
    TELEGRAM_ALLOWED_USER_ID = int(ALLOWED_USER_ID_STR) if ALLOWED_USER_ID_STR else None
except ValueError:
    TELEGRAM_ALLOWED_USER_ID = None

# KMA (기상청) Configuration
KMA_SERVICE_KEY = os.getenv("KMA_SERVICE_KEY")

# Bus (국토교통부 TAGO) Configuration - 미설정 시 공공데이터포털 공용 키(KMA_SERVICE_KEY) 사용
BUS_API_KEY = os.getenv("BUS_API_KEY") or KMA_SERVICE_KEY

# NEIS Configuration
NEIS_API_KEY = os.getenv("NEIS_API_KEY")

# Application Configuration
DATABASE_PATH = os.getenv("DATABASE_PATH", "data/bot.db")
# 절대 경로로 변환하여 DB 연동 안전성 확보
DB_FILE_PATH = BASE_DIR / DATABASE_PATH

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_DIR = BASE_DIR / "logs"

# Ensure directories exist
DB_FILE_PATH.parent.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)
