import re
from concurrent.futures import ThreadPoolExecutor
import pytest
from oge.web import create_app
from oge.storage import SQLiteRepository


@pytest.fixture
def app(tmp_path):
    return create_app({'TESTING': True, 'SECRET_KEY': 'test-only', 'DATABASE': str(tmp_path / 'test.sqlite3')})


def post(client, path, data=None):
    client.get('/')
    with client.session_transaction() as s:
        csrf = s['csrf']
    return client.post(path, data={'csrf': csrf, **(data or {})})


def login(client, username='teacher'):
    assert post(client, '/register', {'username': username, 'password': 'password123'}).status_code == 302
    assert post(client, '/login', {'username': username, 'password': 'password123'}).status_code == 302


def create_test(client):
    return post(client, '/teacher/new', {'title': 'Пробный тест', 'topics': ['logic', 'numbers'], 'count': '2', 'seed': '42'}).location.split('/')[2]


def test_teacher_student_roundtrip_and_restart(app):
    teacher, pupil = app.test_client(), app.test_client()
    login(teacher)
    token = create_test(teacher)
    assert teacher.get(f'/teacher/{token}/results').status_code == 200
    response = post(pupil, f'/t/{token}', {'name': 'Ученик'})
    attempt_url = response.location
    attempt_id = attempt_url.rsplit('/', 1)[1]
    repo = app.extensions['repo']
    attempt = repo.get_attempt(attempt_id)
    html = pupil.get(attempt_url).get_data(as_text=True)
    assert 'explanation' not in html and 'Правильный ответ' not in html
    answers = {f'answer_{i}': t['answer'] for i, t in enumerate(attempt['tasks'])}
    assert post(pupil, attempt_url, answers).status_code == 302
    assert repo.get_attempt(attempt_id)['result']['score'] == 4
    assert '4 / 4' in pupil.get(attempt_url).get_data(as_text=True)
    assert 'Ученик' in teacher.get(f'/teacher/{token}/results').get_data(as_text=True)
    post(pupil, attempt_url, {})
    assert repo.get_attempt(attempt_id)['result']['score'] == 4
    restarted = SQLiteRepository(app.config['DATABASE'])
    assert restarted.get_test(token)['tasks'] == attempt['tasks']
    assert restarted.results(token)[0]['result']['score'] == 4


def test_authorization_csrf_and_result_isolation(app):
    a, b, pupil, stranger = [app.test_client() for _ in range(4)]
    login(a, 'first')
    login(b, 'second')
    token = create_test(a)
    assert b.get(f'/teacher/{token}/results').status_code == 403
    assert stranger.get(f'/teacher/{token}/results').status_code == 302
    attempt_url = post(pupil, f'/t/{token}', {'name': 'Иван'}).location
    assert stranger.get(attempt_url).status_code == 403
    assert post(stranger, attempt_url).status_code == 403
    assert pupil.post(attempt_url).status_code == 400
    assert pupil.post(attempt_url, data={'csrf': 'неверный токен'}).status_code == 400
    assert pupil.get('/t/not-found').status_code == 404


def test_practice_empty_answers_and_html_escaping(app):
    client = app.test_client()
    response = post(client, '/practice', {'name': '<script>alert(1)</script>', 'topics': ['encoding'], 'count': 1, 'seed': 0})
    assert response.status_code == 302
    post(client, response.location)
    html = client.get(response.location).get_data(as_text=True)
    assert '0 / 1' in html and '&lt;script&gt;' in html and '<script>alert' not in html


@pytest.mark.parametrize('data', [ {'topics': ['logic'], 'count': 'abc'}, {'topics': ['logic'], 'count': '20'}, {'topics': ['x'], 'count': '1'}, {'topics': [], 'count': '1'}, {'topics': ['logic'], 'seed': '-2'}])
def test_bad_form(app, data):
    assert post(app.test_client(), '/practice', {'name':'A', 'seed':'0', **data}).status_code == 400


def test_sandbox_and_auth_validation(app):
    client = app.test_client()
    assert post(client, '/sandbox', {'variant':'text_bytes', 'seed':'42'}).status_code == 200
    assert post(client, '/sandbox', {'variant':'evil', 'seed':'42'}).status_code == 400
    assert post(client, '/register', {'username':'a', 'password':'123'}).status_code == 400
    login(client)
    assert post(client, '/register', {'username':'teacher', 'password':'password123'}).status_code == 400
    assert post(client, '/login', {'username':'teacher', 'password':'bad'}).status_code == 400
    assert post(client, '/logout').status_code == 302
    assert client.get('/teacher/new').status_code == 302


def test_atomic_submission(app):
    repo = app.extensions['repo']
    token = app.extensions['service'].start('Параллельная проверка', topics=['logic'], count=1, seed=1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        changed = list(pool.map(lambda score: repo.submit(token, {'score': score}), [0, 1]))
    assert sorted(changed) == [False, True]


def test_storage_error_has_safe_message(app, monkeypatch):
    import sqlite3
    def fail(*args, **kwargs):
        raise sqlite3.OperationalError('private diagnostic')
    monkeypatch.setattr(app.extensions['repo'], 'get_test', fail)
    response = app.test_client().get('/t/any')
    assert response.status_code == 503
    assert b'private diagnostic' not in response.data


def test_summary_ignores_unfinished_and_other_tests(app):
    teacher, pupil = app.test_client(), app.test_client()
    login(teacher)
    token = create_test(teacher)
    other = create_test(teacher)
    url = f'/teacher/{token}/results'
    post(pupil, f'/t/{token}', {'name': 'А'})
    extra = post(pupil, f'/t/{other}', {'name': 'Б'}).location
    post(pupil, extra)
    assert 'Результаты по заданиям' not in teacher.get(url).get_data(as_text=True)

    tasks = app.extensions['repo'].get_test(token)['tasks']
    for answer in [tasks[0]['answer'], 'нет', '  ']:
        path = post(pupil, f'/t/{token}', {'name': 'А'}).location
        post(pupil, path, {'answer_0': answer})
        post(pupil, path, {})
    page = re.sub(r'>\s+<', '><', teacher.get(url).get_data(as_text=True))
    assert page.count('<td>1</td><td>1</td><td>1</td>') == 1
    assert page.count('<td>0</td><td>0</td><td>3</td>') == 3
