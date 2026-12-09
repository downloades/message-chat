import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup
from telegram.ext import ContextTypes
from app.handlers.auth import restricted
from app.database import (
    MAX_BUS_FAVORITES,
    get_user_settings,
    get_bus_favorites,
    add_bus_favorite,
    remove_bus_favorite,
)
from app.services.bus import (
    search_nearby_stops,
    search_stops_by_name,
    fetch_stop_routes,
    fetch_favorite_bus_arrivals,
    fetch_route_stations,
    search_routes_by_number,
    infer_city_code_from_coords,
)
from app.services.bus_tracker import (
    is_tracking_active,
    start_bus_tracking,
    stop_bus_tracking,
)
from app.utils.formatter import format_bus_message, escape_html
from app.utils.time import get_now_seoul

logger = logging.getLogger(__name__)

ROUTES_PER_PAGE = 12


def _build_bus_action_markup(user_id: int) -> InlineKeyboardMarkup:
    track_btn = (
        InlineKeyboardButton("⏹ 알림 중지", callback_data="bus_track:stop")
        if is_tracking_active(user_id)
        else InlineKeyboardButton("🔔 정거장마다 알림", callback_data="bus_track:start")
    )
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🏫 등교 버스", callback_data="bus_dir:go"),
            InlineKeyboardButton("🏠 역방향(하교)", callback_data="bus_dir:back"),
        ],
        [
            InlineKeyboardButton("🔍 버스 번호 검색", callback_data="bus_search:start"),
            InlineKeyboardButton("🔄 새로고침", callback_data="bus_refresh"),
        ],
        [
            track_btn,
            InlineKeyboardButton("⚙️ 버스 설정", callback_data="bus_cfg:menu"),
        ],
    ])


