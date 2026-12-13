"""Generate six native PBIR pages against the local procurement semantic model."""

import argparse
import hashlib
import json
from pathlib import Path

from build_model import BI, PROJECT, MEASURES, write_json

REPORT = PROJECT / "Procurement.Report"
DEFINITION = REPORT / "definition"
PAGES = DEFINITION / "pages"
SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition"
WIDTH, HEIGHT = 1440, 810
NAVY, TEXT, GREEN, RED = "#19324B", "#425772", "#24806E", "#B6525A"


def literal(value):
    if isinstance(value, bool):
        raw = str(value).lower()
    elif isinstance(value, int):
        raw = f"{value}L"
    else:
        raw = "'" + value.replace("'", "''") + "'"
    return {"expr": {"Literal": {"Value": raw}}}


def color(value):
    return {"solid": {"color": literal(value)}}


def bound_color(name):
    expression = measure(name)["field"]
    return {"solid": {"color": {"expr": expression}}}


def cell_color(target, source, *, background=False):
    return {"selector": {"metadata": target["queryRef"], "data": [{"dataViewWildcard": {"matchingOption": 1}}]},
            "properties": {"backColor" if background else "fontColor": bound_color(source)}}


def properties(**values):
    return [{"properties": {name: literal(value) for name, value in values.items()}}]


def column(table, column_name, label=None):
    return projection("Column", table, column_name, label)


def measure(name, label=None):
    return projection("Measure", MEASURES, name, label)


def projection(kind, table, name, label):
    field = {kind: {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}}
    return {"field": field, "queryRef": f"{table}.{name}", "nativeQueryRef": label or f"{table}.{name}",
            "displayName": label or name}


