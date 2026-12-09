import logging
import asyncio
from datetime import datetime, timedelta
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from telegram.ext import Application
from app.database import get_user_settings, get_user_preferences, get_connection, get_bus_favorites
from app.utils.time import get_now_seoul

# API 연동 서비스
from app.services.kma import fetch_kma_forecast, parse_weather_data, analyze_weather
from app.services.airkorea import fetch_air_quality
from app.services.neis import fetch_meal_data, NEISTimetableProvider, fetch_schedule_and_dday, check_school_holiday
from app.services.bus import fetch_favorite_bus_arrivals

# 포맷터 및 이스케이프
from app.utils.formatter import format_weather_message, format_air_message, format_bus_message, escape_html

logger = logging.getLogger(__name__)

# 전역 스케줄러 인스턴스 및 텔레그램 Application 임시 보관
scheduler = BackgroundScheduler(timezone="Asia/Seoul")
_telegram_app: Application = None
_main_loop: asyncio.AbstractEventLoop | None = None


def set_main_loop(loop: asyncio.AbstractEventLoop):
    """봇 메인 asyncio 이벤트 루프를 등록하여 백그라운드 추적 태스크가 유지되도록 합니다."""
    global _main_loop
    _main_loop = loop

def init_scheduler(app: Application):
    """봇 시작 시 스케줄러를 초기화하고 DB에서 활성화된 브리핑 설정을 로드하여 스케줄을 자동 복구합니다."""
    global _telegram_app
    _telegram_app = app
    
    # 스케줄러 구동
    if not scheduler.running:
        scheduler.start()
        logger.info("Background 스케줄러 작동 시작.")
        
    # DB에서 활성화된 알림 로드
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT telegram_user_id, morning_enabled, morning_time, evening_enabled, evening_time FROM settings")
    rows = cursor.fetchall()
    conn.close()
    
    for row in rows:
        user_id = row["telegram_user_id"]
        # 아침 알림 등록
        if row["morning_enabled"] == 1 and row["morning_time"]:
            add_briefing_job(user_id, row["morning_time"], is_morning=True)
        # 저녁 알림 등록
        if row["evening_enabled"] == 1 and row["evening_time"]:
            add_briefing_job(user_id, row["evening_time"], is_morning=False)
            
    logger.info(f"스케줄러 작업 복구 완료. 등록된 작업 수: {len(scheduler.get_jobs())}")

def add_briefing_job(user_id: int, time_str: str, is_morning: bool):
    """특정 사용자의 브리핑 작업을 APScheduler에 등록합니다. (동일 작업 존재 시 덮어씀)"""
    try:
        hour, minute = map(int, time_str.split(":"))
    except ValueError:
        logger.error(f"시간 포맷이 잘못되었습니다. (user: {user_id}, time: {time_str})")
        return
        
    job_id = f"morning_{user_id}" if is_morning else f"evening_{user_id}"
    
    # 기존 작업이 있으면 제거
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)
        
    # Cron 트리거 생성 (매일 지정된 시각 실행)
    trigger = CronTrigger(hour=hour, minute=minute, timezone="Asia/Seoul")
    
    # 스케줄러에 작업 추가 (비동기 코루틴을 백그라운드 스레드에서 안전하게 돌리기 위해 헬퍼 사용)
    scheduler.add_job(
        _trigger_briefing_sync,
        trigger,
        args=[user_id, is_morning],
        id=job_id,
        replace_existing=True
    )
    logger.info(f"알림 작업 등록 완료: {job_id} ({time_str})")

def remove_briefing_job(user_id: int, is_morning: bool):
    """사용자의 알림 작업을 스케줄러에서 삭제합니다."""
    job_id = f"morning_{user_id}" if is_morning else f"evening_{user_id}"
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)
        logger.info(f"알림 작업 제거 완료: {job_id}")

def sync_user_jobs(user_id: int):
    """사용자의 DB 설정을 다시 읽어와 알림 스케줄러를 최신 상태로 동기화합니다."""
    settings = get_user_settings(user_id)
    if not settings:
        remove_briefing_job(user_id, is_morning=True)
        remove_briefing_job(user_id, is_morning=False)
        return
        
    # 아침 알림
    if settings.get("morning_enabled") == 1 and settings.get("morning_time"):
        add_briefing_job(user_id, settings["morning_time"], is_morning=True)
    else:
        remove_briefing_job(user_id, is_morning=True)
        
    # 저녁 알림
    if settings.get("evening_enabled") == 1 and settings.get("evening_time"):
        add_briefing_job(user_id, settings["evening_time"], is_morning=False)
    else:
        remove_briefing_job(user_id, is_morning=False)

