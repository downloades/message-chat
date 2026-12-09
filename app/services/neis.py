import logging
import re
import json
import httpx
from datetime import datetime, timedelta
from app.config import NEIS_API_KEY
from app.database import get_cached_response, set_cached_response
from app.utils.time import get_now_seoul, parse_iso_datetime
from app.services.timetable_provider import TimetableProvider

logger = logging.getLogger(__name__)

# NEIS API URLs
NEIS_SCHOOL_URL = "https://open.neis.go.kr/hub/schoolInfo"
NEIS_MEAL_URL = "https://open.neis.go.kr/hub/mealServiceDietInfo"
NEIS_TIMETABLE_URL = "https://open.neis.go.kr/hub/hisTimetable"
NEIS_SCHEDULE_URL = "https://open.neis.go.kr/hub/SchoolSchedule"

# 알레르기 유발 물질 사전 매핑
ALLERGY_MAP = {
    "1": "난류", "2": "우유", "3": "메밀", "4": "땅콩", "5": "대두",
    "6": "밀", "7": "고등어", "8": "게", "9": "새우", "10": "돼지고기",
    "11": "복숭아", "12": "토마토", "13": "아황산류", "14": "호두",
    "15": "닭고기", "16": "쇠고기", "17": "오징어", "18": "조개류(굴,전복,홍합)",
    "19": "잣"
}

# --- 1. NEIS 학교 정보 연동 ---

async def search_school_by_name(school_name: str) -> list[dict] | None:
    """학교명을 기반으로 NEIS Open API에서 학교 정보를 조회합니다."""
    params = {"Type": "json", "pIndex": 1, "pSize": 10, "SCHUL_NM": school_name}
    if NEIS_API_KEY:
        params["KEY"] = NEIS_API_KEY
        
    try:
        logger.info(f"NEIS 학교 검색 API 호출: {school_name}")
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(NEIS_SCHOOL_URL, params=params)
            if response.status_code != 200:
                logger.error(f"NEIS API HTTP 오류: {response.status_code}")
                return None
                
            data = response.json()
            if "RESULT" in data:
                if data["RESULT"].get("CODE") == "INFO-200":
                    return []
                return None
                
            school_info = data.get("schoolInfo", [])
            if not school_info:
                return []
                
            row = school_info[1].get("row", [])
            return [
                {
                    "school_name": item.get("SCHUL_NM"),
                    "office_code": item.get("ATPT_OFCDC_SC_CODE"),
                    "school_code": item.get("SD_SCHUL_CODE"),
                    "location_name": item.get("LCTN_SC_NM")
                }
                for item in row
            ]
    except Exception as e:
        logger.exception("NEIS 학교 검색 중 예외 발생")
        return None

async def fetch_school_by_code(office_code: str, school_code: str) -> dict | None:
    """교육청 코드와 학교 코드를 활용하여 단일 학교의 세부 정보를 조회합니다."""
    params = {
        "Type": "json",
        "pIndex": 1,
        "pSize": 1,
        "ATPT_OFCDC_SC_CODE": office_code,
        "SD_SCHUL_CODE": school_code
    }
    if NEIS_API_KEY:
        params["KEY"] = NEIS_API_KEY
        
    try:
        logger.info(f"NEIS 학교 코드 조회 API 호출: office={office_code}, school={school_code}")
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(NEIS_SCHOOL_URL, params=params)
            if response.status_code != 200:
                return None
                
            data = response.json()
            school_info = data.get("schoolInfo", [])
            if not school_info:
                return None
                
            row = school_info[1].get("row", [])
            if row:
                return {
                    "school_name": row[0].get("SCHUL_NM"),
                    "office_code": row[0].get("ATPT_OFCDC_SC_CODE"),
                    "school_code": row[0].get("SD_SCHUL_CODE"),
                    "location_name": row[0].get("LCTN_SC_NM")
                }
            return None
    except Exception as e:
        logger.exception("NEIS 학교 코드 조회 중 예외 발생")
        return None

# --- 2. NEIS 시간표 프로바이더 구현 ---

