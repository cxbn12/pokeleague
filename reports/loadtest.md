# Load test

Target `http://localhost:8080`, engine 0.4.0, snapshot 20261209T143032Z, run 2026-12-12 17:09:40. Machine: not given

## Browse (search, detail, related, types)

| Users | Requests | Errors | Req/s | p50 ms | p95 ms | p99 ms |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 3145 | 0 | 314.1 | 1.6 | 10.2 | 11.2 |
| 8 | 4171 | 0 | 416.4 | 17.4 | 37.5 | 47.1 |
| 32 | 4318 | 0 | 428.6 | 73.8 | 109.4 | 133.3 |

## Cost of one league run

600 battles (100 per held-out opponent): 0.459 s in the worker, **0.77 ms per battle**, 0.63 s end to end (median of three runs: 0.75, 0.78, 0.77 ms per battle).

## Browsing while the battle queue is full

20 trainers kept submitting league runs for 20.0 s (2 workers, at most 8 pending, 2 per trainer).

- League runs: 77 accepted, 77 done, 237 refused with 429, 0 failed, 1 served from cache.
- Queue wait: median 0.86 s, max 1.18 s. Submit to result: median 2.36 s, max 2.92 s.
- Browse at 8 users: p95 **65.3 ms** (idle: 37.5 ms), 250.9 req/s, 0 errors.
