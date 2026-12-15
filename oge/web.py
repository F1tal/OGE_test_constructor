import hmac
import os
from pathlib import Path
import secrets
import sqlite3
from functools import wraps
from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from .core import DomainError, Generator, Grader
from .storage import SQLiteRepository
from .service import TestService


def create_app(config=None):
    app = Flask(__name__, instance_path=str(Path(__file__).resolve().parent.parent / 'instance'))
    Path(app.instance_path).mkdir(exist_ok=True)
    keyfile = Path(app.instance_path) / 'secret.key'
    if not keyfile.exists():
        try:
            with keyfile.open('x', encoding='ascii') as f:
                f.write(secrets.token_hex(32))
        except FileExistsError:
            pass
    app.config.update(SECRET_KEY=os.environ.get('SECRET_KEY') or keyfile.read_text('ascii'),
                      DATABASE=str(Path(app.instance_path) / 'oge.sqlite3'),
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                      MAX_CONTENT_LENGTH=65536)
    if config:
        app.config.update(config)
    repo, generator = SQLiteRepository(app.config['DATABASE']), Generator()
    service = TestService(repo, generator, Grader())
    app.extensions.update(repo=repo, generator=generator, service=service)

    @app.before_request
    def csrf_guard():
        session.setdefault('csrf', secrets.token_hex(24))
        if request.method == 'POST' and not hmac.compare_digest(session['csrf'].encode('utf-8'), request.form.get('csrf', '').encode('utf-8')):
            abort(400, description='Форма устарела. Обновите страницу и повторите действие.')

    @app.context_processor
    def context():
        return {'catalog': generator.catalog(), 'csrf': session.get('csrf'), 'teacher': session.get('username')}

    def teacher_required(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not session.get('teacher_id'):
                return redirect(url_for('login'))
            return fn(*args, **kwargs)
        return wrapper

    def number(name, default):
        try:
            return int(request.form.get(name, default))
        except (ValueError, TypeError):
            raise DomainError('Количество и seed должны быть целыми числами.')

    def settings():
        return request.form.getlist('topics'), number('count', 2), number('seed', 0)

    def own_attempt(token):
        if token not in session.get('attempts', []):
            abort(403)
        attempt = repo.get_attempt(token)
        if not attempt:
            abort(404)
        return attempt

    def remember(token):
        session['attempts'] = (session.get('attempts', []) + [token])[-30:]
        return redirect(url_for('attempt', token=token))

    @app.route('/')
    def index():
        return render_template('index.html')

    @app.route('/practice', methods=['GET', 'POST'])
    def practice():
        if request.method == 'POST':
            topics, count, seed = settings()
            return remember(service.start(request.form.get('name', ''), topics=topics, count=count, seed=seed))
        return render_template('builder.html', mode='practice', seed=secrets.randbelow(1000000))

    @app.route('/sandbox', methods=['GET', 'POST'])
    def sandbox():
        task = None
        variant = request.form.get('variant', 'text_bytes')
        seed = number('seed', 42)
        if request.method == 'POST':
            task = generator.preview(variant, seed)
        return render_template('sandbox.html', task=task, variant=variant, seed=seed)

    @app.route('/register', methods=['GET', 'POST'])
    def register():
        if request.method == 'POST':
            username, password = request.form.get('username', '').strip(), request.form.get('password', '')
            if not 3 <= len(username) <= 40 or not 8 <= len(password) <= 128:
                raise DomainError('Логин: 3–40 символов. Пароль: 8–128 символов.')
            try:
                repo.add_teacher(username, generate_password_hash(password))
            except sqlite3.IntegrityError:
                raise DomainError('Такой логин уже занят.')
            flash('Учётная запись создана. Войдите с новым паролем.')
            return redirect(url_for('login'))
        return render_template('auth.html', register=True)

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        if request.method == 'POST':
            user = repo.teacher(request.form.get('username', '').strip())
            if not user or not check_password_hash(user['password_hash'], request.form.get('password', '')):
                raise DomainError('Неверный логин или пароль.')
            attempts = session.get('attempts', [])
            session.clear()
            session.update(teacher_id=user['id'], username=user['username'], csrf=secrets.token_hex(24), attempts=attempts)
            return redirect(url_for('dashboard'))
        return render_template('auth.html', register=False)

    @app.post('/logout')
    def logout():
        session.clear()
        return redirect(url_for('index'))

    @app.route('/teacher')
    @teacher_required
    def dashboard():
        return render_template('dashboard.html', tests=repo.list_tests(session['teacher_id']))

    @app.route('/teacher/new', methods=['GET', 'POST'])
    @teacher_required
    def create_test():
        if request.method == 'POST':
            topics, count, seed = settings()
            token = service.create_test(session['teacher_id'], request.form.get('title', ''), topics, count, seed)
            return redirect(url_for('results', token=token))
        return render_template('builder.html', mode='teacher', seed=secrets.randbelow(1000000))

    @app.route('/t/<token>', methods=['GET', 'POST'])
    def join(token):
        test = repo.get_test(token)
        if not test:
            abort(404)
        if request.method == 'POST':
            return remember(service.start(request.form.get('name', ''), test_id=token))
        return render_template('join.html', test=test)

    @app.route('/a/<token>', methods=['GET', 'POST'])
    def attempt(token):
        data = own_attempt(token)
        if request.method == 'POST':
            answers = [request.form.get(f'answer_{i}', '')[:100] for i in range(len(data['tasks']))]
            service.submit(token, answers)
            return redirect(url_for('attempt', token=token))
        return render_template('attempt.html', attempt=data)

    @app.route('/teacher/<token>/results')
    @teacher_required
    def results(token):
        test = repo.get_test(token)
        if not test:
            abort(404)
        if test['teacher_id'] != session['teacher_id']:
            abort(403)
        results = repo.results(token)
        summary = service.summarize(test['tasks'], results)
        return render_template('results.html', test=test, results=results, summary=summary)

    @app.errorhandler(DomainError)
    def domain_error(error):
        return render_template('error.html', code=400, message=str(error)), 400

    @app.errorhandler(sqlite3.OperationalError)
    def storage_error(error):
        app.logger.exception('SQLite operation failed')
        return render_template('error.html', code=503, message='Хранилище временно недоступно. Повторите запрос позже.'), 503

    for code in (400, 403, 404, 413):
        def handler(error):
            messages = {400: 'Некорректный запрос или устаревшая форма.', 403: 'Нет доступа к этим данным.',
                        404: 'Страница не найдена.', 413: 'Слишком большой запрос.'}
            return render_template('error.html', code=error.code, message=messages[error.code]), error.code
        app.register_error_handler(code, handler)
    return app
