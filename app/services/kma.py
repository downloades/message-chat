import logging
import json
import httpx
from datetime import datetime, timedelta
from app.config import KMA_SERVICE_KEY
from app.database import get_cached_response, set_cached_response
from app.utils.time import get_now_seoul

logger = logging.getLogger(__name__)

# 기상청 단기예보 API 엔드포인트
KMA_API_URL = "http://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst"

def get_kma_base_datetime(now: datetime) -> tuple[str, str]:
    """
    현재 시각을 기준으로 기상청 API 조회에 사용할 최신 base_date와 base_time을 구합니다.
    기상청 단기예보는 02, 05, 08, 11, 14, 17, 20, 23시에 발표되며 발표 후 약 10~15분 딜레이가 있습니다.
    """
    # 15분 전을 기준으로 계산하여 API 데이터가 등록되지 않았을 리스크 감소
    check_time = now - timedelta(minutes=15)
    current_hour = check_time.hour
    
    base_times = [2, 5, 8, 11, 14, 17, 20, 23]
    
    if current_hour < 2:
        # 02시 발표 전에는 전날 23시 발표 자료 사용
        base_date = (check_time - timedelta(days=1)).strftime("%Y%m%d")
        base_time = "2300"
    else:
        applicable_time = max([t for t in base_times if t <= current_hour])
        base_date = check_time.strftime("%Y%m%d")
        base_time = f"{applicable_time:02d}00"
        
    return base_date, base_time

async def fetch_kma_forecast(nx: int, ny: int) -> dict | None:
    """
    기상청 단기예보 API를 호출하여 원본 데이터를 가져옵니다. 
    SQLite 기반 캐싱 및 Retry 2회 기능이 적용되어 있습니다.
    """
    now = get_now_seoul()
    base_date, base_time = get_kma_base_datetime(now)
    
    cache_key = f"kma:nx={nx}:ny={ny}:date={base_date}:time={base_time}"
    
    # 1. 캐시 확인
    cached = get_cached_response(cache_key)
    if cached:
        logger.info(f"기상청 캐시 히트: {cache_key}")
        try:
            return json.loads(cached["response_json"])
        except Exception:
            logger.warning("캐시 파싱 실패. API를 새로 호출합니다.")

    # 2. API 호출 파라미터 구성
    if not KMA_SERVICE_KEY:
        logger.error("KMA_SERVICE_KEY가 설정되지 않았습니다.")
        return None
        
    params = {
        "serviceKey": KMA_SERVICE_KEY,
        "pageNo": 1,
        "numOfRows": 1000, # 하루 이상의 충분한 데이터를 가져옴
        "dataType": "JSON",
        "base_date": base_date,
        "base_time": base_time,
        "nx": nx,
        "ny": ny
    }
    
    # httpx를 이용한 API 비동기 호출 (Retry 최대 2회)
    max_retries = 2
    for attempt in range(1, max_retries + 1):
        try:
            logger.info(f"기상청 API 호출 시도 {attempt}/{max_retries} (nx={nx}, ny={ny}, base_date={base_date}, base_time={base_time})")
            async with httpx.AsyncClient(timeout=10.0) as client:
                # 기상청 API는 URL 인코딩된 serviceKey 이슈가 있으므로 params 전달 방식 유의
                # httpx는 기본적으로 인코딩을 수행하므로, Decoding된 키를 전달받아 사용해야 안전함.
                response = await client.get(KMA_API_URL, params=params)
                
                if response.status_code != 200:
                    logger.error(f"기상청 API 응답 오류 (HTTP Status: {response.status_code})")
                    continue
                
                # API 호출 결과 데이터 파싱
                data = response.json()
                response_header = data.get("response", {}).get("header", {})
                result_code = response_header.get("resultCode")
                
                if result_code == "00":
                    # 성공: 캐시 저장 후 데이터 반환
                    set_cached_response(cache_key, json.dumps(data))
                    return data
                elif result_code == "03": # NO_DATA 에러 (발표 직후 아직 반영되지 않았을 가능성)
                    logger.warning(f"기상청 API NO_DATA 반환 (base_time: {base_time}). 이전 시간대 예보로 전환을 시도합니다.")
                    # 한 단계 이전 시간대로 보정하여 1회 재요청 시도
                    prev_base_date, prev_base_time = get_previous_base_datetime(base_date, base_time)
                    params["base_date"] = prev_base_date
                    params["base_time"] = prev_base_time
                    continue
                else:
                    logger.error(f"기상청 API 비정상 응답 코드: {result_code} ({response_header.get('resultMsg')})")
                    continue
                    
        except httpx.RequestError as e:
            logger.error(f"기상청 API 요청 실패 (시도 {attempt}): {e}")
            if attempt == max_retries:
                # 최종 실패 시 None 반환
                return None
        except Exception as e:
            logger.exception(f"기상청 API 처리 중 알 수 없는 오류 발생: {e}")
            return None
            
    return None

