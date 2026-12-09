import asyncio
import logging
from telegram.error import NetworkError, TimedOut, RetryAfter
from telegram.ext import Application, CommandHandler, MessageHandler, filters, CallbackQueryHandler, ContextTypes
from app.config import TELEGRAM_BOT_TOKEN
from app.handlers.start import start_command, handle_location_message, handle_text_message
from app.handlers.weather import weather_command
from app.handlers.air import air_command
from app.handlers.settings import settings_command, handle_preference_callback, handle_briefing_control_callback
from app.handlers.school import handle_school_callback, handle_grade_callback, handle_class_callback
from app.handlers.timetable import timetable_command
from app.handlers.meal import meal_command, handle_meal_allergy_callback
from app.handlers.dday import dday_command, dday_add_command, dday_del_command
from app.handlers.bus import (
    bus_command,
    handle_bus_refresh_callback,
    handle_bus_settings_callback,
    handle_bus_track_callback,
    handle_bus_dir_callback,
    handle_bus_search_callback,
)

logger = logging.getLogger(__name__)


async def _post_init(application: Application):
    """봇 이벤트 루프 시작 직후 메인 루프를 스케줄러에 등록합니다."""
    from app.services.scheduler import set_main_loop
    set_main_loop(asyncio.get_running_loop())


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    """전역 텔레그램 봇 예외 핸들러 (일시적 네트워크 오류는 간결하게 로깅)."""
    err = context.error
    if isinstance(err, (NetworkError, TimedOut, RetryAfter)):
        logger.warning(f"텔레그램 일시적 네트워크 오류: {err}")
        return
    logger.error("텔레그램 봇 처리 중 예외 발생", exc_info=err)

def create_bot_app() -> Application:
    """Telegram 봇 애플리케이션을 구성하고 핸들러를 등록합니다."""
    if not TELEGRAM_BOT_TOKEN:
        raise ValueError("TELEGRAM_BOT_TOKEN이 설정되지 않았습니다. .env 파일을 확인해 주세요.")

    # Application 빌드 (개인용이므로 디폴트 비동기 Long Polling 설정으로 가볍게 시작)
    app = Application.builder().token(TELEGRAM_BOT_TOKEN).post_init(_post_init).build()

    # 핸들러 등록
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("weather", weather_command))
    app.add_handler(CommandHandler("air", air_command))
    app.add_handler(CommandHandler("timetable", timetable_command))
    app.add_handler(CommandHandler("meal", meal_command))
    app.add_handler(CommandHandler("dday", dday_command))
    app.add_handler(CommandHandler("dday_add", dday_add_command))
    app.add_handler(CommandHandler("dday_del", dday_del_command))
    app.add_handler(CommandHandler("bus", bus_command))
    app.add_handler(CommandHandler("settings", settings_command))
    
    # 인라인 키보드 콜백 핸들러 등록
    app.add_handler(CallbackQueryHandler(handle_school_callback, pattern="^sch:"))
    app.add_handler(CallbackQueryHandler(handle_grade_callback, pattern="^grade:"))
    app.add_handler(CallbackQueryHandler(handle_class_callback, pattern="^class:"))
    app.add_handler(CallbackQueryHandler(handle_preference_callback, pattern="^pref_"))
    app.add_handler(CallbackQueryHandler(handle_meal_allergy_callback, pattern="^meal_all:"))
    app.add_handler(CallbackQueryHandler(handle_briefing_control_callback, pattern="^brief_"))
    app.add_handler(CallbackQueryHandler(handle_bus_refresh_callback, pattern="^bus_refresh$"))
    app.add_handler(CallbackQueryHandler(handle_bus_track_callback, pattern="^bus_track:"))
    app.add_handler(CallbackQueryHandler(handle_bus_dir_callback, pattern="^bus_dir:"))
    app.add_handler(CallbackQueryHandler(handle_bus_search_callback, pattern="^bus_search:"))
    app.add_handler(CallbackQueryHandler(handle_bus_settings_callback, pattern="^bus_cfg:"))
    
    # 텍스트 메시지 및 위치 공유 처리 핸들러 등록
    app.add_handler(MessageHandler(filters.LOCATION, handle_location_message))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))

    # 전역 에러 핸들러 등록
    app.add_error_handler(error_handler)

    logger.info("Telegram 봇 핸들러 등록 완료.")
    return app
