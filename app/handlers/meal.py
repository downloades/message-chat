import logging
from datetime import datetime, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from app.handlers.auth import restricted
from app.database import get_user_settings
from app.services.neis import fetch_meal_data, check_school_holiday
from app.utils.time import get_now_seoul
from app.utils.formatter import escape_html

logger = logging.getLogger(__name__)

@restricted
async def meal_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    급식 조회 명령어 및 버튼 핸들러.
    오늘 또는 내일의 급식 정보를 조회하여 칼로리 정보 및 알레르기 보기 버튼과 함께 보냅니다.
    """
    user_id = update.effective_user.id
    now = get_now_seoul()
    
    # 1. DB 설정 체크
    settings = get_user_settings(user_id)
    if not settings or not settings.get("school_code"):
        await update.message.reply_text(
            "⚙️ **학교 정보 설정이 필요합니다.**\n\n"
            "급식 조회를 위해 먼저 학교 설정을 마쳐야 합니다.\n"
            "/settings 명령을 보내 학교 정보를 입력해 주세요.",
            parse_mode="Markdown"
        )
        return
        
    office_code = settings["office_code"]
    school_code = settings["school_code"]

    # 사용자가 내일 정보를 요청했는지 판별
    text = update.message.text.strip()
    is_tomorrow = "내일" in text or (context.args and "tomorrow" in context.args)
    
    target_dt = now + timedelta(days=1) if is_tomorrow else now
    target_date_str = target_dt.strftime("%Y%m%d")
    target_day_ko = target_dt.strftime('%m월 %d일 %A').replace('Monday', '월요일').replace('Tuesday', '화요일').replace('Wednesday', '수요일').replace('Thursday', '목요일').replace('Friday', '금요일').replace('Saturday', '토요일').replace('Sunday', '일요일')
    
    sent_msg = await update.message.reply_text(f"🍚 {'내일' if is_tomorrow else '오늘'} 급식 정보를 조회하는 중입니다...")
    
    try:
        # 2. 휴일 여부 선 판별
        holiday_info = await check_school_holiday(office_code, school_code, target_dt)
        if holiday_info.get("is_holiday"):
            msg = (
                f"🍚 <b>{'내일' if is_tomorrow else '오늘'} 급식</b>\n"
                f"{target_day_ko}\n\n"
                f"🎉 등록된 급식이 없습니다. (수업 없는 날)"
            )
            await update.message.reply_text(msg, parse_mode="HTML")
            return
            
        # 3. 급식 데이터 조회
        meal_data = await fetch_meal_data(office_code, school_code, target_date_str)
        if not meal_data:
            raise ValueError("급식 데이터를 받아오지 못했습니다.")
            
        dishes = meal_data.get("dishes", [])
        calories = meal_data.get("calories", "N/A")
        query_time_str = now.strftime("%Y-%m-%d %H:%M")
        
        if not dishes:
            msg = (
                f"🍚 <b>{'내일' if is_tomorrow else '오늘'} 급식</b>\n"
                f"{target_day_ko}\n\n"
                f"오늘 등록된 급식이 없습니다."
            )
            await update.message.reply_text(msg, parse_mode="HTML")
        else:
            dish_list = "\n".join([f"• {escape_html(d)}" for d in dishes])
            msg = (
                f"🍚 <b>{'내일' if is_tomorrow else '오늘'} 급식</b>\n"
                f"{target_day_ko}\n\n"
                f"{dish_list}\n\n"
                f"🔥 <b>{calories}</b>\n\n"
                f"🔄 조회: {query_time_str}"
            )
            # 알레르기 안내 인라인 단추
            reply_markup = InlineKeyboardMarkup([[
                InlineKeyboardButton("⚠️ 알레르기 정보", callback_data=f"meal_all:{target_date_str}")
            ]])
            await update.message.reply_text(msg, reply_markup=reply_markup, parse_mode="HTML")
            
    except Exception as e:
        logger.exception(f"급식 조회 중 예외 발생 (User: {user_id})")
        query_time_str = now.strftime("%Y-%m-%d %H:%M")
        error_message = (
            f"🍚 <b>{'내일' if is_tomorrow else '오늘'} 급식</b>\n\n"
            f"⚠️ 급식 정보를 가져오지 못했습니다.\n"
            f"잠시 후 다시 시도해주세요.\n\n"
            f"🔄 조회: {query_time_str}"
        )
        await update.message.reply_text(error_message, parse_mode="HTML")
    finally:
        try:
            await sent_msg.delete()
        except Exception:
            pass

@restricted
async def handle_meal_allergy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """급식 알레르기 정보 인라인 버튼 클릭 시 동작하는 콜백 핸들러."""
    query = update.callback_query
    await query.answer()
    
    data = query.data.split(":")
    if len(data) < 2:
        return
        
    date_str = data[1]
    user_id = query.from_user.id
    
    settings = get_user_settings(user_id)
    if not settings:
        return
        
    office_code = settings["office_code"]
    school_code = settings["school_code"]
    
    import json
    from app.database import get_cached_response
    from app.utils.time import parse_iso_datetime
    
    cache_key = f"meal:{office_code}:{school_code}:{date_str}"
    cached = get_cached_response(cache_key)
    
    meal_data = None
    query_time_str = ""
    
    if cached:
        try:
            meal_data = json.loads(cached["response_json"])
            updated_dt = parse_iso_datetime(cached["updated_at"])
            query_time_str = updated_dt.strftime("%Y-%m-%d %H:%M")
        except Exception as e:
            logger.error(f"알레르기 캐시 역직렬화 실패: {e}")
            
    try:
        # 캐시에 없으면 폴백으로 API 호출
        if not meal_data:
            meal_data = await fetch_meal_data(office_code, school_code, date_str)
            from app.utils.time import get_now_seoul
            query_time_str = get_now_seoul().strftime("%Y-%m-%d %H:%M")
            
        if meal_data and meal_data.get("allergies"):
            allergy_info = "\n".join([f"✔ {escape_html(a)}" for a in meal_data["allergies"]])
            msg = (
                f"⚠️ <b>급식 알레르기 세부 정보</b>\n\n"
                f"{allergy_info}\n\n"
                f"🔄 조회: {query_time_str}"
            )
            await query.message.reply_text(msg, parse_mode="HTML")
        else:
            await query.message.reply_text("ℹ 해당 급식에는 등록된 알레르기 유발 정보가 없습니다.")
    except Exception as e:
        logger.error(f"알레르기 정보 조회 실패: {e}")
        await query.message.reply_text("⚠️ 알레르기 상세 정보를 가져올 수 없습니다.")
