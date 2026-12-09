import logging
import json
import httpx
from datetime import datetime
from app.config import KMA_SERVICE_KEY
from app.database import get_cached_response, set_cached_response
from app.utils.time import get_now_seoul, parse_iso_datetime

logger = logging.getLogger(__name__)

# 에어코리아 API 엔드포인트
NEARBY_STATION_URL = "http://apis.data.go.kr/B552584/MsrstnInfoInqireSvc/getNearbyMsrstnList"
AIR_QUALITY_URL = "http://apis.data.go.kr/B552584/ArpltnInforInqireSvc/getMsrstnAcctoRltmMesureDnsty"

async def fetch_nearby_station(tm_x: float, tm_y: float) -> str | None:
    """
    TM 좌표계를 기준으로 가장 가까운 측정소명을 조회합니다.
    측정소 정보는 변하지 않으므로 캐시 기한을 길게(1일 = 86400초) 설정합니다.
    """
    cache_key = f"air:station_by_coord:{tm_x:.3f}:{tm_y:.3f}"
    
    # 1. 캐시 확인
    cached = get_cached_response(cache_key)
    if cached:
        updated_at = parse_iso_datetime(cached["updated_at"])
        if (get_now_seoul() - updated_at).total_seconds() < 86400: # 24시간 캐시
            logger.info(f"측정소 매핑 캐시 히트: {cache_key}")
            return cached["response_json"]

    if not KMA_SERVICE_KEY:
        logger.error("KMA_SERVICE_KEY (공공데이터 인증키)가 존재하지 않습니다.")
        return None

    params = {
        "serviceKey": KMA_SERVICE_KEY,
        "returnType": "json",
        "tmX": tm_x,
        "tmY": tm_y,
        "pageNo": 1,
        "numOfRows": 5
    }
    
    max_retries = 2
    for attempt in range(1, max_retries + 1):
        try:
            logger.info(f"에어코리아 측정소 조회 API 호출 (시도 {attempt}/{max_retries})")
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(NEARBY_STATION_URL, params=params)
                
                if response.status_code != 200:
                    logger.error(f"측정소 조회 API HTTP 오류: {response.status_code}")
                    continue
                    
                data = response.json()
                items = data.get("response", {}).get("body", {}).get("items", [])
                if items:
                    # 가장 가까운 측정소명 획득
                    station_name = items[0].get("stationName")
                    if station_name:
                        set_cached_response(cache_key, station_name)
                        return station_name
                logger.warning(f"측정소 조회 결과가 비어있습니다. API 응답: {data}")
                
        except Exception as e:
            logger.error(f"측정소 조회 도중 예외 발생 (시도 {attempt}): {e}")
            
    return None

async def fetch_air_quality(station_name: str) -> dict | None:
    """
    특정 측정소의 실시간 대기질 정보를 에어코리아 API로부터 조회합니다.
    30분 단위의 DB 캐시가 적용됩니다.
    """
    cache_key = f"air:quality:{station_name}"
    
    # 1. 캐시 확인 (30분 유효)
    cached = get_cached_response(cache_key)
    if cached:
        updated_at = parse_iso_datetime(cached["updated_at"])
        if (get_now_seoul() - updated_at).total_seconds() < 1800: # 30분
            logger.info(f"대기질 정보 캐시 히트: {cache_key}")
            try:
                return json.loads(cached["response_json"])
            except Exception:
                logger.warning("대기질 캐시 데이터 파싱 실패. API 신규 요청 진행.")

    if not KMA_SERVICE_KEY:
        logger.error("KMA_SERVICE_KEY가 존재하지 않습니다.")
        return None

    params = {
        "serviceKey": KMA_SERVICE_KEY,
        "returnType": "json",
        "stationName": station_name,
        "dataTerm": "DAILY",
        "pageNo": 1,
        "numOfRows": 3,
        "ver": "1.3"
    }
    
    max_retries = 2
    for attempt in range(1, max_retries + 1):
        try:
            logger.info(f"에어코리아 실시간 대기질 조회 API 호출: {station_name} (시도 {attempt}/{max_retries})")
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(AIR_QUALITY_URL, params=params)
                
                if response.status_code != 200:
                    logger.error(f"대기질 조회 API HTTP 오류: {response.status_code}")
                    continue
                    
                data = response.json()
                items = data.get("response", {}).get("body", {}).get("items", [])
                if items:
                    # dataTime 기준 최신 데이터가 상단에 오도록 내림차순 정렬
                    items.sort(key=lambda x: x.get("dataTime", ""), reverse=True)
                    air_data = items[0]
                    # 캐시 저장
                    set_cached_response(cache_key, json.dumps(air_data))
                    return air_data
                    
                logger.warning(f"대기질 조회 결과가 비어있습니다. 응답: {data}")
                
        except Exception as e:
            logger.error(f"대기질 조회 중 예외 발생 (시도 {attempt}): {e}")
            
    return None
