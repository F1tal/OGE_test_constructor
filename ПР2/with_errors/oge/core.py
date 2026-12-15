"""Предметное ядро: не зависит от Flask, SQLite и HTML."""
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
import random


class DomainError(ValueError):
    """Некорректные параметры предметной области."""


@dataclass(frozen=True)
class Task:
    prototype: str
    topic: str
    text: str
    answer: str
    explanation: str
    params: dict

    def to_dict(self):
        return asdict(self)


class TaskTemplate(ABC):
    """Единый контракт полиморфных генераторов (Strategy)."""
    topic: str
    title: str
    variants: dict

    @abstractmethod
    def generate(self, variant: str, rng: random.Random) -> Task:
        """Сгенерировать допустимые параметры, текст и эталон вместе."""


class EncodingTemplate(TaskTemplate):
    topic, title = 'encoding', 'Кодирование информации'
    variants = {'text_bytes': 'Объём текста', 'alphabet_bits': 'Мощность алфавита'}

    def generate(self, variant, rng):
        if variant == 'text_bytes':
            n, bits = rng.randint(20, 200), rng.choice([8, 16, 32])
            return Task(variant, self.topic,
                        f'Текст содержит {n} символов. Каждый символ кодируется {bits} битами. '
                        'Служебные данные не учитываются. Каков объём текста в байтах?',
                        str(n * bits // 8), f'{n} × {bits} / 8 = {n * bits // 8} байт.',
                        {'symbols': n, 'bits_per_symbol': bits})
        if variant == 'alphabet_bits':
            bits = rng.randint(2, 8)
            return Task(variant, self.topic,
                        f'Алфавит содержит {2 ** bits} символов. Все символы имеют равномерные '
                        'двоичные коды. Какова минимальная длина одного кода в битах?',
                        str(bits), f'2^{bits} = {2 ** bits}, поэтому требуется {bits} бит.',
                        {'alphabet_size': 2 ** bits})
        raise DomainError('Неизвестный прототип кодирования.')


class NumbersTemplate(TaskTemplate):
    topic, title = 'numbers', 'Системы счисления'
    variants = {'binary_decimal': 'Из двоичной в десятичную', 'decimal_binary': 'Из десятичной в двоичную'}

    def generate(self, variant, rng):
        n = rng.randint(8, 255)
        if variant == 'binary_decimal':
            text, answer = f'Переведите число {n:b} из двоичной системы в десятичную.', str(n)
        elif variant == 'decimal_binary':
            text, answer = f'Запишите число {n} в двоичной системе без ведущих нулей.', f'{n:b}'
        else:
            raise DomainError('Неизвестный прототип систем счисления.')
        terms = ' + '.join(str(2 ** i) for i in range(7, -1, -1) if n & (1 << i))
        return Task(variant, self.topic, text, answer,
                    f'{n:b}₂ = {terms} = {n}₁₀.', {'decimal': n, 'binary': f'{n:b}'})


class LogicTemplate(TaskTemplate):
    topic, title = 'logic', 'Логические выражения'
    variants = {'interval_count': 'Количество решений', 'not_threshold': 'Отрицание условия'}

    def generate(self, variant, rng):
        a = rng.randint(2, 20)
        b = a + rng.randint(2, 12)
        if variant == 'interval_count':
            return Task(variant, self.topic,
                        f'Сколько целых чисел x удовлетворяет выражению (x > {a}) И (x < {b})?',
                        str(b - a - 1), f'Целые числа от {a + 1} до {b - 1}: {b} − {a} − 1 = {b-a-1}.',
                        {'lower': a, 'upper': b})
        if variant == 'not_threshold':
            return Task(variant, self.topic,
                        f'Найдите наименьшее целое число x, для которого истинно НЕ (x < {a}).',
                        str(a), f'НЕ (x < {a}) равносильно x ≥ {a}. Минимальное целое: {a}.',
                        {'threshold': a})
        raise DomainError('Неизвестный логический прототип.')


class Generator:
    """Композиция стратегий; новый шаблон подключается через конструктор."""
    def __init__(self, templates=None):
        self._templates = tuple(templates or (EncodingTemplate(), NumbersTemplate(), LogicTemplate()))
        self._by_topic = {t.topic: t for t in self._templates}
        self._by_variant = {v: t for t in self._templates for v in t.variants}

    def catalog(self):
        return [{'id': t.topic, 'title': t.title, 'variants': dict(t.variants)} for t in self._templates]

    @staticmethod
    def validate_seed(seed):
        if type(seed) is not int or not 0 <= seed <= 2 ** 31 - 1:
            raise DomainError('Seed должен быть целым числом от 0 до 2147483647.')

    def preview(self, variant, seed):
        self.validate_seed(seed)
        if variant not in self._by_variant:
            raise DomainError('Выберите существующий прототип.')
        return self._by_variant[variant].generate(variant, random.Random(seed))

    def build(self, topics, count, seed):
        self.validate_seed(seed)
        if not topics or len(set(topics)) != len(topics) or any(t not in self._by_topic for t in topics):
            raise DomainError('Выберите от одной до трёх различных тем.')
        if type(count) is not int or not 1 <= count < 10:
            raise DomainError('Количество заданий на тему: от 1 до 10.')
        rng, tasks = random.Random(seed), []
        for topic in topics:
            template = self._by_topic[topic]
            variants = list(template.variants)
            rng.shuffle(variants)
            for i in range(count):
                tasks.append(template.generate(variants[i % len(variants)], rng).to_dict())
        return tasks


class Grader:
    """Проверка коротких ответов без исполнения пользовательского кода."""
    def grade(self, tasks, answers):
        if len(tasks) != len(answers):
            raise DomainError('Количество ответов не соответствует заданиям.')
        normalized = [str(answer).strip() for answer in answers]
        checks = [answer == task['answer'] for task, answer in zip(tasks, normalized)]
        return {'score': sum(checks), 'total': len(tasks), 'checks': checks,
                'answers': [answer[:100] for answer in normalized]}
