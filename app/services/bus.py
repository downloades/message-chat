import asyncio
import json
import logging
from urllib.parse import unquote
import httpx
from app.config import BUS_API_KEY
from app.database import get_cached_response, set_cached_response
from app.utils.time import get_now_seoul, parse_iso_datetime

logger = logging.getLogger(__name__)

# 국토교통부 (TAGO) 전국 통합 버스 API 엔드포인트
TAGO_STTN_BASE_URL = "https://apis.data.go.kr/1613000/BusSttnInfoInqireService"
TAGO_ARVL_BASE_URL = "https://apis.data.go.kr/1613000/ArvlInfoInqireService"
TAGO_ROUTE_BASE_URL = "https://apis.data.go.kr/1613000/BusRouteInfoInqireService"


def _get_decoded_key() -> str | None:
    if not BUS_API_KEY:
        return None
    return unquote(BUS_API_KEY.strip())


def _extract_tago_items(data: dict) -> list[dict]:
    """TAGO JSON 응답에서 items.item 목록을 안전하게 추출합니다."""
    if not isinstance(data, dict):
        return []
    body = data.get("response", {}).get("body", {})
    if not isinstance(body, dict):
        return []
    items = body.get("items")
    if not items or not isinstance(items, dict):
        return []
    item = items.get("item")
    if not item:
        return []
    if isinstance(item, dict):
        return [item]
    if isinstance(item, list):
        return item
    return []


