# Словарь данных

Порядок столбцов в источнике может отличаться. Заголовки должны в точности совпадать с указанными именами. Все поля входных таблиц обязательны.

| Файл | Поля |
|---|---|
| `units` | `unit_code` — код (PCS, M, KG, L, PACK), `name` — название. |
| `suppliers` | `supplier_id` — ID, `name` — название, `lead_days` — базовый срок поставщика в календарных днях. |
| `categories` | `category_id` — ID, `name` — название. |
| `departments` | `department_id` — ID, `name` — название. |
| `materials` | `material_id` — ID, `category_id` — категория, `name` — наименование материала, `unit_code` — единица измерения. |
| `purchase_orders` | `order_id` — ID, `supplier_id` — поставщик, `department_id` — подразделение, `order_date` — дата создания, `due_date` — договорный срок, `status` — `ACTIVE` или `CANCELLED`. |
| `order_items` | `item_id` — ID строки, `order_id` — заказ, `material_id` — материал, `quantity` — количество в единице материала, `unit_price` — цена в RUB за единицу. |
| `deliveries` | `delivery_id` — ID партии, `item_id` — строка заказа, `delivery_date` — фактическая дата, `quantity` — полученное количество в единице материала. |
| `budgets` | `department_id` — подразделение, `month` — первое число месяца, `amount` — сумма плана в RUB. |
| `price_history` | `material_id` — материал, `effective_date` — начало действия котировки, `reference_price` — эталонная цена в RUB за единицу. |

`ACTIVE` охватывает все действующие заказы, включая полностью полученные. Объём и завершённость поставки определяются партиями. Изменение наименования справочника в источнике с тем же ID не создаёт новый ключ.

| Служебная таблица | Поля |
|---|---|
| `audit.etl_runs` | `run_id` — UUID, `source_path` — путь, `source_files` — JSONB с именами и хешами файлов, `source_sha256` — отпечаток снимка, `started_at` и `finished_at` — время, `status` — `running`, `succeeded` или `failed`, `input_count`, `accepted_count`, `rejected_count`, `duplicate_count` — счётчики, `error_type` — этап и причина сбоя, `publication_decision` — решение, пороги и причины. |
| `staging.source_records` | `run_id`, `entity` — логическая таблица, `source_row` — порядковый номер записи после заголовка с единицы, `payload` — исходные разобранные значения в JSON. |
| `audit.data_quality_events` | `run_id`, `entity`, `source_row`, `source_key` — исходные поля ключа в JSON, `code` — код проверки, `field` — поле, `severity` — ERROR, WARNING или INFO, `disposition` — `accepted` или `rejected`. |
| `audit.rejected_records` | `run_id`, `entity`, `source_row`, `code`, `field`. Соединение с `data_quality_events` даёт исходный ID, со `staging.source_records` — значения полей. |

В `core.order_items.is_price_anomaly` хранится результат проверки цены. Это производное поле, оно отсутствует во входном файле.

`audit.published_snapshots` хранит `snapshot_id`, `run_id`, `source_sha256`, время, счётчики и флаг `legacy`. `audit.current_snapshot` указывает на одну текущую публикацию.
