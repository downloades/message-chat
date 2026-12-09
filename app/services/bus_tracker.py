import asyncio
import logging
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from app.services.bus import fetch_favorite_bus_raw_arrivals
from app.utils.formatter import escape_html
from app.utils.time import get_now_seoul

logger = logging.getLogger(__name__)

# 사용자별 활성 버스 추적 태스크 (user_id -> asyncio.Task)
ACTIVE_TRACKERS: dict[int, asyncio.Task] = {}

DEFAULT_POLL_INTERVAL_SEC = 25
DEFAULT_MAX_MINUTES = 30
NO_BUS_TIMEOUT_SEC = 180


def is_tracking_active(user_id: int) -> bool:
    task = ACTIVE_TRACKERS.get(user_id)
    return task is not None and not task.done()


def stop_bus_tracking(user_id: int) -> bool:
    """사용자의 활성 버스 실시간 추적을 중지합니다."""
    task = ACTIVE_TRACKERS.pop(user_id, None)
    if task and not task.done():
        task.cancel()
        logger.info(f"사용자 {user_id} 버스 실시간 추적 중지됨.")
        return True
    return False


def start_bus_tracking(
    user_id: int,
    bot,
    favorites: list[dict],
    max_minutes: int = DEFAULT_MAX_MINUTES,
    poll_interval: int = DEFAULT_POLL_INTERVAL_SEC,
) -> bool:
    """
    즐겨찾기 버스에 대해 한 정류장 지날 때마다 분/정거장 알림을 보내는
    백그라운드 실시간 추적 태스크를 시작합니다. (반드시 실행 중인 asyncio 루프에서 호출)
    """
    if not favorites:
        return False

    stop_bus_tracking(user_id)

    task = asyncio.create_task(
        _track_bus_loop(user_id, bot, favorites, max_minutes, poll_interval)
    )
    ACTIVE_TRACKERS[user_id] = task
    logger.info(f"사용자 {user_id} 버스 실시간 추적 시작 (즐겨찾기 {len(favorites)}개, 최대 {max_minutes}분)")
    return True


def _format_minutes(arrtime_sec: int) -> str:
    if arrtime_sec < 60:
        return "<b>곧 도착</b>"
    mins = arrtime_sec // 60
    return f"약 <b>{mins}분</b>"


