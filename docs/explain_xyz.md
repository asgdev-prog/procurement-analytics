# Планы выполнения XYZ

Результаты совпали с допуском 1E-9 для 5000 строк.

Планы получены в одном сеансе после прогрева обоими запросами. Время зависит от среды и кеша.

## Плотная сетка материалов и месяцев

```text
Sort  (cost=653205.78..653218.28 rows=5000 width=68) (actual rows=5000.00 loops=1)
  Sort Key: m.material_id
  Sort Method: quicksort  Memory: 424kB
  Buffers: shared hit=1405, temp read=1515 written=1868
  ->  HashAggregate  (cost=652823.59..652898.59 rows=5000 width=68) (actual rows=5000.00 loops=1)
        Group Key: m.material_id
        Batches: 1  Memory Usage: 4241kB
        Buffers: shared hit=1405, temp read=1515 written=1868
        ->  Hash Right Join  (cost=212602.02..615323.59 rows=5000000 width=36) (actual rows=180000.00 loops=1)
              Hash Cond: ((q.material_id = m.material_id) AND (q.month = (calendar.month_start)::date))
              Buffers: shared hit=1405, temp read=1515 written=1868
              ->  Subquery Scan on q  (cost=11591.22..15677.44 rows=97947 width=40) (actual rows=74863.00 loops=1)
                    Buffers: shared hit=1017, temp read=338 written=691
                    ->  HashAggregate  (cost=11591.22..14697.97 rows=97947 width=43) (actual rows=74863.00 loops=1)
                          Group Key: i.material_id, m_1.unit_code, (date_trunc('month'::text, (purchase_orders.order_date)::timestamp without time zone))::date
                          Planned Partitions: 4  Batches: 5  Memory Usage: 8241kB  Disk Usage: 3552kB
                          Buffers: shared hit=1017, temp read=338 written=691
                          ->  Hash Join  (cost=993.81..4061.54 rows=97947 width=17) (actual rows=97952.00 loops=1)
                                Hash Cond: (i.material_id = m_1.material_id)
                                Buffers: shared hit=1017
                                ->  Hash Join  (cost=824.31..2900.11 rows=97947 width=14) (actual rows=97952.00 loops=1)
                                      Hash Cond: (i.order_id = purchase_orders.order_id)
                                      Buffers: shared hit=960
                                      ->  Seq Scan on order_items i  (cost=0.00..1803.84 rows=103584 width=14) (actual rows=103584.00 loops=1)
                                            Buffers: shared hit=768
                                      ->  Hash  (cost=517.00..517.00 rows=24585 width=8) (actual rows=24585.00 loops=1)
                                            Buckets: 32768  Batches: 1  Memory Usage: 1217kB
                                            Buffers: shared hit=192
                                            ->  Seq Scan on purchase_orders  (cost=0.00..517.00 rows=24585 width=8) (actual rows=24585.00 loops=1)
                                                  Filter: (status = 'ACTIVE'::text)
                                                  Rows Removed by Filter: 1415
                                                  Buffers: shared hit=192
                                ->  Hash  (cost=107.00..107.00 rows=5000 width=7) (actual rows=5000.00 loops=1)
                                      Buckets: 8192  Batches: 1  Memory Usage: 264kB
                                      Buffers: shared hit=57
                                      ->  Seq Scan on materials m_1  (cost=0.00..107.00 rows=5000 width=7) (actual rows=5000.00 loops=1)
                                            Buffers: shared hit=57
              ->  Hash  (cost=101595.81..101595.81 rows=5000000 width=12) (actual rows=180000.00 loops=1)
                    Buckets: 262144  Batches: 64  Memory Usage: 2179kB
                    Buffers: shared hit=388, temp written=750
                    ->  Nested Loop Left Join  (cost=1395.15..101595.81 rows=5000000 width=12) (actual rows=180000.00 loops=1)
                          Buffers: shared hit=388
                          ->  Nested Loop  (cost=1395.14..1595.80 rows=5000 width=16) (actual rows=5000.00 loops=1)
                                Buffers: shared hit=388
                                ->  Result  (cost=0.64..0.66 rows=1 width=8) (actual rows=1.00 loops=1)
                                      Buffers: shared hit=6
                                      InitPlan 1
                                        ->  Limit  (cost=0.29..0.32 rows=1 width=4) (actual rows=1.00 loops=1)
                                              Buffers: shared hit=3
                                              ->  Index Scan using orders_date_idx on purchase_orders purchase_orders_1  (cost=0.29..758.29 rows=24585 width=4) (actual rows=1.00 loops=1)
                                                    Filter: (status = 'ACTIVE'::text)
                                                    Index Searches: 1
                                                    Buffers: shared hit=3
                                      InitPlan 2
                                        ->  Limit  (cost=0.29..0.32 rows=1 width=4) (actual rows=1.00 loops=1)
                                              Buffers: shared hit=3
                                              ->  Index Scan Backward using orders_date_idx on purchase_orders purchase_orders_2  (cost=0.29..758.29 rows=24585 width=4) (actual rows=1.00 loops=1)
                                                    Filter: (status = 'ACTIVE'::text)
                                                    Index Searches: 1
                                                    Buffers: shared hit=3
                                ->  Hash Right Join  (cost=1394.50..1545.14 rows=5000 width=8) (actual rows=5000.00 loops=1)
                                      Hash Cond: (price_history.material_id = m.material_id)
                                      Buffers: shared hit=382
                                      ->  HashAggregate  (cost=1225.00..1312.50 rows=5000 width=8) (actual rows=5000.00 loops=1)
                                            Group Key: price_history.material_id
                                            Batches: 1  Memory Usage: 409kB
                                            Buffers: shared hit=325
                                            ->  Seq Scan on price_history  (cost=0.00..925.00 rows=60000 width=8) (actual rows=60000.00 loops=1)
                                                  Buffers: shared hit=325
                                      ->  Hash  (cost=107.00..107.00 rows=5000 width=4) (actual rows=5000.00 loops=1)
                                            Buckets: 8192  Batches: 1  Memory Usage: 240kB
                                            Buffers: shared hit=57
                                            ->  Seq Scan on materials m  (cost=0.00..107.00 rows=5000 width=4) (actual rows=5000.00 loops=1)
                                                  Buffers: shared hit=57
                          ->  Function Scan on generate_series calendar  (cost=0.01..10.01 rows=1000 width=8) (actual rows=36.00 loops=5000)
Planning:
  Buffers: shared hit=24
Planning Time: 1.137 ms
Execution Time: 2515.697 ms
```

