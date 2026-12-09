import logging
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from app.handlers.auth import restricted
from app.database import get_user_settings, upsert_user_settings
from app.utils.weather_grid import wgs84_to_grid
from app.utils.tm_coord import wgs84_to_tm
from app.services.location import reverse_geocode, geocode_address
from app.services.airkorea import fetch_nearby_station

logger = logging.getLogger(__name__)

# 임시 메모리 상태 관리 (텍스트 주소 입력을 대기하기 위함)
# 0: 기본 상태, 1: 위치 설정 마법사 대기, 2: 주소 텍스트 입력 대기
# "edit_location_gps": GPS 위치 변경 대기, "edit_location_text": 수동 위치 주소 대기
# "edit_school_search": 개별 학교 정보 검색어 대기
USER_STATE_TEMP = {}

MAIN_MENU_KEYBOARD = [
    ["🌤 날씨", "🌫 대기질"],
    ["📚 시간표", "🍚 급식"],
    ["🚌 버스", "📅 D-DAY"],
    ["☀️ 오늘 정보", "🌙 내일 정보"],
    ["⚙️ 설정"]
]

@restricted
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/start 명령어 핸들러. 최초 설정 마법사 또는 메인 메뉴를 구동합니다."""
    user_id = update.effective_user.id
    settings = get_user_settings(user_id)
    
    # 설정이 완료되었는지 확인 (setup_step == 7 이면 완료로 정의)
    if settings and settings.get("setup_step") == 7:
        await send_main_menu(update, context, "🏠 메인 메뉴로 이동합니다.")
        return

    # 가입이 아직 안 된 최초 실행 시
    upsert_user_settings(user_id, setup_step=1)
    USER_STATE_TEMP[user_id] = 1
    await send_location_request(update, context)

async def send_location_request(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """사용자에게 위치 전송을 요청하는 메시지와 키보드를 보냅니다."""
    keyboard = [
        [KeyboardButton("📍 현재 위치 보내기", request_location=True)],
        [KeyboardButton("✏️ 지역 직접 입력")]
    ]
    reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True, one_time_keyboard=True)
    
    text = (
        "⚙️ **최초 사용자 설정 마법사 (1/7단계)**\n\n"
        "📍 날씨와 대기질 정보를 위해 현재 위치를 보내주세요.\n"
        "아래 버튼을 눌러 위치를 전송하거나, 주소를 직접 입력할 수 있습니다."
    )
    
    if update.message:
        await update.message.reply_text(text, reply_markup=reply_markup, parse_mode="Markdown")
    elif update.callback_query:
        await update.callback_query.message.reply_text(text, reply_markup=reply_markup, parse_mode="Markdown")

@restricted
async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """텍스트 메시지를 처리하는 핵심 라우팅 핸들러."""
    user_id = update.effective_user.id
    text = update.message.text.strip()
    
    # 1. 설정 대메뉴 텍스트 입력인지 검사하여 가로챔
    from app.handlers.settings import handle_settings_option, settings_command
    is_setting_cmd = await handle_settings_option(update, context)
    if is_setting_cmd:
        return
        
    # 2. 메인 메뉴 버튼들 처리
    if text == "🏠 메인 메뉴":
        USER_STATE_TEMP[user_id] = 0
        await send_main_menu(update, context, "메인 메뉴입니다.")
        return
    elif text == "🌤 날씨":
        from app.handlers.weather import weather_command
        await weather_command(update, context)
        return
    elif text == "🌫 대기질":
        from app.handlers.air import air_command
        await air_command(update, context)
        return
    elif text == "📚 시간표":
        from app.handlers.timetable import timetable_command
        await timetable_command(update, context)
        return
    elif text == "🍚 급식":
        from app.handlers.meal import meal_command
        await meal_command(update, context)
        return
    elif text == "🚌 버스":
        from app.handlers.bus import bus_command
        await bus_command(update, context)
        return
    elif text == "📅 D-DAY":
        from app.handlers.dday import dday_command
        await dday_command(update, context)
        return
    elif text == "☀️ 오늘 정보":
        sent_msg = await update.message.reply_text("☀️ **오늘 학교·생활 정보를 순차적으로 조회합니다...**", parse_mode="Markdown")
        import asyncio
        orig_args = context.args
        context.args = ["today"]
        
        try:
            try:
                from app.handlers.weather import weather_command
                await weather_command(update, context)
            except Exception as e:
                logger.error(f"오늘 날씨 버튼 예외: {e}")
                
            await asyncio.sleep(0.5)
            try:
                from app.handlers.air import air_command
                await air_command(update, context)
            except Exception as e:
                logger.error(f"오늘 대기질 버튼 예외: {e}")
                
            await asyncio.sleep(0.5)
            try:
                from app.handlers.timetable import timetable_command
                await timetable_command(update, context)
            except Exception as e:
                logger.error(f"오늘 시간표 버튼 예외: {e}")
                
            await asyncio.sleep(0.5)
            try:
                from app.handlers.meal import meal_command
                await meal_command(update, context)
            except Exception as e:
                logger.error(f"오늘 급식 버튼 예외: {e}")
                
            await asyncio.sleep(0.5)
            try:
                from app.handlers.dday import dday_command
                await dday_command(update, context)
            except Exception as e:
                logger.error(f"오늘 D-DAY 버튼 예외: {e}")

            try:
                from app.database import get_bus_favorites
                if get_bus_favorites(user_id):
                    await asyncio.sleep(0.5)
                    from app.handlers.bus import bus_command
                    await bus_command(update, context)
            except Exception as e:
                logger.error(f"오늘 버스 버튼 예외: {e}")
        finally:
            context.args = orig_args
            try:
                await sent_msg.delete()
            except Exception:
                pass
        return
    elif text == "🌙 내일 정보":
        sent_msg = await update.message.reply_text("🌙 **내일 학교·생활 정보를 순차적으로 조회합니다...**", parse_mode="Markdown")
        import asyncio
        # context.args에 tomorrow 임시 주입하여 개별 핸들러들이 내일을 읽도록 유도
        orig_args = context.args
        context.args = ["tomorrow"]
        
        try:
            try:
                from app.handlers.weather import weather_command
                await weather_command(update, context)
            except Exception as e:
                logger.error(f"내일 날씨 버튼 예외: {e}")
                
            await asyncio.sleep(0.5)
            try:
                from app.handlers.air import air_command
                await air_command(update, context)
            except Exception as e:
                logger.error(f"내일 대기질 버튼 예외: {e}")
                
            await asyncio.sleep(0.5)
            try:
                from app.handlers.timetable import timetable_command
                await timetable_command(update, context)
            except Exception as e:
                logger.error(f"내일 시간표 버튼 예외: {e}")
                
            await asyncio.sleep(0.5)
            try:
                from app.handlers.meal import meal_command
                await meal_command(update, context)
            except Exception as e:
                logger.error(f"내일 급식 버튼 예외: {e}")
                
            await asyncio.sleep(0.5)
            try:
                from app.handlers.dday import dday_command
                await dday_command(update, context)
            except Exception as e:
                logger.error(f"내일 D-DAY 버튼 예외: {e}")
        finally:
            context.args = orig_args
            try:
                await sent_msg.delete()
            except Exception:
                pass
        return
    elif text == "⚙️ 설정":
        USER_STATE_TEMP[user_id] = 0
        await settings_command(update, context)
        return
    
    # 3. 설정 마법사 및 위치 대기 상태별 텍스트 처리
    settings = get_user_settings(user_id)
    step = settings.get("setup_step", 0) if settings else 0
    state = USER_STATE_TEMP.get(user_id, 0)
    
    # "지역 직접 입력" 버튼을 누른 경우 분기 처리
    if text == "✏️ 지역 직접 입력":
        if state == "edit_location_gps":
            USER_STATE_TEMP[user_id] = "edit_location_text"
        else:
            USER_STATE_TEMP[user_id] = 2 # 최초 가입 마법사 주소 대기
            
        await update.message.reply_text(
            "✏️ **지역 직접 입력**\n\n"
            "원하는 지역의 주소를 입력해주세요.\n"
            "예: 서울특별시 마포구 대흥동, 부산 해운대구 등",
            reply_markup=ReplyKeyboardRemove()
        )
        return
        
    # [수정 모드] 개별 위치 주소 텍스트 입력을 받았을 때
    if state == "edit_location_text":
        await update.message.reply_text("🔍 입력하신 주소의 위치를 탐색 중입니다...")
        geo_result = await geocode_address(text)
        
        if not geo_result:
            await update.message.reply_text(
                "❌ 주소를 찾을 수 없습니다. 다시 한 번 정확하게 입력해 주세요.",
                reply_markup=ReplyKeyboardMarkup([[KeyboardButton("✏️ 지역 직접 입력")]], resize_keyboard=True)
            )
            return
            
        lat, lon, display_name = geo_result
        nx, ny = wgs84_to_grid(lat, lon)
        tm_x, tm_y = wgs84_to_tm(lat, lon)
        station_name = await fetch_nearby_station(tm_x, tm_y)
        air_station = station_name if station_name else display_name
        
        # DB 업데이트 (setup_step은 가입 완료 상태인 7 유지)
        upsert_user_settings(
            user_id,
            latitude=lat,
            longitude=lon,
            weather_nx=nx,
            weather_ny=ny,
            air_station=air_station
        )
        
        USER_STATE_TEMP[user_id] = 0
        
        # 완료 화면 출력 및 메인 리턴
        reply_markup = ReplyKeyboardMarkup(MAIN_MENU_KEYBOARD, resize_keyboard=True)
        await update.message.reply_text(
            "✅ **위치 설정 변경이 완료되었습니다!**\n\n"
            f"📍 **새 위치**: {display_name}\n"
            f"🌫 **대기 측정소**: {air_station}측정소\n"
            f"🧭 **기상청 격자**: nx={nx}, ny={ny}",
            reply_markup=reply_markup,
            parse_mode="Markdown"
        )
        return

    # [최초 가입] 주소 텍스트 입력 대기 상태에서 텍스트를 보낸 경우
    if state == 2:
        await update.message.reply_text("🔍 입력하신 주소의 위치를 탐색 중입니다...")
        geo_result = await geocode_address(text)
        
        if not geo_result:
            await update.message.reply_text(
                "❌ 주소를 찾을 수 없거나 오류가 발생했습니다.\n"
                "주소를 좀 더 정확하게 입력해보시거나, 아래 버튼을 눌러 다시 시도해주세요.",
                reply_markup=ReplyKeyboardMarkup([[KeyboardButton("✏️ 지역 직접 입력")]], resize_keyboard=True)
            )
            return
            
        lat, lon, display_name = geo_result
        nx, ny = wgs84_to_grid(lat, lon)
        
        # GRS80 TM 중부원점 변환 및 가장 가까운 측정소 찾기
        tm_x, tm_y = wgs84_to_tm(lat, lon)
        station_name = await fetch_nearby_station(tm_x, tm_y)
        air_station = station_name if station_name else display_name
        
        # DB에 저장 후 setup_step=2 (학교 정보 입력 단계)로 업데이트
        upsert_user_settings(
            user_id,
            latitude=lat,
            longitude=lon,
            weather_nx=nx,
            weather_ny=ny,
            air_station=air_station,
            setup_step=2
        )
        
        USER_STATE_TEMP[user_id] = 0
        
        await update.message.reply_text(
            f"📍 **위치 설정 완료**: {display_name}\n"
            f"🌫 **대기 측정소 매핑**: {air_station}측정소\n\n"
            "🏫 **학교 정보 설정 (2/7단계)**\n"
            "본인의 학교 이름을 입력해 주세요 (예: 동탄고).",
            reply_markup=ReplyKeyboardMarkup([["🏠 메인 메뉴"]], resize_keyboard=True)
        )
        return

    # [수정 모드] 개별 학교 검색 텍스트를 보낸 경우
    if state == "edit_school_search":
        from app.handlers.school import handle_school_search
        await handle_school_search(update, context)
        return

    # [최초 가입] 학교 검색어 입력 대기 상태인 경우 (setup_step == 2)
    if step == 2:
        from app.handlers.school import handle_school_search
        await handle_school_search(update, context)
        return

    # [버스 즐겨찾기 추가] 정류장 이름/번호 검색 입력 대기 상태인 경우
    if state == "bus_stop_search":
        from app.handlers.bus import handle_bus_stop_search_input
        await handle_bus_stop_search_input(update, context)
        return

    # [버스 즐겨찾기 추가] 타 지역 버스 번호 직접 입력 대기 상태인 경우
    if state == "bus_manual_route":
        from app.handlers.bus import handle_bus_manual_route_input
        await handle_bus_manual_route_input(update, context)
        return

    # [수동 버스 검색] 채팅에서 버스 번호 입력 대기 상태인 경우
    if state == "bus_num_search":
        from app.handlers.bus import handle_bus_num_search_input
        await handle_bus_num_search_input(update, context)
        return

    # [시간 설정 모드] 아침/저녁 알림 시각 수동 설정 대기 상태인 경우
    if state in ["set_time_morning", "set_time_evening"]:
        from app.handlers.settings import handle_time_setting_input
        await handle_time_setting_input(update, context, state)
        return

    # [최초 가입 또는 수정 모드] 반 수동 텍스트 입력 대기 상태인 경우 (setup_step == 4 이거나 edit_school_class 상태)
    if step == 4 or state == "edit_school_class":
        from app.handlers.school import parse_class_number
        class_no = parse_class_number(text)
        if class_no is None:
            await update.message.reply_text("⚠️ 올바른 반 번호를 숫자로 입력해 주세요. (예: 3 또는 3반)")
            return
            
        # DB에 반 저장
        upsert_user_settings(user_id, class_no=class_no)
        logger.info(f"사용자 {user_id}: 반 설정 수동 완료 -> {class_no}반")
        
        # 1. 수정 모드였던 경우
        if state == "edit_school_class":
            USER_STATE_TEMP[user_id] = 0
            settings = get_user_settings(user_id)
            keyboard = [["🌤 날씨", "🌫 대기질"], ["⚙️ 설정", "🏠 메인 메뉴"]]
            reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
            await update.message.reply_text(
                "✅ **학교 정보 변경이 완료되었습니다!**\n\n"
                f"🏫 **학교**: {settings.get('school_name')}\n"
                f"👤 **학년/반**: {settings.get('grade')}학년 {settings.get('class_no')}반",
                reply_markup=reply_markup,
                parse_mode="Markdown"
            )
            return
            
        # 2. 최초 가입 마법사였던 경우
        upsert_user_settings(user_id, setup_step=7)
        USER_STATE_TEMP[user_id] = 0
        settings = get_user_settings(user_id)
        location_name = settings.get("air_station") or "설정된 위치"
        await send_setup_complete(update, context, location_name)
        return

    # 일반 안내
    if settings and settings.get("setup_step") == 7:
        await send_main_menu(update, context, "💬 메뉴 버튼을 이용하여 기능을 호출해주세요.")
    else:
        await start_command(update, context)

@restricted
async def handle_location_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Telegram 위치 공유 버튼을 통해 수신된 위치 좌표를 처리합니다."""
    user_id = update.effective_user.id
    location = update.message.location
    lat = location.latitude
    lon = location.longitude
    state = USER_STATE_TEMP.get(user_id, 0)
    
    await update.message.reply_text("📍 수신된 위치 좌표로 지역명을 검색하는 중입니다...")
    
    # 역지오코딩을 통해 주소명 획득
    display_name = await reverse_geocode(lat, lon)
    if not display_name:
        display_name = f"위도 {lat:.4f}, 경도 {lon:.4f}"
        
    nx, ny = wgs84_to_grid(lat, lon)
    
    # GRS80 TM 중부원점 변환 및 가장 가까운 측정소 찾기
    tm_x, tm_y = wgs84_to_tm(lat, lon)
    station_name = await fetch_nearby_station(tm_x, tm_y)
    air_station = station_name if station_name else display_name
    
    # [수정 모드] 위치 변경으로 들어온 경우
    if state == "edit_location_gps":
        upsert_user_settings(
            user_id,
            latitude=lat,
            longitude=lon,
            weather_nx=nx,
            weather_ny=ny,
            air_station=air_station
        )
        USER_STATE_TEMP[user_id] = 0
        
        reply_markup = ReplyKeyboardMarkup(MAIN_MENU_KEYBOARD, resize_keyboard=True)
        await update.message.reply_text(
            "✅ **위치 설정 변경이 완료되었습니다!**\n\n"
            f"📍 **새 위치**: {display_name}\n"
            f"🌫 **대기 측정소**: {air_station}측정소\n"
            f"🧭 **기상청 격자**: nx={nx}, ny={ny}",
            reply_markup=reply_markup,
            parse_mode="Markdown"
        )
        return

    # [최초 가입] 마법사 위치인 경우
    upsert_user_settings(
        user_id,
        latitude=lat,
        longitude=lon,
        weather_nx=nx,
        weather_ny=ny,
        air_station=air_station,
        setup_step=2
    )
    
    USER_STATE_TEMP[user_id] = 0
    
    await update.message.reply_text(
        f"📍 **위치 설정 완료**: {display_name}\n"
        f"🌫 **대기 측정소 매핑**: {air_station}측정소\n\n"
        "🏫 **학교 정보 설정 (2/7단계)**\n"
        "본인의 학교 이름을 입력해 주세요 (예: 동탄고).",
        reply_markup=ReplyKeyboardMarkup([["🏠 메인 메뉴"]], resize_keyboard=True)
    )