class NEISTimetableProvider(TimetableProvider):
    """나이스 고등학교 시간표 API 연동 구현체."""
    
    async def get_timetable(self, office_code: str, school_code: str, grade: int, class_no: int, date_str: str) -> list[str] | None:
        cache_key = f"timetable:{school_code}:{grade}:{class_no}:{date_str}"
        
        # 캐시 확인 (1일 유효)
        cached = get_cached_response(cache_key)
        if cached:
            updated_at = parse_iso_datetime(cached["updated_at"])
            if (get_now_seoul() - updated_at).total_seconds() < 86400:
                logger.info(f"시간표 캐시 히트: {cache_key}")
                return json.loads(cached["response_json"])

        params = {
            "Type": "json",
            "pIndex": 1,
            "pSize": 50,
            "ATPT_OFCDC_SC_CODE": office_code,
            "SD_SCHUL_CODE": school_code,
            "ALL_TI_YMD": date_str,
            "GRADE": grade,
            "CLASS_NM": class_no
        }
        if NEIS_API_KEY:
            params["KEY"] = NEIS_API_KEY

        max_retries = 2
        for attempt in range(1, max_retries + 1):
            try:
                logger.info(f"NEIS 시간표 API 호출 시도 {attempt}/{max_retries} ({date_str})")
                async with httpx.AsyncClient(timeout=10.0) as client:
                    response = await client.get(NEIS_TIMETABLE_URL, params=params)
                    if response.status_code != 200:
                        continue
                        
                    data = response.json()
                    if "RESULT" in data:
                        code = data["RESULT"].get("CODE")
                        if code == "INFO-200": # 수업 없음
                            set_cached_response(cache_key, json.dumps([]))
                            return []
                        continue
                        
                    timetable_info = data.get("hisTimetable", [])
                    if not timetable_info:
                        return []
                        
                    row = timetable_info[1].get("row", [])
                    # 교시별(PERIO)로 과목(ITRT_CNTNT) 정렬
                    sorted_row = sorted(row, key=lambda x: int(x.get("PERIO", 0)))
                    
                    # 1교시부터 순서대로 과목명 채우기
                    periods = ["" for _ in range(7)] # 기본 7교시
                    for item in sorted_row:
                        try:
                            perio_idx = int(item.get("PERIO", 1)) - 1
                            if 0 <= perio_idx < len(periods):
                                periods[perio_idx] = item.get("ITRT_CNTNT", "").strip()
                        except ValueError:
                            continue
                            
                    # 캐시 저장 후 리턴
                    set_cached_response(cache_key, json.dumps(periods))
                    return periods
            except Exception as e:
                logger.error(f"NEIS 시간표 API 호출 도중 오류 (시도 {attempt}): {e}")
                
        return None

# --- 3. NEIS 급식 정보 연동 ---

