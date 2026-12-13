from datetime import date
from decimal import Decimal as D
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from procurement_analytics.audit import leased_connection, prune_audit, recover_runs
from procurement_analytics.bi import export_bi
from procurement_analytics.pipeline import PublicationBlocked, run_etl
from procurement_analytics.report import report
from procurement_analytics.settings import AnalyticsSettings, PublicationPolicy, Settings

from test_alpha2_quality import empty_source

pytestmark = pytest.mark.integration


def test_empty_publication_preserves_core_and_reason(engine, known_snapshot, tmp_path):
    good = run_etl(engine, known_snapshot)
    baseline = report(engine)
    empty = empty_source(tmp_path / "empty")
    with pytest.raises(PublicationBlocked) as failure:
        run_etl(engine, empty, override_reason="attempt to override")
    assert not failure.value.decision["allowed"]
    assert report(engine) == baseline
    assert baseline["snapshot"]["snapshot_id"] == UUID(good["snapshot_id"])
    with engine.connect() as connection:
        decision, status, error = connection.execute(text("""
            SELECT publication_decision, status, error_type FROM audit.etl_runs WHERE run_id = :id
        """), {"id": failure.value.run_id}).one()
    assert status == "failed" and error == "publication_blocked"
    assert decision == failure.value.decision


def test_controlled_volume_override_and_replication_metadata(engine, known_snapshot):
    first = run_etl(engine, known_snapshot)
    path = known_snapshot / "order_items.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("2,1,2,2,20.25\n", ""), encoding="utf-8")
    settings = Settings(publication=PublicationPolicy(min_retained={"order_items": 0.90}))
    with pytest.raises(PublicationBlocked) as failure:
        run_etl(engine, known_snapshot, settings)
    assert failure.value.decision["soft"] == [{
        "code": "volume_drop", "entity": "order_items", "actual": 0.75, "limit": 0.90,
    }]
    assert report(engine)["snapshot"]["snapshot_id"] == UUID(first["snapshot_id"])
    updated = run_etl(engine, known_snapshot, settings, "documented reduction")
    repeated = run_etl(engine, known_snapshot, settings)
    assert updated["source_sha256"] == repeated["source_sha256"]
    assert updated["snapshot_id"] != repeated["snapshot_id"]
    assert updated["accepted_by_table"] == repeated["accepted_by_table"]
    current = report(engine)["snapshot"]
    assert (current["snapshot_id"], current["run_id"], current["source_sha256"]) == (
        UUID(repeated["snapshot_id"]), UUID(repeated["run_id"]), repeated["source_sha256"],
    )
    assert updated["publication"]["override_reason"] == "documented reduction"


def test_unit_grouping_fractional_quantity_and_bi_export(engine, known_snapshot, tmp_path):
    with (known_snapshot / "units.csv").open("a", encoding="utf-8") as file:
        file.write("M,метр\n")
    path = known_snapshot / "materials.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("2,2,M2,PCS", "2,2,M2,M"), encoding="utf-8")
    path = known_snapshot / "order_items.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("2,1,2,2,20.25", "2,1,2,2.5,20.25"), encoding="utf-8")
    run_etl(engine, known_snapshot)
    kpi = report(engine)
    assert kpi["overview"][0]["ordered_units"] is None
    assert kpi["overview"][0]["ordered_value"] == D("172.625")
    assert [(row["unit_code"], row["ordered_quantity"]) for row in kpi["volume_by_unit"]] == [
        ("M", D("2.5")), ("PCS", D("14")),
    ]
    first = tmp_path / "bi1"
    second = tmp_path / "bi2"
    first_manifest = export_bi(engine, first, date(2024, 1, 1))
    second_manifest = export_bi(engine, second, date(2024, 1, 1))
    assert {k: v for k, v in first_manifest.items() if k != "generated_at"} == {
        k: v for k, v in second_manifest.items() if k != "generated_at"
    }
    assert (first / "fact_order_lines.csv").read_bytes() == (second / "fact_order_lines.csv").read_bytes()
    assert "2.500" in (first / "fact_order_lines.csv").read_text(encoding="utf-8")


def test_audit_dry_run_apply_and_active_lease_protection(engine, known_snapshot):
    old = run_etl(engine, known_snapshot)
    current = run_etl(engine, known_snapshot)
    active, interrupted = uuid4(), uuid4()
    with leased_connection(engine, active) as lease:
        with lease.begin():
            lease.execute(text("""
                INSERT INTO audit.etl_runs (run_id, source_path, started_at)
                VALUES (:active, 'fixture', clock_timestamp() - INTERVAL '2 days'),
                       (:interrupted, 'fixture', clock_timestamp() - INTERVAL '2 days')
            """), {"active": active, "interrupted": interrupted})
        assert interrupted in recover_runs(engine, 60)["run_ids"]
        assert active not in recover_runs(engine, 60, apply=True)["run_ids"]
        with engine.begin() as connection:
            status = connection.scalar(text("SELECT status FROM audit.etl_runs WHERE run_id = :id"), {"id": active})
            assert status == "running"
            connection.execute(text("""
                UPDATE audit.etl_runs SET finished_at = clock_timestamp() - INTERVAL '180 days'
                WHERE run_id IN (:old, :current)
            """), {"old": old["run_id"], "current": current["run_id"]})
    recover_runs(engine, 60, apply=True)
    preview = prune_audit(engine, 90)
    assert preview["dry_run"]
    assert UUID(old["run_id"]) in preview["run_ids"]
    assert UUID(current["run_id"]) not in preview["run_ids"]
    with engine.connect() as connection:
        assert connection.scalar(text("""
            SELECT COUNT(*) FROM staging.source_records WHERE run_id = :id
        """), {"id": old["run_id"]}) > 0
    assert not prune_audit(engine, 90, apply=True)["dry_run"]
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT COUNT(*) FROM audit.etl_runs WHERE run_id = :id"),
                                 {"id": old["run_id"]}) == 0
    assert report(engine)["snapshot"]["snapshot_id"] == UUID(current["snapshot_id"])


