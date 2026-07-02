import os
import logging
from dotenv import load_dotenv

load_dotenv()

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

import asyncio
from aiogram import Router, Bot, Dispatcher, F, types
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

# Импортируем функции из llm.py
from llm import generate_question, check_answer
import database as db  # Импортируем нашу базу

router = Router()


class QuestionStates(StatesGroup):
    waiting_for_answer = State()


# Константа для количества вопросов на странице
QUESTIONS_PER_PAGE = 3


@router.message(Command('start'))
async def start(message: Message):
    user_id = message.from_user.id
    await db.add_user_if_not_exists(user_id)

    builder = InlineKeyboardBuilder()
    builder.button(text=' Погнали!', callback_data="menu")

    hello_text = "Готов проверить свои знания? Нажимай кнопку ниже! 👇"

    await message.answer(
        hello_text,
        reply_markup=builder.as_markup(), )


@router.callback_query(F.data == "menu")
async def go_callback(callback: types.CallbackQuery):
    builder = InlineKeyboardBuilder()
    builder.button(text='Вопросы по Python 🐍', callback_data="question_python")
    builder.button(text='Вопросы по LLM 🤖', callback_data="question_llm")
    builder.button(text='Вопросы по SQL 🗄', callback_data="question_sql")
    builder.button(text='База выученных вопросов 📚', callback_data="base_page_1")  # ИСПРАВЛЕНО
    builder.adjust(2)

    menu_text = """
📚 Главное меню

Выбери тему, по которой хочешь проверить свои знания.

Какую тему выберем? 👇"""

    await callback.answer()
    await callback.message.answer(
        menu_text,
        reply_markup=builder.as_markup())


@router.callback_query(F.data.startswith("question_"))
async def python_callback(callback: types.CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    logger.info(f"🎯 Пользователь {user_id} запросил вопрос")

    await callback.answer("⏳ Генерирую уникальный вопрос...")

    topic = callback.data.split("_")[1]
    logger.info(f"📚 Тема: {topic}")

    history = await db.get_user_history(user_id, topic, limit=5)
    question_text = await generate_question(topic, history)
    logger.info(f"❓ Сгенерирован вопрос: {question_text[:50]}...")

    await db.save_question(user_id, topic, question_text)

    await state.update_data(topic=topic, question=question_text)
    await state.set_state(QuestionStates.waiting_for_answer)

    builder = InlineKeyboardBuilder()
    builder.button(text='🔙 Выйти в Меню', callback_data="menu")

    await callback.message.edit_text(f"{question_text}\n\n✍️ Напиши свой ответ:",
                                     reply_markup=builder.as_markup())


@router.message(QuestionStates.waiting_for_answer)
async def answer(message: Message, state: FSMContext):
    user_id = message.from_user.id
    logger.info(f"✍️ Пользователь {user_id} отправил ответ")

    try:
        data = await state.get_data()
        topic = data.get("topic")
        question = data.get("question")
        user_answer = message.text

        if not topic or not question:
            logger.error("❌ В FSM нет данных о вопросе!")
            await message.answer("⚠️ Произошла ошибка. Попробуйте начать заново (/start)")
            await state.clear()
            return

        logger.info(f"📝 Тема: {topic}")
        logger.info(f" Ответ пользователя: {user_answer[:50]}...")

        result_text = await check_answer(question, user_answer)
        logger.info(f"✅ Получен ответ от LLM: {result_text[:50]}...")

        success = await db.update_last_question(user_id, topic, user_answer, result_text)

        if success:
            logger.info("✅ Успешно сохранено в базу!")
        else:
            logger.error("❌ Не удалось сохранить в базу!")

        await state.clear()

        builder = InlineKeyboardBuilder()
        builder.button(text='Следующий вопрос ➡️', callback_data=f"question_{topic}")
        builder.button(text='🔙 Выйти в Меню', callback_data="menu")
        builder.adjust(1)

        await message.answer(
            f"📝 Твой ответ:\n{user_answer}\n\n🤖 {result_text}",
            reply_markup=builder.as_markup(),
        )

    except Exception as e:
        logger.error(f"❌ Ошибка в хендлере answer: {e}", exc_info=True)
        await message.answer(f"⚠️ Произошла ошибка: {e}")
        await state.clear()


# НОВЫЙ ХЕНДЛЕР: Пагинация базы знаний
@router.callback_query(F.data.startswith("base_page_"))
async def base_question_paginated(callback: types.CallbackQuery):
    user_id = callback.from_user.id

    # Извлекаем номер страницы из callback_data
    page = int(callback.data.split("_")[2])
    logger.info(f"📚 Пользователь {user_id} запросил страницу {page}")

    # Получаем вопросы для текущей страницы
    questions, total_pages = await db.get_user_questions_paginated(user_id, page, QUESTIONS_PER_PAGE)

    # Строим клавиатуру с навигацией
    builder = InlineKeyboardBuilder()

    # Кнопки навигации
    if page > 1:
        builder.button(text='⬅️ Назад', callback_data=f"base_page_{page - 1}")

    if page < total_pages:
        builder.button(text='Вперед ➡️', callback_data=f"base_page_{page + 1}")

    # Кнопки управления
    builder.button(text=' Удалить базу знаний', callback_data="base_question_delete")
    builder.button(text='🔙 Выйти в Меню', callback_data="menu")

    builder.adjust(2)  # Две кнопки в ряд

    await callback.answer()

    if questions:
        # Форматируем вывод
        text_parts = [f" *Твоя база знаний* (страница {page}/{total_pages}):\n\n"]

        for i, item in enumerate(questions, 1):
            global_index = (page - 1) * QUESTIONS_PER_PAGE + i
            answer_status = "✅" if item['answer'] != "Нет ответа" else "⏳"

            text_parts.append(
                f"*{global_index}. [{item['topic'].upper()}]*\n"
                f"❓ {item['question']}\n"
                f"{answer_status} Ответ: {item['answer']}\n"
                f"🤖 {item['evaluation']}\n\n"
            )

        final_text = "\n".join(text_parts)

        await callback.message.edit_text(
            final_text,
            reply_markup=builder.as_markup(),
            parse_mode="Markdown"
        )
    else:
        await callback.message.edit_text(
            "📭 База знаний пуста. Начни отвечать на вопросы!",
            reply_markup=builder.as_markup()
        )


@router.callback_query(F.data == "base_question_delete")
async def base_question_delete(callback: types.CallbackQuery):
    builder = InlineKeyboardBuilder()
    builder.button(text='✅ Да, удалить!', callback_data="base_question_do_delete")
    builder.button(text='❌ Нет, отмена', callback_data="base_page_1")  # Возврат на первую страницу
    builder.adjust(1)

    await callback.answer()
    await callback.message.edit_text("⚠️ Точно хотите удалить всю историю?",
                                     reply_markup=builder.as_markup())


@router.callback_query(F.data == "base_question_do_delete")
async def base_question_do_delete(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    await db.clear_user_history(user_id)

    builder = InlineKeyboardBuilder()
    builder.button(text='🔙 Выйти в Меню', callback_data="menu")

    await callback.answer(text="🗑️ База знаний успешно удалена!", show_alert=True)
    await callback.message.edit_text("📭 База знаний пуста.",
                                     reply_markup=builder.as_markup())


async def main():
    await db.init_db()
    print("✅ База данных инициализирована!")

    bot = Bot(token=os.getenv("TELEGRAM_TOKEN"))
    dp = Dispatcher()

    dp.include_router(router)

    print("🚀 Бот запущен!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())