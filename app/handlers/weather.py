import logging
from telegram import Update
from telegram.ext import ContextTypes
from app.handlers.auth import restricted
from app.database import get_user_settings
from app.services.kma import fetch_kma_forecast, parse_weather_data, analyze_weather
from app.utils.formatter import format_weather_message, escape_html
from app.utils.time import get_now_seoul

logger = logging.getLogger(__name__)

@restricted
async def weather_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    날씨 정보를 요청했을 때의 핸들러입니다.
    사용자의 위치(nx, ny) 정보를 조회하여 기상청 API에서 날씨 데이터를 가져와 전송합니다.
    """
    user_id = update.effective_user.id
    now = get_now_seoul()
    
    # 1. DB 설정 확인
    settings = get_user_settings(user_id)
    if not settings or settings.get("weather_nx") is None or settings.get("weather_ny") is None:
        await update.message.reply_text(
            "⚙️ **위치 설정이 필요합니다.**\n\n"
            "날씨 정보를 조회하기 전에 먼저 위치 설정을 해야 합니다.\n"
            "/start 명령어를 입력하여 설정을 시작해 주세요.",
            parse_mode="Markdown"
        )
        return
        
    nx = settings["weather_nx"]
    ny = settings["weather_ny"]
    location_name = settings.get("air_station") or "설정된 위치"

    # 내일 날씨 요청 판별
    text = update.message.text.strip()
    is_tomorrow = "내일" in text or (context.args and "tomorrow" in context.args)
    
    sent_msg = await update.message.reply_text(f"🌤 기상청에서 {'내일' if is_tomorrow else '오늘'} 날씨 예보를 조회하는 중입니다...")
    
    from datetime import timedelta
    target_dt = now + timedelta(days=1) if is_tomorrow else now
    target_date_str = target_dt.strftime("%Y%m%d")
    
    try:
        # 2. 기상청 API 호출
        api_response = await fetch_kma_forecast(nx, ny)
        if not api_response:
            raise ValueError("기상청 API 응답이 비어있거나 실패했습니다.")
            
        # 3. 데이터 파싱 및 분석
        parsed = parse_weather_data(api_response)
        if not parsed:
            raise ValueError("기상청 응답 데이터 파싱 실패")
            
        analysis = analyze_weather(parsed, target_date_str)
        
        # 4. 메시지 포맷팅 및 발송
        message = format_weather_message(location_name, analysis, now)
        if is_tomorrow:
            message = message.replace("🌤 <b>오늘 날씨</b>", "🌙 <b>내일 날씨 예보</b>")
        await update.message.reply_text(message, parse_mode="HTML")
        logger.info(f"사용자 {user_id}에게 {'내일' if is_tomorrow else '오늘'} 날씨 정보 발송 완료 (nx={nx}, ny={ny})")
        
    except Exception as e:
        logger.exception(f"날씨 조회 중 예외 발생 (User: {user_id})")
        # 오류 발생 시 독립적인 에러 메시지 전송 (전체 브리핑 중단 방지 목적)
        query_time_str = now.strftime("%Y-%m-%d %H:%M")
        title = "🌙 <b>내일 날씨 예보</b>" if is_tomorrow else "🌤 <b>오늘 날씨</b>"
        error_message = (
            f"{title}\n"
            f"📍 {escape_html(location_name)}\n\n"
            f"⚠️ 기상청 정보를 가져오지 못했습니다.\n"
            f"잠시 후 다시 시도해주세요.\n\n"
            f"🔄 조회: {query_time_str}"
        )
        await update.message.reply_text(error_message, parse_mode="HTML")
    finally:
        try:
            await sent_msg.delete()
        except Exception:
            pass
