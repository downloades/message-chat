import logging
from datetime import datetime, timedelta
from telegram import Update
from telegram.ext import ContextTypes
from app.handlers.auth import restricted
from app.database import get_user_settings
from app.services.neis import NEISTimetableProvider, check_school_holiday
from app.utils.time import get_now_seoul
from app.utils.formatter import escape_html

logger = logging.getLogger(__name__)

@restricted
async def timetable_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    시간표 조회 명령어 및 버튼 핸들러.
    오늘 또는 내일의 학교 시간표를 조회합니다. (휴일 예외처리 내장)
    """
    user_id = update.effective_user.id
    now = get_now_seoul()
    
    # 1. DB 설정 체크
    settings = get_user_settings(user_id)
    if not settings or not settings.get("school_code") or not settings.get("grade") or not settings.get("class_no"):
        await update.message.reply_text(
            "⚙️ **학교 정보 설정이 필요합니다.**\n\n"
            "시간표 조회를 위해 먼저 학교 설정을 마쳐야 합니다.\n"
            "/settings 명령을 보내 학교 정보를 입력해 주세요.",
            parse_mode="Markdown"
        )
        return
        
    office_code = settings["office_code"]
    school_code = settings["school_code"]
    school_name = settings.get("school_name", "학교")
    grade = settings["grade"]
    class_no = settings["class_no"]

    # 사용자가 내일 정보를 요청했는지 판별
    text = update.message.text.strip()
    is_tomorrow = "내일" in text or (context.args and "tomorrow" in context.args)
    
    target_dt = now + timedelta(days=1) if is_tomorrow else now
    target_date_str = target_dt.strftime("%Y%m%d")
    target_day_ko = target_dt.strftime('%m월 %d일 %A').replace('Monday', '월요일').replace('Tuesday', '화요일').replace('Wednesday', '수요일').replace('Thursday', '목요일').replace('Friday', '금요일').replace('Saturday', '토요일').replace('Sunday', '일요일')
    
    sent_msg = await update.message.reply_text(f"📚 {'내일' if is_tomorrow else '오늘'} 시간표 정보를 조회하는 중입니다...")
    
    try:
        # 2. 휴일 여부 선 판별
        holiday_info = await check_school_holiday(office_code, school_code, target_dt)
        if holiday_info.get("is_holiday"):
            msg = (
                f"📚 <b>{'내일' if is_tomorrow else '오늘'} 시간표</b>\n"
                f"{target_day_ko}\n"
                f"{escape_html(school_name)} {grade}학년 {class_no}반\n\n"
                f"🎉 오늘은 수업이 없는 날입니다.\n"
                f"사유: <b>{escape_html(holiday_info['reason'])}</b>\n\n"
                f"다음 등교일: {holiday_info['next_school_day']}"
            )
            await update.message.reply_text(msg, parse_mode="HTML")
            return
            
        # 3. 시간표 파서 구동
        provider = NEISTimetableProvider()
        timetable = None
        try:
            timetable = await provider.get_timetable(office_code, school_code, grade, class_no, target_date_str)
        except Exception as e:
            logger.error(f"나이스 시간표 API 조회 에러: {e}")
            
        # 시간표가 완전히 비어 있는지 (과목명이 전혀 없는지) 체크
        is_empty = True
        if timetable:
            for subject in timetable:
                if subject and subject.strip():
                    is_empty = False
                    break
                    
        used_local = False
        if is_empty:
            # 주말이 아닌 경우에만 로컬 폴백 작동
            if target_dt.weekday() not in [5, 6]:
                from app.services.timetable_provider import load_local_timetable
                local_data = load_local_timetable(target_dt)
                if local_data:
                    timetable = local_data
                    is_empty = False
                    used_local = True
                    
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
            
        query_time_str = now.strftime("%Y-%m-%d %H:%M")
        
        msg = (
            f"📚 <b>{'내일' if is_tomorrow else '오늘'} 시간표</b>\n"
            f"{target_day_ko}\n"
            f"{escape_html(school_name)} {grade}학년 {class_no}반\n\n"
            f"{timetable_content}\n\n"
            f"🔄 조회: {query_time_str}"
        )
        await update.message.reply_text(msg, parse_mode="HTML")
        
    except Exception as e:
        logger.exception(f"시간표 조회 중 예외 발생 (User: {user_id})")
        query_time_str = now.strftime("%Y-%m-%d %H:%M")
        error_message = (
            f"📚 <b>{'내일' if is_tomorrow else '오늘'} 시간표</b>\n\n"
            f"⚠️ 시간표 정보를 가져오지 못했습니다.\n"
            f"잠시 후 다시 시도해주세요.\n\n"
            f"🔄 조회: {query_time_str}"
        )
        await update.message.reply_text(error_message, parse_mode="HTML")
    finally:
        try:
            await sent_msg.delete()
        except Exception:
            pass
