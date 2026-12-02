# FitClub — ЛЗ13: Жоба менеджерінің жеке AI-ассистенті (PM Radar)

![FitClub ЛЗ13 архитектурасы](pm-assistant-architecture.svg)

## Мақсаты және негізгі қағидасы

ЛЗ13 аясында FitClub командасы (**Айдос, Ануар, Әділбек**) жоба менеджерінің апталық статус-есебін дайындау мен трекердегі ескірген тапсырмаларды анықтау процесін тегін ашық стек (`Python + llama.cpp / Ollama + GitHub Actions`) арқылы автоматтандырып, нақты верификация және ROI өлшемдерін жүргізді.

**Негізгі инженерлік ереже:** *«Барлық сандарды, күндерді, cycle time, p85 және тапсырма жасын (age) тек Python скрипті есептейді; тілдік модель тек дайын фактілердің айналасында қазақша мәтінді құрастырады, содан кейін адам жаппай верификациялайды».*

## Артефактілер тізімі

| Талап (ЛЗ13) | Файл / Дәлел | Иесі |
|---|---|---|
| Процесті таңдау және бас тартылған кандидаттар | [process-selection.md](process-selection.md) | Айдос |
| Автоматтандыруға дейінгі 3 қолмен өлшем | [manual-baseline.md](manual-baseline.md), `artifacts/pm-assistant/manual-baseline.json` | Айдос |
| GitHub API + локалды `llama-cpp`/`Ollama` + Cloud API скрипті | `scripts/weekly_status.py` | Айдос |
| Промпт шаблондары (`v1` және `v2`) | [prompt-templates.md](prompt-templates.md), [prompts/prompt_v1.txt](prompts/prompt_v1.txt), [prompts/prompt_v2.txt](prompts/prompt_v2.txt) | Айдос / Әділбек |
| 6 нақты локалды прогон (`qwen2.5:1.5b`) | `docs/pm-ai/reports/*.md`, `artifacts/pm-assistant/*-run-*.json` | Айдос |
| GitHub Actions кестелік іске қосу (cron + Ollama) | `.github/workflows/weekly-status.yml` | Айдос |
| Жаппай тексеру журналы және дәлдік аудиті | [verification-log.md](verification-log.md), `artifacts/pm-assistant/verification-summary.json` | Әділбек |
| Уақыт үнемі және өтелу (ROI) талдауы | [roi-analysis.md](roi-analysis.md) | Айдос |
| Командалық нұсқаулық және тыйым салынған деректер тізімі | [team-guideline.md](team-guideline.md) | Ануар |
| Интерактивті PM Радар UI (Flask + автономды HTML) | [pm-radar.html](pm-radar.html), `src/fitclub/templates/pm-radar.html` (`/pm-radar`) | Айдос |
| Үш қатысушының қорғау сценарийі | [defense-lz13.md](defense-lz13.md) | Барлық команда |

## Эмпирикалық қорытынды (26.11.2026)

**03.12.2026 жаңарту:** Трекер реттелгеннен кейін [жаңа week-13 facts](../../artifacts/pm-assistant/week-13-facts.json) және [PM Radar](pm-radar.html) GitHub API-ден қайта алынды. Тарихи 26.11 қорытындысы төменде бастапқы өлшем ретінде сақталған. Жаңа срезде аяқталмаған US-08 және US-13 ашық тұрғандықтан, I2 межесінің кешігуі тәуекел ретінде көрсетіледі; жабылған #1, #11, #13, #14, #33, #34, #35 трекер ауытқуы ретінде саналмайды.

1. **Детерминистік конвейер (`Sprint 1`, `Sprint 2`, `13-апта Live`):** 0% қатемен нақты анықтады:
   - `13-апта Live`: **ҚЫЗЫЛ (`RED`)** — `I2` межесі (`2026-11-25`) 1 күнге өткен, **9 `MVP P1` тарихы** (`#7–#9` жасы `70.4` күн, `#23–#27, #32` жасы `56.5` күн) ашық, **2 ЛЗ11 әрекеті** (`#34`, `#35` — `15.3` күн) және **5 трекер ауытқуы** (`#1, #11, #13, #14, #33`) бар.
2. **Локалды `qwen2.5:1.5b` прогондары (6 / 6 орындалды):**
   - `Prompt v1` жалпы қате үлесі: **48,5%** (`16/33`, мағыналық — `24,2%`).
   - `Prompt v2` жалпы қате үлесі: **71,9%** (`23/32`, мағыналық — `40,6%`).
   - **Тұжырым:** Шағын `1.5B` моделі қазақша іскерлік прозада JSON-ға оралып, сөздерді латынша бұзатындықтан, онымен мәтін генерациялау таза уақытты үнемдемейді ($\Delta T = -1,49$ мин). Ал детерминистік `--facts-only` + `/pm-radar` қабаты аптасына **+10,73 мин (64%)** уақыт үнемдейді.

## Жергілікті іске қосу

```powershell
# 1. Тек детерминистік фактілерді есептеу (0.5 сек, 0% қате)
python scripts/weekly_status.py --period week-13 --facts-only
python scripts/render_pm_radar.py

# 2. Локалды llama-server немесе Ollama арқылы іске қосу
python scripts/weekly_status.py --period week-13 --provider llama-cpp --model qwen2.5:1.5b --prompt-version v2
# немесе Ollama-мен:
python scripts/weekly_status.py --period week-13 --provider ollama --model qwen2.5:3b --prompt-version v2
```
