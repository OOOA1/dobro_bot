import asyncio
import logging
import time
import os
import signal
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
import random
from dotenv import load_dotenv

# ===== НАСТРОЙКА =====
load_dotenv()
API_TOKEN = os.environ.get("BOT_TOKEN")
if not API_TOKEN:
    raise ValueError("BOT_TOKEN не задан! Проверьте .env файл.")
bot = Bot(token=API_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("bot.log", encoding="utf-8")
    ]
)
logger = logging.getLogger(__name__)

# ===== HEARTBEAT =====
HEARTBEAT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "heartbeat.txt")
HEARTBEAT_INTERVAL = 10  # секунд между heartbeat


async def heartbeat_loop():
    """Фоновая задача: обновляет файл heartbeat каждые N секунд"""
    while True:
        try:
            with open(HEARTBEAT_FILE, "w") as f:
                f.write(str(time.time()))
            logger.debug("Heartbeat updated")
        except Exception as e:
            logger.error(f"Heartbeat write error: {e}")
        await asyncio.sleep(HEARTBEAT_INTERVAL)


# ===== ХРАНЕНИЕ ДАННЫХ ИГРОКОВ =====
user_games = {}  # {user_id: game_data}


class GameData:
    """Класс для хранения состояния игры одного пользователя"""
    def __init__(self):
        self.name = ""
        self.age = 14
        self.week = 1
        self.money = 500
        self.study = 70
        self.energy = 70
        self.mood = 70
        self.awaiting_name = False


class GameStates(StatesGroup):
    """Состояния FSM"""
    playing = State()
    shopping = State()


# ===== КЛАВИАТУРЫ =====
def get_main_keyboard():
    """Клавиатура основного меню"""
    buttons = [
        [types.KeyboardButton(text="1 📃 Раздавать листовки")],
        [types.KeyboardButton(text="2 📱 Вести соцсети")],
        [types.KeyboardButton(text="3 💻 Фриланс")],
        [types.KeyboardButton(text="4 📚 Учиться в школе")],
        [types.KeyboardButton(text="5 🛌 Отдохнуть")],
        [types.KeyboardButton(text="6 🛍 Купить что-то")],
        [types.KeyboardButton(text="0 ❌ Закончить игру")]
    ]
    return types.ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True)


def get_shop_keyboard():
    """Клавиатура магазина"""
    buttons = [
        [types.KeyboardButton(text="1 🍔 Вкусная еда (300 ₽)")],
        [types.KeyboardButton(text="2 🎮 Игра/подписка (1000 ₽)")],
        [types.KeyboardButton(text="3 👕 Одежда (2000 ₽)")],
        [types.KeyboardButton(text="↪ Назад в меню")]
    ]
    return types.ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True)


