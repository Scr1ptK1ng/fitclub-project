# fitclub-project
Фитнес-клубты басқару жүйесі. Жергілікті демо: `docker compose -f compose.demo.yaml up --build`. Өндірістік құрастыру: `docker compose up --build` (PostgreSQL, Redis, миграция, Gunicorn). Render.com тегін жариялауы `render.yaml` Blueprint арқылы қолдау табады (`GROQ_API_KEY` қосылса, `/help` бетінде `llama-3.3-70b-versatile` іске қосылады). Құпия мәндер `.env` арқылы беріледі; репозиторийге салынбайды.

## Course artifacts

- [ЛЗ9: екі спринттегі жұмыс ағыны](docs/flow/README.md)
- [ЛЗ11: тестілеу, UAT, postmortem және runbook](docs/qa/README.md)
- [ЛЗ10: CI/CD және DORA](docs/ci/README.md)
- [ЛЗ12: жергілікті AI көмекшісі және evals](docs/product-ai/README.md)
- [ЛЗ13: жоба менеджерінің жеке AI-ассистенті (PM Radar)](docs/pm-ai/README.md)