async def _call_tago_api(
    url: str,
    params: dict,
    timeout: float = 8.0,
) -> tuple[dict | None, str | None]:
    """국토교통부 TAGO Open API 공통 호출 헬퍼."""
    service_key = _get_decoded_key()
    if not service_key:
        return None, "버스 API 키(BUS_API_KEY 또는 KMA_SERVICE_KEY)가 설정되지 않았습니다."

    req_params = {
        "serviceKey": service_key,
        "_type": "json",
        **params,
    }

    max_retries = 2
    last_error = None

    for attempt in range(1, max_retries + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.get(url, params=req_params)

            if response.status_code == 401:
                logger.error(f"버스 API HTTP 401 Unauthorized: url={url}")
                return None, "버스 API 인증 오류(401): 공공데이터포털에서 해당 API 활용신청 및 키 동기화(신청 직후 최대 30분 소요)를 확인해 주세요."

            if response.status_code != 200:
                last_error = f"버스 API HTTP 오류 ({response.status_code})"
                logger.warning(f"{last_error} [시도 {attempt}/{max_retries}] url={url}")
                continue

            raw_text = response.text.strip()
            if raw_text.startswith("<"):
                if "SERVICE_KEY_IS_NOT_REGISTERED_ERROR" in raw_text:
                    return None, "공공데이터포털에서 '국토교통부_(TAGO)_버스정류소정보 / 버스도착정보 / 버스노선정보' 활용신청이 필요합니다."
                last_error = "버스 API XML 오류 응답"
                logger.warning(f"{last_error}: {raw_text[:180]}")
                continue

            data = response.json()
            header = data.get("response", {}).get("header", {})
            result_code = str(header.get("resultCode", ""))
            result_msg = str(header.get("resultMsg", ""))

            if result_code in ("00", "0"):
                return data, None

            last_error = f"버스 API 오류 ({result_code}: {result_msg})"
            logger.warning(f"{last_error} [시도 {attempt}/{max_retries}]")
            if "NOT_REGISTERED" in result_msg or result_code in ("20", "30", "31", "32"):
                return None, "공공데이터포털 버스 API 인증키가 유효하지 않거나 활용신청되지 않았습니다."

        except httpx.RequestError as e:
            last_error = f"버스 API 네트워크 오류: {e}"
            logger.warning(f"{last_error} [시도 {attempt}/{max_retries}]")
        except Exception as e:
            last_error = f"버스 API 처리 예외: {e}"
            logger.error(last_error, exc_info=True)

    return None, last_error or "버스 API 호출에 실패했습니다."


# --- 정류장 검색 ---


async def search_nearby_stops(lat: float, lon: float, limit: int = 12) -> tuple[list[dict], str | None]:
    """GPS 좌표 반경 내 근접 버스 정류소 목록을 조회합니다."""
    data, err = await _call_tago_api(
        f"{TAGO_STTN_BASE_URL}/getCrdntPrxmtSttnList",
        {
            "gpsLati": f"{lat:.6f}",
            "gpsLong": f"{lon:.6f}",
            "numOfRows": limit,
            "pageNo": 1,
        },
    )
    if err:
        return [], err
    return _extract_tago_items(data)[:limit], None


async def infer_city_code_from_coords(lat: float | None, lon: float | None) -> str | None:
    """저장된 위도/경도로부터 가장 가까운 정류소의 cityCode를 추론합니다."""
    if lat is None or lon is None:
        return None
    stops, err = await search_nearby_stops(lat, lon, limit=3)
    if not err and stops and stops[0].get("citycode") is not None:
        return str(stops[0]["citycode"])
    return None


async def search_stops_by_name(
    query: str,
    lat: float | None = None,
    lon: float | None = None,
    limit: int = 12,
) -> tuple[list[dict], str | None]:
    """정류장 이름 또는 번호(숫자)로 정류소를 검색합니다."""
    query = query.strip()
    if not query:
        return [], "검색어를 입력해 주세요."

    is_digits = query.isdigit()
    search_param = {"nodeNo": query} if is_digits else {"nodeNm": query}

    city_codes_to_try: list[str] = []
    inferred_city = await infer_city_code_from_coords(lat, lon)
    if inferred_city:
        city_codes_to_try.append(inferred_city)

    for fallback_code in ["11", "23", "25", "22", "24", "21"]:
        if fallback_code not in city_codes_to_try:
            city_codes_to_try.append(fallback_code)

    if inferred_city:
        data, err = await _call_tago_api(
            f"{TAGO_STTN_BASE_URL}/getSttnNoList",
            {"cityCode": inferred_city, **search_param, "numOfRows": limit, "pageNo": 1},
        )
        if err:
            return [], err
        items = _extract_tago_items(data)
        if items:
            for it in items:
                it.setdefault("citycode", inferred_city)
            return items[:limit], None

    fallback_targets = [c for c in city_codes_to_try if c != inferred_city][:4]
    if not fallback_targets:
        return [], None

    tasks = [
        _call_tago_api(
            f"{TAGO_STTN_BASE_URL}/getSttnNoList",
            {"cityCode": c, **search_param, "numOfRows": 5, "pageNo": 1},
        )
        for c in fallback_targets
    ]
    results = await asyncio.gather(*tasks)

    combined: list[dict] = []
    last_err = None
    for c, (data, err) in zip(fallback_targets, results):
        if err:
            last_err = err
            continue
        for it in _extract_tago_items(data):
            it.setdefault("citycode", c)
            combined.append(it)

    if not combined and last_err:
        return [], last_err
    return combined[:limit], None


# --- 정류장 경유 노선 조회 ---


async def fetch_stop_routes(city_code: str, node_id: str) -> tuple[list[dict], str | None]:
    """
    특정 정류소를 경유하는 전체 버스 노선 목록을 조회합니다.
    실시간 도착 API와 경유 노선 API를 병합하고, 실시간 도착 예정이 빠른 순서대로 정렬합니다.
    """
    all_items: list[dict] = []
    page_no = 1
    num_of_rows = 100

    while True:
        data, err = await _call_tago_api(
            f"{TAGO_STTN_BASE_URL}/getSttnThrghRouteList",
            {"cityCode": str(city_code), "nodeid": str(node_id), "numOfRows": num_of_rows, "pageNo": page_no},
        )
        if err:
            if page_no == 1:
                all_items = []
            break

        page_items = _extract_tago_items(data)
        all_items.extend(page_items)

        total_count_raw = data.get("response", {}).get("body", {}).get("totalCount", 0)
        total_count = int(total_count_raw) if str(total_count_raw).isdigit() else len(all_items)
        if len(all_items) >= total_count or not page_items:
            break
        page_no += 1

    # 실시간 도착 정보 조회 및 병합 (도착 빠른 순 정렬 + 타 지역 노선 포함)
    live_by_route: dict[str, dict] = {}
    live_items, live_err = await fetch_stop_live_arrivals(city_code, node_id)
    if not live_err and live_items:
        for lv in live_items:
            rid = str(lv.get("routeid", ""))
            if not rid:
                continue
            arrtime = int(lv.get("arrtime", 999999))
            if rid not in live_by_route or arrtime < live_by_route[rid]["arrtime"]:
                live_by_route[rid] = lv

    if not all_items and live_err and not live_by_route:
        return [], live_err

    merged_by_id: dict[str, dict] = {}
    for it in all_items:
        rid = str(it.get("routeid", ""))
        if rid and rid not in merged_by_id:
            merged_by_id[rid] = dict(it)

    for rid, lv in live_by_route.items():
        if rid not in merged_by_id:
            merged_by_id[rid] = {
                "routeid": rid,
                "routeno": lv.get("routeno", ""),
                "routetp": lv.get("routetp", ""),
            }
        merged_by_id[rid]["arrtime"] = lv.get("arrtime")
        merged_by_id[rid]["arrprevstationcnt"] = lv.get("arrprevstationcnt")

    merged = list(merged_by_id.values())

    def _route_sort_key(x: dict):
        arr = x.get("arrtime")
        if arr is not None:
            return (0, int(arr), 0, str(x.get("routeno", "")))
        rno = str(x.get("routeno", ""))
        digits = "".join(ch for ch in rno if ch.isdigit())
        return (1, 999999, int(digits) if digits else 999999, rno)

    merged.sort(key=_route_sort_key)
    return merged, None


# --- 노선 경유 정류장 목록 (7일 캐시: 현재 버스가 서 있는 정류장 이름 매핑용) ---


async def fetch_route_stations(city_code: str, route_id: str) -> list[dict]:
    """노선의 전체 경유 정류장 순서 목록을 반환합니다. (7일 캐시)"""
    cache_key = f"bus:tago_route_stns:{city_code}:{route_id}"
    cached = get_cached_response(cache_key)
    if cached:
        updated_at = parse_iso_datetime(cached["updated_at"])
        if (get_now_seoul() - updated_at).total_seconds() < 86400 * 7:
            try:
                return json.loads(cached["response_json"])
            except Exception:
                pass

    data, err = await _call_tago_api(
        f"{TAGO_ROUTE_BASE_URL}/getRouteAcctoThrghSttnList",
        {"cityCode": str(city_code), "routeId": str(route_id), "numOfRows": 200, "pageNo": 1},
    )
    if err or not data:
        return []

    stations = [
        {
            "stationId": str(it.get("nodeid", "")),
            "stationName": str(it.get("nodenm", "")),
            "seq": int(it["nodeord"]) if str(it.get("nodeord", "")).isdigit() else None,
            "updowncd": str(it.get("updowncd", "") or ""),
        }
        for it in _extract_tago_items(data)
    ]

    if stations:
        set_cached_response(cache_key, json.dumps(stations, ensure_ascii=False))
    return stations


async def search_routes_by_number(route_no: str, city_code: str) -> tuple[list[dict], str | None]:
    """노선 번호(예: '203', '9')로 TAGO 노선 정보를 검색합니다."""
    data, err = await _call_tago_api(
        f"{TAGO_ROUTE_BASE_URL}/getRouteNoList",
        {"cityCode": str(city_code), "routeNo": str(route_no).strip(), "numOfRows": 20, "pageNo": 1},
    )
    if err:
        return [], err
    items = _extract_tago_items(data)
    exact = [it for it in items if str(it.get("routeno", "")).strip() == str(route_no).strip()]
    return (exact or items), None


async def _resolve_current_station_name(
    city_code: str,
    route_id: str,
    target_node_id: str,
    prev_cnt: int | None,
) -> str | None:
    """남은 정거장 수(prev_cnt)와 노선 경유 정류장 목록으로 현재 버스가 서 있는 정류장 이름을 찾습니다."""
    if prev_cnt is None or prev_cnt < 0:
        return None
    stations = await fetch_route_stations(city_code, route_id)
    if not stations:
        return None

    target_seq = None
    for st in stations:
        if st["stationId"] == str(target_node_id) and st["seq"] is not None:
            target_seq = st["seq"]
            break

    if target_seq is None:
        return None

    bus_seq = target_seq - prev_cnt
    for st in stations:
        if st["seq"] == bus_seq:
            return st["stationName"]
    return None


# --- 실시간 도착 정보 조회 (캐시 절대 미사용) ---


async def fetch_stop_live_arrivals(city_code: str, node_id: str) -> tuple[list[dict], str | None]:
    """[실시간 전용 - 캐시 미사용] 정류소의 실시간 버스 도착 예정 정보를 반환합니다."""
    data, err = await _call_tago_api(
        f"{TAGO_ARVL_BASE_URL}/getSttnAcctoArvlPrearngeInfoList",
        {"cityCode": str(city_code), "nodeId": str(node_id), "numOfRows": 100, "pageNo": 1},
        timeout=8.0,
    )
    if err:
        return [], err

    normalized = []
    for it in _extract_tago_items(data):
        raw_cnt = it.get("arrprevstationcnt")
        raw_sec = it.get("arrtime")
        normalized.append({
            "routeid": str(it.get("routeid", "")),
            "routeno": str(it.get("routeno", "")),
            "routetp": str(it.get("routetp", "") or ""),
            "arrprevstationcnt": int(raw_cnt) if str(raw_cnt).isdigit() else None,
            "arrtime": int(raw_sec) if str(raw_sec).isdigit() else 999999,
            "vehicletp": str(it.get("vehicletp", "") or ""),
        })
    return normalized, None


def _format_arrival_text(
    arrtime_sec: int | str | None,
    prev_cnt: int | str | None,
    vehicle_tp: str | None,
    current_station_name: str | None = None,
) -> str:
    try:
        sec = int(arrtime_sec)
    except (TypeError, ValueError):
        return "도착 정보 확인 불가"

    time_str = "곧 도착" if sec < 60 else f"{sec // 60}분"
    parts = [f"<b>{time_str}</b>"]

    detail_parts = []
    if prev_cnt is not None and str(prev_cnt).isdigit():
        detail_parts.append(f"{prev_cnt}정거장 전")
    if current_station_name:
        detail_parts.append(f"현: {current_station_name}")
    if detail_parts:
        parts.append(f"({' · '.join(detail_parts)})")

    if vehicle_tp and "저상" in str(vehicle_tp):
        parts.append("[저상]")
    return " ".join(parts)


async def fetch_favorite_bus_raw_arrivals(favorites: list[dict]) -> list[dict]:
    """
    [실시간 전용 - 캐시 미사용]
    즐겨찾기 버스 목록에 대해 정류장별 실시간 도착 API를 병렬 호출하고
    노선별로 매칭된 도착 정보 + 현재 버스가 서 있는 정류장 이름을 반환합니다.
    """
    if not favorites:
        return []

    unique_stops: dict[tuple[str, str], dict] = {}
    for fav in favorites:
        key = (str(fav["city_code"]), str(fav["node_id"]))
        if key not in unique_stops:
            unique_stops[key] = fav

    stop_keys = list(unique_stops.keys())
    logger.info(f"실시간 버스 도착 API 호출 (정류장 {len(stop_keys)}곳, 즐겨찾기 {len(favorites)}개)")

    tasks = [fetch_stop_live_arrivals(cc, nid) for cc, nid in stop_keys]
    stop_responses = await asyncio.gather(*tasks)

    arrivals_by_stop = {key: resp for key, resp in zip(stop_keys, stop_responses)}

    results: list[dict] = []
    station_lookup_tasks = []
    pending_refs: list[dict] = []

    for fav in favorites:
        key = (str(fav["city_code"]), str(fav["node_id"]))
        items, err = arrivals_by_stop[key]

        if err:
            results.append({"favorite": fav, "error": err, "matched": []})
            continue

        target_route_id = str(fav.get("route_id") or "")
        target_route_no = str(fav["route_no"])
        is_manual = not target_route_id or target_route_id.startswith("manual:")

        matched = [
            dict(it) for it in items
            if (not is_manual and str(it.get("routeid", "")) == target_route_id)
            or (is_manual and str(it.get("routeno", "")) == target_route_no)
        ]
        matched.sort(key=lambda x: int(x.get("arrtime", 999999)))

        results.append({"favorite": fav, "error": None, "matched": matched})

        for it in matched[:2]:
            station_lookup_tasks.append(
                _resolve_current_station_name(
                    city_code=str(fav["city_code"]),
                    route_id=str(it.get("routeid") or target_route_id),
                    target_node_id=str(fav["node_id"]),
                    prev_cnt=it.get("arrprevstationcnt"),
                )
            )
            pending_refs.append(it)

    if station_lookup_tasks:
        station_names = await asyncio.gather(*station_lookup_tasks, return_exceptions=True)
        for it, stn_name in zip(pending_refs, station_names):
            if isinstance(stn_name, str) and stn_name:
                it["current_station_name"] = stn_name

    return results


async def fetch_favorite_bus_arrivals(favorites: list[dict]) -> list[dict]:
    """[실시간 전용 - 캐시 미사용] 포맷팅된 즐겨찾기 버스 도착 정보 리스트를 반환합니다."""
    raw_results = await fetch_favorite_bus_raw_arrivals(favorites)
    results: list[dict] = []
    for item in raw_results:
        if item["error"]:
            results.append({"favorite": item["favorite"], "error": item["error"], "arrivals": []})
            continue

        formatted_arrivals = [
            _format_arrival_text(
                it.get("arrtime"),
                it.get("arrprevstationcnt"),
                it.get("vehicletp"),
                it.get("current_station_name"),
            )
            for it in item["matched"][:2]
        ]
        results.append({"favorite": item["favorite"], "error": None, "arrivals": formatted_arrivals})

    return results
