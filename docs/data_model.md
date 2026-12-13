# Модель данных

```mermaid
erDiagram
    SUPPLIERS ||--o{ PURCHASE_ORDERS : supplies
    DEPARTMENTS ||--o{ PURCHASE_ORDERS : requests
    DEPARTMENTS ||--o{ BUDGETS : plans
    CATEGORIES ||--o{ MATERIALS : groups
    UNITS ||--o{ MATERIALS : measures
    MATERIALS ||--o{ PRICE_HISTORY : has
    MATERIALS ||--o{ ORDER_ITEMS : describes
    PURCHASE_ORDERS ||--o{ ORDER_ITEMS : contains
    ORDER_ITEMS ||--o{ DELIVERIES : receives
    ETL_RUNS ||--o{ SOURCE_RECORDS : stages
    SOURCE_RECORDS ||--o{ DATA_QUALITY_EVENTS : yields
    DATA_QUALITY_EVENTS ||--o| REJECTED_RECORDS : records
    ETL_RUNS o|--o| PUBLISHED_SNAPSHOTS : publishes
    PUBLISHED_SNAPSHOTS ||--o| CURRENT_SNAPSHOT : selected
```

| Схема и таблица | Гранулярность и первичный ключ |
|---|---|
| `core.units` | Единица на `unit_code`. |
| `core.suppliers` | Один поставщик на `supplier_id`. |
| `core.categories` | Одна категория на `category_id`. |
| `core.departments` | Одно подразделение на `department_id`. |
| `core.materials` | Один материал в одной единице на `material_id`. |
| `core.purchase_orders` | Один заголовок заказа на `order_id`. |
| `core.order_items` | Одна строка заказа на `item_id`. |
| `core.deliveries` | Одна партия по строке заказа на `delivery_id`. |
| `core.budgets` | План подразделения на месяц, ключ `(department_id, month)`. |
| `core.price_history` | Справочная цена материала с даты действия, ключ `(material_id, effective_date)`. |
| `audit.etl_runs` | Одна попытка загрузки на `run_id`. |
| `staging.source_records` | Исходная строка, ключ `(run_id, entity, source_row)`. |
| `audit.data_quality_events` | Событие на поле исходной строки, ключ `(run_id, entity, source_row, code, field)`. |
| `audit.rejected_records` | Отклонённая строка, ключ `(run_id, entity, source_row)`. |
| `audit.published_snapshots` | Публикация на `snapshot_id`. |
| `audit.current_snapshot` | Один указатель на актуальный снимок, ключ `singleton`. |
| `audit.schema_version` | Одна применённая миграция на `revision`. |

Тип количества `NUMERIC(13,3)`. Цена и бюджет `NUMERIC(12,2)`. Стоимость строк и партий хранит точный результат умножения. При дробных количествах он может иметь до пяти десятичных знаков. Денежные отчёты агрегируют точные значения, округление для отображения остаётся за клиентом. Даты бизнеса хранятся как `DATE`, время аудита как `TIMESTAMPTZ`.