class Page:
    def __init__(self, key, title, caption):
        self.key = key
        self.id = hashlib.sha1(f"procurement/{key}".encode()).hexdigest()[:20]
        self.count = 0
        self.visual_ids = set()
        self.path = PAGES / self.id
        write_json(self.path / "page.json", {
            "$schema": f"{SCHEMA}/page/2.1.0/schema.json", "name": self.id,
            "displayName": title, "displayOption": "FitToPage", "height": HEIGHT, "width": WIDTH,
        })
        self.visual("textbox", "header", (24, 8, 1392, 67), objects={
            "general": [{"properties": {"paragraphs": [
                {"textRuns": [{"value": title, "textStyle": {
                    "fontFamily": "Segoe UI Semibold", "fontSize": "23pt", "color": NAVY,
                }}]},
                {"textRuns": [{"value": caption, "textStyle": {
                    "fontFamily": "Segoe UI", "fontSize": "11pt", "color": TEXT,
                }}]},
            ]}}]
        }, no_container=True)
        self.visual("pageNavigator", "navigation", (24, 759, 1392, 37), no_container=True,
                    objects={"layout": properties(orientation=2, cellPadding=4)})

    def visual(self, kind, key, rect, title=None, *, fields=None, sort=None, desc=False,
               objects=None, no_container=False, color_value=None, alt=None):
        self.count += 1
        name = hashlib.sha1(f"{self.key}/{key}".encode()).hexdigest()[:20]
        self.visual_ids.add(name)
        x, y, w, h = rect
        spec = {"visualType": kind}
        if fields:
            spec["query"] = {"queryState": {
                role: {"projections": columns} for role, columns in fields.items()
            }}
            if sort:
                spec["query"]["sortDefinition"] = {
                    "sort": [{"field": sort["field"], "direction": "Descending" if desc else "Ascending"}],
                    "isDefaultSort": False,
                }
            spec["drillFilterOtherVisuals"] = True
        if objects:
            spec["objects"] = objects
        container = {
            "title": properties(show=bool(title), text=title or "", fontSize=13),
            "subTitle": properties(show=False),
        }
        if kind in {"card", "slicer"}:
            container["padding"] = properties(top=4, bottom=4, left=10, right=10)
        if alt:
            container["general"] = properties(altText=alt)
        if no_container:
            container.update(background=properties(show=False), border=properties(show=False))
        if color_value:
            props = spec.setdefault("objects", {}).setdefault("labels", [{"properties": {}}])[0]["properties"]
            props["color"] = color(color_value) if color_value.startswith("#") else bound_color(color_value)
            props.setdefault("fontSize", literal(24))
        spec["visualContainerObjects"] = container
        write_json(self.path / "visuals" / name / "visual.json", {
            "$schema": f"{SCHEMA}/visualContainer/2.0.0/schema.json", "name": name,
            "position": {"x": x, "y": y, "width": w, "height": h, "z": self.count * 1000, "tabOrder": self.count * 1000},
            "visual": spec,
        })

    def cards(self, metrics, *, y=158, h=83):
        spacing = 12
        width = (1392 - spacing * (len(metrics) - 1)) // len(metrics)
        for index, (name, title, *tone) in enumerate(metrics):
            labels = {}
            if name in EXACT_COUNTS:
                labels.update(labelDisplayUnits=1, labelPrecision=0)
            if name == "Portfolio Period":
                labels.update(fontSize=18)
            self.visual("card", f"card_{name}", (24 + index * (width + spacing), y, width, h), title,
                        fields={"Values": [measure(name)]}, color_value=tone[0] if tone else NAVY,
                        objects={"categoryLabels": properties(show=False), "labels": properties(**labels)},
                        alt=CARD_NOTES.get(name))

    def slicers(self, selections):
        spacing = 12
        width = (1392 - spacing * (len(selections) - 1)) // len(selections)
        for i, (table, field, title, *selected) in enumerate(selections):
            objects = {"data": properties(mode="Dropdown"), "header": properties(show=False)}
            if selected:
                field_ref = {"Column": {"Expression": {"SourceRef": {"Source": "d"}}, "Property": field}}
                condition = {"In": {"Expressions": [field_ref], "Values": [[literal(selected[0])["expr"]]]}}
                objects["general"] = [{"properties": {"filter": {"filter": {
                    "Version": 2, "From": [{"Name": "d", "Entity": table, "Type": 0}],
                    "Where": [{"Condition": condition}],
                }}}}]
            self.visual("slicer", "slicer_" + table, (24 + i * (width + spacing), 78, width, 76), title,
                        fields={"Values": [column(table, field, title)]}, objects=objects)

    def table(self, key, rect, title, fields, *, sort=None, desc=False, totals=True, formats=()):
        styles = {"total": properties(totals=totals), "columnHeaders": properties(columnAdjustment="growToFit")}
        if formats:
            styles["values"] = [cell_color(target, source) for target, source in formats]
        self.visual("tableEx", key, rect, title, fields={"Values": fields}, sort=sort, desc=desc, objects=styles)

    def chart(self, kind, key, rect, title, axis, values, *, sort=None, desc=False, extra=None):
        chart_options = {"lineStyles": properties(lineChartType="linear")} if kind == "lineChart" else {}
        if axis == MONTH and kind == "lineChart":
            axis = column("dim_calendar", "month_start", "Месяц")
            sort = axis
            chart_options["categoryAxis"] = properties(axisType="Scalar")
        self.visual(kind, key, rect, title, fields={"Category": [axis], "Y": values, **(extra or {})},
                    sort=sort, desc=desc, objects=chart_options)


EXACT_COUNTS = {
    "Active Orders", "Price Anomaly Count", "Portfolio Material Count", "Unclassified Materials",
    "Current Input Records", "Current Accepted Records", "Current Rejected Records", "Current Warning Count",
}
CARD_NOTES = {
    "Ordered Amount": "Стоимость активных позиций по дате заказа, в рублях.",
    "Received Amount": "Стоимость принятых партий по цене позиции и дате поступления, в рублях.",
}

MONTH = column("dim_calendar", "year_month", "Месяц")
SUPPLIER = column("dim_suppliers", "name", "Поставщик")
CATEGORY = column("dim_categories", "name", "Категория")
MATERIAL = column("dim_materials", "name", "Материал")
DEPARTMENT = column("dim_departments", "name", "Подразделение")
PERIOD_SLICER = ("dim_calendar", "year_month", "Месяц")
CATEGORY_SLICER = ("dim_categories", "name", "Категория")
SUPPLIER_SLICER = ("dim_suppliers", "name", "Поставщик")
DEPARTMENT_SLICER = ("dim_departments", "name", "Подразделение")