## Агрегация моментов без плотной сетки

```text
Sort  (cost=19355.55..19368.05 rows=5000 width=68) (actual rows=5000.00 loops=1)
  Sort Key: material_xyz.material_id
  Sort Method: quicksort  Memory: 424kB
  Buffers: shared hit=1405, temp read=338 written=691
  ->  Subquery Scan on material_xyz  (cost=18059.55..19048.36 rows=5000 width=68) (actual rows=5000.00 loops=1)
        Buffers: shared hit=1405, temp read=338 written=691
        ->  Nested Loop  (cost=18059.55..18998.36 rows=5000 width=154) (actual rows=5000.00 loops=1)
              Buffers: shared hit=1405, temp read=338 written=691
              ->  Result  (cost=0.64..0.66 rows=1 width=8) (actual rows=1.00 loops=1)
                    Buffers: shared hit=6
                    InitPlan 1
                      ->  Limit  (cost=0.29..0.32 rows=1 width=4) (actual rows=1.00 loops=1)
                            Buffers: shared hit=3
                            ->  Index Scan using orders_date_idx on purchase_orders purchase_orders_1  (cost=0.29..758.29 rows=24585 width=4) (actual rows=1.00 loops=1)
                                  Filter: (status = 'ACTIVE'::text)
                                  Index Searches: 1
                                  Buffers: shared hit=3
                    InitPlan 2
                      ->  Limit  (cost=0.29..0.32 rows=1 width=4) (actual rows=1.00 loops=1)
                            Buffers: shared hit=3
                            ->  Index Scan Backward using orders_date_idx on purchase_orders purchase_orders_2  (cost=0.29..758.29 rows=24585 width=4) (actual rows=1.00 loops=1)
                                  Filter: (status = 'ACTIVE'::text)
                                  Index Searches: 1
                                  Buffers: shared hit=3
              ->  Hash Left Join  (cost=18058.91..18222.69 rows=5000 width=72) (actual rows=5000.00 loops=1)
                    Hash Cond: (m.material_id = moments.material_id)
                    Buffers: shared hit=1399, temp read=338 written=691
                    ->  Hash Right Join  (cost=1394.50..1545.14 rows=5000 width=8) (actual rows=5000.00 loops=1)
                          Hash Cond: (price_history.material_id = m.material_id)
                          Buffers: shared hit=382
                          ->  HashAggregate  (cost=1225.00..1312.50 rows=5000 width=8) (actual rows=5000.00 loops=1)
                                Group Key: price_history.material_id
                                Batches: 1  Memory Usage: 409kB
                                Buffers: shared hit=325
                                ->  Seq Scan on price_history  (cost=0.00..925.00 rows=60000 width=8) (actual rows=60000.00 loops=1)
                                      Buffers: shared hit=325
                          ->  Hash  (cost=107.00..107.00 rows=5000 width=4) (actual rows=5000.00 loops=1)
                                Buckets: 8192  Batches: 1  Memory Usage: 240kB
                                Buffers: shared hit=57
                                ->  Seq Scan on materials m  (cost=0.00..107.00 rows=5000 width=4) (actual rows=5000.00 loops=1)
                                      Buffers: shared hit=57
                    ->  Hash  (cost=16661.91..16661.91 rows=200 width=68) (actual rows=5000.00 loops=1)
                          Buckets: 8192 (originally 1024)  Batches: 1 (originally 1)  Memory Usage: 319kB
                          Buffers: shared hit=1017, temp read=338 written=691
                          ->  Subquery Scan on moments  (cost=16656.91..16661.91 rows=200 width=68) (actual rows=5000.00 loops=1)
                                Buffers: shared hit=1017, temp read=338 written=691
                                ->  HashAggregate  (cost=16656.91..16659.91 rows=200 width=76) (actual rows=5000.00 loops=1)
                                      Group Key: i.material_id
                                      Batches: 1  Memory Usage: 4001kB
                                      Buffers: shared hit=1017, temp read=338 written=691
                                      ->  HashAggregate  (cost=11591.22..14697.97 rows=97947 width=43) (actual rows=74863.00 loops=1)
                                            Group Key: i.material_id, m_1.unit_code, (date_trunc('month'::text, (purchase_orders.order_date)::timestamp without time zone))::date
                                            Planned Partitions: 4  Batches: 5  Memory Usage: 8241kB  Disk Usage: 3552kB
                                            Buffers: shared hit=1017, temp read=338 written=691
                                            ->  Hash Join  (cost=993.81..4061.54 rows=97947 width=17) (actual rows=97952.00 loops=1)
                                                  Hash Cond: (i.material_id = m_1.material_id)
                                                  Buffers: shared hit=1017
                                                  ->  Hash Join  (cost=824.31..2900.11 rows=97947 width=14) (actual rows=97952.00 loops=1)
                                                        Hash Cond: (i.order_id = purchase_orders.order_id)
                                                        Buffers: shared hit=960
                                                        ->  Seq Scan on order_items i  (cost=0.00..1803.84 rows=103584 width=14) (actual rows=103584.00 loops=1)
                                                              Buffers: shared hit=768
                                                        ->  Hash  (cost=517.00..517.00 rows=24585 width=8) (actual rows=24585.00 loops=1)
                                                              Buckets: 32768  Batches: 1  Memory Usage: 1217kB
                                                              Buffers: shared hit=192
                                                              ->  Seq Scan on purchase_orders  (cost=0.00..517.00 rows=24585 width=8) (actual rows=24585.00 loops=1)
                                                                    Filter: (status = 'ACTIVE'::text)
                                                                    Rows Removed by Filter: 1415
                                                                    Buffers: shared hit=192
                                                  ->  Hash  (cost=107.00..107.00 rows=5000 width=7) (actual rows=5000.00 loops=1)
                                                        Buckets: 8192  Batches: 1  Memory Usage: 264kB
                                                        Buffers: shared hit=57
                                                        ->  Seq Scan on materials m_1  (cost=0.00..107.00 rows=5000 width=7) (actual rows=5000.00 loops=1)
                                                              Buffers: shared hit=57
Planning:
  Buffers: shared hit=24
Planning Time: 4.174 ms
Execution Time: 681.642 ms
```