# ===== ИГРОВАЯ ЛОГИКА =====
def process_game_week(game, choice):
    """Обрабатывает выбор игрока за неделю"""
    message = ""

    if choice == "1":  # Листовки
        game.money += 300
        game.energy -= 10
        game.mood -= 5
        message = f"{game.name}, ты раздавал листовки и заработал 300 ₽."

    elif choice == "2":  # Соцсети
        result = random.choice(["успех", "провал"])
        game.energy -= 10
        if result == "успех":
            game.money += 1000
            game.mood += 10
            message = "Успех! Ты заработал 1000 ₽."
        else:
            game.money += 200
            game.mood -= 5
            message = "Особого роста нет. Ты получил 200 ₽."

    elif choice == "3":  # Фриланс
        result = random.choice(["успех", "провал"])
        game.energy -= 15
        if result == "успех":
            game.money += 1500
            game.mood += 5
            message = "Много клиентов! Ты заработал 1500 ₽."
        else:
            message = "Клиентов не было. Ты ничего не заработал."

    elif choice == "4":  # Школа
        game.study += 10
        game.energy -= 5
        game.mood -= 5
        message = f"{game.name}, ты уделил время школе. Оценки улучшились."

    elif choice == "5":  # Отдых
        game.energy += 15
        game.mood += 10
        message = f"{game.name}, ты отдохнул и восстановил силы."

    elif choice == "6":  # Магазин
        return "shop"

    # Карманные деньги каждый день
    game.money += 500

    # Проверка последствий
    if game.energy < 30:
        game.study -= 10
        message += "\n\n⚠ Ты сильно устал. Учёба пострадала."

    if game.study < 40:
        game.mood -= 10
        message += "\n\n👨‍👩‍👦 Родителей вызвали в школу. Настроение падает."

    # Ограничение значений
    game.energy = max(0, min(100, game.energy))
    game.mood = max(0, min(100, game.mood))
    game.study = max(0, min(100, game.study))

    # Переход на новую неделю/год
    game.week += 1
    if game.week > 5:
        game.age += 1
        game.week = 1
        message += f"\n\n🎉 Тебе исполнилось {game.age} лет!"

        if game.age == 15:
            message += "\n\nНовые хотелки:\n• Чаще гулять с друзьями\n• Нужны деньги на развлечения"
        elif game.age == 16:
            message += "\n\nНовые проблемы:\n• Хочется нормальную одежду\n• Нужно откладывать деньги\n• Давит школа и экзамены"
        elif game.age == 17:
            message += "\n\nТы почти взрослый:\n• Думаешь о будущем\n• Нужны деньги на большие цели"

    return message


def get_status_message(game):
    """Формирует строку со статусом игрока"""
    return (
        f"📊 Статус {game.name}:\n"
        f"Возраст: {game.age} лет | Неделя: {game.week}\n"
        f"💰 Деньги: {game.money} ₽\n"
        f"📚 Учёба: {game.study}/100\n"
        f"⚡ Энергия: {game.energy}/100\n"
        f"😊 Настроение: {game.mood}/100\n"
        f"\nЧто будешь делать на этой неделе?"
    )


def process_shopping(game, choice):
    """Обрабатывает покупки в магазине"""
    if choice == "1" and game.money >= 300:
        game.money -= 300
        game.mood += 5
        return "🍔 Ты купил вкусную еду. Настроение +5!"
    elif choice == "2" and game.money >= 1000:
        game.money -= 1000
        game.mood += 15
        return "🎮 Ты купил игру или подписку. Настроение +15!"
    elif choice == "3" and game.money >= 2000:
        game.money -= 2000
        game.mood += 20
        return "👕 Ты купил новую одежду. Настроение +20!"
    else:
        return "❌ Не хватает денег или неверный выбор."


# ===== ОБРАБОТЧИКИ СООБЩЕНИЙ =====
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    """Начало игры"""
    user_id = message.from_user.id

    game = GameData()
    user_games[user_id] = game
    game.awaiting_name = True

    await message.answer(
        "🎮 Добро пожаловать в игру 'Финансовая грамотность'!\n\n"
        "Ты школьник с 500 ₽ карманных денег в неделю.\n"
        "Этого не хватает, поэтому нужно подрабатывать.\n\n"
        "Как тебя зовут?",
        reply_markup=types.ReplyKeyboardRemove()
    )
    await state.set_state(GameStates.playing)


@dp.message(Command("status"))
async def cmd_status(message: types.Message):
    """Показать текущий статус"""
    user_id = message.from_user.id
    if user_id not in user_games:
        await message.answer("❌ У вас нет активной игры. Начните игру командой /start")
        return

    game = user_games[user_id]
    await message.answer(get_status_message(game), reply_markup=get_main_keyboard())