async def fetch_meal_data(office_code: str, school_code: str, date_str: str) -> dict | None:
    """나이스 API에서 특정 일자의 급식을 조회하고 알레르기 번호 매핑 및 식단을 전처리합니다."""
    cache_key = f"meal:{school_code}:{date_str}"
    
    # 캐시 확인 (1일 유효)
    cached = get_cached_response(cache_key)
    if cached:
        updated_at = parse_iso_datetime(cached["updated_at"])
        if (get_now_seoul() - updated_at).total_seconds() < 86400:
            logger.info(f"급식 캐시 히트: {cache_key}")
            return json.loads(cached["response_json"])
            
    params = {
        "Type": "json",
        "pIndex": 1,
        "pSize": 5,
        "ATPT_OFCDC_SC_CODE": office_code,
        "SD_SCHUL_CODE": school_code,
        "MLSV_YMD": date_str
    }
    if NEIS_API_KEY:
        params["KEY"] = NEIS_API_KEY
        
    max_retries = 2
    for attempt in range(1, max_retries + 1):
        try:
            logger.info(f"NEIS 급식 API 호출 시도 {attempt}/{max_retries} ({date_str})")
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(NEIS_MEAL_URL, params=params)
                if response.status_code != 200:
                    continue
                    
                data = response.json()
                if "RESULT" in data:
                    code = data["RESULT"].get("CODE")
                    if code == "INFO-200": # 급식 정보 없음
                        empty_meal = {"dishes": [], "calories": "N/A", "allergies": []}
                        set_cached_response(cache_key, json.dumps(empty_meal))
                        return empty_meal
                    continue
                    
                meal_service = data.get("mealServiceDietInfo", [])
                if not meal_service:
                    continue
                    
                row = meal_service[1].get("row", [])
                if not row:
                    continue
                    
                meal_item = row[0]
                dish_raw = meal_item.get("DDISH_NM", "")
                calories = meal_item.get("CAL_INFO", "N/A")
                
                # 식단명 파싱 및 알레르기 분석
                # <br/> 태그로 나눈 뒤 각 요리에 들어간 알레르기 번호 수집
                dishes_clean = []
                allergy_ingredients = []
                
                dish_lines = [line.strip() for line in dish_raw.split("<br/>") if line.strip()]
                for line in dish_lines:
                    # 요리명에서 알레르기 번호 (1.2.3) 형태 추출
                    allergy_nums = re.findall(r'\d+', line)
                    # 요리명에서 알레르기 괄호 제거
                    clean_name = re.sub(r'\([0-9\.]+\)', '', line).strip()
                    dishes_clean.append(clean_name)
                    
                    if allergy_nums:
                        # 한글 알레르기명 매핑
                        names = [ALLERGY_MAP[num] for num in allergy_nums if num in ALLERGY_MAP]
                        if names:
                            allergy_ingredients.append(f"{clean_name}: {', '.join(names)}")
                            
                meal_result = {
                    "dishes": dishes_clean,
                    "calories": calories,
                    "allergies": allergy_ingredients
                }
                
                set_cached_response(cache_key, json.dumps(meal_result))
                return meal_result
                
        except Exception as e:
            logger.error(f"NEIS 급식 API 호출 도중 오류 (시도 {attempt}): {e}")
            
    return None

# --- 4. NEIS 학사일정 및 D-DAY 분석 ---

