import os
import sys
import logging
from logging.handlers import RotatingFileHandler
from app.config import LOG_LEVEL, LOG_DIR
from app.database import init_db
from app.bot import create_bot_app

def setup_logging():
    """로그 로테이션을 적용하고 민감한 정보를 노출하지 않는 로깅 환경을 구성합니다."""
    log_format = "[%(asctime)s] [%(levelname)s] [%(name)s]: %(message)s"
    level = getattr(logging, LOG_LEVEL.upper(), logging.INFO)
    
    # 루트 로거 설정
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    
    # 1. 콘솔 핸들러
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(logging.Formatter(log_format))
    root_logger.addHandler(console_handler)
    
    # 2. 로테이팅 파일 핸들러 (5MB 단위, 최대 5개 아카이브)
    log_file_path = LOG_DIR / "bot.log"
    file_handler = RotatingFileHandler(
        log_file_path,
        maxBytes=5 * 1024 * 1024, # 5MB
        backupCount=5,
        encoding="utf-8"
    )
    file_handler.setFormatter(logging.Formatter(log_format))
    root_logger.addHandler(file_handler)
    
    # 제3자 라이브러리(httpx, telegram)의 지나치게 상세한 로그 억제
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.INFO)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    logging.info("로깅 시스템이 초기화되었습니다. 로그 파일: %s", log_file_path)

def main():
    try:
        # 1. 로깅 및 DB 초기화
        setup_logging()
        logging.info("데이터베이스를 초기화하는 중...")
        init_db()
        logging.info("데이터베이스 초기화 완료.")

        # 2. 봇 인스턴스 빌드, 스케줄러 초기화 및 폴링 시작
        logging.info("Telegram 봇을 시작합니다. (Long Polling)...")
        app = create_bot_app()
        
        from app.services.scheduler import init_scheduler
        init_scheduler(app)
        
        app.run_polling()
        
    except KeyboardInterrupt:
        logging.info("사용자에 의해 봇이 안전하게 종료되었습니다.")
    except Exception as e:
        logging.critical("봇 구동 중 치명적인 오류가 발생하여 종료되었습니다.", exc_info=True)
        sys.exit(1)

if __name__ == "__main__":
    main()
