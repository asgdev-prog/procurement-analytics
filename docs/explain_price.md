# Планы выполнения PPV

Результаты совпали точно для 97952 строк.

Планы получены в одном сеансе после прогрева обоими запросами. Время зависит от среды и кеша.

## Соединение всех подходящих котировок и сортировка

```text
Unique  (cost=1.62..53377.23 rows=103584 width=46) (actual rows=97952.00 loops=1)
  Buffers: shared hit=104344
  ->  Incremental Sort  (cost=1.62..52397.77 rows=391786 width=46) (actual rows=672267.00 loops=1)
        Sort Key: i.item_id, h.effective_date DESC
        Presorted Key: i.item_id
        Full-sort Groups: 19244  Sort Method: quicksort  Average Memory: 26kB  Peak Memory: 26kB
        Buffers: shared hit=104344
        ->  Nested Loop Left Join  (cost=1.18..41669.06 rows=391786 width=46) (actual rows=672267.00 loops=1)
              Join Filter: (h.effective_date <= purchase_orders.order_date)
              Rows Removed by Join Filter: 503157
              Buffers: shared hit=104344
              ->  Nested Loop  (cost=0.88..18262.60 rows=97947 width=24) (actual rows=97952.00 loops=1)
                    Buffers: shared hit=89047
                    ->  Nested Loop  (cost=0.59..14312.68 rows=97947 width=24) (actual rows=97952.00 loops=1)
                          Buffers: shared hit=79046
                          ->  Index Scan using order_items_pkey on order_items i  (cost=0.29..3465.05 rows=103584 width=24) (actual rows=103584.00 loops=1)
                                Index Searches: 1
                                Buffers: shared hit=1046
                          ->  Memoize  (cost=0.30..0.33 rows=1 width=8) (actual rows=0.95 loops=103584)
                                Cache Key: i.order_id
                                Cache Mode: logical
                                Hits: 77584  Misses: 26000  Evictions: 0  Overflows: 0  Memory Usage: 2687kB
                                Buffers: shared hit=78000
                                ->  Index Scan using purchase_orders_pkey on purchase_orders  (cost=0.29..0.32 rows=1 width=8) (actual rows=0.95 loops=26000)
                                      Index Cond: (order_id = i.order_id)
                                      Filter: (status = 'ACTIVE'::text)
                                      Rows Removed by Filter: 0
                                      Index Searches: 26000
                                      Buffers: shared hit=78000
                    ->  Memoize  (cost=0.29..0.31 rows=1 width=4) (actual rows=1.00 loops=97952)
                          Cache Key: i.material_id
                          Cache Mode: logical
                          Hits: 92952  Misses: 5000  Evictions: 0  Overflows: 0  Memory Usage: 508kB
                          Buffers: shared hit=10001
                          ->  Index Only Scan using materials_pkey on materials m  (cost=0.28..0.30 rows=1 width=4) (actual rows=1.00 loops=5000)
                                Index Cond: (material_id = i.material_id)
                                Heap Fetches: 0
                                Index Searches: 5000
                                Buffers: shared hit=10001
              ->  Memoize  (cost=0.30..0.53 rows=12 width=14) (actual rows=12.00 loops=97952)
                    Cache Key: i.material_id
                    Cache Mode: logical
                    Hits: 92952  Misses: 5000  Evictions: 0  Overflows: 0  Memory Usage: 3145kB
                    Buffers: shared hit=15297
                    ->  Index Scan using price_history_pkey on price_history h  (cost=0.29..0.52 rows=12 width=14) (actual rows=12.00 loops=5000)
                          Index Cond: (material_id = i.material_id)
                          Index Searches: 5000
                          Buffers: shared hit=15297
Planning:
  Buffers: shared hit=36
Planning Time: 1.294 ms
Execution Time: 2732.337 ms
```

## Адресный поиск котировки через LATERAL и LIMIT

```text
Nested Loop Left Join  (cost=1.17..374544.82 rows=97947 width=46) (actual rows=97952.00 loops=1)
  Buffers: shared hit=382903
  ->  Nested Loop  (cost=0.88..18262.60 rows=97947 width=24) (actual rows=97952.00 loops=1)
        Buffers: shared hit=89047
        ->  Nested Loop  (cost=0.59..14312.68 rows=97947 width=24) (actual rows=97952.00 loops=1)
              Buffers: shared hit=79046
              ->  Index Scan using order_items_pkey on order_items i  (cost=0.29..3465.05 rows=103584 width=24) (actual rows=103584.00 loops=1)
                    Index Searches: 1
                    Buffers: shared hit=1046
              ->  Memoize  (cost=0.30..0.33 rows=1 width=8) (actual rows=0.95 loops=103584)
                    Cache Key: i.order_id
                    Cache Mode: logical
                    Hits: 77584  Misses: 26000  Evictions: 0  Overflows: 0  Memory Usage: 2687kB
                    Buffers: shared hit=78000
                    ->  Index Scan using purchase_orders_pkey on purchase_orders  (cost=0.29..0.32 rows=1 width=8) (actual rows=0.95 loops=26000)
                          Index Cond: (order_id = i.order_id)
                          Filter: (status = 'ACTIVE'::text)
                          Rows Removed by Filter: 0
                          Index Searches: 26000
                          Buffers: shared hit=78000
        ->  Memoize  (cost=0.29..0.31 rows=1 width=4) (actual rows=1.00 loops=97952)
              Cache Key: i.material_id
              Cache Mode: logical
              Hits: 92952  Misses: 5000  Evictions: 0  Overflows: 0  Memory Usage: 508kB
              Buffers: shared hit=10001
              ->  Index Only Scan using materials_pkey on materials m  (cost=0.28..0.30 rows=1 width=4) (actual rows=1.00 loops=5000)
                    Index Cond: (material_id = i.material_id)
                    Heap Fetches: 0
                    Index Searches: 5000
                    Buffers: shared hit=10001
  ->  Limit  (cost=0.29..3.62 rows=1 width=10) (actual rows=1.00 loops=97952)
        Buffers: shared hit=293856
        ->  Index Scan Backward using price_history_pkey on price_history h  (cost=0.29..13.62 rows=4 width=10) (actual rows=1.00 loops=97952)
              Index Cond: ((material_id = i.material_id) AND (effective_date <= purchase_orders.order_date))
              Index Searches: 97952
              Buffers: shared hit=293856
Planning:
  Buffers: shared hit=24
Planning Time: 1.095 ms
Execution Time: 1505.656 ms
```
