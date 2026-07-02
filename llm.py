import os
from dotenv import load_dotenv

load_dotenv()

from langchain_openai import ChatOpenAI
from langchain_core.prompts import PromptTemplate

#Инициализируем модель
llm = ChatOpenAI(
    model="gpt-4o-mini",
    temperature=0.7,
    api_key=os.getenv("OPENAI_API_KEY"),
)

#Шаблон на генерацию вопроса
generate_prompt = PromptTemplate(input_variables=["topic", "history"],
    template="""Ты — экзаменатор. Придумай один вопрос по теме "{topic}" для проверки знаний.
ВАЖНО: Не повторяй вопросы, которые уже были заданы. Вот список предыдущих вопросов:
{history}    

Вопрос должен быть чётким и коротким. Напиши только сам вопрос, без лишнего текста.""")

#Шаблон на проверку ответа
check_prompt = PromptTemplate(
    input_variables=["question", "user_answer"],
    template="""Ты — строгий, но добрый преподаватель.
    Вопрос: {question}
    Ответ студента: {user_answer}
    
    Оцени ответ: правильно или неправильно, и дай краткое пояснение (1-2 предложения).
    Формат ответа:
    ✅ Правильно / ❌ Неправильно
    Пояснение: ...""")

# Создаём цепочки (Chain) для удобного вызова
generate_chain = generate_prompt | llm
check_chain = check_prompt | llm

# Асинхронные функции-обёртки для удобства использования в хэндлерах
async def generate_question(topic: str, history: list[str]) -> str:
    """Генерирует вопрос, учитывая историю"""
    # Если истории нет, пишем что список пуст
    history_str = "\n".join(f"- {q}" for q in history) if history else "Список пуст (это первый вопрос)"

    """Генерирует вопрос по теме через OpenAI"""
    response = await generate_chain.ainvoke({"topic": topic, "history": history_str})
    return response.content.strip()

async def check_answer(question: str, user_answer: str) -> str:
    """Проверяет ответ пользователя через OpenAI"""
    response = await check_chain.ainvoke({
        "question": question,
        "user_answer": user_answer
    })
    return response.content.strip()