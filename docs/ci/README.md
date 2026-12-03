# ЛЗ10 — CI/CD және DORA

## 03.12.2026 жаңартылған күй

[Run 47177332234](https://github.com/Scr1ptK1ng/fitclub-project/actions/runs/47177332234)
`9893766` коммиті үшін **success** күйімен аяқталды.
35 pytest, Ruff, eval, pip-audit, Gitleaks және Docker build өтті.
Render осы коммитті автоматты түрде жариялады, `/health` HTTP 200 берді.
[Техникалық тексеру есебі](../qa/release-2026-12-03.md).

Төмендегі 03.12.2026 бұрынғы run туралы billing жазбасы тарихи күйді сипаттайды.
Render-дегі автодеплой `render.yaml` арқылы орындалады.

`.github/workflows/ci.yml` әр push және pull request үшін линтерді, барлық pytest тесттерін, ЛЗ12 eval тексеруін, тәуелділік аудитін, Gitleaks құпия іздеуін және Docker құрастыруын орындайды. Нәтижелер Actions artifact ретінде сақталады. Render автодеплойы render.yaml арқылы бапталған. Өндірістік дерекқор миграциясы, backup және `/health` растауы [релиз парағында](../qa/release-checklist.md) тексеріледі.

`python scripts/dora_report.py` GitHub API-дегі deployments, releases және workflow runs санын нақты уақытта алады; [машина оқитын нәтиже](dora-results.json) бірге сақталады. DORA анықтамалары:

| Көрсеткіш | Есептеу ережесі |
|---|---|
| Релиз жиілігі | Сәтті өндірістік deployment саны / апта |
| Өзгерістің жету уақыты | commit-тен өндірістік deployment-ке дейінгі медиана |
| Өзгерістен болған ақау үлесі | Өндірістік ақауға әкелген deployment / барлық production deployment |
| Қалпына келу уақыты | Өндірістік инцидент басталғаннан қызмет қалпына келгенге дейінгі медиана |

Өндірістік deployment тіркелмесе, көрсеткіштерге **N/A** қойылады. CI өтуі мен сынақ стендіндегі ЛЗ11 инциденті өндірістік deployment не production failure ретінде саналмайды.

Жақсарту әрекеттері: (1) әр релизге commit SHA, deployment уақыты мен мәртебесін тіркеу; (2) өндірістік инцидентке басталу/қалпына келу уақытын және себеп болған deployment-ті байланыстыру. Осы деректер жиналғанда DORA есептеуі толықтырылады.

## 03.12.2026 нақты тексеру күйі

Жергілікті ортада pytest **25/25**, Ruff, pip-audit, Gitleaks және Docker build өтті; PostgreSQL миграциясы тест контейнерінде exit code 0 берді. [GitHub Actions run 46965116805](https://github.com/Scr1ptK1ng/fitclub-project/actions/runs/46965116805) job басталмай тұрып тоқтады. GitHub check annotation-ындағы нақты себеп: **«The job was not started because your account is locked due to a billing issue.»** Бұл код тестінің нәтижесі емес. Аккаунт иесі GitHub-та осы шектеуді жойғаннан кейін push немесе `workflow_dispatch` арқылы CI-ді қайта қосып, жасыл run сілтемесін осы жерге енгізу қажет.