def executive():
    p = Page("overview", "Обзор закупок", "Синтетическое предприятие · заказы и поступления в рублях")
    p.visual("card", "observation", (1040, 8, 376, 66), "Период наблюдения",
             fields={"Values": [measure("Observation Period")]},
             objects={"categoryLabels": properties(show=False), "labels": properties(fontSize=13)})
    p.slicers([PERIOD_SLICER, CATEGORY_SLICER, SUPPLIER_SLICER, DEPARTMENT_SLICER])
    p.cards([("Ordered Amount", "Заказано"), ("Received Amount", "Поставлено"),
             ("Active Orders", "Активные заказы"), ("On-Time Delivery Rate", "Партии в срок", "On-Time Color")])
    p.chart("lineChart", "volume_trend", (24, 245, 796, 254), "Заказы и поступления по месяцам", MONTH,
            [measure("Ordered by Month", "Заказано"), measure("Received by Month", "Поставлено"),
             measure("Rolling Average 3M", "Заказано · среднее 3 мес.")], sort=MONTH,
            extra={"Tooltips": [measure("Cumulative Ordered", "Заказано нарастающим"),
                                measure("Active Suppliers", "Активные поставщики"),
                                measure("Delivery Count", "Партии"),
                                measure("On-Time Delivery Count", "Партии в срок")]})
    category_value = measure("Ordered Amount", "Заказано")
    p.chart("clusteredBarChart", "category", (832, 245, 584, 254), "Структура закупок по категориям", CATEGORY,
            [category_value], sort=category_value, desc=True)
    p.table("leaders", (24, 511, 540, 232), "Крупнейшие поставщики", [
        SUPPLIER, measure("Ordered Amount", "Заказано"), measure("Supplier Spend Share", "Доля"),
    ], sort=category_value, desc=True)
    p.table("comparison", (576, 511, 840, 232), "Сравнение периодов", [
        MONTH, measure("Ordered Amount MoM", "Заказы к пред. мес."), measure("Ordered Amount YoY", "Заказы г/г"),
        measure("Received Amount MoM", "Поставки к пред. мес."), measure("Received Amount YoY", "Поставки г/г"),
        measure("Ordered Amount Prior Year", "Заказы год назад"), measure("Received Amount Prior Year", "Поставки год назад"),
    ], sort=MONTH, desc=True)
    return p


def prices(default_material):
    p = Page("prices", "Закупочные цены", "Чистый PPV сохраняет знаки · сумма модулей показывает объём отклонений · резерв оценивает потенциал")
    p.slicers([PERIOD_SLICER, CATEGORY_SLICER, ("dim_materials", "name", "Материал", default_material), SUPPLIER_SLICER])
    p.cards([("Purchase Price Variance", "Чистый PPV"), ("Absolute Net PPV", "Модуль чистого PPV"),
             ("Total Absolute Line PPV", "Сумма модулей PPV"), ("Indicative Price Reserve", "Расчётный резерв"),
             ("Price Observation Coverage", "Покрытие ориентиром")])
    unit = measure("Weighted Unit Price", "Цена заказа")
    ref = measure("Weighted Reference Price", "Ориентир")
    p.chart("clusteredColumnChart", "price_trend", (24, 245, 754, 252), "Цена материала по месяцам с заказами", MONTH,
            [unit, ref], sort=MONTH)
    p.chart("clusteredBarChart", "quoted_prices", (790, 245, 626, 252), "Сравнение поставщиков материала", SUPPLIER,
            [unit, ref], sort=unit, desc=True)
    band = column("fact_order_lines", "deviation_band", "Отклонение")
    p.chart("clusteredColumnChart", "deviation", (24, 509, 414, 234), "Распределение отклонений цен", band,
            [measure("Active Order Lines", "Позиций")], sort=band)
    magnitude = measure("Total Absolute Line PPV", "Сумма |PPV|")
    p.table("largest", (450, 509, 966, 234), "Позиции с наибольшим отклонением", [
        column("fact_order_lines", "item_id", "Позиция"), MATERIAL, SUPPLIER,
        measure("Reference Amount", "Стоимость по ориентиру"), measure("Purchase Price Variance", "PPV"),
        magnitude, measure("Weighted Reference Deviation", "Отклонение %"),
        measure("Price Anomaly Count", "Аномалии"),
    ], sort=magnitude, desc=True)
    return p


