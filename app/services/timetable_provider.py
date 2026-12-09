from abc import ABC, abstractmethod

class TimetableProvider(ABC):
    """
    학교 시간표 데이터를 제공하는 추상 인터페이스입니다.
    향후 다른 사설 시간표 API(예: 컴시간 등) 연동을 지원하기 위해 프로바이더 구조로 추상화합니다.
    """
    
    @abstractmethod
    async def get_timetable(self, office_code: str, school_code: str, grade: int, class_no: int, date_str: str) -> list[str] | None:
        """
        특정 학교, 학년, 반, 일자의 시간표 데이터를 가져와 교시 순서대로 과목명 리스트를 반환합니다.
        데이터가 없거나 휴일인 경우 빈 리스트 [] 를, 오류 발생 시 None을 반환합니다.
        """
        pass

import os
import json
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

def load_local_timetable(date_obj: datetime) -> list[str] | None:
    """
    로컬 backup 설정 파일(data/my_timetable.json)로부터 요일별 시간표를 조회합니다.
    주말(토/일)인 경우 빈 리스트 []를 반환합니다.
    """
    weekday_idx = date_obj.weekday()
    # 5: 토, 6: 일
    if weekday_idx in [5, 6]:
        return []
        
    weekdays_ko = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]
    day_name = weekdays_ko[weekday_idx]
    
    # 로컬 경로 설정 (프로젝트 루트 data/my_timetable.json)
    local_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "data", "my_timetable.json")
    
    if not os.path.exists(local_path):
        logger.warning(f"로컬 수동 시간표 설정 파일이 존재하지 않습니다: {local_path}")
        return None
        
    try:
        with open(local_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data.get(day_name)
    except Exception as e:
        logger.error(f"로컬 시간표 파일을 읽는 도중 오류 발생: {e}")
        return None
