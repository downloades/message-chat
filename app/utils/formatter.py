import html
from datetime import datetime

def escape_html(text: str) -> str:
    """HTML 특수문자를 이스케이프하여 Telegram HTML 포맷 전송 에러를 방지합니다."""
    if not text:
        return ""
    return html.escape(str(text))

def get_sky_icon(sky: int, pty: int) -> str:
    """SKY(하늘상태)와 PTY(강수형태) 코드를 바탕으로 이모지와 텍스트를 반환합니다."""
    # PTY: 0(없음), 1(비), 2(비/눈), 3(눈), 4(소나기)
    if pty == 1:
        return "🌧"
    elif pty == 2:
        return "🌨"
    elif pty == 3:
        return "❄️"
    elif pty == 4:
        return "☔"
    
    # SKY: 1(맑음), 3(구름많음), 4(흐림)
    if sky == 1:
        return "☀️"
    elif sky == 3:
        return "🌤"
    elif sky == 4:
        return "☁️"
    
    return "🌡"

def format_weather_message(location_name: str, analysis: dict, query_time: datetime) -> str:
    """
    분석된 날씨 데이터를 바탕으로 요구사항에 부합하는 Telegram HTML 메시지를 빌드합니다.
    """
    loc_esc = escape_html(location_name)
    
    # 현재 또는 가장 가까운 시간의 기온 찾기
    now_hour = query_time.strftime("%H")
    current_temp = "N/A"
    
    hourly_list = analysis.get("hourly", [])
    if hourly_list:
        # 현재 시간과 가장 가까운 시간 탐색
        closest = min(hourly_list, key=lambda x: abs(int(x["time"]) - int(now_hour)))
        current_temp = f"{closest['temp']:.1f}" if closest else "N/A"

    min_temp = f"{analysis['min_temp']:.1f}" if analysis['min_temp'] is not None else "N/A"
    max_temp = f"{analysis['max_temp']:.1f}" if analysis['max_temp'] is not None else "N/A"
    
    # 예보 기준 시각 가공 (예: 20260818 0500 -> 05:00)
    base_time_raw = analysis.get("base_time_str", "")
    base_time_formatted = "N/A"
    if len(base_time_raw) >= 13:
        # YYYYMMDD HHMM 포맷 가정
        base_time_formatted = f"{base_time_raw[9:11]}:{base_time_raw[11:13]}"

    # 시간대별 주요 날씨 빌드 (예: 09시, 12시, 15시, 18시 등 주요 3시간 간격 표시)
    # 가독성을 높이기 위해 전체 리스트 중 대표 시각만 추림
    hourly_rows = []
    # 09, 12, 15, 18, 21시 등 주요 생활 시간대를 위주로 표시
    target_hours = ["06", "09", "12", "15", "18", "21"]
    
    for item in hourly_list:
        if item["time"] in target_hours:
            icon = get_sky_icon(item["sky"], item["pty"])
            temp_str = f"{item['temp']:.0f}°C"
            
            # 비가 오거나 강수확률이 있는 경우 표시 강화
            if item["pty"] > 0 or item["pop"] > 0:
                pop_str = f" · 강수 {item['pop']}%"
            else:
                pop_str = ""
                
            hourly_rows.append(f"<b>{item['time']}시</b> {icon} {temp_str}{pop_str}")
            
    hourly_content = "\n".join(hourly_rows)

    # 우산 필요 여부 코멘트
    umbrella_comment = ""
    if analysis.get("umbrella_needed"):
        rain_times_str = ", ".join(analysis.get("rain_times", []))
        umbrella_comment = (
            f"☔ <b>{rain_times_str} 전후로 비 가능성이 있습니다.</b>\n"
            "→ 외출 시 우산을 챙기시는 것을 추천합니다! 💡"
        )
    else:
        umbrella_comment = "☀️ 오늘은 비 예보가 없습니다. 편안한 하루 되세요!"

    # 조회 시각
    query_time_str = query_time.strftime("%Y-%m-%d %H:%M")

    # 메시지 조합
    message = (
        f"🌤 <b>오늘 날씨</b>\n"
        f"📍 {loc_esc}\n\n"
        f"현재 기온: <b>{current_temp}°C</b>\n"
        f"최저 <b>{min_temp}°C</b> / 최고 <b>{max_temp}°C</b>\n\n"
        f"{hourly_content}\n\n"
        f"{umbrella_comment}\n\n"
        f"🕒 예보 기준: {base_time_formatted}\n"
        f"🔄 조회: {query_time_str}"
    )
    
    return message

def get_grade_str(grade_val: str) -> tuple[str, str]:
    """에어코리아 등급 코드를 한글 명칭과 이모지로 변환합니다."""
    val = str(grade_val).strip()
    if val == "1":
        return "좋음", "🟢"
    elif val == "2":
        return "보통", "🟡"
    elif val == "3":
        return "나쁨", "🔴"
    elif val == "4":
        return "매우 나쁨", "🔴"
    return "정보 없음", "⚪"