def get_previous_base_datetime(base_date: str, base_time: str) -> tuple[str, str]:
    """기상청 단기예보 발표시각 기준 이전 시간대의 base_date와 base_time을 구합니다."""
    dt_str = f"{base_date} {base_time}"
    dt = datetime.strptime(dt_str, "%Y%m%d %H%M")
    
    base_times = [2, 5, 8, 11, 14, 17, 20, 23]
    current_hour = dt.hour
    
    # 이전 발표 시각 구하기
    applicable_times = [t for t in base_times if t < current_hour]
    if not applicable_times:
        # 전날 23시
        prev_dt = dt - timedelta(days=1)
        prev_date = prev_dt.strftime("%Y%m%d")
        prev_time = "2300"
    else:
        prev_time = f"{max(applicable_times):02d}00"
        prev_date = base_date
        
    return prev_date, prev_time

def parse_weather_data(api_response: dict) -> dict | None:
    """
    기상청 API JSON 데이터를 파싱하여 화면 표시에 용이한 핵심 날씨 데이터 딕셔너리로 가공합니다.
    """
    try:
        items = api_response.get("response", {}).get("body", {}).get("items", {}).get("item", [])
        if not items:
            return None
            
        # 발표 정보
        first_item = items[0]
        base_date = first_item.get("baseDate")
        base_time = first_item.get("baseTime")
        
        # 시간대별 정렬을 위해 딕셔너리 구조화
        # fcstDate + fcstTime -> category -> fcstValue
        forecasts = {}
        for item in items:
            fcst_date = item.get("fcstDate")
            fcst_time = item.get("fcstTime")
            category = item.get("category")
            value = item.get("fcstValue")
            
            key = (fcst_date, fcst_time)
            if key not in forecasts:
                forecasts[key] = {}
            forecasts[key][category] = value
            
        # 가공된 데이터 반환
        return {
            "base_date": base_date,
            "base_time": base_time,
            "forecasts": forecasts
        }
    except Exception as e:
        logger.exception("기상청 API 데이터 파싱 실패")
        return None

def analyze_weather(parsed_data: dict, target_date_str: str) -> dict:
    """
    하루 분량의 기상 데이터를 종합 분석하여 최고/최저 기온, 시간대별 기온/강수확률 및 우산 필요성 여부를 도출합니다.
    """
    forecasts = parsed_data["forecasts"]
    
    daily_forecast = []
    temps = []
    
    # 시간대순 정렬
    sorted_keys = sorted(forecasts.keys())
    
    for date_str, time_str in sorted_keys:
        if date_str != target_date_str:
            continue
            
        fc = forecasts[(date_str, time_str)]
        
        # TMP(기온), POP(강수확률), PTY(강수형태), SKY(하늘상태)
        try:
            temp = float(fc.get("TMP", 0))
            pop = int(fc.get("POP", 0))
            pty = int(fc.get("PTY", 0))
            sky = int(fc.get("SKY", 1))
            
            temps.append(temp)
            daily_forecast.append({
                "time": time_str[:2], # HH
                "temp": temp,
                "pop": pop,
                "pty": pty,
                "sky": sky
            })
        except (ValueError, TypeError):
            continue

    # 최고/최저 기온 계산 (TMN, TMX가 원본에 없거나 파싱되지 않을 경우 시간대별 데이터에서 추출)
    # 기상청에서 당일 실시간 호출 시 TMN/TMX 데이터가 이미 누락되거나 내일 것에만 포함될 수 있으므로, 
    # 오늘 예보 중 최저/최고값으로 보완하는 방식이 안전합니다.
    tmn_val = None
    tmx_val = None
    
    # 원본 데이터에서 TMN, TMX 직접 추출 시도
    for fc in forecasts.values():
        if "TMN" in fc:
            try:
                tmn_val = float(fc["TMN"])
            except ValueError:
                pass
        if "TMX" in fc:
            try:
                tmx_val = float(fc["TMX"])
            except ValueError:
                pass
                
    if not tmn_val and temps:
        tmn_val = min(temps)
    if not tmx_val and temps:
        tmx_val = max(temps)

    # 우산 알림 조건 검증 (강수 형태가 1, 2, 4 이거나 강수확률이 60% 이상인 구간 탐지)
    rain_times = []
    for item in daily_forecast:
        # PTY: 0(없음), 1(비), 2(비/눈), 3(눈), 4(소나기)
        if item["pty"] in [1, 2, 4] or item["pop"] >= 60:
            rain_times.append(f"{item['time']}시")
            
    umbrella_needed = len(rain_times) > 0
    
    return {
        "base_time_str": f"{parsed_data['base_date']} {parsed_data['base_time']}",
        "min_temp": tmn_val,
        "max_temp": tmx_val,
        "hourly": daily_forecast,
        "umbrella_needed": umbrella_needed,
        "rain_times": rain_times
    }