def test_advanced_kpis_from_known_values(engine, known_snapshot):
    inserts = {
        "purchase_orders": "5,2,2,2025-01-15,2025-01-20,ACTIVE\n",
        "order_items": "5,5,1,2,120.00\n",
        "materials": "4,3,Нулевой спрос,PCS\n",
    }
    for name, value in inserts.items():
        with (known_snapshot / f"{name}.csv").open("a", encoding="utf-8") as file:
            file.write(value)
    run_etl(engine, known_snapshot)
    kpi = report(engine, analytics=AnalyticsSettings(abc_b=0.94, score_min_observations=1))
    m1, m2, m3, m4 = kpi["material_abc_xyz"]
    assert [row["abc"] for row in (m1, m2, m3, m4)] == ["A", "B", "C", None]
    assert m1["ordered_value"] == D("341")
    assert float(m1["spend_share"]) == pytest.approx(341 / 402.5)
    assert m1["observation_months"] == 13 and m1["purchased_months"] == 2
    assert float(m1["mean_quantity"]) == pytest.approx(12 / 13)
    assert float(m1["stddev_quantity"]) == pytest.approx((104 / 13 - (12 / 13)**2)**0.5)
    assert m1["abc_xyz"] == "AZ" and m4["xyz_exclusion"] == "zero_mean"
    assert report(engine, analytics=AnalyticsSettings(xyz_min_months=14))[
        "material_abc_xyz"
    ][0]["xyz_exclusion"] == "insufficient_history"

    concentration = kpi["concentration"][0]
    assert concentration["largest_supplier_id"] == 2
    assert float(concentration["hhi"]) == pytest.approx(10000 * ((141.5 / 402.5)**2 + (261 / 402.5)**2))
    assert concentration["top5_share"] == D("1")
    assert kpi["concentration"][-1]["hhi"] is None
    suppliers = {row["supplier_id"]: row for row in kpi["supplier_scorecard"]}
    assert suppliers[1]["score"] == D("42.50")
    assert suppliers[1]["median_delay_days"] == -0.5 and suppliers[1]["criteria_used"] == 4
    assert suppliers[3]["score"] is None and suppliers[3]["criteria_used"] == 0
    sparse = {
        row["supplier_id"]: row for row in report(engine, analytics=AnalyticsSettings(score_min_observations=2))[
            "supplier_scorecard"
        ]
    }
    assert sparse[2]["criteria_used"] == 1 and sparse[2]["score"] == D("81.90")
    assert kpi["price_summary"][0]["ppv"] == D("40")
    assert kpi["price_summary"][0]["indicative_reserve"] == D("40")
    assert kpi["material_price_monthly"][0]["weighted_unit_price"] == D("120")
    assert float(suppliers[2]["weighted_reference_deviation"]) == pytest.approx(40 / 221)

    jan, feb, mar, apr, *_, next_jan = kpi["trends"]
    assert len(kpi["trends"]) == 13 and jan["ordered_mom_pct"] is None
    assert float(feb["ordered_mom_pct"]) == pytest.approx(100 * (21 / 141.5 - 1))
    assert mar["ordered_mom_pct"] == D("-100") and apr["ordered_mom_pct"] is None
    assert float(mar["ordered_ma3"]) == pytest.approx(162.5 / 3)
    assert next_jan["ordered_cumulative"] == D("402.50")
    assert float(next_jan["ordered_yoy_pct"]) == pytest.approx(100 * (240 / 141.5 - 1))
    jan_1, _, feb_1, feb_2, *_ = kpi["budget_trends"]
    assert jan_1["cumulative_variance"] == D("-9.60")
    assert feb_1["cumulative_plan"] is None and feb_1["cumulative_received"] == D("101")
    assert feb_2["over_budget"] is True


def test_abc_ties_use_material_id(engine, known_snapshot):
    path = known_snapshot / "order_items.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("2,1,2,2,20.25", "2,1,2,10,10.10"), encoding="utf-8")
    run_etl(engine, known_snapshot)
    rows = report(engine, analytics=AnalyticsSettings(abc_a=0.4))["material_abc_xyz"]
    assert [(row["material_id"], row["abc"]) for row in rows] == [(1, "A"), (2, "B"), (3, "B")]
