import random
import pytest
from oge.core import DomainError, Generator, Grader, TaskTemplate, Task


@pytest.mark.parametrize('variant', ['text_bytes', 'alphabet_bits', 'binary_decimal', 'decimal_binary', 'interval_count', 'not_threshold'])
def test_templates_and_oracles(variant):
    generator = Generator()
    for seed in range(250):
        t = generator.preview(variant, seed)
        assert t == generator.preview(variant, seed)
        p = t.params
        if variant == 'text_bytes':
            assert 20 <= p['symbols'] <= 200 and p['bits_per_symbol'] in (8, 16, 32)
            expected = p['symbols'] * p['bits_per_symbol'] // 8
        elif variant == 'alphabet_bits':
            assert 4 <= p['alphabet_size'] <= 256
            expected = (p['alphabet_size'] - 1).bit_length()
        elif variant in ('binary_decimal', 'decimal_binary'):
            assert 8 <= p['decimal'] <= 255 and int(p['binary'], 2) == p['decimal']
            expected = p['decimal'] if variant == 'binary_decimal' else bin(p['decimal'])[2:]
        elif variant == 'interval_count':
            assert 2 <= p['lower'] <= 20 and 2 <= p['upper'] - p['lower'] <= 12
            expected = sum(p['lower'] < x < p['upper'] for x in range(-100, 101))
        else:
            expected = min(x for x in range(-100, 101) if not x < p['threshold'])
        assert str(expected) == t.answer


def test_balanced_variants_and_reproducibility():
    g = Generator()
    tasks = g.build(['encoding', 'numbers', 'logic'], 10, 0)
    assert len(tasks) == 30
    assert len({t['prototype'] for t in tasks}) == 6
    assert tasks == g.build(['encoding', 'numbers', 'logic'], 10, 0)
    assert tasks != g.build(['encoding', 'numbers', 'logic'], 10, 1)


@pytest.mark.parametrize('topics,count,seed', [([], 1, 0), (['bad'], 1, 0), (['logic','logic'], 1, 0), (['logic'], 0, 0), (['logic'], 11, 0), (['logic'], 1, -1), (['logic'], 1, 2**31), (['logic'], True, 1)])
def test_invalid_generation(topics, count, seed):
    with pytest.raises(DomainError):
        Generator().build(topics, count, seed)


def test_unknown_prototype():
    with pytest.raises(DomainError):
        Generator().preview('unknown', 1)


def test_grading_normalization_and_no_code_execution():
    tasks = [{'answer': '12'}, {'answer': '101'}, {'answer': '3'}]
    result = Grader().grade(tasks, [' 12 ', '0101', '__import__("os")'])
    assert result['checks'] == [True, False, False]
    assert result['score'] == 1
    with pytest.raises(DomainError):
        Grader().grade(tasks, [])


def test_strategy_extension_without_generator_changes():
    class FixedTemplate(TaskTemplate):
        topic, title, variants = 'fixed', 'Fixed', {'fixed': 'Fixed'}
        def generate(self, variant, rng):
            return Task(variant, self.topic, '1 + 1?', '2', '1 + 1 = 2', {})
    assert Generator([FixedTemplate()]).build(['fixed'], 1, 0)[0]['answer'] == '2'


def test_does_not_modify_global_random_state():
    before = random.getstate()
    Generator().build(['logic'], 2, 42)
    assert before == random.getstate()
