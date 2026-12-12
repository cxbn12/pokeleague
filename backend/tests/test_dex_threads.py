"""The API serves requests from a thread pool and all threads share one Dex and one SQLite
connection. Learnsets are cached for the life of the process, so a query corrupted by a
concurrent one would make a legal team illegal until restart (found in a desktop UI check:
"hydreigon cannot learn 'dark-pulse'" after the Team page loaded six Pokémon at once)."""
from concurrent.futures import ThreadPoolExecutor

from app import db
from app.rules.config import LearnsetRules
from app.rules.dex import Dex


def test_learnsets_are_correct_under_concurrent_first_use():
    rules = LearnsetRules()
    expected = Dex(db.connect())
    names = [n for n, m in expected.mons.items() if m.is_default][:300]
    want = {n: expected.learnable(expected.mon(n), rules) for n in names}

    for _ in range(3):                              # a fresh Dex each round: cold caches
        dex = Dex(db.connect())
        with ThreadPoolExecutor(16) as pool:
            got = dict(pool.map(lambda n: (n, dex.learnable(dex.mon(n), rules)), names * 2))
        wrong = [n for n in names if got[n] != want[n]]
        assert not wrong, f"{len(wrong)} learnsets differ under concurrency, e.g. {wrong[:3]}"