@dp.message(GameStates.playing)
async def handle_game_input(message: types.Message, state: FSMContext):
    """Обработка основного игрового процесса"""
    user_id = message.from_user.id

    if user_id not in user_games:
        await message.answer("❌ Игра не найдена. Используйте /start")
        return

    game = user_games[user_id]
    text = message.text.strip()

    # Если ожидаем имя
    if game.awaiting_name:
        game.name = text if text else "Игрок"
        game.awaiting_name = False
        await message.answer(
            f"Приятно познакомиться, {game.name}!\n"
            f"Тебе {game.age} лет. Удачи в игре!",
            reply_markup=get_main_keyboard()
        )
        await message.answer(get_status_message(game))
        return

    # Проверка на конец игры
    if text == "0" or text.lower() == "закончить игру":
        final_message = (
            f"🏁 Игра завершена, {game.name}!\n\n"
            f"Итоговые показатели:\n"
            f"• Возраст: {game.age} лет\n"
            f"• Деньги: {game.money} ₽\n"
            f"• Учёба: {game.study}/100\n\n"
        )

        if game.study >= 70:
            final_message += "🎓 Ты готов к поступлению в университет!"
        else:
            final_message += "📚 Ты готов к поступлению в колледж. Учёба далась тяжело."

        final_message += "\n\nНачать заново: /start"

        del user_games[user_id]
        await state.clear()
        await message.answer(final_message, reply_markup=types.ReplyKeyboardRemove())
        return

    # Обработка выбора действия (1-6)
    if text.startswith(("1", "2", "3", "4", "5", "6")):
        choice = text[0]

        if choice == "6":
            await message.answer(
                "🛍 Что ты хочешь купить?",
                reply_markup=get_shop_keyboard()
            )
            await state.set_state(GameStates.shopping)
            return

        result = process_game_week(game, choice)

        if game.age >= 18:
            final_message = (
                f"🎓 {game.name}, ты закончил школу!\n\n"
                f"Итоговые показатели:\n"
                f"• Деньги: {game.money} ₽\n"
                f"• Учёба: {game.study}/100\n\n"
            )

            if game.study >= 70:
                final_message += "🎉 Ты успешно поступил в университет!"
            else:
                final_message += "📘 Ты поступил в колледж."

            final_message += "\n\nНачать заново: /start"

            del user_games[user_id]
            await state.clear()
            await message.answer(final_message, reply_markup=types.ReplyKeyboardRemove())
            return

        await message.answer(result)
        await message.answer(get_status_message(game), reply_markup=get_main_keyboard())
    else:
        await message.answer("Пожалуйста, используйте кнопки меню или введите цифру от 0 до 6")


@dp.message(GameStates.shopping)
async def handle_shopping(message: types.Message, state: FSMContext):
    """Обработка покупок в магазине"""
    user_id = message.from_user.id
    text = message.text.strip()

    if user_id not in user_games:
        await message.answer("❌ Игра не найдена")
        await state.clear()
        return

    game = user_games[user_id]

    if "назад" in text.lower():
        await message.answer("Возвращаемся в главное меню", reply_markup=get_main_keyboard())
        await state.set_state(GameStates.playing)
        await message.answer(get_status_message(game))
        return

    if text.startswith(("1", "2", "3")):
        choice = text[0]
        result = process_shopping(game, choice)
        await message.answer(result, reply_markup=get_main_keyboard())

        game.week += 1
        if game.week > 5:
            game.age += 1
            game.week = 1
            await message.answer(f"\n🎉 Тебе исполнилось {game.age} лет!")

        await state.set_state(GameStates.playing)
        await message.answer(get_status_message(game))
    else:
        await message.answer("Используйте кнопки для выбора покупки")


# ===== ЗАПУСК БОТА =====
async def main():
    """Основная функция запуска"""
    logger.info("Бот запускается...")

    # Запускаем heartbeat в фоне
    asyncio.create_task(heartbeat_loop())
    logger.info(f"Heartbeat запущен (интервал {HEARTBEAT_INTERVAL}с, файл: {HEARTBEAT_FILE})")

    # Записываем PID для watchdog
    pid_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot.pid")
    with open(pid_file, "w") as f:
        f.write(str(os.getpid()))

    try:
        await dp.start_polling(bot)
    finally:
        # Чистим файлы при штатном завершении
        for f in [HEARTBEAT_FILE, pid_file]:
            if os.path.exists(f):
                os.remove(f)


if __name__ == "__main__":
    asyncio.run(main())