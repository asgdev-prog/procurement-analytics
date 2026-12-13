# Power BI · Procurement Analytics

Откройте `project/Procurement.pbip` в Power BI Desktop и нажмите **Главная → Обновить**. Переносимый PBIP содержит компактный синтетический demo. Версия, использованная при проверке, — **2.159.1231.0**. Для более ранних выпусков требуется поддержка схем PBIR и TMDL проекта.

| Страница | Аналитика и фильтры |
|---|---|
| Обзор | Заказано и поставлено по месяцам, категории, поставщики. Фильтры месяца, категории, поставщика и подразделения. |
| Цены | Чистый PPV, модуль чистого PPV, сумма модулей по позициям, расчётный резерв и покрытие котировками. Выбранный материал задаёт единицу сравнения. |
| Поставщики | Динамические сроки и концентрация. Ранг по заказанной стоимости отделён от балла Scorecard за снимок. |
| Номенклатура | Девять ячеек ABC/XYZ, материалы вне матрицы, Парето и явные причины пропуска XYZ. |
| Бюджет | План, стоимость поставок, отклонения и пропуски по подразделению и целому месяцу. |
| Качество | Верхние карточки относятся к текущему снимку. График и таблицы описывают историю загрузок. |

## Обновление и showcase

Для внешнего набора передайте весь BI Export, включая CSV и манифест. В открытом отчёте задайте `ExportFolder` в Power Query, примените изменения и обновите модель. Чтобы вернуться к demo, очистите значение `ExportFolder` и обновите снова. Для showcase в BI-архиве укажите папку `data/showcase`. Она хранится отдельно от малой встроенной модели.

```powershell
.\.venv\Scripts\procurement.exe bi-export --full --output data/bi-demo
.\.venv\Scripts\procurement.exe bi-export --month 2024-01-01 --output data/bi-control
.\.venv\Scripts\procurement.exe bi-export --start 2024-02-15 --end 2024-03-20 --output data/bi-range
```

Для сборки модели задайте источник v2. `--on-time-target` определяет цель для цветовой индикации своевременности. По умолчанию 0,95. Пороги балла 65 и 85 — настройки демонстрационного отчёта.

```powershell
.\.venv\Scripts\python.exe bi/model/build_model.py --data data/bi-demo --on-time-target 0.95
.\.venv\Scripts\python.exe bi/model/build_report.py
```

В BI-архив также входит `bi/Procurement-0.3.0-beta.1.pbix` со встроенным demo. Он сохранён штатно через **Файл → Сохранить как** и проверен отдельным открытием в Desktop. [Документированные форматы Microsoft](https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-overview)

[Модель](../docs/bi_model.md) · [Меры](dax/README.md) · [Power Query](power_query/LoadCsv.m) · [Тема](theme/procurement.json) · [Сверка](validation/README.md)
