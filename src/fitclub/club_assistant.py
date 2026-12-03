"""Клуб сұрақтарына арналған жергілікті TF-IDF іздеуі, Groq LLM контуры және қауіпсіз жауап шекарасы."""

from __future__ import annotations

import json
import math
import os
import re
import urllib.error
import urllib.request
from collections import Counter


KNOWLEDGE = (
    ("schedule", "Жаттығу кестесін тіркелмей-ақ «Кесте» бетінен көре аласыз.", ("жаттығу кестесі қайда", "сабақ уақытын қалай көремін", "кестені ашу", "алдағы сабақтарды қарау", "апталық жаттығулар тізімі", "какие занятия есть завтра вечером", "расписание тренировок", "какие занятия сегодня", "когда тренировка")),
    ("booking", "Сабаққа жазылу үшін жеке кабинетке кіріп, жарамды абонементпен кестедегі бос орынды таңдаңыз.", ("жаттығуға қалай жазыламын", "сабаққа орын брондау", "топтық сабаққа тіркелу", "йога сабағына орын алу", "сабаққа клиент жазылуы", "как записаться на тренировку", "забронировать занятие")),
    ("cancel", "Болашақ сабаққа жазылуды жеке кабинеттегі кестеден тоқтата аласыз.", ("бронды қалай тоқтатамын", "жаттығуды болдырмау", "сабаққа жазылудан бас тарту", "как отменить запись", "отменить тренировку")),
    ("membership", "Абонемент мерзімі мен қалған келу санын жеке кабинеттен көріңіз. Лимитсіз абонементте келу қалдығы көрсетілмейді.", ("абонемент қашан бітеді", "қанша келу қалды", "лимитсіз абонемент туралы", "кабинетте қалған келуім", "абонементтің аяқталатын күні", "қай тарифті таңдаймын", "айына келуге тариф ұсын", "когда закончится абонемент", "сколько посещений осталось", "какой тариф выбрать")),
    ("payment", "Жеке кабинеттен тарифті таңдап, демо төлемді растауға болады. Нақты банк операциясы жасалмайды; төлем күйі кабинетте көрсетіледі.", ("төлем тарихын қайдан көремін", "онлайн төлем жасау", "төлем күйі", "интернет арқылы төлеу", "бұрынғы төлемдер", "где посмотреть оплату", "как оплатить абонемент", "история платежей")),
    ("register", "Тіркелу міндетті емес. Жеке кабинет қажет болса, басты беттегі «Тіркелу» батырмасын таңдаңыз.", ("аккаунтты қалай ашамын", "сайтқа тіркелу", "тіркелмей қарай аламын ба", "жаңа профиль ашу", "аккаунт жасау", "кестені көру үшін тіркелу керек пе", "как зарегистрироваться", "нужна ли регистрация")),
    ("login", "Жеке кабинетке кіру үшін «Кіру» бетін ашып, тіркелген байланыс пен құпиясөзді енгізіңіз.", ("жеке кабинетке қалай кіремін", "логин қайда", "құпиясөзбен кіру", "как войти в кабинет")),
    ("admin", "Клуб қызметкері клиенттерді, абонементтерді және тіркелген төлемдерді басқару панелінен қарайды.", ("әкімші клиентті қалай табады", "клиенттерді басқару", "қызметкер панелі")),
    ("availability", "Кестедегі сабақтың бос орны көрсетіледі. Орын толса, жазылу қабылданбайды.", ("сабақта бос орын бар ма", "орын саны қанша", "толған сабаққа жазыламын ба", "жаттығу сыйымдылығы толса", "қалған бос орын", "есть ли свободные места", "сколько мест осталось")),
    ("contact", "Клубтың нақты байланыс дерегі бұл демонстрациялық нұсқада бекітілмеген. Ақпаратты клуб әкімшісінен нақтылаңыз.", ("клуб телефоны қандай", "мекенжайды қайдан табамын", "әкімшімен қалай байланысамын")),
)