def suppliers():
    p = Page("suppliers", "Поставщики", "Динамические показатели по выбранному периоду · балл рассчитан по всему снимку")
    p.slicers([PERIOD_SLICER, CATEGORY_SLICER, SUPPLIER_SLICER])
    p.cards([("On-Time Delivery Rate", "Партии в срок", "On-Time Color"), ("Fully On-Time Line Rate", "Позиции в срок", "Full On-Time Color"),
             ("Top-1 Supplier Share", "Доля лидера"), ("Top-5 Supplier Share", "Доля топ-5"), ("HHI", "HHI")])
    p.visual("scatterChart", "spend_and_delivery", (24, 245, 716, 248), "Заказано и исполнено в срок",
             fields={"Category": [SUPPLIER], "X": [measure("Ordered Amount", "Заказано, ₽")],
                     "Y": [measure("On-Time Delivery Rate", "Партии в срок")],
                     "Tooltips": [measure("Delivery Count", "Партии"), measure("Supplier Score", "Балл за весь снимок"), measure("On-Time Target", "Цель партий")]})
    p.table("concentration", (752, 245, 664, 248), "Концентрация по категориям", [
        CATEGORY, measure("HHI", "HHI"), measure("Top-1 Supplier Share", "Топ-1"),
        measure("Top-5 Supplier Share", "Топ-5"),
    ], sort=measure("HHI"), desc=True)
    rank = measure("Supplier Rank", "Место по сумме")
    p.table("scorecard", (24, 505, 1392, 238), "Ранг по заказанной стоимости и балл Scorecard", [
        rank, SUPPLIER, measure("Ordered Amount", "Заказано"), measure("Supplier Spend Share", "Доля"),
        measure("On-Time Delivery Rate", "Партии в срок"), measure("Fulfillment Rate", "Исполнено"),
        measure("Average Delivery Delay", "Сред. задержка, дн."), measure("Median Delivery Delay", "Медиана, дн."),
        measure("Supplier Score", "Балл"), measure("Scorecard Period", "Период балла"),
    ], sort=rank, totals=False, formats=[
        (measure("On-Time Delivery Rate"), "On-Time Color"),
        (measure("Average Delivery Delay"), "Delay Color"),
        (measure("Median Delivery Delay"), "Median Delay Color"),
        (measure("Supplier Score"), "Supplier Score Color"),
    ])
    return p


def portfolio():
    p = Page("portfolio", "Номенклатура", "ABC и XYZ рассчитаны по активным заказам за период снимка")
    p.slicers([CATEGORY_SLICER, ("dim_units", "name", "Единица"), ("dim_materials", "name", "Материал")])
    p.cards([("Portfolio Material Count", "Материалы"), ("Unclassified Materials", "Вне матрицы"), ("Portfolio Amount", "Заказано за период"),
             ("Portfolio Period", "Период классификации")])
    abc = column("agg_material_portfolio", "abc", "ABC")
    matrix = measure("Matrix Material Count", "Материалы")
    p.visual("pivotTable", "matrix", (24, 245, 390, 240), "Матрица ABC/XYZ",
             fields={"Rows": [column("abc_axis", "class_key", "ABC")],
                     "Columns": [column("xyz_axis", "class_key", "XYZ")], "Values": [matrix]},
             objects={"values": [cell_color(matrix, "Matrix Tone", background=True)]})
    p.chart("clusteredColumnChart", "by_class", (426, 245, 396, 240), "Стоимость ABC · пусто: без класса", abc,
            [measure("Portfolio Amount", "Заказано")], sort=abc)
    position = column("agg_material_portfolio", "abc_position", "Место по стоимости")
    p.chart("lineClusteredColumnComboChart", "pareto", (834, 245, 582, 240), "Парето номенклатуры", position,
            [measure("Portfolio Amount", "Заказано")], sort=position,
            extra={"Y2": [measure("Cumulative Spend Share", "Накопленная доля")]})
    amount = measure("Portfolio Amount", "Заказано")
    p.table("materials", (24, 497, 1392, 246), "Состав портфеля", [
        MATERIAL, amount, measure("Material Spend Share", "Доля"), measure("Cumulative Spend Share", "Накопл. доля"),
        measure("ABC Class", "ABC"), measure("XYZ Class", "XYZ"), measure("ABC/XYZ Segment", "Сегмент"),
        measure("Portfolio CV", "CV"), measure("Portfolio History Status", "История XYZ"),
    ], sort=amount, desc=True)
    return p


