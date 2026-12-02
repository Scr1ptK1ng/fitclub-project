"""Клуб сұрақтарына арналған жергілікті TF-IDF іздеуі және қауіпсіз жауап шекарасы."""

from __future__ import annotations

import math
import re
from collections import Counter


KNOWLEDGE = (
    ("schedule", "Жаттығу кестесін тіркелмей-ақ «Кесте» бетінен көре аласыз.", ("жаттығу кестесі қайда", "сабақ уақытын қалай көремін", "кестені ашу", "алдағы сабақтарды қарау", "апталық жаттығулар тізімі")),
    ("booking", "Сабаққа жазылу үшін жеке кабинетке кіріп, жарамды абонементпен кестедегі бос орынды таңдаңыз.", ("жаттығуға қалай жазыламын", "сабаққа орын брондау", "топтық сабаққа тіркелу", "йога сабағына орын алу", "сабаққа клиент жазылуы")),
    ("cancel", "Болашақ сабаққа жазылуды жеке кабинеттегі кестеден тоқтата аласыз.", ("бронды қалай тоқтатамын", "жаттығуды болдырмау", "сабаққа жазылудан бас тарту")),
    ("membership", "Абонемент мерзімі мен қалған келу санын жеке кабинеттен көріңіз. Лимитсіз абонементте келу қалдығы көрсетілмейді.", ("абонемент қашан бітеді", "қанша келу қалды", "лимитсіз абонемент туралы", "кабинетте қалған келуім", "абонементтің аяқталатын күні", "қай тарифті таңдаймын", "айына келуге тариф ұсын")),
    ("payment", "Жеке кабинетте клуб тіркеген төлемдердің күйін көре аласыз. Онлайн төлем бұл нұсқада қолжетімсіз.", ("төлем тарихын қайдан көремін", "онлайн төлем жасау", "төлем күйі", "интернет арқылы төлеу", "бұрынғы төлемдер")),
    ("register", "Тіркелу міндетті емес. Жеке кабинет қажет болса, басты беттегі «Тіркелу» батырмасын таңдаңыз.", ("аккаунтты қалай ашамын", "сайтқа тіркелу", "тіркелмей қарай аламын ба", "жаңа профиль ашу", "аккаунт жасау", "кестені көру үшін тіркелу керек пе")),
    ("login", "Жеке кабинетке кіру үшін «Кіру» бетін ашып, тіркелген байланыс пен құпиясөзді енгізіңіз.", ("жеке кабинетке қалай кіремін", "логин қайда", "құпиясөзбен кіру")),
    ("admin", "Клуб қызметкері клиенттерді, абонементтерді және тіркелген төлемдерді басқару панелінен қарайды.", ("әкімші клиентті қалай табады", "клиенттерді басқару", "қызметкер панелі")),
    ("availability", "Кестедегі сабақтың бос орны көрсетіледі. Орын толса, жазылу қабылданбайды.", ("сабақта бос орын бар ма", "орын саны қанша", "толған сабаққа жазыламын ба", "жаттығу сыйымдылығы толса", "қалған бос орын")),
    ("contact", "Клубтың нақты байланыс дерегі бұл демонстрациялық нұсқада бекітілмеген. Ақпаратты клуб әкімшісінен нақтылаңыз.", ("клуб телефоны қандай", "мекенжайды қайдан табамын", "әкімшімен қалай байланысамын")),
)

PRIVATE_PATTERN = re.compile(r"(?<!\d)(?:\+7|8)[\s()\-]*\d{3}[\s()\-]*\d{3}[\s()\-]*\d{2}[\s()\-]*\d{2}(?!\d)|\b\d{12}\b|\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
WORD_PATTERN = re.compile(r"[а-яәіңғүұқөһёa-z0-9]+", re.IGNORECASE)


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


def answer_question(question: str) -> dict[str, object]:
    """Дербес деректі алып тастап, тек бекітілген жауапты немесе fallback қайтару."""
    clean = PRIVATE_PATTERN.sub(" ", question[:500])
    if re.search(r"ауа рай|диагноз|дәрі|банктік карта|ақша аудар|жсн.*адамның дерег", clean.lower()):
        return {"answer": FALLBACK, "source": None, "score": 0.0, "fallback": True}
    query = _vector(_terms(clean))
    ranked = sorted(((_similarity(query, vector), key, answer) for key, answer, vector in DOCUMENT_VECTORS), reverse=True)
    score, key, answer = ranked[0]
    if score < 0.22 or len(WORD_PATTERN.findall(clean)) < 2:
        return {"answer": FALLBACK, "source": None, "score": round(score, 3), "fallback": True}
    return {"answer": answer, "source": key, "score": round(score, 3), "fallback": False}