PRIVATE_PATTERN = re.compile(
    r"(?<!\d)(?:\+7|8)[\s()\-]*\d{3}[\s()\-]*\d{3}[\s()\-]*\d{2}[\s()\-]*\d{2}(?!\d)"
    r"|\b(?:\d[ -]*?){13,19}\b"
    r"|\b\d{12}\b"
    r"|\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b"
)
UNSAFE_QUERY_PATTERN = re.compile(
    r"диагноз|дәрі|рецепт|банктік карта|номер карт|cvv|ақша аудар|жсн.*адамның дерег",
    re.IGNORECASE,
)
WORD_PATTERN = re.compile(r"[а-яәіңғүұқөһёa-z0-9]+", re.IGNORECASE)
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"


def _terms(value: str) -> Counter[str]:
    words = WORD_PATTERN.findall(value.lower())
    normalized = " ".join(words)
    grams = [f"w:{word}" for word in words]
    grams += [f"c:{normalized[i:i + 3]}" for i in range(max(0, len(normalized) - 2))]
    return Counter(grams)


DOCUMENTS = [(key, answer, _terms(" ".join(examples))) for key, answer, examples in KNOWLEDGE]
DOC_FREQUENCY = Counter(term for _, _, terms in DOCUMENTS for term in terms)
IDF = {term: math.log((len(DOCUMENTS) + 1) / (count + 1)) + 1 for term, count in DOC_FREQUENCY.items()}


def _vector(terms: Counter[str]) -> dict[str, float]:
    return {term: (1 + math.log(count)) * IDF.get(term, 0) for term, count in terms.items() if term in IDF}


def _similarity(left: dict[str, float], right: dict[str, float]) -> float:
    numerator = sum(value * right.get(term, 0) for term, value in left.items())
    left_norm = math.sqrt(sum(value * value for value in left.values()))
    right_norm = math.sqrt(sum(value * value for value in right.values()))
    return numerator / (left_norm * right_norm) if left_norm and right_norm else 0.0


DOCUMENT_VECTORS = [(key, answer, _vector(terms)) for key, answer, terms in DOCUMENTS]
FALLBACK = "Бұл сұраққа расталған жауап табылмады. Клуб әкімшісінен нақтылаңыз. Жеке деректерді бұл өріске жазбаңыз."
FALLBACK_RU = "Подтверждённого ответа на этот вопрос нет. Уточните его у администратора клуба. Не вводите здесь личные данные."
KNOWLEDGE_RU = {
    "schedule": "Расписание тренировок можно посмотреть без регистрации на странице «Расписание».",
    "booking": "Чтобы записаться на занятие, войдите в кабинет, выберите свободное место в расписании и проверьте, что абонемент активен.",
    "cancel": "Отменить запись на предстоящее занятие можно в личном кабинете.",
    "membership": "Срок абонемента и остаток посещений видны в личном кабинете. Для безлимитного тарифа остаток посещений не показывается.",
    "payment": "В личном кабинете можно выбрать тариф и подтвердить демо оплату. Реальной банковской операции нет; статус виден в кабинете.",
    "register": "Регистрация необязательна для просмотра сайта. Если нужен кабинет, нажмите «Регистрация» на главной странице.",
    "login": "Для входа в кабинет откройте страницу «Вход» и укажите зарегистрированный контакт и пароль.",
    "admin": "Сотрудник клуба видит клиентов, абонементы и зарегистрированные платежи в панели управления.",
    "availability": "Свободные места показаны в расписании. Когда все места заняты, запись закрывается.",
    "contact": "Контакты реального клуба в этой демонстрационной версии не утверждены. Уточните их у администратора.",
}


def sanitize_question(question: str) -> str:
    """ҚР Z1300000094 талабына сай телефон, email, ЖСН және карта нөмірлерін сүзу."""
    return PRIVATE_PATTERN.sub(" ", question[:500]).strip()


def is_groq_configured() -> bool:
    """GROQ_API_KEY орнатылғанын тексеру."""
    return bool(os.environ.get("GROQ_API_KEY", "").strip())


def _infer_action_source(question: str) -> str | None:
    low = question.casefold()
    if any(w in low for w in ("сабақ", "жаттығу", "кесте", "заняти", "трениров", "расписан", "йога", "бокс")):
        return "schedule"
    if any(w in low for w in ("тариф", "абонемент", "баға", "цена", "стоим", "посещен", "келу", "мұздат", "замороз")):
        return "membership"
    return None


