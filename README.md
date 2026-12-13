# Procurement Analytics System

Система аналитики закупок помогает отделам снабжения и финансов отслеживать стоимость заказов и поставок, своевременность поставщиков, отклонения закупочных цен и исполнение бюджета. Все данные синтетические.

**Стек** · Python 3.12, pandas, SQLAlchemy, PostgreSQL, Power BI Desktop, Power Query, DAX, PBIP/TMDL, pytest.

[Быстрый запуск](#быстрый-запуск) · [Галерея](#галерея) · [GitHub Releases](https://github.com/asgdev-prog/procurement-analytics/releases)

![Обзор закупок на наборе showcase в Power BI Desktop](bi/screenshots/overview.png)

| Что проверено в 0.3.0-beta.1 | Результат |
|---|---|
| Полная загрузка ETL | 307 464 входные строки и 104 000 эталонных позиций закупок в генераторе full |
| Демонстрационный набор | 20 000 эталонных позиций закупок в showcase |
| Отчёт и модель | 6 страниц, 19 таблиц, 21 связь, 98 мер DAX |
| Сверка SQL и DAX | 74 меры с прямым SQL-эталоном, 835 успешных сравнений |
| Автоматизированные тесты | 35 тестов pytest, включая интеграцию на PostgreSQL 16.16 |

[Отчёт версии](RELEASE_REPORT.md) · [Матрица покрытия DAX](bi/validation/measure-coverage.csv)

## Быстрый запуск

1. Посмотрите [галерею шести страниц](#галерея), снятых на showcase.
2. После публикации скачайте файл PBIX в разделе **Assets** на странице [GitHub Releases](https://github.com/asgdev-prog/procurement-analytics/releases).
3. Откройте PBIX в Power BI Desktop. Проверенная версия — 2.159.1231.0. Встроенный demo доступен и в [проекте PBIP](bi/project/Procurement.pbip). [Инструкция для BI](bi/README.md)
4. При необходимости [воспроизведите полный ETL](#воспроизведение-etl).

## Архитектура и методы

Синтетический CSV/XLSX → проверка и карантин → атомарная публикация снимка в PostgreSQL → SQL-витрины → модель Power BI. ETL сохраняет аудит и связи с исходными строками. BI Export поддерживает полный снимок, месяц и произвольный интервал.

Аналитика включает ABC/XYZ, Supplier Scorecard, HHI, ценовой анализ PPV и накопительный бюджет. Бюджет сравнивается по подразделению и полным месяцам. Ценовой резерв оценивается по справочной котировке. ABC/XYZ и Scorecard относятся к расчётному периоду снимка. [Архитектура](docs/architecture.md) · [Модель BI](docs/bi_model.md) · [Формулы](docs/analytics_methods.md) · [Case study](docs/case_study.md) · [Технический разбор](docs/technical_walkthrough.md)

## Производительность SQL

Локальный прогон выполнен на наборе full в PostgreSQL 18.4. Для каждой пары запросов планы получены в одном сеансе после прогрева обоими запросами. Значения отражают время выполнения из EXPLAIN ANALYZE. [План XYZ](docs/explain_xyz.md) · [План PPV](docs/explain_price.md)

| Задача | Сравниваемые запросы | Время |
|---|---|---:|
| XYZ | Плотная сетка материалов и месяцев → агрегация моментов без сетки | 2 515,697 → 681,642 мс |
| PPV | Соединение и сортировка всех подходящих котировок → адресный поиск через LATERAL и LIMIT | 2 732,337 → 1 505,656 мс |

## Воспроизведение ETL

Нужны Python 3.12 и PostgreSQL. Пример использует Docker Compose для запуска новой демонстрационной БД. Для существующей выделенной базы задайте `DATABASE_URL` и пропустите команды подготовки `.env` и запуска контейнера.

```powershell
py -3.12 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -e '.[test]'
Copy-Item .env.example .env
docker compose up -d --wait db
$procurement = '.\.venv\Scripts\procurement.exe'
& $procurement run-all --mode full --output data/beta-full
& $procurement bi-export --full --output data/bi-full
```

Для меньшей выборки используйте `--mode demo` или `--mode showcase` с отдельной базой и новым каталогом генерации. Для интеграционных тестов задайте `TEST_DATABASE_URL` на выделенную БД с суффиксом `_test` и правом создания временных баз, затем выполните `& $python -m pytest -ra`. [Локальные результаты и статус CI](RELEASE_REPORT.md#фактические-проверки)

## Галерея

| Обзор | Закупочные цены | Поставщики |
|---|---|---|
| [![Обзор](bi/screenshots/overview.png)](bi/screenshots/overview.png) | [![Цены](bi/screenshots/prices.png)](bi/screenshots/prices.png) | [![Поставщики](bi/screenshots/suppliers.png)](bi/screenshots/suppliers.png) |

| Номенклатура | Контроль бюджета | Качество данных |
|---|---|---|
| [![Номенклатура](bi/screenshots/portfolio.png)](bi/screenshots/portfolio.png) | [![Бюджет](bi/screenshots/budget.png)](bi/screenshots/budget.png) | [![Качество](bi/screenshots/quality.png)](bi/screenshots/quality.png) |

## Структура

- `src/procurement_analytics/` — ETL, контроль качества, SQL и экспорт.
- `bi/` — проект PBIP, DAX, Power Query, скриншоты и сверка.
- `tests/` — модульные и интеграционные тесты.
- `docs/` — архитектура, аналитика, технический разбор и подготовка к публикации.

## English summary

Procurement Analytics System is a synthetic procurement analytics portfolio project. It combines audited snapshot publication in PostgreSQL, SQL analytics, verified DAX measures, and a portable six-page Power BI report. The repository includes reproducible inputs, reconciliation evidence, and a technical walkthrough.
