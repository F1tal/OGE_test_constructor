from oge.service import TestService as Service


def test_summary_counts_each_position_separately():
    tasks = [{'text': 'A'}, {'text': 'A'}]
    rows = [{'result': {'answers': ['1', ''], 'checks': [True, False]}},
            {'result': {'answers': ['2', ''], 'checks': [False, False]}}]
    assert Service.summarize(tasks, rows) == [
        {'text': 'A', 'correct': 1, 'wrong': 1, 'skipped': 0},
        {'text': 'A', 'correct': 0, 'wrong': 0, 'skipped': 2},
    ]


def test_summary_without_submissions():
    assert Service.summarize([{'text': 'A'}], []) == []