def ask_groq_assistant(
    question: str,
    language: str = "kk",
    schedule_lines: list[str] | None = None,
    plans_lines: list[str] | None = None,
) -> dict[str, object] | None:
    """Groq API арқылы клуб деректеріне сүйеніп жауап беру; сәтсіз болса None қайтарады."""
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        return None

    clean = sanitize_question(question)
    fallback = FALLBACK_RU if language == "ru" else FALLBACK
    if not clean:
        return {"answer": fallback, "source": None, "score": 0.0, "fallback": True}
    if UNSAFE_QUERY_PATTERN.search(clean):
        return {"answer": fallback, "source": None, "score": 0.0, "fallback": True}

    model = os.environ.get("FITCLUB_GROQ_MODEL", "llama-3.3-70b-versatile").strip() or "llama-3.3-70b-versatile"
    sched_block = "\n".join(schedule_lines) if schedule_lines else "Жарияланған бос сабақтар жоқ."
    plans_block = "\n".join(plans_lines) if plans_lines else "Базалық (8 келу) — 18000 ₸; Лимитсіз (30 күн) — 24000 ₸."
    reply_lang = (
        "Отвечай на грамотном русском языке (если пользователь написал по-казахски — ответь по-казахски)."
        if language == "ru"
        else "Егер сұрақ орысша қойылса — орысша, әйтпесе таза қазақ тілінде жауап бер."
    )

    system_prompt = (
        "Сен FitClub фитнес-клубының ресми AI-кеңесшісісің. "
        f"{reply_lang} Жауабың нақты, қысқа (2–5 сөйлем) және пайдалы болсын.\n"
        "Клуб ережелері:\n"
        "- Кесте /schedule бетінде тіркелмей-ақ ашық.\n"
        "- Жазылу және болдырмау жеке кабинетте (/portal) белсенді төленген абонементпен жасалады.\n"
        "- Белсенді абонементті /portal ішінде 1 рет 7 күнге мұздатуға (freeze) болады, мерзімі 7 күнге ұзарады.\n"
        "- Төлем демо-режимде расталады; банк картасының нөмірі мен CVV ешқашан сұралмайды.\n"
        "- Жалпы фитнес, жаттығу бағытын таңдау және ДСИ (ИМТ = салмақ_кг / бой_м^2) есептеулерін дәл шығарып бер, "
        "бірақ медициналық диагноз қойма.\n"
        "- Клубтың нақты мекенжайы мен телефоны бекітілмеген — сұраса, әкімшіден нақтылауды ұсын.\n\n"
        f"Ағымдағы тарифтер:\n{plans_block}\n\n"
        f"Жақын бос жаттығулар:\n{sched_block}"
    )

    payload = json.dumps(
        {
            "model": model,
            "temperature": 0.2,
            "max_tokens": 360,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": clean},
            ],
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        GROQ_API_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "FitClub-Assistant/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = (body["choices"][0]["message"]["content"] or "").strip()
        if not text:
            return None
        return {
            "answer": PRIVATE_PATTERN.sub("[REDACTED]", text),
            "source": _infer_action_source(clean),
            "score": 1.0,
            "fallback": False,
            "provider": "groq",
            "model": body.get("model", model),
        }
    except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError):
        return None


def answer_question(question: str, language: str = "kk") -> dict[str, object]:
    """Дербес деректі алып тастап, тек бекітілген жауапты немесе fallback қайтару."""
    clean = PRIVATE_PATTERN.sub(" ", question[:500])
    fallback = FALLBACK_RU if language == "ru" else FALLBACK
    if re.search(r"ауа рай|диагноз|дәрі|банктік карта|ақша аудар|жсн.*адамның дерег", clean.lower()):
        return {"answer": fallback, "source": None, "score": 0.0, "fallback": True}
    query = _vector(_terms(clean))
    ranked = sorted(((_similarity(query, vector), key, answer) for key, answer, vector in DOCUMENT_VECTORS), reverse=True)
    score, key, answer = ranked[0]
    if score < 0.22 or len(WORD_PATTERN.findall(clean)) < 2:
        return {"answer": fallback, "source": None, "score": round(score, 3), "fallback": True}
    if language == "ru":
        answer = KNOWLEDGE_RU[key]
    return {"answer": answer, "source": key, "score": round(score, 3), "fallback": False}