def _trigger_briefing_sync(user_id: int, is_morning: bool):
    """APScheduler 백그라운드 스레드에서 비동기 코루틴을 동기적으로 감싸 구동하는 진입점입니다."""
    if _telegram_app is None:
        logger.error("텔레그램 Application이 초기화되지 않아 브리핑을 전송할 수 없습니다.")
        return

    # 봇 메인 이벤트 루프가 등록되어 있으면 그쪽에서 실행 (장기 백그라운드 추적 태스크 유지용)
    if _main_loop is not None and _main_loop.is_running():
        asyncio.run_coroutine_threadsafe(send_briefing(user_id, is_morning), _main_loop)
        return

    # 폴백: 비동기 루프를 얻어 코루틴 실행
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
    if loop.is_running():
        asyncio.run_coroutine_threadsafe(send_briefing(user_id, is_morning), loop)
    else:
        loop.run_until_complete(send_briefing(user_id, is_morning))

# --- 6. 브리핑 발송 코어 비동기 로직 ---

async def send_briefing(user_id: int, is_morning: bool):
    """
    지정된 날짜와 사용자의 설정에 따라 5개의 주요 정보를 
    독립된 개별 메시지로 순차 발송합니다.
    """
    logger.info(f"브리핑 발송 개시 (User: {user_id}, 아침={is_morning})")
    
    settings = get_user_settings(user_id)
    pref = get_user_preferences(user_id)
    
    if not settings:
        logger.warning(f"사용자 {user_id}의 설정을 찾을 수 없어 브리핑을 중단합니다.")
        return
        
    # 대상 일자 정의: 아침 브리핑 = 오늘 날짜 / 저녁 브리핑 = 내일 날짜
    now = get_now_seoul()
    target_dt = now if is_morning else now + timedelta(days=1)
    target_date_str = target_dt.strftime("%Y%m%d")
    
    # 텔레그램 메신저 인스턴스
    bot = _telegram_app.bot
    
    # 1. 휴일 여부 확인 (학교 관련 급식, 시간표 조회를 제한하기 위함)
    office_code = settings.get("office_code")
    school_code = settings.get("school_code")
    
    is_holiday = False
    holiday_reason = ""
    next_school_day = ""
    
    if office_code and school_code:
        holiday_info = await check_school_holiday(office_code, school_code, target_dt)
        is_holiday = holiday_info.get("is_holiday", False)
        holiday_reason = holiday_info.get("reason", "")
        next_school_day = holiday_info.get("next_school_day", "")

    # 브리핑 간 짧은 지연시간 함수
    async def safe_delay():
        await asyncio.sleep(0.8)

    # --- 1) 날씨 발송 ---
    if pref.get("weather") == 1:
        try:
            nx = settings.get("weather_nx")
            ny = settings.get("weather_ny")
            loc_name = settings.get("air_station") or "내 주소"
            if nx is not None and ny is not None:
                api_response = await fetch_kma_forecast(nx, ny)
                if api_response:
                    parsed = parse_weather_data(api_response)
                    if parsed:
                        analysis = analyze_weather(parsed, target_date_str)
                        # 아침/내일 날씨에 맞게 헤더 변형
                        msg = format_weather_message(loc_name, analysis, now)
                        if not is_morning:
                            msg = msg.replace("🌤 <b>오늘 날씨</b>", "🌙 <b>내일 날씨 예보</b>")
                        await bot.send_message(chat_id=user_id, text=msg, parse_mode="HTML")
                    else:
                        raise ValueError("날씨 데이터 파싱 실패")
                else:
                    raise ValueError("날씨 API 실패")
        except Exception as e:
            logger.error(f"브리핑 날씨 전송 실패: {e}")
            # 에러 메시지도 독립 발송
            await bot.send_message(
                chat_id=user_id,
                text=f"{'🌤 오늘' if is_morning else '🌙 내일'} 날씨\n\n⚠️ 기상청 정보를 가져오지 못했습니다.\n🔄 조회: {now.strftime('%H:%M')}",
                parse_mode="HTML"
            )
        await safe_delay()

    # --- 2) 대기질 발송 ---
    if pref.get("air_quality") == 1:
        try:
            station_name = settings.get("air_station")
            if station_name:
                air_data = await fetch_air_quality(station_name)
                if air_data:
                    msg = format_air_message(station_name, air_data, now)
                    if not is_morning:
                        msg = msg.replace("🌫 <b>현재 대기질</b>", "🌫 <b>내일 대기질 예보</b> (최근 측정 기준)")
                    await bot.send_message(chat_id=user_id, text=msg, parse_mode="HTML")
                else:
                    raise ValueError("대기질 API 실패")
        except Exception as e:
            logger.error(f"브리핑 대기질 전송 실패: {e}")
            await bot.send_message(
                chat_id=user_id,
                text=f"🌫 대기질\n\n⚠️ 대기질 정보를 가져오지 못했습니다.\n🔄 조회: {now.strftime('%H:%M')}",
                parse_mode="HTML"
            )
        await safe_delay()

    # --- 3) 시간표 발송 ---
    if pref.get("timetable") == 1:
        try:
            grade = settings.get("grade")
            class_no = settings.get("class_no")
            school_name = settings.get("school_name", "학교")
            
            if office_code and school_code and grade and class_no:
                if is_holiday:
                    # 휴일 처리
                    # 날짜 요일 한글화
                    target_day_ko = target_dt.strftime('%m월 %d일 %A').replace('Monday', '월요일').replace('Tuesday', '화요일').replace('Wednesday', '수요일').replace('Thursday', '목요일').replace('Friday', '금요일').replace('Saturday', '토요일').replace('Sunday', '일요일')
                    msg = (
                        f"📚 <b>{'오늘' if is_morning else '내일'} 시간표</b>\n"
                        f"{target_day_ko}\n"
                        f"{escape_html(school_name)} {grade}학년 {class_no}반\n\n"
                        f"🎉 오늘은 수업이 없는 날입니다.\n"
                        f"사유: <b>{escape_html(holiday_reason)}</b>\n\n"
                        f"다음 등교일: {next_school_day}"
                    )
                    await bot.send_message(chat_id=user_id, text=msg, parse_mode="HTML")
                else:
                    provider = NEISTimetableProvider()
                    timetable = None
                    try:
                        timetable = await provider.get_timetable(office_code, school_code, grade, class_no, target_date_str)
                    except Exception as e:
                        logger.error(f"브리핑 중 나이스 시간표 조회 실패: {e}")
                        
                    is_empty = True
                    if timetable:
                        for subject in timetable:
                            if subject and subject.strip():
                                is_empty = False
                                break
                                
                    used_local = False
                    if is_empty:
                        if target_dt.weekday() not in [5, 6]:
                            from app.services.timetable_provider import load_local_timetable
                            local_data = load_local_timetable(target_dt)
                            if local_data:
                                timetable = local_data
                                is_empty = False
                                used_local = True
                                
                    target_day_ko = target_dt.strftime('%m월 %d일 %A').replace('Monday', '월요일').replace('Tuesday', '화요일').replace('Wednesday', '수요일').replace('Thursday', '목요일').replace('Friday', '금요일').replace('Saturday', '토요일').replace('Sunday', '일요일')
                    
                    if is_empty:
                        if target_dt.weekday() in [5, 6]:
                            timetable_content = "🎉 <b>오늘은 수업이 없는 날(주말)입니다.</b>"
                        else:
                            timetable_content = "ℹ️ <b>해당 날짜에 등록된 시간표가 없습니다.</b>\n(방학 또는 단축/임시 휴업일 등)"
                    else:
                        rows = []
                        for i, subject in enumerate(timetable):
                            subj_display = escape_html(subject) if subject else "-"
                            rows.append(f"<b>{i+1}교시</b>  {subj_display}")
                        timetable_content = "\n".join(rows)
                        if used_local:
                            timetable_content += "\n\n⚠️ <b>나이스 조회 불가로 내부 설정 데이터로 조회하였습니다.</b>"
                            
                    msg = (
                        f"📚 <b>{'오늘' if is_morning else '내일'} 시간표</b>\n"
                        f"{target_day_ko}\n"
                        f"{escape_html(school_name)} {grade}학년 {class_no}반\n\n"
                        f"{timetable_content}\n\n"
                        f"🔄 조회: {now.strftime('%Y-%m-%d %H:%M')}"
                    )
                    await bot.send_message(chat_id=user_id, text=msg, parse_mode="HTML")
        except Exception as e:
            logger.error(f"브리핑 시간표 전송 실패: {e}")
            await bot.send_message(
                chat_id=user_id,
                text=f"📚 시간표\n\n⚠️ 시간표 정보를 가져오지 못했습니다.\n🔄 조회: {now.strftime('%H:%M')}",
                parse_mode="HTML"
            )
        await safe_delay()

    # --- 4) 급식 발송 ---
    if pref.get("meal") == 1:
        try:
            if office_code and school_code:
                if is_holiday:
                    # 휴업일 급식 처리
                    target_day_ko = target_dt.strftime('%m월 %d일 %A').replace('Monday', '월요일').replace('Tuesday', '화요일').replace('Wednesday', '수요일').replace('Thursday', '목요일').replace('Friday', '금요일').replace('Saturday', '토요일').replace('Sunday', '일요일')
                    msg = (
                        f"🍚 <b>{'오늘' if is_morning else '내일'} 급식</b>\n"
                        f"{target_day_ko}\n\n"
                        f"🎉 등록된 급식이 없습니다. (수업 없는 날)"
                    )
                    await bot.send_message(chat_id=user_id, text=msg, parse_mode="HTML")
                else:
                    meal_data = await fetch_meal_data(office_code, school_code, target_date_str)
                    if meal_data:
                        dishes = meal_data.get("dishes", [])
                        cal = meal_data.get("calories", "N/A")
                        target_day_ko = target_dt.strftime('%m월 %d일 %A').replace('Monday', '월요일').replace('Tuesday', '화요일').replace('Wednesday', '수요일').replace('Thursday', '목요일').replace('Friday', '금요일').replace('Saturday', '토요일').replace('Sunday', '일요일')
                        
                        if not dishes:
                            msg = (
                                f"🍚 <b>{'오늘' if is_morning else '내일'} 급식</b>\n"
                                f"{target_day_ko}\n\n"
                                f"오늘 등록된 급식이 없습니다."
                            )
                            await bot.send_message(chat_id=user_id, text=msg, parse_mode="HTML")
                        else:
                            dish_list = "\n".join([f"• {escape_html(d)}" for d in dishes])
                            msg = (
                                f"🍚 <b>{'오늘' if is_morning else '내일'} 급식</b>\n"
                                f"{target_day_ko}\n\n"
                                f"{dish_list}\n\n"
                                f"🔥 <b>{cal}</b>\n\n"
                                f"🔄 조회: {now.strftime('%Y-%m-%d %H:%M')}"
                            )
                            # 인라인 버튼으로 알레르기 안내 배치
                            # callback_data: meal_all:{date} 형태로 수신 처리
                            from telegram import InlineKeyboardMarkup, InlineKeyboardButton
                            markup = InlineKeyboardMarkup([[InlineKeyboardButton("⚠️ 알레르기 정보", callback_data=f"meal_all:{target_date_str}")]])
                            await bot.send_message(chat_id=user_id, text=msg, reply_markup=markup, parse_mode="HTML")
                    else:
                        raise ValueError("급식 데이터 실패")
        except Exception as e:
            logger.error(f"브리핑 급식 전송 실패: {e}")
            await bot.send_message(
                chat_id=user_id,
                text=f"🍚 급식\n\n⚠️ 급식 정보를 가져오지 못했습니다.\n🔄 조회: {now.strftime('%H:%M')}",
                parse_mode="HTML"
            )
        await safe_delay()

    # --- 5) D-DAY 발송 ---
    if pref.get("dday") == 1:
        try:
            if office_code and school_code:
                events = await fetch_schedule_and_dday(office_code, school_code)
                # 수동 D-DAY도 불러오기
                from app.database import get_connection
                conn = get_connection()
                cursor = conn.cursor()
                cursor.execute("SELECT title, date, category FROM manual_dday WHERE telegram_user_id = ?", (user_id,))
                manual_rows = cursor.fetchall()
                conn.close()
                
                # 수동 D-DAY 파싱 추가
                combined_events = []
                # 1) NEIS 학사일정
                if events:
                    for ev in events:
                        combined_events.append({
                            "title": ev["title"],
                            "d_day_str": ev["d_day_str"],
                            "date_range": f"{ev['start_date']} ~ {ev['end_date']}" if ev['start_date'] != ev['end_date'] else ev['start_date'],
                            "days_left": ev["days_left"]
                        })
                
                # 2) 수동 D-DAY 연산
                today_date = now.date()
                for row in manual_rows:
                    try:
                        m_dt = datetime.strptime(row["date"], "%Y-%m-%d").date()
                        if m_dt >= today_date:
                            days_diff = (m_dt - today_date).days
                            d_day_str = f"D-{days_diff}" if days_diff > 0 else "D-DAY"
                            combined_events.append({
                                "title": row["title"],
                                "d_day_str": d_day_str,
                                "date_range": row["date"],
                                "days_left": days_diff
                            })
                    except Exception:
                        continue
                        
                # 남은 일자 오름차순으로 정렬
                combined_events = sorted(combined_events, key=lambda x: (x["days_left"] < 0, x["days_left"]))
                
                # 상위 5개 일정만 선별하여 컴팩트하게 노출
                display_events = combined_events[:5]
                
                if not display_events:
                    msg = (
                        f"📅 <b>학교 D-DAY</b>\n\n"
                        f"예정된 주요 학사일정이 없습니다."
                    )
                    await bot.send_message(chat_id=user_id, text=msg, parse_mode="HTML")
                else:
                    rows = []
                    for ev in display_events:
                        title_style = f"<b>{escape_html(ev['title'])}</b>"
                        dday_style = f"<code>{ev['d_day_str']}</code>"
                        date_style = f"({ev['date_range']})"
                        rows.append(f"📌 {title_style} - {dday_style}\n   {date_style}")
                        
                    events_content = "\n\n".join(rows)
                    msg = (
                        f"📅 <b>학교 D-DAY</b>\n\n"
                        f"{events_content}\n\n"
                        f"🔄 조회: {now.strftime('%Y-%m-%d %H:%M')}"
                    )
                    await bot.send_message(chat_id=user_id, text=msg, parse_mode="HTML")
        except Exception as e:
            logger.error(f"브리핑 D-DAY 전송 실패: {e}")
            await bot.send_message(
                chat_id=user_id,
                text=f"📅 D-DAY\n\n⚠️ 학사일정 정보를 가져오지 못했습니다.\n🔄 조회: {now.strftime('%H:%M')}",
                parse_mode="HTML"
            )
        await safe_delay()

    # --- 6) 버스 도착 정보 발송 (아침 알림 전용, D-DAY 뒤 실시간 API 즉시 조회) ---
    if is_morning and pref.get("bus", 1) == 1:
        try:
            favorites = get_bus_favorites(user_id, direction="go") or get_bus_favorites(user_id)
            if favorites:
                bus_now = get_now_seoul()
                bus_results = await fetch_favorite_bus_arrivals(favorites)
                bus_msg = format_bus_message(bus_results, bus_now)
                from telegram import InlineKeyboardMarkup, InlineKeyboardButton
                from app.services.bus_tracker import start_bus_tracking

                if is_morning:
                    # 아침 알림부터는 한 정류장 지날 때마다 실시간 추적 자동 시작 (1회 통과 시 종료)
                    start_bus_tracking(user_id, bot, favorites)
                    bus_msg += "\n\n🔔 <i>한 정거장 지날 때마다 실시간 알림을 보내드립니다. (1회 통과 또는 최대 30분 후 자동 종료)</i>"
                    bus_markup = InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("🔄 새로고침", callback_data="bus_refresh"),
                            InlineKeyboardButton("⏹ 알림 중지", callback_data="bus_track:stop"),
                        ]
                    ])
                else:
                    bus_markup = InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("🔄 새로고침", callback_data="bus_refresh"),
                            InlineKeyboardButton("🔔 정거장마다 알림", callback_data="bus_track:start"),
                        ]
                    ])
                await bot.send_message(chat_id=user_id, text=bus_msg, reply_markup=bus_markup, parse_mode="HTML")
        except Exception as e:
            logger.error(f"브리핑 버스 정보 전송 실패: {e}")
            await bot.send_message(
                chat_id=user_id,
                text=f"🚌 버스 도착 정보\n\n⚠️ 실시간 버스 정보를 가져오지 못했습니다.\n🔄 조회: {get_now_seoul().strftime('%H:%M:%S')}",
                parse_mode="HTML"
            )

    logger.info(f"사용자 {user_id} 브리핑 발송 완료.")