def budget():
    p = Page("budget", "Контроль бюджета", "Факт оценён по договорной цене поставленного товара · бюджет по подразделению и месяцу")
    p.slicers([PERIOD_SLICER, DEPARTMENT_SLICER])
    p.cards([("Budget Amount", "План"), ("Received Amount", "Факт поставок"), ("Budget Variance", "Факт минус план", "Budget Color"),
             ("Budget Utilization", "Исполнение", "Budget Color")])
    p.chart("clusteredColumnChart", "monthly_budget", (24, 245, 690, 243), "Месячный план и факт", MONTH,
            [measure("Budget Amount", "План"), measure("Received Amount", "Факт")], sort=MONTH)
    p.chart("lineChart", "cum_budget", (726, 245, 690, 243), "Накопительный план и факт", MONTH,
            [measure("Cumulative Budget", "План нарастающим"), measure("Cumulative Received", "Факт нарастающим")], sort=MONTH)
    variance = measure("Budget Variance", "Факт − план")
    p.table("budget_gaps", (24, 500, 1018, 243), "Подразделения по отклонению и пропускам плана", [
        DEPARTMENT, measure("Budget Amount", "План"), measure("Received Amount", "Факт"),
        variance, measure("Budget Utilization", "Исполнение"),
        measure("Cumulative Budget Variance", "Накопл. откл."), measure("Missing Budget Cells", "Пропуски"),
    ], sort=variance, desc=True, formats=[
        (measure("Budget Variance"), "Budget Color"), (measure("Budget Utilization"), "Budget Color"),
        (measure("Missing Budget Cells"), "Missing Budget Color"),
    ])
    for index, (name, label) in enumerate([
        ("Overspent Departments", "Подразделения с перерасходом"),
        ("Missing Budget Cells", "Пропущенные планы"),
    ]):
        p.visual("card", f"budget_{index}", (1054, 500 + index * 122, 362, 111), label,
                 fields={"Values": [measure(name)]}, color_value={"Overspent Departments": "Overspent Color",
                                                                  "Missing Budget Cells": "Missing Budget Color"}[name],
                 objects={"categoryLabels": properties(show=False)})
    return p