async def _track_bus_loop(
    user_id: int,
    bot,
    favorites: list[dict],
    max_minutes: int,
    poll_interval: int,
):
    """주기적으로 버스 도착 API를 조회하여 정거장 변경 시 알림을 발송합니다."""
    stop_markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("⏹ 버스 알림 중지", callback_data="bus_track:stop")]
    ])

    # 즐겨찾기별 추적 상태
    states: dict[int, dict] = {
        fav["id"]: {
            "fav": fav,
            "last_cnt": None,
            "last_sec": None,
            "seen": False,
            "finished": False,
        }
        for fav in favorites
    }

    max_seconds = max_minutes * 60
    elapsed = 0
    last_msg_id: int | None = None

    async def _send_replacing_previous(text: str, reply_markup=None):
        nonlocal last_msg_id
        if last_msg_id is not None:
            try:
                await bot.delete_message(chat_id=user_id, message_id=last_msg_id)
            except Exception:
                pass
            last_msg_id = None
        sent = await bot.send_message(
            chat_id=user_id,
            text=text,
            reply_markup=reply_markup,
            parse_mode="HTML",
        )
        last_msg_id = sent.message_id

    try:
        while elapsed < max_seconds:
            await asyncio.sleep(poll_interval)
            elapsed += poll_interval

            active_favs = [st["fav"] for st in states.values() if not st["finished"]]
            if not active_favs:
                break

            raw_results = await fetch_favorite_bus_raw_arrivals(active_favs)

            for item in raw_results:
                fav = item["favorite"]
                st = states[fav["id"]]
                if item["error"]:
                    continue

                route_no = escape_html(fav["route_no"])
                node_name = escape_html(fav["node_name"])
                matched = item["matched"]

                if not matched:
                    # 직전까지 1~2정거장 전이었던 버스가 목록에서 사라지면 도착/통과로 판단
                    if st["seen"] and st["last_cnt"] is not None and st["last_cnt"] <= 2:
                        st["finished"] = True
                        await _send_replacing_previous(
                            f"✅ <b>{route_no}번</b> ({node_name})\n"
                            "버스가 정류장을 통과하여 알림을 종료합니다."
                        )
                    continue

                nearest = matched[0]
                raw_cnt = nearest.get("arrprevstationcnt")
                raw_sec = nearest.get("arrtime")
                if not str(raw_cnt).isdigit() or not str(raw_sec).isdigit():
                    continue

                curr_cnt = int(raw_cnt)
                curr_sec = int(raw_sec)

                # 이전보다 남은 정거장 수가 갑자기 커졌다면(=앞 차가 지나가고 다음 차로 바뀜) 1회 종료
                if st["last_cnt"] is not None and (
                    curr_cnt > st["last_cnt"] + 1
                    or (st["last_cnt"] <= 2 and curr_cnt > st["last_cnt"])
                ):
                    st["finished"] = True
                    await _send_replacing_previous(
                        f"✅ <b>{route_no}번</b> ({node_name})\n"
                        "버스가 정류장을 통과하여 알림을 종료합니다."
                    )
                    continue

                st["seen"] = True

                # 첫 관측 시에는 기준값만 저장 (초기 메시지 직후 중복 발송 방지)
                if st["last_cnt"] is None:
                    st["last_cnt"] = curr_cnt
                    st["last_sec"] = curr_sec
                    continue

                # 한 정거장 지날 때마다 (남은 정거장 수가 바뀔 때마다) 이전 알림 삭제 후 새 알림 발송
                if curr_cnt != st["last_cnt"]:
                    st["last_cnt"] = curr_cnt
                    st["last_sec"] = curr_sec
                    now_str = get_now_seoul().strftime("%H:%M:%S")
                    time_str = _format_minutes(curr_sec)
                    curr_stn = nearest.get("current_station_name")

                    if curr_cnt == 0:
                        loc_str = "<b>잠시 후 도착</b>"
                    else:
                        loc_str = f"<b>{curr_cnt}정거장 전</b>"

                    stn_line = f"\n🚏 현재 위치: <b>{escape_html(curr_stn)}</b>" if curr_stn else ""

                    await _send_replacing_previous(
                        f"🚌 <b>{route_no}번</b> ({node_name})\n"
                        f"📍 {loc_str} · {time_str}"
                        f"{stn_line}\n"
                        f"🕒 {now_str}",
                        reply_markup=stop_markup,
                    )

            # 모든 버스 추적이 끝났으면 종료
            if all(st["finished"] for st in states.values()):
                logger.info(f"사용자 {user_id} 모든 추적 버스 통과로 추적 자동 종료.")
                break

            # 초기 3분 동안 운행 중인 버스가 한 대도 없으면 조용히 종료
            if elapsed >= NO_BUS_TIMEOUT_SEC and not any(st["seen"] for st in states.values()):
                logger.info(f"사용자 {user_id} 운행 예정 버스 없음으로 추적 자동 종료.")
                break
        else:
            # 최대 추적 시간(30분) 만료
            if any(not st["finished"] for st in states.values()):
                await _send_replacing_previous(
                    f"⏱ 실시간 버스 추적 최대 시간({max_minutes}분)이 지나 알림을 자동 종료합니다."
                )

    except asyncio.CancelledError:
        logger.info(f"사용자 {user_id} 버스 추적 태스크 취소됨.")
    except Exception as e:
        logger.error(f"사용자 {user_id} 버스 추적 중 예외: {e}", exc_info=True)
    finally:
        current = asyncio.current_task()
        if ACTIVE_TRACKERS.get(user_id) is current:
            ACTIVE_TRACKERS.pop(user_id, None)
