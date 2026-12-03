# FitClub — резерв және қалпына келтіру

## Neon және автоматты резерв скрипті

Render Environment ішіндегі `FITCLUB_DATABASE_URL` айнымалысына Neon
Console → Connect арқылы алынған **direct/unpooled** PostgreSQL URL енгізіледі.
URL-дегі `sslmode=require` және `channel_binding=require` параметрлері сақталады.
Миграция мен pg_dump үшін direct қосылым қолданылады.
[Neon нұсқаулығы](https://neon.com/docs/manage/backup-pg-dump).

Render автоинициализациясында PostgreSQL үшін `flask --app fitclub db upgrade`,
құпиясөз берілсе `init-admin`, одан кейін seed-demo және check-db орындалады.
Алғашқы әкімші құпиясөзі init-admin талабымен кемінде 12 таңба болады.
Қарапайым Compose іске қосылуы бұрынғы migrate сервисін қолданады.

Native `postgresql://` URL қолданбада орнатылған psycopg 3 драйверіне түрленеді.
Дерекқор паролі қоршаған ортада беріледі.

Neon URL `FITCLUB_DATABASE_URL` ретінде орнатылған машинада:

```text
python scripts/backup_postgres.py --output-dir /private/fitclub-backups --keep 7
```

Қажет құралдар: requirements.txt тәуелділіктері және сервер нұсқасына
сәйкес pg_dump. Скрипт парольді pg_dump-қа PGPASSWORD арқылы береді,
stderr ішіндегі ықтимал құпия мәндер экранға шығарылмайды.

Жергілікті Compose үшін:

```text
python scripts/backup_postgres.py --compose --output-dir /private/fitclub-backups --keep 7
```

Windows-та output-dir үшін рұқсаты шектеулі жергілікті абсолют жол беріңіз.
Бөлек compose файлымен `--compose-file`, база/пайдаланушы үшін
`--database` және `--user` параметрлері бар.

Скрипт біткен dump-ты атомарлы сақтап, соңғы 7 сәтті dump-ты қалдырады.
Сәтсіз pg_dump кезінде ескі резервтер сақталады және exit code 1 қайтады.
Скриптті Task Scheduler не cron күнделікті іске қоса алады. Scheduler ортасында
сол айнымалы, Python және pg_dump немесе Docker қолжетімді болуы керек.
Локалды компьютер өшіп тұрса, сол компьютердегі кесте орындалмайды.
Сыртқы резерв қоймасы бұл конфигурацияда берілмеген.

04.12.2026 PostgreSQL 17 оқшауланған контейнерінде жаңа базаға
start_server арқылы барлық үш миграция орындалды. Екінші іске қосу
әкімші мен demo деректерін қайталамады. backup_postgres.py --compose
жасаған архив бөлек бос базаға pg_restore арқылы ашылды, клиенттер саны
және alembic_version сәйкес келді. Native режиміндегі парольді тек env
арқылы беру, қате кезіндегі файл атомарлығы мен 7 архив сақтау
регрессиялық тесттермен тексеріледі.

Neon-дағы нақты базаға қосылуды Render Environment мәні берілгеннен
кейін бөлек тексеру қажет.

## PostgreSQL, Docker Compose

Командалар PostgreSQL 17 құралдарын қолданады. Резерв файлына қызмет деректері
кіретіндіктен, оны репозиторийден тыс рұқсаты шектеулі жерде сақтаңыз.

PowerShell, жұмыс істеп тұрған Compose ортасында:

```powershell
$fitclubBackupDirectory = Join-Path $env:LOCALAPPDATA 'FitClubBackups'
New-Item -ItemType Directory -Force -Path $fitclubBackupDirectory | Out-Null
$fitclubBackupName = 'fitclub-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.dump'
docker compose exec -T postgres pg_dump -U fitclub -d fitclub -Fc -f /tmp/fitclub-backup.dump
if ($LASTEXITCODE -ne 0) { throw 'pg_dump failed' }
$fitclubPostgresContainer = docker compose ps -q postgres
docker cp "${fitclubPostgresContainer}:/tmp/fitclub-backup.dump" (Join-Path $fitclubBackupDirectory $fitclubBackupName)
if ($LASTEXITCODE -ne 0) { throw 'Backup copy failed' }
```

Қалпына келтіруді алдымен бөлек, бос тест базасына орындаңыз.
Төмендегі атау тек қалпына келтіру сынағына арналған:

```powershell
docker compose exec -T postgres createdb -U fitclub fitclub_restore_check
if ($LASTEXITCODE -ne 0) { throw 'Test database creation failed' }
docker cp (Join-Path $fitclubBackupDirectory $fitclubBackupName) "${fitclubPostgresContainer}:/tmp/fitclub-restore.dump"
if ($LASTEXITCODE -ne 0) { throw 'Restore copy failed' }
docker compose exec -T postgres pg_restore -U fitclub -d fitclub_restore_check --no-owner --no-acl --exit-on-error /tmp/fitclub-restore.dump
if ($LASTEXITCODE -ne 0) { throw 'pg_restore failed' }
```

Тексеру үшін қалпына келтірілген базаға қосылған бөлек FitClub ортасында
`flask --app fitclub check-db` орындаңыз. Әр кестенің жол санын,
ID тізімін және бақылау жазбаларының мәндерін бастапқы базамен салыстырыңыз.
Сынақ базасы мен резерв файлын растаудан кейінгі жою — жеке операция.

## SQLite

Белсенді SQLite файлына резерв алу үшін Python стандартты
`sqlite3.Connection.backup()` API-ін қолданыңыз.
Төмендегі жолдарды нақты жергілікті файлдарға ауыстырыңыз.

```python
import sqlite3
from contextlib import closing
from pathlib import Path

source = Path("instance/fitclub.db").resolve()
backup = Path("private-backups/fitclub-backup.db").resolve()
backup.parent.mkdir(parents=True, exist_ok=True)

with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as origin:
    with closing(sqlite3.connect(backup)) as destination:
        origin.backup(destination)
        assert destination.execute("PRAGMA integrity_check").fetchone() == ("ok",)
```

Қалпына келтіру сынағында backup файлын бастапқы дерек ретінде алып,
жаңа бөлек файлға `backup()` орындаңыз. Сол базаға қосылған FitClub
`check-db` тексеруінен өтіп, барлық кесте мазмұны салыстырылуы керек.

## Тіркелетін дәлел

Нұсқа/commit, UTC уақыт, база түрі, резерв орны, қалпына келтіру ұзақтығы,
кестелерді салыстыру нәтижесі және орындаушы тіркеледі.
03.12.2026 сынағы [релиз есебінде](release-2026-12-03.md).

Күнделікті кесте мен 7 резервті сақтау конфигурациясы орындау ортасы
анықталғаннан кейін бапталады. Бұл нұсқаулық қолмен резерв алу және
оқшауланған қалпына келтіру қадамдарын береді.