async def send_setup_complete(update: Update, context: ContextTypes.DEFAULT_TYPE, location_name: str):
    """설정 완료 메시지와 함께 메인 메뉴로 진입하는 키보드를 전송합니다."""
    user_id = update.effective_user.id
    settings = get_user_settings(user_id)
    
    nx, ny = "N/A", "N/A"
    air_station = "N/A"
    if settings:
        nx = settings.get("weather_nx", "N/A")
        ny = settings.get("weather_ny", "N/A")
        air_station = settings.get("air_station", "N/A")
        
    text = (
        "✅ **설정이 최종 완료되었습니다!** (완성형)\n\n"
        f"🏫 **학교**: {settings.get('school_name')}\n"
        f"👤 **학년/반**: {settings.get('grade')}학년 {settings.get('class_no')}반\n"
        f"📍 **위치 설정**: {location_name}\n"
        f"🌫 **대기 측정소**: {air_station}측정소\n"
        f"🧭 **기상청 격자**: nx={nx}, ny={ny}\n\n"
        "지금부터 아래 메뉴 버튼을 이용해 모든 조회 기능을 이용하실 수 있습니다!\n"
        "자동 알림 설정은 '⚙️ 설정' 메뉴에서 구성하실 수 있습니다."
    )

    reply_markup = ReplyKeyboardMarkup(MAIN_MENU_KEYBOARD, resize_keyboard=True)
    
    if update.message:
        await update.message.reply_text(text, reply_markup=reply_markup, parse_mode="Markdown")
    elif update.callback_query:
        await update.callback_query.message.reply_text(text, reply_markup=reply_markup, parse_mode="Markdown")

async def send_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE, message_text: str):
    """메인 메뉴 키보드를 출력합니다."""
    reply_markup = ReplyKeyboardMarkup(MAIN_MENU_KEYBOARD, resize_keyboard=True)
    await update.message.reply_text(message_text, reply_markup=reply_markup)
