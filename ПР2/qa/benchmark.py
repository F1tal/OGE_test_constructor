"""Reproduce the PR1 index and PR2 index on identical synthetic rows."""
import cProfile
import json
import platform
import pstats
import sqlite3
import statistics
import tempfile
import time
import tracemalloc
from pathlib import Path

from oge.storage import RESULTS_INDEX, RESULTS_SQL, SQLiteRepository


def build_db(path):
    repo = SQLiteRepository(path)
    tasks = '[{"answer":"3","text":"Пример"}]'
    result = '{"score":1,"total":1,"checks":[true],"answers":["3"]}'
    with repo.connection() as db:
        db.execute("DROP INDEX attempts_completed_order")
        db.execute("CREATE INDEX attempts_test ON attempts(test_id)")
        db.execute("INSERT INTO teachers VALUES(1,'qa','fixture')")
        db.execute("INSERT INTO tests(id,teacher_id,title,tasks,config) VALUES('T',1,'QA','[]','{}')")
        db.executemany(
            """INSERT INTO attempts(id,test_id,name,tasks,state,result,submitted_at)
               VALUES(?, 'T', 'QA', ?, ?, ?, ?)""",
            ((str(i), tasks, "submitted" if i % 200 == 0 else "in_progress",
              result if i % 200 == 0 else None,
              f"2026-01-01 00:{i // 3600:02}:{i // 60 % 60:02}" if i % 200 == 0 else None)
             for i in range(50000)),
        )
    return repo


def metrics(repo, label, directory):
    with repo.connection() as db:
        plan = [row[3] for row in db.execute("EXPLAIN QUERY PLAN " + RESULTS_SQL, ("T",))]
        steps = 0

        def count_step():
            nonlocal steps
            steps += 1
            return 0

        db.set_progress_handler(count_step, 1)
        db.execute(RESULTS_SQL, ("T",)).fetchall()
    profile = cProfile.Profile()
    profile.enable()
    for _ in range(50):
        repo.results("T")
    profile.disable()
    profile.dump_stats(directory / f"{label}.prof")
    with (directory / f"{label}-profile.txt").open("w", encoding="utf-8") as file:
        pstats.Stats(profile, stream=file).strip_dirs().sort_stats("cumulative").print_stats(18)
    for _ in range(5):
        repo.results("T")
    elapsed = []
    for _ in range(7):
        started = time.perf_counter_ns()
        for _ in range(15):
            repo.results("T")
        elapsed.append((time.perf_counter_ns() - started) / 15000)
    tracemalloc.start()
    rows = repo.results("T")
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {"median_us": round(statistics.median(elapsed), 1),
            "series_us": [round(value, 1) for value in elapsed],
            "peak_python_bytes": peak, "sqlite_vm_steps": steps, "plan": plan}, rows


def main():
    directory = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix="oge-bench-", dir=directory) as tmp:
        repo = build_db(Path(tmp) / "bench.sqlite3")
        before, rows_before = metrics(repo, "baseline", directory)
        with repo.connection() as db:
            db.execute("DROP INDEX attempts_test")
            db.execute(RESULTS_INDEX)
        after, rows_after = metrics(repo, "optimized", directory)
    assert rows_before == rows_after and len(rows_after) == 250
    result = {"python": platform.python_version(), "system": platform.platform(),
              "sqlite": sqlite3.sqlite_version, "rows": 50000, "submitted": 250,
              "baseline": before, "optimized": after,
              "improvement_pct": round((1 - after["median_us"] / before["median_us"]) * 100, 1)}
    (directory / "benchmark.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
