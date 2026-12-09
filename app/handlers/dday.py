import logging
from datetime import datetime
from telegram import Update
from telegram.ext import ContextTypes
from app.handlers.auth import restricted
from app.database import get_user_settings, get_connection
from app.services.neis import fetch_schedule_and_dday
from app.utils.time import get_now_seoul
from app.utils.formatter import escape_html

logger = logging.getLogger(__name__)

@restricted
async def dday_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    D-DAY 조회 명령어 및 버튼 핸들러.
    NEIS 자동 학사일정과 수동 등록 D-DAY 일정을 취합하여 시간순으로 상위 5개 일정을 출력합니다.
    """
    user_id = update.effective_user.id
    now = get_now_seoul()
    
    # 1. DB 설정 체크
    settings = get_user_settings(user_id)
    if not settings or not settings.get("school_code"):
        await update.message.reply_text(
            "⚙️ **학교 정보 설정이 필요합니다.**\n\n"
            "D-DAY 조회를 위해 먼저 학교 설정을 마쳐야 합니다.\n"
            "/settings 명령을 보내 학교 정보를 입력해 주세요.",
            parse_mode="Markdown"
        )
        return
        
    office_code = settings["office_code"]
    school_code = settings["school_code"]
    
    sent_msg = await update.message.reply_text("📅 학사일정 및 D-DAY 정보를 분석 중입니다...")
    
    try:
        # 2. NEIS 자동 D-DAY 조회
        neis_events = await fetch_schedule_and_dday(office_code, school_code)
        
        # 3. 수동 D-DAY 조회
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT id, title, date FROM manual_dday WHERE telegram_user_id = ?", (user_id,))
        manual_rows = cursor.fetchall()
        conn.close()
        
        combined_events = []
        today_date = now.date()
        
        # NEIS 일정 취합
        if neis_events:
            for ev in neis_events:
                combined_events.append({
                    "id": f"neis_{ev['title']}",
                    "title": ev["title"],
                    "d_day_str": ev["d_day_str"],
                    "date_range": f"{ev['start_date']} ~ {ev['end_date']}" if ev['start_date'] != ev['end_date'] else ev['start_date'],
                    "days_left": ev["days_left"]
                })
                
        # 수동 D-DAY 취합 및 잔여일 계산
        for row in manual_rows:
            try:
                m_dt = datetime.strptime(row["date"], "%Y-%m-%d").date()
                if m_dt >= today_date:
                    days_diff = (m_dt - today_date).days
                    d_day_str = f"D-{days_diff}" if days_diff > 0 else "D-DAY"
                    combined_events.append({
                        "id": f"manual_{row['id']}",
                        "title": row["title"],
                        "d_day_str": d_day_str,
                        "date_range": row["date"],
                        "days_left": days_diff
                    })
            except Exception:
                continue
                
        # 남은 날짜 시간순 정렬 (진행 중인 일정 우선, 미래 일정 순)
        combined_events = sorted(combined_events, key=lambda x: (x["days_left"] < 0, x["days_left"]))
        display_events = combined_events[:5]
        
        if not display_events:
            await update.message.reply_text("📅 **학교 D-DAY**\n\n예정된 중요 학사일정이 없습니다.", parse_mode="Markdown")
            return
            
        rows = []
        for ev in display_events:
            title_style = f"<b>{escape_html(ev['title'])}</b>"
            dday_style = f"<code>{ev['d_day_str']}</code>"
            date_style = f"({ev['date_range']})"
            
            # 수동 D-DAY인 경우 삭제 편의를 위해 ID를 작게 기재해 주면 사용자 편의성 대폭 증가
            db_id_suffix = ""
            if str(ev["id"]).startswith("manual_"):
                db_id_suffix = f" <i>[삭제ID: {ev['id'].split('_')[1]}]</i>"
                
            rows.append(f"📌 {title_style} - {dday_style}{db_id_suffix}\n   {date_style}")
            
        events_content = "\n\n".join(rows)
        query_time_str = now.strftime("%Y-%m-%d %H:%M")
        
        msg = (
            f"📅 <b>학교 D-DAY</b>\n\n"
            f"{events_content}\n\n"
            f"💡 수동 D-DAY 추가: <code>/dday_add 수능 2026-11-12</code>\n"
            f"💡 수동 D-DAY 삭제: <code>/dday_del 삭제ID</code>\n\n"
            f"🔄 조회: {query_time_str}"
        )
        await update.message.reply_text(msg, parse_mode="HTML")
        
    except Exception as e:
        logger.exception(f"D-DAY 조회 중 예외 발생 (User: {user_id})")
        query_time_str = now.strftime("%Y-%m-%d %H:%M")
        error_message = (
            f"📅 <b>학교 D-DAY</b>\n\n"
            f"⚠️ 학사일정 정보를 가져오지 못했습니다.\n"
            f"잠시 후 다시 시도해주세요.\n\n"
            f"🔄 조회: {query_time_str}"
        )
        await update.message.reply_text(error_message, parse_mode="HTML")
    finally:
        try:
            await sent_msg.delete()
        except Exception:
            pass

@restricted
async def dday_add_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """수동 D-DAY 등록 명령어 핸들러. 형식: /dday_add [제목] [YYYY-MM-DD]"""
    user_id = update.effective_user.id
    
    if len(context.args) < 2:
        await update.message.reply_text(
            "⚠️ **형식이 올바르지 않습니다.**\n\n"
            "사용법: `/dday_add [일정명] [YYYY-MM-DD]`\n"
            "예: `/dday_add 2학기중간고사 2026-10-01`",
            parse_mode="Markdown"
        )
        return
        
    title = context.args[0]
    date_str = context.args[1]
    
    # 날짜 유효성 검증
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        await update.message.reply_text("⚠️ 날짜 형식이 올바르지 않습니다. `YYYY-MM-DD` 형식으로 입력해 주세요.")
        return
        
    # DB 저장
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO manual_dday (telegram_user_id, title, date, category) VALUES (?, ?, ?, 'manual')",
        (user_id, title, date_str)
    )
    conn.commit()
    conn.close()
    
    logger.info(f"사용자 {user_id}: 수동 D-DAY 등록 완료 -> {title} ({date_str})")
    await update.message.reply_text(f"✅ 수동 D-DAY <b>'{escape_html(title)}'</b> ({date_str}) 등록이 완료되었습니다.", parse_mode="HTML")

@restricted
async def dday_del_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """수동 D-DAY 삭제 명령어 핸들러. 형식: /dday_del [ID]"""
    user_id = update.effective_user.id
    
    if not context.args:
        await update.message.reply_text("⚠️ 삭제할 D-DAY의 ID를 입력해 주세요. (예: `/dday_del 3`)", parse_mode="Markdown")
        return
        
    try:
        db_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("⚠️ 올바른 숫자 ID를 입력해 주세요.")
        return
        
    # DB 확인 및 삭제
    conn = get_connection()
    cursor = conn.cursor()
    
    # 사용자의 것인지 검사
    cursor.execute("SELECT 1 FROM manual_dday WHERE id = ? AND telegram_user_id = ?", (db_id, user_id))
    row = cursor.fetchone()
    
    if not row:
        conn.close()
        await update.message.reply_text("⚠️ 해당 ID를 가진 일정을 찾을 수 없거나 삭제할 권한이 없습니다.")
        return
        
    cursor.execute("DELETE FROM manual_dday WHERE id = ?", (db_id,))
    conn.commit()
    conn.close()
    
    logger.info(f"사용자 {user_id}: 수동 D-DAY 삭제 완료 -> ID {db_id}")
    await update.message.reply_text("✅ 지정된 D-DAY 일정이 정상적으로 삭제되었습니다.")