async def fetch_schedule_and_dday(office_code: str, school_code: str) -> list[dict] | None:
    """
    나이스 API로부터 올해의 학사일정을 조회하여 D-DAY 정보를 분석합니다.
    학사일정은 연단위로 자주 변경되지 않으므로 12시간 동안 캐싱합니다.
    """
    now = get_now_seoul()
    current_year = now.year
    
    cache_key = f"schedule:{school_code}:{current_year}"
    cached = get_cached_response(cache_key)
    if cached:
        updated_at = parse_iso_datetime(cached["updated_at"])
        if (now - updated_at).total_seconds() < 43200: # 12시간
            logger.info(f"학사일정 캐시 히트: {cache_key}")
            return json.loads(cached["response_json"])
            
    # 올해 1월 1일부터 내년 2월 28일까지 넉넉히 조회하여 학년도 말 보장
    from_date = f"{current_year}0101"
    to_date = f"{current_year + 1}0228"
    
    params = {
        "Type": "json",
        "pIndex": 1,
        "pSize": 500,
        "ATPT_OFCDC_SC_CODE": office_code,
        "SD_SCHUL_CODE": school_code,
        "AA_FROM_YMD": from_date,
        "AA_TO_YMD": to_date
    }
    if NEIS_API_KEY:
        params["KEY"] = NEIS_API_KEY
        
    try:
        logger.info(f"NEIS 학사일정 API 호출: {from_date} ~ {to_date}")
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(NEIS_SCHEDULE_URL, params=params)
            if response.status_code != 200:
                logger.error(f"학사일정 API HTTP 오류: {response.status_code}")
                return None
                
            data = response.json()
            if "RESULT" in data:
                return []
                
            schedule_info = data.get("SchoolSchedule", [])
            if not schedule_info:
                return []
                
            row = schedule_info[1].get("row", [])
            
            # 중요 일정 키워드 필터링 및 정규화
            # 시험(중간고사, 기말고사, 지필평가), 방학, 개학, 종업식, 졸업식, 재량휴업일 등
            important_events = []
            
            # 다중 일정을 기간별로 병합하기 위한 임시 저장소
            # { (event_name): [dates] }
            event_dates = {}
            
            for item in row:
                event_name = item.get("EVENT_NM", "").strip()
                date_str = item.get("AA_YMD", "")
                
                if not event_name or not date_str:
                    continue
                    
                # 중요 키워드 분류
                category = None
                if any(k in event_name for k in ["중간고사", "1차지필", "1차 지필"]):
                    category = "중간고사"
                elif any(k in event_name for k in ["기말고사", "2차지필", "2차 지필"]):
                    category = "기말고사"
                elif "지필평가" in event_name or "평가" in event_name or "시험" in event_name:
                    category = "시험"
                elif "방학" in event_name:
                    category = "방학"
                elif "개학" in event_name:
                    category = "개학"
                elif "종업" in event_name:
                    category = "종업식"
                elif "졸업" in event_name:
                    category = "졸업식"
                elif any(k in event_name for k in ["재량휴업", "재량 휴업", "개교기념"]):
                    category = "재량휴업일"
                    
                if category:
                    key = (category, event_name)
                    if key not in event_dates:
                        event_dates[key] = []
                    event_dates[key].append(date_str)
            
            # 날짜를 기간(시작일, 종료일)으로 변환 (5일 이내로 연속된 일정만 한 그룹으로 묶고, 벌어져 있으면 개별 이벤트로 분리)
            today_date = now.date()
            for (category, event_name), dates in event_dates.items():
                sorted_dates = sorted(dates)
                
                # 날짜 리스트를 차이가 5일 이하인 세그먼트들로 분리
                segments = []
                current_segment = [sorted_dates[0]]
                
                for d_str in sorted_dates[1:]:
                    prev_dt = datetime.strptime(current_segment[-1], "%Y%m%d")
                    curr_dt = datetime.strptime(d_str, "%Y%m%d")
                    if (curr_dt - prev_dt).days <= 5:
                        current_segment.append(d_str)
                    else:
                        segments.append(current_segment)
                        current_segment = [d_str]
                segments.append(current_segment)
                
                for seg in segments:
                    start_date_str = seg[0]
                    end_date_str = seg[-1]
                    
                    start_dt = datetime.strptime(start_date_str, "%Y%m%d").date()
                    end_dt = datetime.strptime(end_date_str, "%Y%m%d").date()
                    
                    # 이미 완전히 종료된 일정은 제외
                    if end_dt < today_date:
                        continue
                        
                    # D-DAY 계산 및 시험 일차 계산
                    d_day_str = ""
                    is_ongoing = False
                    
                    if start_dt <= today_date <= end_dt:
                        # 현재 진행 중 (특히 시험인 경우 중요)
                        is_ongoing = True
                        ongoing_day = (today_date - start_dt).days + 1
                        d_day_str = f"진행 중 ({ongoing_day}일차)"
                    else:
                        # 예정된 일정
                        days_diff = (start_dt - today_date).days
                        d_day_str = f"D-{days_diff}"
                        
                    important_events.append({
                        "title": event_name,
                        "category": category,
                        "start_date": start_dt.isoformat(),
                        "end_date": end_dt.isoformat(),
                        "d_day_str": d_day_str,
                        "is_ongoing": is_ongoing,
                        "days_left": (start_dt - today_date).days if not is_ongoing else -1
                    })
            
            # 동일 시작일(start_date)을 가진 중복 일정 제거 (글자수가 긴 것을 대표로 선별)
            unique_events = []
            seen_dates = set()
            # 시작일 기준 오름차순, 글자수 기준 내림차순 정렬하여 순회
            for ev in sorted(important_events, key=lambda x: (x["start_date"], -len(x["title"]))):
                date_key = ev["start_date"]
                if date_key in seen_dates:
                    continue
                seen_dates.add(date_key)
                unique_events.append(ev)
                
            # 남은 날짜 오름차순 정렬
            important_events = sorted(unique_events, key=lambda x: (x["days_left"] < 0, x["days_left"]))
            
            set_cached_response(cache_key, json.dumps(important_events))
            return important_events
            
    except Exception as e:
        logger.exception("NEIS 학사일정 분석 실패")
        return None

# --- 5. 휴일 판정 및 다음 등교일 계산 ---

