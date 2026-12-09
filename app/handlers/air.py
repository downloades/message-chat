import logging
from telegram import Update
from telegram.ext import ContextTypes
from app.handlers.auth import restricted
from app.database import get_user_settings
from app.services.airkorea import fetch_air_quality
from app.utils.formatter import format_air_message, escape_html
from app.utils.time import get_now_seoul

logger = logging.getLogger(__name__)

@restricted
async def air_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    대기질 조회 명령어 및 버튼 핸들러.
    사용자의 설정 측정소에서 실시간 미세먼지, 초미세먼지, 오존 정보를 가져옵니다.
    """
    user_id = update.effective_user.id
    now = get_now_seoul()
    
    # 1. DB 설정 정보 확인
    settings = get_user_settings(user_id)
    if not settings or not settings.get("air_station"):
        await update.message.reply_text(
            "⚙️ **위치 설정이 필요합니다.**\n\n"
            "대기질 정보를 조회하기 전에 위치 설정을 마쳐야 합니다.\n"
            "/start 명령어를 입력하여 설정을 시작해 주세요.",
            parse_mode="Markdown"
        )
        return
        
    station_name = settings["air_station"]
    
    text = update.message.text.strip()
    is_tomorrow = "내일" in text or (context.args and "tomorrow" in context.args)
    
    sent_msg = await update.message.reply_text(f"🌫 에어코리아에서 {'내일' if is_tomorrow else '실시간'} 대기오염 정보를 조회 중입니다...")
    
    try:
        # 2. 에어코리아 API 호출
        air_data = await fetch_air_quality(station_name)
        if not air_data:
            raise ValueError("에어코리아 API 응답이 없거나 실패했습니다.")
            
        # 3. 메시지 포맷팅 및 전송
        message = format_air_message(station_name, air_data, now)
        if is_tomorrow:
            message = message.replace("🌫 <b>현재 대기질</b>", "🌫 <b>내일 대기질 예보</b> (최근 측정 기준)")
        await update.message.reply_text(message, parse_mode="HTML")
        logger.info(f"사용자 {user_id}에게 {'내일' if is_tomorrow else '오늘'} 대기질 정보 발송 완료 (측정소: {station_name})")
        
    except Exception as e:
        logger.exception(f"대기질 조회 중 예외 발생 (User: {user_id})")
        query_time_str = now.strftime("%Y-%m-%d %H:%M")
        title = "🌫 <b>내일 대기질 예보</b> (최근 측정 기준)" if is_tomorrow else "🌫 <b>현재 대기질</b>"
        error_message = (
            f"{title}\n\n"
            f"⚠️ 대기질 정보를 가져오지 못했습니다.\n"
            f"잠시 후 다시 시도해주세요.\n\n"
            f"📍 측정소: {escape_html(station_name)}측정소\n\n"
            f"🔄 조회: {query_time_str}"
        )
        await update.message.reply_text(error_message, parse_mode="HTML")
    finally:
        try:
            await sent_msg.delete()
        except Exception:
            pass