@restricted
async def bus_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/bus 명령어 또는 [🚌 버스] 버튼 클릭 시 실시간 버스 도착 정보를 조회합니다."""
    user_id = update.effective_user.id
    favorites = get_bus_favorites(user_id)

    if not favorites:
        markup = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔍 버스 번호 검색", callback_data="bus_search:start")],
            [InlineKeyboardButton("⚙️ 버스 즐겨찾기 설정하기", callback_data="bus_cfg:menu")],
        ])
        await update.message.reply_text(
            "🚌 <b>등록된 즐겨찾기 버스가 없습니다.</b>\n\n"
            "<code>⚙️ 설정 → 🚌 버스 설정</code>에서 자주 타는 정류장과 버스를 최대 5개까지 미리 등록해 두시면,\n"
            "버튼 클릭 및 자동 브리핑 시 실시간 도착 정보를 바로 받아볼 수 있습니다.",
            reply_markup=markup,
            parse_mode="HTML",
        )
        return

    sent_msg = await update.message.reply_text("🚌 실시간 버스 도착 정보를 조회하는 중입니다...")
    try:
        now = get_now_seoul()
        results = await fetch_favorite_bus_arrivals(favorites)
        msg = format_bus_message(results, now)
        await sent_msg.edit_text(msg, reply_markup=_build_bus_action_markup(user_id), parse_mode="HTML")
    except Exception as e:
        logger.error(f"실시간 버스 조회 실패: {e}", exc_info=True)
        await sent_msg.edit_text(
            "⚠️ <b>실시간 버스 정보를 가져오지 못했습니다.</b>\n잠시 후 다시 시도해 주세요.",
            parse_mode="HTML",
        )


@restricted
async def handle_bus_refresh_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """[🔄 새로고침] 인라인 버튼 클릭 시 실시간 버스 API를 다시 호출하여 메시지를 갱신합니다."""
    query = update.callback_query
    await query.answer("실시간 버스 정보를 새로고침합니다...")

    user_id = query.from_user.id
    favorites = get_bus_favorites(user_id)
    if not favorites:
        await query.edit_message_text("🚌 등록된 즐겨찾기 버스가 없습니다.")
        return

    try:
        now = get_now_seoul()
        results = await fetch_favorite_bus_arrivals(favorites)
        msg = format_bus_message(results, now)
        await query.edit_message_text(msg, reply_markup=_build_bus_action_markup(user_id), parse_mode="HTML")
    except Exception as e:
        logger.error(f"버스 새로고침 예외: {e}")


@restricted
async def handle_bus_track_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """[🔔 정거장마다 알림] / [⏹ 알림 중지] 콜백을 처리합니다."""
    query = update.callback_query
    user_id = query.from_user.id
    action = query.data.split(":")[1] if ":" in query.data else "stop"

    if action == "stop":
        stopped = stop_bus_tracking(user_id)
        await query.answer("실시간 버스 알림을 중지했습니다." if stopped else "이미 중지되어 있습니다.")
        try:
            await query.edit_message_reply_markup(reply_markup=_build_bus_action_markup(user_id))
        except Exception:
            pass
        if stopped:
            await query.message.reply_text("⏹ <b>실시간 버스 정거장 알림을 중지했습니다.</b>", parse_mode="HTML")
        return

    if action == "start":
        favorites = get_bus_favorites(user_id)
        if not favorites:
            await query.answer("등록된 즐겨찾기 버스가 없습니다.", show_alert=True)
            return

        start_bus_tracking(user_id, context.bot, favorites)
        await query.answer("정거장 지날 때마다 알림을 시작합니다!")
        try:
            await query.edit_message_reply_markup(reply_markup=_build_bus_action_markup(user_id))
        except Exception:
            pass
        await query.message.reply_text(
            "🔔 <b>실시간 버스 정거장 알림을 시작합니다.</b>\n"
            "한 정거장 지날 때마다 남은 정거장과 예상 시간(분)을 알려드리며,\n"
            "해당 버스가 1회 도착(통과)하거나 30분이 지나면 자동 종료됩니다.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⏹ 버스 알림 중지", callback_data="bus_track:stop")]]),
            parse_mode="HTML",
        )


# --- ⚙️ 버스 즐겨찾기 설정 UI (최대 5개) ---


def _build_bus_settings_view(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    favorites = get_bus_favorites(user_id)
    count = len(favorites)

    lines = [
        f"🚌 <b>버스 즐겨찾기 설정 ({count}/{MAX_BUS_FAVORITES})</b>\n",
        "미리 지정한 정류장과 버스를 최대 5개까지 등록할 수 있습니다.",
        "날씨/브리핑 발송 시 D-DAY 뒤에 실시간으로 조회되어 전송됩니다.\n",
    ]

    keyboard: list[list[InlineKeyboardButton]] = []

    if favorites:
        lines.append("<b>현재 등록된 버스:</b>")
        for idx, fav in enumerate(favorites, start=1):
            node_name = escape_html(fav["node_name"])
            route_no = escape_html(fav["route_no"])
            dir_badge = "🏫 등교" if fav.get("direction", "go") == "go" else "🏠 하교"
            tp = f" ({escape_html(fav['route_type'])})" if fav.get("route_type") else ""
            lines.append(f"{idx}. [{dir_badge}] <b>{route_no}번</b>{tp} — {node_name}")
            keyboard.append([
                InlineKeyboardButton(
                    f"🗑 {idx}. {fav['route_no']}번 ({fav['node_name'][:12]}) 삭제",
                    callback_data=f"bus_cfg:del:{fav['id']}",
                )
            ])
    else:
        lines.append("<i>아직 등록된 버스가 없습니다.</i>")

    if count < MAX_BUS_FAVORITES:
        keyboard.append([
            InlineKeyboardButton(
                f"➕ 버스 추가 ({MAX_BUS_FAVORITES - count}자리 남음)",
                callback_data="bus_cfg:add",
            )
        ])

    keyboard.append([InlineKeyboardButton("💾 설정 완료", callback_data="bus_cfg:done")])
    return "\n".join(lines), InlineKeyboardMarkup(keyboard)


async def send_bus_settings_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """버스 즐겨찾기 관리 인라인 패널을 전송하거나 갱신합니다."""
    user_id = update.effective_user.id
    text, markup = _build_bus_settings_view(user_id)

    if update.callback_query:
        await update.callback_query.message.edit_text(text, reply_markup=markup, parse_mode="HTML")
    elif update.message:
        await update.message.reply_text(text, reply_markup=markup, parse_mode="HTML")


async def _show_stop_list(message, context: ContextTypes.DEFAULT_TYPE, stops: list[dict], title: str):
    """검색된 정류장 목록을 인라인 버튼으로 표시합니다."""
    context.user_data["bus_search_stops"] = stops
    keyboard = []
    for idx, stop in enumerate(stops[:12]):
        name = stop.get("nodenm", "정류장")
        no = stop.get("nodeno")
        label = f"🚏 {name} ({no})" if no else f"🚏 {name}"
        keyboard.append([InlineKeyboardButton(label[:40], callback_data=f"bus_cfg:stop:{idx}")])

    keyboard.append([InlineKeyboardButton("🔙 뒤로", callback_data="bus_cfg:add")])
    await message.edit_text(
        f"{title}\n\n원하는 정류장을 선택해 주세요.",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="HTML",
    )


async def _show_route_page(message, context: ContextTypes.DEFAULT_TYPE, page: int = 0):
    """선택한 정류장의 경유 노선 목록을 페이지네이션하여 표시합니다."""
    stop = context.user_data.get("bus_selected_stop", {})
    routes = context.user_data.get("bus_stop_routes", [])
    stop_name = escape_html(stop.get("nodenm", "정류장"))

    total = len(routes)
    total_pages = max(1, (total + ROUTES_PER_PAGE - 1) // ROUTES_PER_PAGE)
    page = max(0, min(page, total_pages - 1))

    start = page * ROUTES_PER_PAGE
    end = start + ROUTES_PER_PAGE
    page_items = routes[start:end]

    keyboard: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for offset, route in enumerate(page_items):
        idx = start + offset
        rno = str(route.get("routeno", "?"))
        arr = route.get("arrtime")
        if arr is not None:
            sec = int(arr)
            t_lbl = "곧도착" if sec < 60 else f"{sec // 60}분"
            btn_label = f"🚌 {rno} ({t_lbl})"
        else:
            rtp = str(route.get("routetp", ""))
            short_tp = rtp.replace("버스", "") if rtp else ""
            btn_label = f"🚌 {rno} ({short_tp})" if short_tp else f"🚌 {rno}"
        row.append(InlineKeyboardButton(btn_label[:22], callback_data=f"bus_cfg:route:{idx}"))
        if len(row) == 2:
            keyboard.append(row)
            row = []
    if row:
        keyboard.append(row)

    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton("⬅️ 이전", callback_data=f"bus_cfg:rpage:{page - 1}"))
        nav_row.append(InlineKeyboardButton(f"{page + 1}/{total_pages}", callback_data="bus_cfg:noop"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton("다음 ➡️", callback_data=f"bus_cfg:rpage:{page + 1}"))
        keyboard.append(nav_row)

    keyboard.append([InlineKeyboardButton("✏️ 버스 번호 직접 입력 (목록에 없을 때)", callback_data="bus_cfg:manual_route")])
    keyboard.append([InlineKeyboardButton("🔙 정류장 다시 선택", callback_data="bus_cfg:add")])

    await message.edit_text(
        f"🚏 <b>{stop_name}</b> 경유 노선 ({total}개)\n\n"
        "즐겨찾기에 추가할 버스 번호를 선택해 주세요.",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="HTML",
    )


@restricted
async def handle_bus_settings_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """버스 즐겨찾기 설정 관련 인라인 콜백을 처리합니다."""
    query = update.callback_query
    user_id = query.from_user.id
    parts = query.data.split(":")
    action = parts[1] if len(parts) > 1 else "menu"

    if action == "noop":
        await query.answer()
        return

    if action == "menu":
        await query.answer()
        await send_bus_settings_panel(update, context)
        return

    if action == "done":
        await query.answer()
        from app.handlers.start import USER_STATE_TEMP
        USER_STATE_TEMP[user_id] = 0
        await query.message.delete()
        from app.handlers.settings import settings_command
        await settings_command(update, context)
        return

    if action == "del":
        fav_id = int(parts[2])
        deleted = remove_bus_favorite(user_id, fav_id)
        await query.answer("삭제되었습니다." if deleted else "이미 삭제된 항목입니다.")
        await send_bus_settings_panel(update, context)
        return

    if action == "add":
        await query.answer()
        favorites = get_bus_favorites(user_id)
        if len(favorites) >= MAX_BUS_FAVORITES:
            await query.answer(f"최대 {MAX_BUS_FAVORITES}개까지만 등록할 수 있습니다.", show_alert=True)
            await send_bus_settings_panel(update, context)
            return

        markup = InlineKeyboardMarkup([
            [InlineKeyboardButton("📍 내 위치 주변 정류장 찾기", callback_data="bus_cfg:nearby")],
            [InlineKeyboardButton("🔍 정류장 이름 / 번호 검색", callback_data="bus_cfg:search")],
            [InlineKeyboardButton("🔙 뒤로", callback_data="bus_cfg:menu")],
        ])
        await query.message.edit_text(
            "➕ <b>즐겨찾기 버스 추가</b>\n\n"
            "먼저 정류장을 찾는 방법을 선택해 주세요.",
            reply_markup=markup,
            parse_mode="HTML",
        )
        return

    if action == "nearby":
        await query.answer()
        settings = get_user_settings(user_id)
        lat = settings.get("latitude") if settings else None
        lon = settings.get("longitude") if settings else None

        if lat is None or lon is None:
            markup = InlineKeyboardMarkup([
                [InlineKeyboardButton("🔍 정류장 이름 검색", callback_data="bus_cfg:search")],
                [InlineKeyboardButton("🔙 뒤로", callback_data="bus_cfg:add")],
            ])
            await query.message.edit_text(
                "⚠️ <b>저장된 위치 좌표가 없습니다.</b>\n\n"
                "<code>⚙️ 설정 → 📍 위치 변경</code>에서 위치를 먼저 설정하거나,\n"
                "정류장 이름 검색을 이용해 주세요.",
                reply_markup=markup,
                parse_mode="HTML",
            )
            return

        await query.message.edit_text("🔍 설정된 위치 주변 정류장을 조회하는 중입니다...")
        stops, err = await search_nearby_stops(lat, lon)
        if err or not stops:
            markup = InlineKeyboardMarkup([
                [InlineKeyboardButton("🔍 정류장 이름 검색", callback_data="bus_cfg:search")],
                [InlineKeyboardButton("🔙 뒤로", callback_data="bus_cfg:add")],
            ])
            await query.message.edit_text(
                f"⚠️ <b>주변 정류장을 찾지 못했습니다.</b>\n{escape_html(err or '검색 결과 없음')}",
                reply_markup=markup,
                parse_mode="HTML",
            )
            return

        await _show_stop_list(query.message, context, stops, "📍 <b>내 위치 주변 정류장</b>")
        return

    if action == "search":
        await query.answer()
        from app.handlers.start import USER_STATE_TEMP
        USER_STATE_TEMP[user_id] = "bus_stop_search"
        await query.message.delete()
        await query.message.reply_text(
            "🔍 <b>정류장 이름 또는 정류장 번호 입력</b>\n\n"
            "등록할 정류장 이름(예: <code>강남역</code>, <code>동탄역</code>) 또는 5자리 정류장 번호를 입력해 주세요.",
            reply_markup=ReplyKeyboardMarkup([["⚙️ 설정", "🏠 메인 메뉴"]], resize_keyboard=True),
            parse_mode="HTML",
        )
        return

    if action == "manual_route":
        await query.answer()
        stop = context.user_data.get("bus_selected_stop")
        if not stop:
            await query.message.edit_text("⚠️ 정류장 선택 정보가 만료되었습니다. 다시 시도해 주세요.")
            return
        from app.handlers.start import USER_STATE_TEMP
        USER_STATE_TEMP[user_id] = "bus_manual_route"
        await query.message.delete()
        await query.message.reply_text(
            f"✏️ <b>버스 번호 직접 입력</b>\n"
            f"정류장: <b>{escape_html(stop.get('nodenm', '정류장'))}</b>\n\n"
            "목록에 보이지 않는 타 지역 버스 번호(예: <code>9</code>, <code>203</code>, <code>H1</code>)를 입력해 주세요.",
            reply_markup=ReplyKeyboardMarkup([["⚙️ 설정", "🏠 메인 메뉴"]], resize_keyboard=True),
            parse_mode="HTML",
        )
        return

    if action == "stop":
        await query.answer()
        idx = int(parts[2])
        stops = context.user_data.get("bus_search_stops", [])
        if idx < 0 or idx >= len(stops):
            await query.message.edit_text("⚠️ 정류장 선택 정보가 만료되었습니다. 다시 검색해 주세요.")
            return

        stop = stops[idx]
        context.user_data["bus_selected_stop"] = stop
        city_code = str(stop.get("citycode", ""))
        node_id = str(stop.get("nodeid", ""))

        await query.message.edit_text(f"🔍 <b>{escape_html(stop.get('nodenm', '정류장'))}</b> 경유 노선을 불러오는 중입니다...", parse_mode="HTML")
        routes, err = await fetch_stop_routes(city_code, node_id)
        if err or not routes:
            markup = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 뒤로", callback_data="bus_cfg:add")]])
            await query.message.edit_text(
                f"⚠️ <b>경유 노선을 조회하지 못했습니다.</b>\n{escape_html(err or '등록된 노선 정보가 없습니다.')}",
                reply_markup=markup,
                parse_mode="HTML",
            )
            return

        context.user_data["bus_stop_routes"] = routes
        await _show_route_page(query.message, context, page=0)
        return

    if action == "rpage":
        await query.answer()
        page = int(parts[2])
        await _show_route_page(query.message, context, page=page)
        return

    if action == "route":
        idx = int(parts[2])
        stop = context.user_data.get("bus_selected_stop")
        routes = context.user_data.get("bus_stop_routes", [])
        if not stop or idx < 0 or idx >= len(routes):
            await query.answer("선택 정보가 만료되었습니다. 다시 시도해 주세요.", show_alert=True)
            return

        await query.answer()
        route = routes[idx]
        context.user_data["bus_pending_fav"] = {
            "city_code": str(stop.get("citycode", "")),
            "node_id": str(stop.get("nodeid", "")),
            "node_name": str(stop.get("nodenm", "정류장")),
            "node_no": str(stop.get("nodeno", "")) if stop.get("nodeno") is not None else "",
            "route_id": str(route.get("routeid", "")),
            "route_no": str(route.get("routeno", "")),
            "route_type": str(route.get("routetp", "")) if route.get("routetp") else "",
        }
        markup = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("🏫 등교 (학교 가는 길)", callback_data="bus_cfg:save_dir:go"),
                InlineKeyboardButton("🏠 하교 (역/집 오는 길)", callback_data="bus_cfg:save_dir:back"),
            ],
            [InlineKeyboardButton("🔙 취소", callback_data="bus_cfg:menu")],
        ])
        await query.message.edit_text(
            f"🚌 <b>{escape_html(route.get('routeno', ''))}번</b> ({escape_html(stop.get('nodenm', ''))})\n\n"
            "어느 방향 버스로 등록할까요?",
            reply_markup=markup,
            parse_mode="HTML",
        )
        return

    if action == "save_dir":
        direction = parts[2] if len(parts) > 2 else "go"
        pending = context.user_data.pop("bus_pending_fav", None)
        if not pending:
            await query.answer("등록 정보가 만료되었습니다.", show_alert=True)
            await send_bus_settings_panel(update, context)
            return
        ok, msg = add_bus_favorite(
            user_id=user_id,
            city_code=pending["city_code"],
            node_id=pending["node_id"],
            node_name=pending["node_name"],
            node_no=pending["node_no"],
            route_id=pending["route_id"],
            route_no=pending["route_no"],
            route_type=pending["route_type"],
            provider="tago",
            direction=direction,
        )
        await query.answer(msg, show_alert=not ok)
        await send_bus_settings_panel(update, context)
        return


async def handle_bus_stop_search_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """사용자가 텍스트로 입력한 정류장 이름/번호를 검색하여 인라인 목록으로 응답합니다."""
    user_id = update.effective_user.id
    query_text = update.message.text.strip()

    from app.handlers.start import USER_STATE_TEMP
    USER_STATE_TEMP[user_id] = 0

    settings = get_user_settings(user_id)
    lat = settings.get("latitude") if settings else None
    lon = settings.get("longitude") if settings else None

    sent_msg = await update.message.reply_text(f"🔍 '<b>{escape_html(query_text)}</b>' 정류장을 검색하는 중입니다...", parse_mode="HTML")
    stops, err = await search_stops_by_name(query_text, lat=lat, lon=lon)

    if err or not stops:
        markup = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔍 다시 검색", callback_data="bus_cfg:search")],
            [InlineKeyboardButton("📍 내 위치 주변 정류장", callback_data="bus_cfg:nearby")],
            [InlineKeyboardButton("🔙 버스 설정으로", callback_data="bus_cfg:menu")],
        ])
        await sent_msg.edit_text(
            f"⚠️ <b>정류장을 찾지 못했습니다.</b>\n{escape_html(err or '다른 검색어나 주변 정류장 찾기를 이용해 보세요.')}",
            reply_markup=markup,
            parse_mode="HTML",
        )
        return

    await _show_stop_list(sent_msg, context, stops, f"🔍 '<b>{escape_html(query_text)}</b>' 검색 결과")


async def handle_bus_manual_route_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """목록에 없는 타 지역 버스 번호를 직접 입력받아 즐겨찾기에 등록합니다."""
    user_id = update.effective_user.id
    route_no = update.message.text.strip()

    from app.handlers.start import USER_STATE_TEMP
    USER_STATE_TEMP[user_id] = 0

    stop = context.user_data.get("bus_selected_stop")
    if not stop:
        await update.message.reply_text("⚠️ 정류장 선택 정보가 만료되었습니다. `⚙️ 설정 → 🚌 버스 설정`에서 다시 시도해 주세요.")
        return

    context.user_data["bus_pending_fav"] = {
        "city_code": str(stop.get("citycode", "")),
        "node_id": str(stop.get("nodeid", "")),
        "node_name": str(stop.get("nodenm", "정류장")),
        "node_no": str(stop.get("nodeno", "")) if stop.get("nodeno") is not None else "",
        "route_id": f"manual:{route_no}",
        "route_no": route_no,
        "route_type": "직접등록",
    }
    from app.handlers.settings import SETTINGS_KEYBOARD
    await update.message.reply_text("방향을 선택해 주세요.", reply_markup=ReplyKeyboardMarkup(SETTINGS_KEYBOARD, resize_keyboard=True))
    await update.message.reply_text(
        f"🚌 <b>{escape_html(route_no)}번</b> ({escape_html(stop.get('nodenm', ''))})\n\n어느 방향 버스로 등록할까요?",
        reply_markup=InlineKeyboardMarkup([
            [
                InlineKeyboardButton("🏫 등교 (학교 가는 길)", callback_data="bus_cfg:save_dir:go"),
                InlineKeyboardButton("🏠 하교 (역/집 오는 길)", callback_data="bus_cfg:save_dir:back"),
            ],
            [InlineKeyboardButton("🔙 취소", callback_data="bus_cfg:menu")],
        ]),
        parse_mode="HTML",
    )


# --- 🏫 등교 / 🏠 역방향(하교) 버튼 & 🔍 수동 버스 번호 검색 (채팅) ---


@restricted
async def handle_bus_dir_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """[🏫 등교 버스] / [🏠 역방향(하교)] 버튼 클릭 시 해당 방향 즐겨찾기만 실시간 조회합니다."""
    query = update.callback_query
    user_id = query.from_user.id
    direction = query.data.split(":")[1] if ":" in query.data else "go"
    label = "🏫 등교(학교행)" if direction == "go" else "🏠 하교(역방향)"

    favorites = get_bus_favorites(user_id, direction=direction)
    if not favorites:
        await query.answer(f"{label} 버스가 아직 등록되지 않았습니다.", show_alert=True)
        return

    await query.answer(f"{label} 버스를 실시간 조회합니다...")
    try:
        now = get_now_seoul()
        results = await fetch_favorite_bus_arrivals(favorites)
        msg = f"[{label}]\n" + format_bus_message(results, now)
        await query.edit_message_text(msg, reply_markup=_build_bus_action_markup(user_id), parse_mode="HTML")
    except Exception as e:
        logger.error(f"방향별 버스 조회 실패: {e}")


@restricted
async def handle_bus_search_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """채팅에서 수동 버스 번호 검색 및 학교행/역방향 선택을 처리합니다."""
    query = update.callback_query
    user_id = query.from_user.id
    parts = query.data.split(":")
    action = parts[1] if len(parts) > 1 else "start"

    from app.handlers.start import USER_STATE_TEMP, MAIN_MENU_KEYBOARD

    if action == "start":
        await query.answer()
        USER_STATE_TEMP[user_id] = "bus_num_search"
        await query.message.reply_text(
            "🔍 <b>수동 버스 번호 검색</b>\n\n"
            "조회할 버스 번호를 채팅으로 입력해 주세요. (예: <code>203</code>, <code>9</code>, <code>H1</code>)",
            reply_markup=ReplyKeyboardMarkup([["🏠 메인 메뉴"]], resize_keyboard=True),
            parse_mode="HTML",
        )
        return

    if action == "dir":
        await query.answer()
        direction = parts[2] if len(parts) > 2 else "go"
        route_no = context.user_data.get("bus_search_route_no", "")
        if not route_no:
            await query.message.edit_text("⚠️ 검색 정보가 만료되었습니다. 다시 검색해 주세요.")
            return

        # 1) 즐겨찾기에 등록된 해당 노선+방향이 있으면 바로 실시간 조회
        favs = [
            f for f in get_bus_favorites(user_id, direction=direction)
            if str(f["route_no"]).strip() == str(route_no).strip()
        ]
        if favs:
            await query.message.edit_text(f"🚌 <b>{escape_html(route_no)}번</b> 실시간 도착 정보를 조회 중입니다...", parse_mode="HTML")
            now = get_now_seoul()
            results = await fetch_favorite_bus_arrivals(favs)
            dir_lbl = "🏫 학교 가는 길" if direction == "go" else "🏠 역으로 오는 길"
            msg = f"[{dir_lbl}]\n" + format_bus_message(results, now)
            await query.message.edit_text(msg, reply_markup=_build_bus_action_markup(user_id), parse_mode="HTML")
            return

        # 2) 즐겨찾기에 없으면 노선 경유 정류장을 방향(상행/하행)으로 나누어 정류장 선택 제공
        route_info = context.user_data.get("bus_search_route_info")
        if not route_info:
            await query.message.edit_text(
                f"⚠️ <b>{escape_html(route_no)}번</b>의 해당 방향 즐겨찾기/노선 정보가 없습니다.\n"
                "<code>⚙️ 설정 → 🚌 버스 설정</code>에서 등교/하교 정류장을 등록해 두시면 바로 조회됩니다.",
                parse_mode="HTML",
            )
            return

        city_code = str(route_info["city_code"])
        route_id = str(route_info["routeid"])
        await query.message.edit_text(f"🔍 <b>{escape_html(route_no)}번</b> 정류장 목록을 불러오는 중입니다...", parse_mode="HTML")
        stations = await fetch_route_stations(city_code, route_id)
        if not stations:
            await query.message.edit_text("⚠️ 해당 노선의 정류장 목록을 가져오지 못했습니다.")
            return

        # updowncd('0'/'1') 또는 전체 순번 절반 분할로 상행/하행 분리
        up_stns = [s for s in stations if s.get("updowncd") == "0"]
        down_stns = [s for s in stations if s.get("updowncd") == "1"]
        if up_stns and down_stns:
            target_stns = up_stns if direction == "go" else down_stns
        else:
            mid = max(1, len(stations) // 2)
            target_stns = stations[:mid] if direction == "go" else stations[mid:]

        context.user_data["bus_search_dir_stns"] = target_stns
        context.user_data["bus_search_dir_city"] = city_code
        context.user_data["bus_search_dir_route"] = route_info
        await _render_search_dir_stations(query.message, context, page=0)
        return

    if action == "spage":
        await query.answer()
        page = int(parts[2])
        await _render_search_dir_stations(query.message, context, page=page)
        return

    if action == "pick_stn":
        await query.answer()
        idx = int(parts[2])
        stns = context.user_data.get("bus_search_dir_stns", [])
        city_code = context.user_data.get("bus_search_dir_city", "")
        route_info = context.user_data.get("bus_search_dir_route")
        if not route_info or idx < 0 or idx >= len(stns):
            await query.message.edit_text("⚠️ 선택 정보가 만료되었습니다.")
            return

        stn = stns[idx]
        temp_fav = [{
            "id": -1,
            "provider": "tago",
            "city_code": city_code,
            "node_id": str(stn["stationId"]),
            "node_name": str(stn["stationName"]),
            "route_id": str(route_info["routeid"]),
            "route_no": str(route_info["routeno"]),
        }]
        await query.message.edit_text("🚌 실시간 도착 정보를 조회 중입니다...")
        results = await fetch_favorite_bus_arrivals(temp_fav)
        msg = format_bus_message(results, get_now_seoul())
        await query.message.edit_text(msg, reply_markup=_build_bus_action_markup(user_id), parse_mode="HTML")


async def _render_search_dir_stations(message, context: ContextTypes.DEFAULT_TYPE, page: int = 0):
    stns = context.user_data.get("bus_search_dir_stns", [])
    route_no = context.user_data.get("bus_search_route_no", "")
    per_page = 10
    total = len(stns)
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))

    start = page * per_page
    page_items = stns[start:start + per_page]

    keyboard = [
        [InlineKeyboardButton(f"🚏 {s['stationName']}"[:38], callback_data=f"bus_search:pick_stn:{start + i}")]
        for i, s in enumerate(page_items)
    ]
    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("⬅️ 이전", callback_data=f"bus_search:spage:{page - 1}"))
        nav.append(InlineKeyboardButton(f"{page + 1}/{total_pages}", callback_data="bus_cfg:noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton("다음 ➡️", callback_data=f"bus_search:spage:{page + 1}"))
        keyboard.append(nav)

    await message.edit_text(
        f"🚌 <b>{escape_html(route_no)}번</b> 정류장 선택 ({page + 1}/{total_pages})\n\n"
        "도착 정보를 볼 정류장을 선택해 주세요.",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="HTML",
    )


async def handle_bus_num_search_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """채팅으로 버스 번호를 입력받아 학교 가는 방향 / 역으로 오는 방향 2개 버튼을 제시합니다."""
    user_id = update.effective_user.id
    route_no = update.message.text.strip()

    from app.handlers.start import USER_STATE_TEMP, MAIN_MENU_KEYBOARD
    USER_STATE_TEMP[user_id] = 0

    context.user_data["bus_search_route_no"] = route_no
    context.user_data.pop("bus_search_route_info", None)

    # 즐겨찾기 노선 우선 확인, 없으면 사용자 위치 cityCode로 TAGO 노선 조회
    favs = [f for f in get_bus_favorites(user_id) if str(f["route_no"]).strip() == route_no]
    if favs:
        context.user_data["bus_search_route_info"] = {
            "city_code": str(favs[0]["city_code"]),
            "routeid": str(favs[0]["route_id"]),
            "routeno": route_no,
        }
    else:
        settings = get_user_settings(user_id)
        lat = settings.get("latitude") if settings else None
        lon = settings.get("longitude") if settings else None
        city_code = await infer_city_code_from_coords(lat, lon)
        if city_code:
            routes, err = await search_routes_by_number(route_no, city_code)
            if not err and routes:
                r = routes[0]
                context.user_data["bus_search_route_info"] = {
                    "city_code": city_code,
                    "routeid": str(r.get("routeid", "")),
                    "routeno": str(r.get("routeno", route_no)),
                    "startn": str(r.get("startnodenm", "") or r.get("startn", "") or ""),
                    "endn": str(r.get("endnodenm", "") or r.get("endn", "") or ""),
                }

    info = context.user_data.get("bus_search_route_info") or {}
    sub = ""
    if info.get("startn") and info.get("endn"):
        sub = f"\n({escape_html(info['startn'])} ↔ {escape_html(info['endn'])})"

    markup = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🏫 학교 가는 방향", callback_data="bus_search:dir:go"),
            InlineKeyboardButton("🏠 역으로 오는 방향", callback_data="bus_search:dir:back"),
        ]
    ])
    await update.message.reply_text(
        f"🚌 <b>{escape_html(route_no)}번</b> 조회{sub}\n\n"
        "확인할 방향을 선택해 주세요.",
        reply_markup=markup,
        parse_mode="HTML",
    )
    await update.message.reply_text(
        "위 버튼에서 방향을 선택하세요.",
        reply_markup=ReplyKeyboardMarkup(MAIN_MENU_KEYBOARD, resize_keyboard=True),
    )
