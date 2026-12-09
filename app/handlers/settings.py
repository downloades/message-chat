import logging
import re
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from app.handlers.auth import restricted
from app.database import (
    get_user_settings,
    get_user_preferences,
    upsert_user_settings,
    update_user_preferences,
    get_bus_favorites,
    clear_bus_favorites,
    MAX_BUS_FAVORITES,
)
from app.handlers.start import start_command, send_location_request
from app.services.scheduler import sync_user_jobs

logger = logging.getLogger(__name__)

# 심플하게 개선된 설정 대메뉴 키보드 레이아웃 (알림 시간 변경 버튼 삭제 및 2열 정렬)
SETTINGS_KEYBOARD = [
    ["🏫 학교/학년/반 변경", "📋 받을 정보 선택"],
    ["🚌 버스 설정", "📍 위치 변경"],
    ["☀️ 아침 알림 설정", "🌙 전날 알림 설정"],
    ["🗑 설정 초기화", "🏠 메인 메뉴"]
]

@restricted
async def settings_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/settings 명령어 및 [⚙️ 설정] 버튼 클릭 시 설정 대메뉴 키보드를 보여줍니다."""
    reply_markup = ReplyKeyboardMarkup(SETTINGS_KEYBOARD, resize_keyboard=True)
    
    settings = get_user_settings(update.effective_user.id)
    morning_status = "ON" if settings and settings.get("morning_enabled") == 1 else "OFF"
    evening_status = "ON" if settings and settings.get("evening_enabled") == 1 else "OFF"
    
    morning_time = settings.get("morning_time", "07:10") if settings else "07:10"
    evening_time = settings.get("evening_time", "21:30") if settings else "21:30"
    
    school_name = settings.get("school_name") if settings else None
    grade = settings.get("grade") if settings else None
    class_no = settings.get("class_no") if settings else None
    air_station = settings.get("air_station") if settings else None
    
    school_info = f"{school_name} ({grade}학년 {class_no}반)" if school_name and grade and class_no else "설정 안 됨"
    location_info = f"{air_station}측정소" if air_station else "설정 안 됨"
    bus_count = len(get_bus_favorites(update.effective_user.id))
    
    from app.utils.formatter import escape_html
    school_info_esc = escape_html(school_info)
    location_info_esc = escape_html(location_info)
    
    text = (
        "⚙️ <b>설정 변경 메뉴</b>\n\n"
        f"🏫 <b>학교 정보</b>: {school_info_esc}\n"
        f"📍 <b>대기 위치</b>: {location_info_esc}\n"
        f"🚌 <b>즐겨찾기 버스</b>: {bus_count}/{MAX_BUS_FAVORITES}개 등록\n"
        f"☀️ <b>아침 알림</b>: <b>{morning_status}</b> ({morning_time})\n"
        f"🌙 <b>전날 알림</b>: <b>{evening_status}</b> ({evening_time})\n\n"
        "변경하고자 하는 설정을 아래 버튼 중에서 선택해 주세요."
    )
    
    if update.message:
        await update.message.reply_text(text, reply_markup=reply_markup, parse_mode="HTML")
    elif update.callback_query:
        # 콜백에서 전송 시 기존 키보드 유지하면서 메시지만 전송
        await update.callback_query.message.reply_text(text, reply_markup=reply_markup, parse_mode="HTML")

@restricted
async def handle_settings_option(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """설정 대메뉴 텍스트 입력을 처리합니다."""
    user_id = update.effective_user.id
    text = update.message.text.strip()
    
    from app.handlers.start import USER_STATE_TEMP
    
    if text == "📍 위치 변경":
        logger.info(f"사용자 {user_id}: 위치 변경 요청")
        USER_STATE_TEMP[user_id] = "edit_location_gps"
        keyboard = [
            [KeyboardButton("📍 현재 위치 보내기", request_location=True)],
            [KeyboardButton("✏️ 지역 직접 입력")],
            [KeyboardButton("⚙️ 설정")]
        ]
        reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True, one_time_keyboard=True)
        await update.message.reply_text(
            "📍 **위치 설정 변경**\n\n"
            "날씨와 대기질 정보를 갱신하기 위해 새로운 위치를 전송해 주세요.",
            reply_markup=reply_markup,
            parse_mode="Markdown"
        )
        return True
        
    elif text == "🗑 설정 초기화":
        logger.info(f"사용자 {user_id}: 설정 초기화 요청")
        upsert_user_settings(
            user_id,
            setup_step=0,
            school_name=None,
            office_code=None,
            school_code=None,
            grade=None,
            class_no=None,
            latitude=None,
            longitude=None,
            weather_nx=None,
            weather_ny=None,
            air_station=None,
            morning_enabled=0,
            evening_enabled=0
        )
        USER_STATE_TEMP[user_id] = 0
        clear_bus_favorites(user_id)
        sync_user_jobs(user_id) # 스케줄러 작업 제거
        await update.message.reply_text("🗑 **기존 설정이 모두 초기화되었습니다.**", parse_mode="Markdown")
        await start_command(update, context)
        return True
        
    elif text == "🏫 학교/학년/반 변경":
        logger.info(f"사용자 {user_id}: 학교 변경 요청")
        USER_STATE_TEMP[user_id] = "edit_school_search"
        await update.message.reply_text(
            "🏫 **학교 설정 변경**\n\n"
            "새로 변경할 학교 이름을 입력해 주세요 (예: 동탄고).",
            reply_markup=ReplyKeyboardMarkup([["⚙️ 설정", "🏠 메인 메뉴"]], resize_keyboard=True)
        )
        return True
        
    elif text == "📋 받을 정보 선택":
        await send_preference_selection(update, context)
        return True

    elif text == "🚌 버스 설정":
        from app.handlers.bus import send_bus_settings_panel
        await send_bus_settings_panel(update, context)
        return True
        
    elif text in ["☀️ 아침 알림 설정", "🌙 전날 알림 설정"]:
        is_morning = "아침" in text
        await send_briefing_control_panel(update, context, is_morning)
        return True
        
    return False

# --- ☀️/🌙 개별 알림 제어판 인라인 화면 구성 ---

async def send_briefing_control_panel(update: Update, context: ContextTypes.DEFAULT_TYPE, is_morning: bool):
    """각 알림별 ON/OFF 상태와 시간 설정을 한 화면에서 처리하는 인라인 제어판을 전송합니다."""
    user_id = update.effective_user.id
    settings = get_user_settings(user_id)
    
    field_enabled = "morning_enabled" if is_morning else "evening_enabled"
    field_time = "morning_time" if is_morning else "evening_time"
    
    status = "ON" if settings and settings.get(field_enabled) == 1 else "OFF"
    time_val = settings.get(field_time, "07:10" if is_morning else "21:30") if settings else ("07:10" if is_morning else "21:30")
    
    # 인라인 키보드 구성
    mode_str = "morning" if is_morning else "evening"
    toggle_label = "❌ 알림 끄기" if status == "ON" else "✅ 알림 켜기"
    toggle_target = "off" if status == "ON" else "on"
    
    keyboard = [
        [
            InlineKeyboardButton(toggle_label, callback_data=f"brief_toggle:{mode_str}:{toggle_target}"),
            InlineKeyboardButton("🕐 시간 변경", callback_data=f"brief_time:{mode_str}")
        ],
        [InlineKeyboardButton("💾 설정 완료", callback_data="brief_save")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    text = (
        f"{'☀️' if is_morning else '🌙'} <b>{'아침 알림 설정' if is_morning else '전날 알림 설정'}</b>\n\n"
        f"현재 상태: <b>{status}</b>\n"
        f"알림 시각: <b>{time_val}</b>\n\n"
        f"아래 버튼을 눌러 알림을 제어하거나 시각을 수정하십시오."
    )
    
    if update.message:
        await update.message.reply_text(text, reply_markup=reply_markup, parse_mode="HTML")
    elif update.callback_query:
        await update.callback_query.message.edit_text(text, reply_markup=reply_markup, parse_mode="HTML")

@restricted
async def handle_briefing_control_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """알림 제어판 인라인 클릭 처리 핸들러."""
    query = update.callback_query
    await query.answer()
    
    user_id = query.from_user.id
    data = query.data.split(":")
    action = data[0]
    
    from app.handlers.start import USER_STATE_TEMP
    
    if action == "brief_save":
        # 제어판 닫고 설정 대메뉴 다시 로드
        await query.message.delete()
        await settings_command(update, context)
        return
        
    mode = data[1] # morning or evening
    is_morning = mode == "morning"
    
    if action == "brief_toggle":
        target = data[2] # on or off
        enabled_val = 1 if target == "on" else 0
        field_enabled = "morning_enabled" if is_morning else "evening_enabled"
        
        # DB 저장
        upsert_user_settings(user_id, **{field_enabled: enabled_val})
        sync_user_jobs(user_id) # 스케줄러 즉시 동기화
        
        # 화면 갱신
        await send_briefing_control_panel(update, context, is_morning)
        
    elif action == "brief_time":
        USER_STATE_TEMP[user_id] = f"set_time_{mode}"
        
        # 기존 인라인 화면 제거하고 깔끔하게 텍스트 대기 유도
        await query.message.delete()
        
        keyboard = [["⚙️ 설정"]]
        await query.message.reply_text(
            f"⏰ **{'아침 알림' if is_morning else '전날 알림'} 시간 변경**\n\n"
            f"알림을 받아볼 시각을 <b>24시간 형식(HH:MM)</b>으로 입력해 주세요.\n"
            f"예시: <code>07:15</code> 또는 <code>21:30</code>",
            reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True),
            parse_mode="HTML"
        )

# --- 📋 받을 정보 선택 인라인 토글 구현 ---

async def send_preference_selection(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """받을 정보 모듈(날씨, 대기질, 시간표, 급식, D-DAY) 토글 인라인 키보드를 전송합니다."""
    user_id = update.effective_user.id
    pref = get_user_preferences(user_id)
    
    keyboard = _build_preference_keyboard(pref)
    
    text = (
        "📋 **받을 정보 선택**\n\n"
        "자동 브리핑(및 메인 메뉴 기능 제한) 시 수신하려는 정보를 체크해 주세요.\n"
        "인라인 버튼을 클릭하여 토글할 수 있습니다."
    )
    
    if update.message:
        await update.message.reply_text(text, reply_markup=keyboard, parse_mode="Markdown")
    elif update.callback_query:
        await update.callback_query.message.edit_text(text, reply_markup=keyboard, parse_mode="Markdown")

def _build_preference_keyboard(pref: dict) -> InlineKeyboardMarkup:
    """preferences 상태 사전을 대조하여 ✅/❌ 인라인 키보드를 빌드합니다."""
    def get_btn(label, key):
        icon = "✅" if pref.get(key) == 1 else "❌"
        return InlineKeyboardButton(f"{icon} {label}", callback_data=f"pref_toggle:{key}")
        
    keyboard = [
        [get_btn("날씨", "weather")],
        [get_btn("대기질", "air_quality")],
        [get_btn("시간표", "timetable")],
        [get_btn("급식", "meal")],
        [get_btn("D-DAY", "dday")],
        [get_btn("버스", "bus")],
        [InlineKeyboardButton("💾 설정 저장 완료", callback_data="pref_save")]
    ]
    return InlineKeyboardMarkup(keyboard)

@restricted
async def handle_preference_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """받을 정보 토글 인라인 키보드 클릭 시 수신되는 콜백 핸들러."""
    query = update.callback_query
    await query.answer()
    
    user_id = query.from_user.id
    data = query.data
    
    if data == "pref_save":
        await query.message.delete()
        await query.message.reply_text(
            "✅ **받을 정보 설정이 정상 저장되었습니다.**",
            reply_markup=ReplyKeyboardMarkup(SETTINGS_KEYBOARD, resize_keyboard=True)
        )
        return
        
    pref_key = data.split(":")[1]
    pref = get_user_preferences(user_id)
    
    # 0 -> 1, 1 -> 0 토글
    new_val = 0 if pref.get(pref_key) == 1 else 1
    update_user_preferences(user_id, **{pref_key: new_val})
    
    # 키보드 새로 갱신하여 렌더링
    updated_pref = get_user_preferences(user_id)
    await query.edit_message_reply_markup(reply_markup=_build_preference_keyboard(updated_pref))

# --- 🕐 알림 시간 변경 텍스트 입력 처리 파트 ---

async def handle_time_setting_input(update: Update, context: ContextTypes.DEFAULT_TYPE, mode: str):
    """사용자가 알림 시각을 수동 입력했을 때 유효성 체크 및 스케줄러 동기화를 처리합니다."""
    user_id = update.effective_user.id
    text = update.message.text.strip()
    
    # 시간 형식 유효성 체크 (HH:MM)
    if not re.match(r'^(0\d|1\d|2[0-3]):[0-5]\d$', text):
        await update.message.reply_text(
            "⚠️ **입력한 시간 형식이 올바르지 않습니다.**\n\n"
            "시와 분은 반드시 콜론(`:`)으로 구분하여 **24시간 형식(00:00 ~ 23:59)**으로 입력하셔야 합니다.\n"
            "예: 아침 7시 15분 → <code>07:15</code>\n"
            "예: 밤 9시 30분 → <code>21:30</code>",
            parse_mode="HTML"
        )
        return
        
    is_morning = "morning" in mode
    field_enabled = "morning_enabled" if is_morning else "evening_enabled"
    field_time = "morning_time" if is_morning else "evening_time"
    
    # DB 저장 및 알림 ON 세팅
    upsert_user_settings(user_id, **{
        field_enabled: 1,
        field_time: text
    })
    
    # 스케줄러 작업 즉시 동적 갱신
    sync_user_jobs(user_id)
    
    from app.handlers.start import USER_STATE_TEMP
    USER_STATE_TEMP[user_id] = 0 # 상태 초기화
    
    reply_markup = ReplyKeyboardMarkup(SETTINGS_KEYBOARD, resize_keyboard=True)
    
    await update.message.reply_text(
        f"✅ <b>{'아침 알림' if is_morning else '전날 알림'} 설정 완료!</b>\n\n"
        f"매일 <b>{text}</b>에 지정된 브리핑 메시지를 각각 개별적으로 발송합니다.",
        reply_markup=reply_markup,
        parse_mode="HTML"
    )
