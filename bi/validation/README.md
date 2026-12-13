# Сверка SQL и DAX

PostgreSQL независимо вычисляет ожидания для контрольных срезов. Скрипт проверяет те же срезы через ADOMD.NET в локальном Analysis Services открытого Power BI Desktop. CSV содержит ожидание, фактическое значение, абсолютное отклонение, допуск и статус. `BLANK` обозначает отсутствие значения. Денежный допуск составляет 0,00001 ₽, для долей применяется 10⁻⁹, а счётчики проверяются точно. Дата последней успешной загрузки сопоставляется в UTC с допуском около 5,2 мс.

| Снимок | Сравнения | Что проверено |
|---|---:|---|
| [Demo](reconciliation-demo.csv) | 371 | Полный период, месяц, год, подразделение, материал, поставщик, комбинированные и пустые срезы, история повторного ETL. |
| [Full](reconciliation-full.csv) | 115 | Полный объём, выбранный месяц и границы времени наблюдений. |
| [Edge](reconciliation-edge.csv) | 170 | Дробные количества, частичное исполнение, противоположные знаки PPV, пропуски плана и действие фильтров на бюджет и историю. |
| [Showcase](reconciliation-showcase.csv) | 179 | Многолетняя выборка, профиль поставщика, портфель, выбранная категория в подразделении и пустой период. |

Все 835 сравнений прошли. [Матрица](measure-coverage.csv) показывает тип каждой меры и самый сильный вид проверки. Числовые видимые показатели отнесены к бизнес-показателям, скрытые расчётные меры к вспомогательным, а подписи и цвета к текстовым и форматирующим. У 74 мер есть прямая сверка SQL, у девяти проверяются расчёты через зависимости и ещё 15 отдельно исполняются. [Журнал выполнения](measure-smoke.csv) охватывает все 98 мер.

## Воспроизведение

Задайте `DATABASE_URL` для того же снимка и истории ETL, из которых сделан BI Export. Укажите PID открытого Desktop в `$reportPid` и его папку `bin` в `$desktopBin`. Для внешнего снимка сначала обновите отчёт с нужным `ExportFolder`. Snapshot ID выявляет несовпадение источников.

```powershell
New-Item -ItemType Directory -Force artifacts | Out-Null
.\.venv\Scripts\python.exe bi/validation/sql_targets.py --dataset demo --output artifacts/sql-targets.json
$metadata = .\bi\validation\refresh_desktop.ps1 -DesktopProcessId $reportPid -DesktopBin $desktopBin -Refresh | ConvertFrom-Json
.\bi\validation\check_desktop.ps1 -Server $metadata.server -Catalog $metadata.catalog -ClientAssembly (Join-Path $desktopBin 'Microsoft.PowerBI.AdomdClient.dll') -Targets artifacts/sql-targets.json -Output artifacts/reconciliation.csv -MeasureSource bi/dax/measures.dax -SmokeOutput artifacts/measure-smoke.csv
```

Для отдельной пустой базы edge сформируйте `.\.venv\Scripts\python.exe bi/validation/make_edge_source.py --output data/bi-edge-source`. Выполните `procurement migrate`, `procurement etl --source data/bi-edge-source` и `procurement bi-export --full --output data/bi-edge` исполняемым файлом из `.venv/Scripts`. Обновите отчёт с этим экспортом и выполните `sql_targets.py --dataset edge`. Для остальных режимов используйте `--dataset full` или `--dataset showcase` соответственно.

Пересобрать матрицу можно по журналу исполнения и фактическим результатам четырёх сверок.

```powershell
$reconciliations = @('demo', 'full', 'edge', 'showcase') | ForEach-Object { "bi/validation/reconciliation-$_.csv" }
.\.venv\Scripts\python.exe bi/validation/measure_coverage.py --measures bi/dax/measures.dax --smoke bi/validation/measure-smoke.csv --output bi/validation/measure-coverage.csv $reconciliations
```

[Подключение внешних инструментов к Desktop](https://learn.microsoft.com/en-us/power-bi/transform-model/desktop-external-tools)