def quality():
    p = Page("quality", "Качество данных", "Карточки относятся к текущему снимку · график и таблицы показывают историю запусков")
    p.cards([("Current Input Records", "Вход текущего снимка"), ("Current Accepted Records", "Приняты в снимок", GREEN),
             ("Current Rejected Records", "Отклонены в запуске", RED), ("Current Acceptance Rate", "Доля принятых", GREEN),
             ("Current Warning Count", "Предупреждения запуска")], y=148, h=82)
    for name, title, rect in [
        ("Current Snapshot", "Актуальный идентификатор снимка", (24, 78, 620, 64)),
        ("Publication Label", "Состояние публикации", (656, 78, 350, 64)),
        ("Last Successful ETL", "Последний успех · UTC", (1018, 78, 398, 64)),
    ]:
        p.visual("card", name, rect, title, fields={"Values": [measure(name)]},
                 objects={"categoryLabels": properties(show=False), "labels": properties(fontSize=13)})
    severity = column("agg_quality_events", "severity", "Уровень")
    p.visual("clusteredColumnChart", "severity", (24, 242, 462, 242), "События истории по уровням",
             fields={"Category": [severity], "Y": [measure("Quality Event Count", "События")]},
             objects={"dataPoint": [{"selector": {"data": [{"dataViewWildcard": {"matchingOption": 1}}]},
                                     "properties": {"fill": bound_color("Event Severity Color")}}]})
    events = measure("Quality Event Count", "События")
    p.table("codes", (498, 242, 918, 242), "Коды, уровень и таблица источника", [
        column("agg_quality_events", "entity", "Таблица"), column("agg_quality_events", "code", "Код"), severity, events,
    ], sort=events, desc=True)
    started = column("dim_audit_runs", "started_at", "Старт · UTC")
    p.table("history", (24, 496, 1392, 247), "История загрузок", [
        started, column("dim_audit_runs", "run_id", "ID запуска"), column("dim_audit_runs", "publication_state", "Решение"),
        measure("Input Records", "Вход"), measure("Accepted Records", "Приняты"), measure("Rejected Records", "Отклонены"),
        measure("Error Count", "Ошибки"), measure("Warning Count", "Предупреждения"), measure("Duplicate Count", "Дубликаты"),
    ], sort=started, desc=True)
    return p


def build(default_material="СИЗ / артикул M00126"):
    pages_meta = json.loads((PAGES / "pages.json").read_text(encoding="utf-8"))
    report = json.loads((DEFINITION / "report.json").read_text(encoding="utf-8"))
    previous_pages = set(pages_meta["pageOrder"])
    pages = [executive(), prices(default_material), suppliers(), portfolio(), budget(), quality()]
    pages_meta["pageOrder"] = [page.id for page in pages]
    pages_meta["activePageName"] = pages[0].id
    for orphan in previous_pages - set(pages_meta["pageOrder"]):
        directory = PAGES / orphan
        if directory.is_dir() and sorted(path.name for path in directory.iterdir()) == ["page.json"]:
            (directory / "page.json").unlink()
            directory.rmdir()
    for page in pages:
        for directory in (page.path / "visuals").iterdir():
            if directory.is_dir() and directory.name not in page.visual_ids:
                if sorted(path.name for path in directory.iterdir()) == ["visual.json"]:
                    (directory / "visual.json").unlink()
                    directory.rmdir()
    write_json(PAGES / "pages.json", pages_meta)
    package = "RegisteredResources"
    name = "procurement.json"
    theme = json.loads((BI / "theme" / name).read_text(encoding="utf-8"))
    report.setdefault("objects", {})["outspacePane"] = properties(visible=False, expanded=False)
    report["themeCollection"]["customTheme"] = {
        "name": theme["name"], "type": package,
        "reportVersionAtImport": report["themeCollection"]["baseTheme"]["reportVersionAtImport"],
    }
    report["resourcePackages"] = [item for item in report["resourcePackages"] if item["name"] != package]
    report["resourcePackages"].append({
        "name": package, "type": package, "items": [{"name": theme["name"], "path": name, "type": "CustomTheme"}],
    })
    write_json(REPORT / "StaticResources" / package / name, theme)
    shared = "SharedResources"
    base = "ProcurementBase"
    base_theme = {"name": base, "dataColors": theme["dataColors"], "background": "#FFFFFF", "foreground": "#19324B"}
    report["themeCollection"]["baseTheme"]["name"] = base
    report["resourcePackages"] = [item for item in report["resourcePackages"] if item["name"] != shared]
    report["resourcePackages"].insert(0, {"name": shared, "type": shared, "items": [
        {"name": base, "path": f"BaseThemes/{base}.json", "type": "BaseTheme"}
    ]})
    write_json(REPORT / f"StaticResources/{shared}/BaseThemes/{base}.json", base_theme)
    legacy = REPORT / f"StaticResources/{shared}/BaseThemes/Fluent2-CY26SU10.json"
    legacy.unlink(missing_ok=True)
    write_json(DEFINITION / "report.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--default-material", default="СИЗ / артикул M00126")
    build(parser.parse_args().default_material)