async def check_school_holiday(office_code: str, school_code: str, date_obj: datetime) -> dict:
    """
    특정 날짜가 학교 수업이 없는 날인지 판별합니다.
    주말이거나, 학사일정 상 수업설정이 N이거나, 휴업 이벤트가 있는 날인지 대조합니다.
    수수료/호출 낭비를 피하기 위해 학사일정을 가져와서 파싱합니다.
    """
    date_str = date_obj.strftime("%Y%m%d")
    weekday = date_obj.weekday() # 5: 토, 6: 일
    
    # 1. 주말인 경우 기본 휴일 처리
    if weekday in [5, 6]:
        next_school_day = await _find_next_school_day(office_code, school_code, date_obj)
        return {
            "is_holiday": True,
            "reason": "주말",
            "next_school_day": next_school_day.strftime("%Y-%m-%d")
        }
        
    # 2. 학사일정 불러와서 해당 일자 대조
    params = {
        "Type": "json",
        "pIndex": 1,
        "pSize": 10,
        "ATPT_OFCDC_SC_CODE": office_code,
        "SD_SCHUL_CODE": school_code,
        "AA_FROM_YMD": date_str,
        "AA_TO_YMD": date_str
    }
    if NEIS_API_KEY:
        params["KEY"] = NEIS_API_KEY
        
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(NEIS_SCHEDULE_URL, params=params)
            if response.status_code == 200:
                data = response.json()
                if "SchoolSchedule" in data:
                    row = data["SchoolSchedule"][1].get("row", [])
                    if row:
                        item = row[0]
                        # 수업설정여부(SBJ_ESTB_YN)가 'N' 이거나 휴업일인 경우
                        # 또는 공휴일/휴업 성격의 이벤트인 경우
                        event_name = item.get("EVENT_NM", "").strip()
                        is_sub_estab = item.get("SBJ_ESTB_YN", "Y")
                        
                        if is_sub_estab == "N" or any(k in event_name for k in ["휴업", "공휴일", "기념일", "추석", "설날", "방학"]):
                            next_school_day = await _find_next_school_day(office_code, school_code, date_obj)
                            return {
                                "is_holiday": True,
                                "reason": event_name or "재량휴업일",
                                "next_school_day": next_school_day.strftime("%Y-%m-%d")
                            }
    except Exception as e:
        logger.error(f"휴일 여부 체크 중 API 실패: {e}")
        
    return {"is_holiday": False, "reason": "", "next_school_day": ""}

async def _find_next_school_day(office_code: str, school_code: str, start_date: datetime) -> datetime:
    """start_date 다음날부터 탐색하며 주말이 아니고 학사일정 상 수업이 개설되는 첫 번째 등교일을 반환합니다."""
    current = start_date + timedelta(days=1)
    
    # 무한 루프 방지용 (최대 120일 탐색 - 방학 고려)
    for _ in range(120):
        # 주말 검증
        if current.weekday() in [5, 6]:
            current += timedelta(days=1)
            continue
            
        # 해당 일자가 학사일정 상 수업설정이 N인지 검증
        date_str = current.strftime("%Y%m%d")
        params = {
            "Type": "json",
            "pIndex": 1,
            "pSize": 5,
            "ATPT_OFCDC_SC_CODE": office_code,
            "SD_SCHUL_CODE": school_code,
            "AA_FROM_YMD": date_str,
            "AA_TO_YMD": date_str
        }
        if NEIS_API_KEY:
            params["KEY"] = NEIS_API_KEY
            
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(NEIS_SCHEDULE_URL, params=params)
                if response.status_code == 200:
                    data = response.json()
                    if "SchoolSchedule" in data:
                        row = data["SchoolSchedule"][1].get("row", [])
                        if row:
                            item = row[0]
                            event_name = item.get("EVENT_NM", "").strip()
                            is_sub_estab = item.get("SBJ_ESTB_YN", "Y")
                            # 휴업일이거나 수업 미개설일이면 스킵
                            if is_sub_estab == "N" or any(k in event_name for k in ["휴업", "방학", "기념일"]):
                                current += timedelta(days=1)
                                continue
        except Exception:
            # 외부 통신 실패 시 주말만 아니면 일단 등교일로 보수적 가정
            pass
            
        return current
        
    return start_date + timedelta(days=1)
