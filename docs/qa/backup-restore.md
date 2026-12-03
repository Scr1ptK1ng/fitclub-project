# FitClub — резерв және қалпына келтіру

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
