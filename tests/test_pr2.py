import pytest

from oge.core import DomainError, Generator, Grader
from oge.service import TestService as Service
from oge.storage import SQLiteRepository
from oge.web import create_app
from werkzeug.serving import make_server
from threading import Thread
from urllib.request import urlopen


@pytest.mark.parametrize("seed,valid", [(True, False), (-1, False), (0, True),
                                         (1, True), (2147483646, True),
                                         (2147483647, True), (2147483648, False)])
def test_seed_paths(seed, valid):
    if valid:
        assert Generator.validate_seed(seed) is None
    else:
        with pytest.raises(DomainError):
            Generator.validate_seed(seed)


@pytest.mark.parametrize("count,valid", [(0, False), (1, True), (2, True),
                                         (9, True), (10, True), (11, False),
                                         (-1, False), (True, False), ("2", False)])
def test_count_black_box(count, valid):
    generate = lambda: Generator().build(["logic"], count, 42)
    if valid:
        assert len(generate()) == count
    else:
        with pytest.raises(DomainError):
            generate()


class RepositoryStub:
    def __init__(self, state, reject_write=False):
        self.item = None if state is None else {
            "state": state, "tasks": [{"answer": "3"}],
            "result": {"score": 0} if state == "submitted" else None,
        }
        self.events = []
        self.reject_write = reject_write

    def get_attempt(self, token):
        self.events.append(("read", token))
        return self.item

    def submit(self, token, result):
        self.events.append(("write", token, result))
        if self.reject_write:
            raise OSError("write failed")
        self.item.update(state="submitted", result=result)
        return True


class GraderStub:
    def __init__(self, reject=False):
        self.calls = []
        self.reject = reject

    def grade(self, tasks, answers):
        self.calls.append((tasks, answers))
        if self.reject:
            raise DomainError("bad answers")
        return {"score": 1}


@pytest.mark.parametrize("state,reject_grade,reject_write,error,events", [
    (None, False, False, DomainError, ["read"]),
    ("submitted", False, False, None, ["read"]),
    ("in_progress", False, False, None, ["read", "write", "read"]),
    ("in_progress", True, False, DomainError, ["read"]),
    ("in_progress", False, True, OSError, ["read", "write"]),
])
def test_top_down_submit(state, reject_grade, reject_write, error, events):
    repo = RepositoryStub(state, reject_write)
    grader = GraderStub(reject_grade)
    service = Service(repo, None, grader)
    if error:
        with pytest.raises(error):
            service.submit("A", ["3"])
        if state == "in_progress":
            assert repo.item["state"] == "in_progress"
    else:
        assert service.submit("A", ["3"]) == {"score": int(state == "in_progress")}
    assert [event[0] for event in repo.events] == events
    assert all(event[1] == "A" for event in repo.events)
    assert grader.calls == ([([{"answer": "3"}], ["3"])] if state == "in_progress" else [])
    for event in repo.events:
        if event[0] == "write":
            assert event[2] == {"score": 1}


def test_driver_grader():
    assert Grader().grade([{"answer": "3"}], [" 3 "]) == {
        "score": 1, "total": 1, "checks": [True], "answers": ["3"]
    }


def test_driver_repository(tmp_path):
    repo = SQLiteRepository(tmp_path / "driver.sqlite3")
    repo.save_attempt("A", None, "Ученик", [{"answer": "3"}])
    assert repo.submit("A", {"score": 1})
    assert not repo.submit("A", {"score": 0})
    assert repo.get_attempt("A")["result"] == {"score": 1}


def test_bottom_up_assembled(tmp_path):
    repo = SQLiteRepository(tmp_path / "assembled.sqlite3")
    service = Service(repo, Generator(), Grader())
    token = service.start("Ученик", topics=["logic"], count=2, seed=42)
    answers = [task["answer"] for task in repo.get_attempt(token)["tasks"]]
    with pytest.raises(DomainError):
        service.submit(token, [])
    assert repo.get_attempt(token)["state"] == "in_progress"
    assert service.submit(token, answers)["score"] == 2
    assert service.submit(token, ["0", "0"])["score"] == 2


def test_empty_test_id_is_rejected_before_storage(tmp_path):
    repo = SQLiteRepository(tmp_path / "defect.sqlite3")
    with pytest.raises(DomainError, match="Тест не найден"):
        Service(repo, Generator(), Grader()).start("Ученик", test_id="", topics=["logic"])


def test_displayed_answer_and_checked_answer_are_identical():
    task = {"answer": "3"}
    answer = "3" + " " * 99 + "4"
    result = Grader().grade([task], [answer])
    assert result["answers"] == ["3"]
    assert result["checks"] == [True]


@pytest.mark.parametrize("role,token,status", [
    (None, "T", 302), (None, "absent", 302), ("owner", "absent", 404),
    ("other", "T", 403), ("owner", "T", 200),
])
def test_results_decision_table(tmp_path, role, token, status):
    app = create_app({"TESTING": True, "DATABASE": tmp_path / "matrix.sqlite3", "SECRET_KEY": "fixture"})
    repo = app.extensions["repo"]
    owner = repo.add_teacher("owner", "fixture")
    other = repo.add_teacher("other", "fixture")
    repo.save_test("T", owner, "QA results", [], {"seed": 42})
    client = app.test_client()
    if role:
        with client.session_transaction() as session:
            session["teacher_id"] = owner if role == "owner" else other
    response = client.get(f"/teacher/{token}/results")
    assert response.status_code == status
    if status == 302:
        assert response.location.endswith("/login")
    assert (b"QA results" in response.data) == (status == 200)


def test_local_http_smoke(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": tmp_path / "http.sqlite3", "SECRET_KEY": "fixture"})
    server = make_server("127.0.0.1", 0, app)
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        for path, phrase in [("/", "Подготовка к ОГЭ по информатике"), ("/sandbox", "ПЕСОЧНИЦА")]:
            with urlopen(base + path, timeout=5) as response:
                assert response.status == 200
                assert phrase in response.read().decode("utf-8")
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
