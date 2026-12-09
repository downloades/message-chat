import logging
import re
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup
from telegram.ext import ContextTypes
from app.handlers.auth import restricted
from app.database import get_user_settings, upsert_user_settings
from app.services.neis import search_school_by_name, fetch_school_by_code
from app.handlers.start import send_setup_complete

logger = logging.getLogger(__name__)

def parse_class_number(text: str) -> int | None:
    """텍스트 입력에서 숫자(반 번호)만 파싱하여 정수로 반환합니다. 예: '3반' -> 3"""
    nums = re.findall(r'\d+', text)
    if nums:
        return int(nums[0])
    return None

@restricted
async def handle_school_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """학교명 검색을 실행하고 인라인 키보드 결과 목록을 띄웁니다."""
    user_id = update.effective_user.id
    school_keyword = update.message.text.strip()
    
    if len(school_keyword) < 2:
        await update.message.reply_text("⚠️ 학교 이름은 최소 2글자 이상 입력해 주세요.")
        return
        
    await update.message.reply_text(f"🔍 '{school_keyword}' 학교 정보를 NEIS에서 검색 중입니다...")
    
    schools = await search_school_by_name(school_keyword)
    if schools is None:
        await update.message.reply_text("⚠️ 학교 검색 중 오류가 발생했습니다. 잠시 후 다시 검색해 주세요.")
        return
        
    if not schools:
        await update.message.reply_text("❌ 검색 결과가 없습니다. 학교명을 다시 정확하게 입력해 주세요.")
        return
        
    # 인라인 키보드 생성 (최대 10개 결과 목록화)
    keyboard = []
    for sch in schools:
        cb_data = f"sch:{sch['school_code']}:{sch['office_code']}"
        label = f"{sch['school_name']} / {sch['location_name']}"
        keyboard.append([InlineKeyboardButton(label, callback_data=cb_data)])
        
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text(
        "🏫 **아래 학교 목록 중에서 본인의 학교를 선택해 주세요.**",
        reply_markup=reply_markup,
        parse_mode="Markdown"
    )

@restricted
async def handle_school_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """사용자가 인라인 키보드에서 학교를 클릭했을 때 호출됩니다."""
    query = update.callback_query
    await query.answer()
    
    data = query.data.split(":")
    if len(data) < 3:
        return
        
    school_code = data[1]
    office_code = data[2]
    user_id = query.from_user.id
    
    from app.handlers.start import USER_STATE_TEMP
    state = USER_STATE_TEMP.get(user_id, 0)
    
    # 상세 조회하여 학교명 획득
    school_info = await fetch_school_by_code(office_code, school_code)
    if not school_info:
        await query.edit_message_text("⚠️ 학교 상세 정보를 가져오는데 실패했습니다. 다시 시도해 주세요.")
        return
        
    school_name = school_info["school_name"]
    
    # DB 저장
    upsert_user_settings(
        user_id,
        school_name=school_name,
        office_code=office_code,
        school_code=school_code
    )
    
    # 모드에 따른 분기 처리
    if state == "edit_school_search":
        USER_STATE_TEMP[user_id] = "edit_school_grade"
        title_text = "🏫 **학교 설정 변경**\n\n"
        step_text = "학년을 선택해 주세요."
    else:
        upsert_user_settings(user_id, setup_step=3)
        title_text = f"🏫 **선택한 학교**: {school_name}\n\n"
        step_text = "👤 **설정 마법사 (3/7단계)**\n학년을 선택해 주세요."
        
    logger.info(f"사용자 {user_id}: 학교 설정 완료 -> {school_name} (상태: {state})")
    
    keyboard = [
        [
            InlineKeyboardButton("1학년", callback_data="grade:1"),
            InlineKeyboardButton("2학년", callback_data="grade:2"),
            InlineKeyboardButton("3학년", callback_data="grade:3")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(
        f"{title_text}{step_text}",
        reply_markup=reply_markup,
        parse_mode="Markdown"
    )

@restricted
async def handle_grade_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """사용자가 학년을 클릭했을 때 호출됩니다."""
    query = update.callback_query
    await query.answer()
    
    data = query.data.split(":")
    if len(data) < 2:
        return
        
    grade = int(data[1])
    user_id = query.from_user.id
    
    from app.handlers.start import USER_STATE_TEMP
    state = USER_STATE_TEMP.get(user_id, 0)
    
    # DB 저장
    upsert_user_settings(user_id, grade=grade)
    logger.info(f"사용자 {user_id}: 학년 설정 완료 -> {grade}학년 (상태: {state})")
    
    # 모드 분기
    if state == "edit_school_grade":
        USER_STATE_TEMP[user_id] = "edit_school_class"
        title_text = f"🏫 **학교 변경**: {grade}학년\n\n"
        step_text = "반을 선택해 주세요.\n숫자를 직접 입력하여 설정하실 수도 있습니다. (예: 3 또는 3반)"
    else:
        upsert_user_settings(user_id, setup_step=4)
        settings = get_user_settings(user_id)
        school_name = settings.get("school_name", "학교")
        title_text = f"🏫 **학교**: {school_name} ({grade}학년)\n\n"
        step_text = f"👥 **설정 마법사 (4/7단계)**\n반을 선택해 주세요.\n숫자를 직접 입력하여 설정하실 수도 있습니다. (예: 3 또는 3반)"
        
    # 1반부터 20반까지 넉넉하게 제공하며 가로 4개씩 줄바꿈 배치합니다.
    keyboard = []
    current_row = []
    for i in range(1, 21):
        current_row.append(InlineKeyboardButton(f"{i}반", callback_data=f"class:{i}"))
        if len(current_row) == 4:
            keyboard.append(current_row)
            current_row = []
    if current_row:
        keyboard.append(current_row)
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(
        f"{title_text}{step_text}",
        reply_markup=reply_markup,
        parse_mode="Markdown"
    )

@restricted
async def handle_class_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """사용자가 반 인라인 버튼을 눌렀을 때 호출됩니다."""
    query = update.callback_query
    await query.answer()
    
    data = query.data.split(":")
    if len(data) < 2:
        return
        
    class_no = int(data[1])
    user_id = query.from_user.id
    
    from app.handlers.start import USER_STATE_TEMP
    state = USER_STATE_TEMP.get(user_id, 0)
    
    # DB 저장
    upsert_user_settings(user_id, class_no=class_no)
    logger.info(f"사용자 {user_id}: 반 설정 완료 -> {class_no}반 (상태: {state})")
    
    await query.edit_message_text("✅ 반 설정이 확인되었습니다. 설정을 저장 중입니다...")
    
    settings = get_user_settings(user_id)
    
    # [수정 모드] 개별 설정 변경 완료 시
    if state == "edit_school_class":
        USER_STATE_TEMP[user_id] = 0
        keyboard = [["🌤 날씨", "🌫 대기질"], ["⚙️ 설정", "🏠 메인 메뉴"]]
        reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
        await query.message.reply_text(
            "✅ **학교 정보 변경이 완료되었습니다!**\n\n"
            f"🏫 **학교**: {settings.get('school_name')}\n"
            f"👤 **학년/반**: {settings.get('grade')}학년 {settings.get('class_no')}반",
            reply_markup=reply_markup,
            parse_mode="Markdown"
        )
        return
        
    # [최초 가입 마법사] 완료 시
    upsert_user_settings(user_id, setup_step=7)
    USER_STATE_TEMP[user_id] = 0
    location_name = settings.get("air_station") or "설정된 위치"
    await send_setup_complete(update, context, location_name)
