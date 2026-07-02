import datetime
import logging
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy import BigInteger, String, Text, DateTime, func, select, delete

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Создаем асинхронный движок
engine = create_async_engine("sqlite+aiosqlite:///bot_database.db", echo=True)

# Фабрика сессий
async_session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


# --- БАЗОВЫЙ КЛАСС И МОДЕЛИ ---
class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, unique=True)


class QuestionHistory(Base):
    __tablename__ = "question_history"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    topic: Mapped[str] = mapped_column(String(50))
    question_text: Mapped[str] = mapped_column(Text)
    user_answer: Mapped[str] = mapped_column(Text, nullable=True)
    llm_evaluation: Mapped[str] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=func.now())


# --- ФУНКЦИИ ИНИЦИАЛИЗАЦИИ ---
async def init_db():
    """Создает таблицы в базе данных, если их нет"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("✅ База данных инициализирована")


# --- CRUD ОПЕРАЦИИ ---

async def add_user_if_not_exists(user_id: int):
    """Добавляет пользователя, если его еще нет в базе"""
    async with async_session_maker() as session:
        user = await session.get(User, user_id)
        if not user:
            session.add(User(user_id=user_id))
            await session.commit()
            logger.info(f"➕ Добавлен новый пользователь: {user_id}")


async def get_user_history(user_id: int, topic: str, limit: int = 5) -> list[str]:
    """Получает последние N вопросов пользователя по теме"""
    async with async_session_maker() as session:
        query = (
            select(QuestionHistory.question_text)
            .where(QuestionHistory.user_id == user_id, QuestionHistory.topic == topic)
            .order_by(QuestionHistory.created_at.desc())
            .limit(limit)
        )
        result = await session.execute(query)
        questions = [row[0] for row in result.all()]
        logger.info(f"📚 Найдено {len(questions)} предыдущих вопросов для пользователя {user_id}")
        return questions


async def save_question(user_id: int, topic: str, question_text: str) -> int:
    """Сохраняет новый заданный вопрос в базу и возвращает ID записи"""
    async with async_session_maker() as session:
        new_record = QuestionHistory(
            user_id=user_id,
            topic=topic,
            question_text=question_text
        )
        session.add(new_record)
        await session.commit()
        await session.refresh(new_record)  # Обновляем объект, чтобы получить ID

        logger.info(f"💾 Сохранен вопрос для пользователя {user_id} по теме {topic}, ID записи: {new_record.id}")

        # ПРОВЕРКА: сразу ищем эту запись
        check_query = select(QuestionHistory).where(QuestionHistory.id == new_record.id)
        check_result = await session.execute(check_query)
        found = check_result.scalar_one_or_none()

        if found:
            logger.info(f"✅ Проверка: запись с ID {new_record.id} найдена в базе")
        else:
            logger.error(f"❌ Проверка: запись с ID {new_record.id} НЕ найдена после сохранения!")

        return new_record.id


async def update_last_question(user_id: int, topic: str, user_answer: str, evaluation: str):
    """Обновляет последний вопрос ответом и проверкой"""
    logger.info(f"🔄 Попытка обновить последний вопрос для пользователя {user_id}, тема {topic}")

    async with async_session_maker() as session:
        # Сначала посмотрим ВСЕ вопросы этого пользователя
        all_query = select(QuestionHistory).where(QuestionHistory.user_id == user_id)
        all_result = await session.execute(all_query)
        all_questions = all_result.scalars().all()

        logger.info(f"📊 Всего вопросов в базе для пользователя {user_id}: {len(all_questions)}")
        for q in all_questions:
            logger.info(f"   - ID: {q.id}, topic: {q.topic}, question: {q.question_text[:30]}...")

        # Теперь ищем по теме
        query = (
            select(QuestionHistory)
            .where(QuestionHistory.user_id == user_id, QuestionHistory.topic == topic)
            .order_by(QuestionHistory.created_at.desc())
            .limit(1)
        )
        result = await session.execute(query)
        last_question = result.scalar_one_or_none()

        if last_question:
            logger.info(f"✅ Найден вопрос для обновления (ID: {last_question.id})")
            logger.info(f"📝 Ответ: {user_answer[:50]}...")
            last_question.user_answer = user_answer
            last_question.llm_evaluation = evaluation
            await session.commit()
            logger.info("✅ Вопрос успешно обновлен в базе!")
            return True
        else:
            logger.error(f"❌ Не найден вопрос для пользователя {user_id} по теме {topic}")
            return False


async def get_all_user_questions(user_id: int) -> list[dict]:
    """Получает всю историю вопросов пользователя для отображения в меню"""
    async with async_session_maker() as session:
        query = (
            select(QuestionHistory)
            .where(QuestionHistory.user_id == user_id)
            .order_by(QuestionHistory.created_at.desc())
        )
        result = await session.execute(query)
        records = result.scalars().all()

        logger.info(f"📊 Найдено {len(records)} вопросов для пользователя {user_id}")

        return [
            {
                "topic": rec.topic,
                "question": rec.question_text,
                "answer": rec.user_answer or "Нет ответа",
                "evaluation": rec.llm_evaluation or "Не проверено"
            }
            for rec in records
        ]


async def clear_user_history(user_id: int):
    """Удаляет всю историю конкретного пользователя"""
    async with async_session_maker() as session:
        query = delete(QuestionHistory).where(QuestionHistory.user_id == user_id)
        result = await session.execute(query)
        await session.commit()
        logger.info(f"🗑️ Удалено {result.rowcount} записей для пользователя {user_id}")


async def get_user_questions_paginated(user_id: int, page: int = 1, per_page: int = 3) -> tuple[list[dict], int]:
    """
    Получает вопросы с пагинацией
    Возвращает: (список вопросов на странице, общее количество страниц)
    """
    async with async_session_maker() as session:
        # Сначала считаем общее количество записей
        count_query = select(func.count(QuestionHistory.id)).where(QuestionHistory.user_id == user_id)
        count_result = await session.execute(count_query)
        total_records = count_result.scalar() or 0

        total_pages = max(1, (total_records + per_page - 1) // per_page)  # Округление вверх

        if total_records == 0:
            return [], 0

        # Получаем вопросы для текущей страницы
        offset = (page - 1) * per_page
        query = (
            select(QuestionHistory)
            .where(QuestionHistory.user_id == user_id)
            .order_by(QuestionHistory.created_at.desc())
            .limit(per_page)
            .offset(offset)
        )
        result = await session.execute(query)
        records = result.scalars().all()

        logger.info(f"📊 Страница {page}/{total_pages}, найдено {len(records)} вопросов")

        questions = [
            {
                "topic": rec.topic,
                "question": rec.question_text,
                "answer": rec.user_answer or "Нет ответа",
                "evaluation": rec.llm_evaluation or "Не проверено"
            }
            for rec in records
        ]

        return questions, total_pages