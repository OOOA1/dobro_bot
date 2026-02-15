#!/usr/bin/env python3
"""
Watchdog для Telegram-бота.
Следит за heartbeat-файлом и перезапускает бота при зависании или падении.

Использование:
    python watchdog.py

Настройки можно менять через переменные окружения:
    HEARTBEAT_TIMEOUT  — через сколько секунд без heartbeat считать бота мёртвым (по умолчанию 60)
    CHECK_INTERVAL     — как часто проверять heartbeat (по умолчанию 15)
    MAX_RESTARTS       — макс. перезапусков подряд до паузы (по умолчанию 5)
    COOLDOWN_PERIOD    — пауза после MAX_RESTARTS перезапусков (по умолчанию 300 сек)
"""

import subprocess
import time
import os
import sys
import signal
import logging

# ===== НАСТРОЙКИ =====
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BOT_SCRIPT = os.path.join(SCRIPT_DIR, "bot.py")
HEARTBEAT_FILE = os.path.join(SCRIPT_DIR, "heartbeat.txt")
PID_FILE = os.path.join(SCRIPT_DIR, "bot.pid")
LOG_FILE = os.path.join(SCRIPT_DIR, "watchdog.log")

HEARTBEAT_TIMEOUT = int(os.environ.get("HEARTBEAT_TIMEOUT", 60))   # секунд
CHECK_INTERVAL = int(os.environ.get("CHECK_INTERVAL", 15))         # секунд
MAX_RESTARTS = int(os.environ.get("MAX_RESTARTS", 5))              # подряд
COOLDOWN_PERIOD = int(os.environ.get("COOLDOWN_PERIOD", 300))      # секунд

# ===== ЛОГИРОВАНИЕ =====
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [WATCHDOG] %(levelname)s: %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_FILE, encoding="utf-8")
    ]
)
logger = logging.getLogger("watchdog")

# ===== ГЛОБАЛЬНЫЕ ПЕРЕМЕННЫЕ =====
bot_process: subprocess.Popen | None = None
restart_count = 0
last_restart_time = 0.0


def start_bot() -> subprocess.Popen:
    """Запускает процесс бота"""
    global restart_count, last_restart_time

    logger.info(f"Запуск бота: {sys.executable} {BOT_SCRIPT}")
    proc = subprocess.Popen(
        [sys.executable, BOT_SCRIPT],
        cwd=SCRIPT_DIR,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    logger.info(f"Бот запущен, PID={proc.pid}")

    restart_count += 1
    last_restart_time = time.time()
    return proc


def stop_bot(proc: subprocess.Popen):
    """Останавливает процесс бота"""
    if proc is None or proc.poll() is not None:
        return

    logger.info(f"Останавливаю бота PID={proc.pid}...")

    # Сначала мягко (SIGTERM)
    proc.terminate()
    try:
        proc.wait(timeout=10)
        logger.info("Бот остановлен (SIGTERM)")
    except subprocess.TimeoutExpired:
        # Если не помогло — жёстко (SIGKILL)
        logger.warning("Бот не ответил на SIGTERM, отправляю SIGKILL")
        proc.kill()
        proc.wait(timeout=5)
        logger.info("Бот убит (SIGKILL)")


def get_last_heartbeat() -> float | None:
    """Читает время последнего heartbeat из файла"""
    try:
        with open(HEARTBEAT_FILE, "r") as f:
            return float(f.read().strip())
    except (FileNotFoundError, ValueError):
        return None


def is_bot_alive(proc: subprocess.Popen) -> bool:
    """Проверяет, жив ли процесс бота"""
    if proc is None:
        return False
    return proc.poll() is None


def check_heartbeat() -> str:
    """
    Проверяет heartbeat.
    Возвращает: "ok", "stale" (завис), "missing" (нет файла)
    """
    last_hb = get_last_heartbeat()
    if last_hb is None:
        return "missing"

    age = time.time() - last_hb
    if age > HEARTBEAT_TIMEOUT:
        return "stale"

    return "ok"


def cleanup():
    """Чистит файлы при завершении watchdog"""
    for f in [HEARTBEAT_FILE, PID_FILE]:
        if os.path.exists(f):
            try:
                os.remove(f)
            except OSError:
                pass


def handle_shutdown(signum, frame):
    """Обработка сигнала завершения watchdog"""
    global bot_process
    logger.info(f"Watchdog получил сигнал {signum}, завершаюсь...")
    if bot_process:
        stop_bot(bot_process)
    cleanup()
    sys.exit(0)


def main():
    global bot_process, restart_count

    logger.info("=" * 50)
    logger.info("Watchdog запущен")
    logger.info(f"  Скрипт бота:      {BOT_SCRIPT}")
    logger.info(f"  Heartbeat файл:    {HEARTBEAT_FILE}")
    logger.info(f"  Таймаут heartbeat: {HEARTBEAT_TIMEOUT}с")
    logger.info(f"  Интервал проверки: {CHECK_INTERVAL}с")
    logger.info(f"  Макс. перезапусков: {MAX_RESTARTS}")
    logger.info(f"  Cooldown:          {COOLDOWN_PERIOD}с")
    logger.info("=" * 50)

    # Обрабатываем сигналы для чистого завершения
    signal.signal(signal.SIGTERM, handle_shutdown)
    signal.signal(signal.SIGINT, handle_shutdown)

    # Первый запуск бота
    bot_process = start_bot()

    # Даём боту время на старт перед первой проверкой heartbeat
    logger.info(f"Жду {HEARTBEAT_TIMEOUT}с для первого старта бота...")
    time.sleep(HEARTBEAT_TIMEOUT)

    while True:
        try:
            process_alive = is_bot_alive(bot_process)
            hb_status = check_heartbeat()

            needs_restart = False
            reason = ""

            if not process_alive:
                exit_code = bot_process.returncode if bot_process else "N/A"
                needs_restart = True
                reason = f"Процесс бота завершился (exit code: {exit_code})"

            elif hb_status == "stale":
                last_hb = get_last_heartbeat()
                age = time.time() - last_hb if last_hb else float('inf')
                needs_restart = True
                reason = f"Heartbeat устарел ({age:.0f}с назад, лимит {HEARTBEAT_TIMEOUT}с)"

            elif hb_status == "missing":
                needs_restart = True
                reason = "Heartbeat файл не найден"

            if needs_restart:
                logger.warning(f"Проблема: {reason}")

                # Проверяем cooldown
                if restart_count >= MAX_RESTARTS:
                    elapsed = time.time() - last_restart_time
                    if elapsed < COOLDOWN_PERIOD:
                        wait = COOLDOWN_PERIOD - elapsed
                        logger.error(
                            f"Достигнут лимит перезапусков ({MAX_RESTARTS}). "
                            f"Пауза {wait:.0f}с..."
                        )
                        time.sleep(wait)
                    restart_count = 0

                # Перезапуск
                stop_bot(bot_process)

                # Удаляем старый heartbeat
                if os.path.exists(HEARTBEAT_FILE):
                    os.remove(HEARTBEAT_FILE)

                logger.info(f"Перезапуск бота (попытка #{restart_count + 1})...")
                bot_process = start_bot()

                # Даём время на старт
                time.sleep(HEARTBEAT_TIMEOUT)
            else:
                # Всё хорошо — сбрасываем счётчик перезапусков
                restart_count = 0

            time.sleep(CHECK_INTERVAL)

        except Exception as e:
            logger.error(f"Ошибка в watchdog: {e}", exc_info=True)
            time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()