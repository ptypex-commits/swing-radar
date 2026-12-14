@echo off
REM 윈도우 작업 스케줄러용: 평일 15:50에 토스 보유종목 → GitHub 동기화
cd /d %~dp0
python toss_sync.py --push >> sync_log.txt 2>&1
