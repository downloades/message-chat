import logging
from functools import wraps
from telegram import Update
from telegram.ext import ContextTypes
from app.config import TELEGRAM_ALLOWED_USER_ID

logger = logging.getLogger(__name__)

def restricted(func):
    """
    허용된 Telegram User ID만 핸들러를 실행할 수 있도록 제한하는 데코레이터입니다.
    """
    @wraps(func)
    async def wrapped(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
        user = update.effective_user
        if not user:
            return

        user_id = user.id

        if TELEGRAM_ALLOWED_USER_ID is None:
            logger.error("TELEGRAM_ALLOWED_USER_ID가 .env에 설정되지 않았습니다. 모든 접근을 거부합니다.")
            if update.message:
                await update.message.reply_text("⚠️ 봇 보안 설정이 활성화되지 않았습니다. 관리자에게 문의하세요.")
            return

        if user_id != TELEGRAM_ALLOWED_USER_ID:
            logger.warning(f"비인가 사용자 접근 차단 (User ID: {user_id}, Username: {user.username})")
            if update.message:
                await update.message.reply_text("⛔ 이 봇은 개인용으로 설정되어 있으며, 허용된 사용자만 접근할 수 있습니다.")
            elif update.callback_query:
                await update.callback_query.answer("⛔ 접근 권한이 없습니다.", show_alert=True)
            return

        return await func(update, context, *args, **kwargs)
    return wrapped