def format_air_message(station_name: str, air_data: dict, query_time: datetime) -> str:
    """에어코리아 실시간 데이터를 요구사항 형식에 부합하는 HTML 메시지로 포맷팅합니다."""
    station_esc = escape_html(station_name)
    
    # 등급 및 값 추출 (데이터가 점검중 등으로 수치 미제공일 경우 예외처리)
    def parse_val(val, unit):
        val_str = str(val).strip()
        if not val_str or val_str in ["-", "None"]:
            return "측정불가"
        return f"{val_str}{unit}"
        
    pm10_val = parse_val(air_data.get("pm10Value"), "㎍/㎥")
    pm25_val = parse_val(air_data.get("pm25Value"), "㎍/㎥")
    o3_val = parse_val(air_data.get("o3Value"), "ppm")
    
    pm10_lbl, pm10_ico = get_grade_str(air_data.get("pm10Grade"))
    pm25_lbl, pm25_ico = get_grade_str(air_data.get("pm25Grade"))
    o3_lbl, o3_ico = get_grade_str(air_data.get("o3Grade"))
    
    if pm25_val == "측정불가":
        pm25_lbl = "정보 없음 (장비점검 등)"
        
    measure_time = air_data.get("dataTime", "N/A")
    query_time_str = query_time.strftime("%Y-%m-%d %H:%M")
    
    # 데이터 지연 또는 갱신 실패 감지 문구
    data_warning = ""
    # 현재 시간 대비 2시간 이상 지난 경우 갱신 지연 경고 문구 추가
    if measure_time != "N/A":
        try:
            m_dt = datetime.strptime(measure_time, "%Y-%m-%d %H:%M")
            if (query_time.replace(tzinfo=None) - m_dt).total_seconds() > 7200:
                data_warning = "⚠️ <i>최근 측정자료가 아직 갱신되지 않았습니다.</i>\n\n"
        except Exception:
            pass

    message = (
        f"🌫 <b>현재 대기질</b>\n\n"
        f"미세먼지 PM10\n"
        f"{pm10_ico} {pm10_lbl}\n"
        f"<code>{pm10_val}</code>\n\n"
        f"초미세먼지 PM2.5\n"
        f"{pm25_ico} {pm25_lbl}\n"
        f"<code>{pm25_val}</code>\n\n"
        f"오존 O3\n"
        f"{o3_ico} {o3_lbl}\n"
        f"<code>{o3_val}</code>\n\n"
        f"{data_warning}"
        f"📍 측정소: {station_esc}측정소\n\n"
        f"🕒 측정: {measure_time}\n"
        f"🔄 조회: {query_time_str}"
    )
    return message


def format_bus_message(results: list[dict], query_time: datetime) -> str:
    """실시간 버스 도착 정보 목록을 Telegram HTML 메시지로 포맷팅합니다."""
    if not results:
        return (
            "🚌 <b>실시간 버스 도착 정보</b>\n\n"
            "등록된 즐겨찾기 버스가 없습니다.\n"
            "<code>⚙️ 설정 → 🚌 버스 설정</code>에서 최대 5개까지 등록할 수 있습니다."
        )

    # 정류장별로 그룹화 (등록 순서 유지)
    stops_order: list[tuple[str, str]] = []
    grouped: dict[tuple[str, str], list[dict]] = {}
    for item in results:
        fav = item["favorite"]
        key = (str(fav["node_id"]), str(fav["node_name"]))
        if key not in grouped:
            stops_order.append(key)
            grouped[key] = []
        grouped[key].append(item)

    blocks = []
    for node_id, node_name in stops_order:
        items = grouped[(node_id, node_name)]
        node_no = items[0]["favorite"].get("node_no")
        stop_label = f"{escape_html(node_name)}"
        if node_no:
            stop_label += f" ({escape_html(node_no)})"

        lines = [f"🚏 <b>{stop_label}</b>"]
        for item in items:
            fav = item["favorite"]
            route_no = escape_html(fav["route_no"])
            route_tp = fav.get("route_type")
            tp_str = f" ({escape_html(route_tp)})" if route_tp else ""

            if item.get("error"):
                lines.append(f"• <b>{route_no}번</b>{tp_str} → ⚠️ {escape_html(item['error'])}")
            elif item.get("arrivals"):
                arr_str = " / ".join(item["arrivals"])
                lines.append(f"• <b>{route_no}번</b>{tp_str} → {arr_str}")
            else:
                lines.append(f"• <b>{route_no}번</b>{tp_str} → 도착 예정 없음")

        blocks.append("\n".join(lines))

    query_time_str = query_time.strftime("%Y-%m-%d %H:%M:%S")
    content = "\n\n".join(blocks)
    return (
        f"🚌 <b>실시간 버스 도착 정보</b>\n\n"
        f"{content}\n\n"
        f"🔄 실시간 조회: {query_time_str}"
    )


