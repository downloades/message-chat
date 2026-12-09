from datetime import datetime, timedelta
import pytz

SEOUL_TZ = pytz.timezone("Asia/Seoul")

def get_now_seoul() -> datetime:
    """대한민국 서울 시간대의 현재 datetime 객체를 반환합니다."""
    return datetime.now(SEOUL_TZ)

def format_datetime_seoul(dt: datetime) -> str:
    """datetime 객체를 YYYY-MM-DD HH:MM 형식의 문자열로 포맷팅합니다."""
    if dt.tzinfo is None:
        dt = SEOUL_TZ.localize(dt)
    else:
        dt = dt.astimezone(SEOUL_TZ)
    return dt.strftime("%Y-%m-%d %H:%M")

def get_date_str(dt: datetime) -> str:
    """datetime 객체를 YYYYMMDD 형식의 문자열로 반환합니다."""
    return dt.strftime("%Y%m%d")

def parse_iso_datetime(iso_str: str) -> datetime:
    """ISO 포맷 문자열을 timezone-aware datetime 객체로 파싱합니다."""
    dt = datetime.fromisoformat(iso_str)
    if dt.tzinfo is None:
        dt = pytz.utc.localize(dt)
    return dt.astimezone(SEOUL_TZ)
