"""Сценарии приложения; зависимости передаются через конструктор."""
import secrets
from .core import DomainError


class TestService:
    def __init__(self, repository, generator, grader):
        self._repository = repository
        self._generator = generator
        self._grader = grader

    def create_test(self, teacher_id, title, topics, count, seed):
        title = title.strip()
        if not 1 <= len(title) <= 120:
            raise DomainError('Название теста должно содержать от 1 до 120 символов.')
        tasks = self._generator.build(topics, count, seed)
        token = secrets.token_urlsafe(18)
        self._repository.save_test(token, teacher_id, title, tasks,
                                   {'topics': topics, 'count': count, 'seed': seed})
        return token

    def start(self, name, *, test_id=None, topics=None, count=2, seed=0):
        name = name.strip()
        if not 1 <= len(name) <= 80:
            raise DomainError('Введите имя или псевдоним длиной от 1 до 80 символов.')
        if test_id is not None:
            test = self._repository.get_test(test_id)
            if not test:
                raise DomainError('Тест не найден.')
            tasks = test['tasks']
        else:
            tasks = self._generator.build(topics, count, seed)
        token = secrets.token_urlsafe(24)
        self._repository.save_attempt(token, test_id, name, tasks)
        return token

    def submit(self, token, answers):
        attempt = self._repository.get_attempt(token)
        if not attempt:
            raise DomainError('Попытка не найдена.')
        if attempt['state'] == 'submitted':
            return attempt['result']
        result = self._grader.grade(attempt['tasks'], answers)
        self._repository.submit(token, result)
        return self._repository.get_attempt(token)['result']

    @staticmethod
    def summarize(tasks, results):
        if not results:
            return []
        rows = []
        for i, task in enumerate(tasks):
            correct = sum(row['result']['checks'][i] for row in results)
            skipped = sum(not row['result']['answers'][i] for row in results)
            rows.append({
                'text': task['text'],
                'correct': correct,
                'wrong': len(results) - correct - skipped,
                'skipped': skipped,
            })
        return rows
