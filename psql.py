#!/usr/bin/env python3
"""
PostgreSQL Fair Performance Test
Абсолютно честный тест с фиксированным количеством операций
"""

import time
import random
import string
import json
import os
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import statistics

try:
    import psycopg2
    from psycopg2.extras import execute_batch
except ImportError:
    print("❌ Ошибка: необходимо установить psycopg2")
    print("Выполните: pip install psycopg2-binary")
    exit(1)

# ============================================================================
# КОНФИГУРАЦИЯ - ИДЕНТИЧНА ДЛЯ ОБОИХ ТЕСТОВ
# ============================================================================

# Подключение к PostgreSQL
DB_CONFIG = {
    'host': 'localhost',
    'port': 5432,
    'database': 'benchmark_db',
    'user': 'postgres',
    'password': 'postgres'
}

# Фиксированное количество операций (НЕ время!)
TOTAL_USERS = 50_000          # Точное количество пользователей для вставки
TOTAL_POSTS = 20_000          # Точное количество постов
TOTAL_COMMENTS = 30_000       # Точное количество комментариев

# Количество SELECT запросов для теста чтения
SELECT_QUERIES = 10_000       # Фиксированное количество запросов

# Количество UPDATE операций
UPDATE_OPERATIONS = 1_000     # Фиксированное количество обновлений

# Параметры
BATCH_SIZE = 100              # Размер батча для INSERT
NUM_READ_THREADS = 4          # Потоков для чтения
RANDOM_SEED = 42              # Для воспроизводимости

# Режим durability (ВАЖНО: одинаков для обеих БД!)
# 'fast' = synchronous_commit=off (PostgreSQL) / synchronous=OFF (SQLite)
# 'safe' = synchronous_commit=on (PostgreSQL) / synchronous=FULL (SQLite)
DURABILITY_MODE = 'safe'

RESULTS_FILE = "benchmark_postgresql_fair_results.json"


class Colors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    BOLD = '\033[1m'
    END = '\033[0m'


def print_header(text):
    print(f"\n{Colors.BOLD}{Colors.CYAN}{'='*70}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.CYAN}{text.center(70)}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.CYAN}{'='*70}{Colors.END}\n")


def print_stat(label, value, unit=""):
    print(f"{Colors.BOLD}{label:.<45}{Colors.END} {Colors.GREEN}{value:>12}{unit}{Colors.END}")


def generate_random_string(length=20):
    return ''.join(random.choices(string.ascii_letters + string.digits, k=length))


def get_connection(autocommit=False):
    """Создание подключения к PostgreSQL с настройками durability"""
    try:
        conn = psycopg2.connect(**DB_CONFIG)

        # Если нужен autocommit, устанавливаем ДО любых запросов
        if autocommit:
            conn.autocommit = True

        cursor = conn.cursor()

        # Устанавливаем режим durability
        if DURABILITY_MODE == 'fast':
            cursor.execute("SET synchronous_commit = off")
        else:
            cursor.execute("SET synchronous_commit = on")

        cursor.close()

        # Если не autocommit, коммитим SET команду
        if not autocommit:
            conn.commit()

        return conn
    except psycopg2.Error as e:
        print(f"{Colors.RED}❌ Ошибка подключения к PostgreSQL: {e}{Colors.END}")
        print(f"\n{Colors.YELLOW}Убедитесь что:{Colors.END}")
        print(f"  1. PostgreSQL запущен")
        print(f"  2. База данных '{DB_CONFIG['database']}' создана")
        print(f"  3. Пользователь и пароль верны")
        exit(1)


def setup_database():
    """Инициализация базы данных"""
    print(f"{Colors.YELLOW}📦 Инициализация PostgreSQL базы данных...{Colors.END}")

    conn = get_connection(autocommit=True)
    cursor = conn.cursor()

    # Удаляем старые таблицы
    cursor.execute("DROP TABLE IF EXISTS comments CASCADE")
    cursor.execute("DROP TABLE IF EXISTS posts CASCADE")
    cursor.execute("DROP TABLE IF EXISTS users CASCADE")

    # Создаём таблицы (идентичная структура)
    cursor.execute("""
        CREATE TABLE users (
            id SERIAL PRIMARY KEY,
            username VARCHAR(50) NOT NULL,
            email VARCHAR(100) NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            score INTEGER DEFAULT 0
        )
    """)

    cursor.execute("""
        CREATE TABLE posts (
            id SERIAL PRIMARY KEY,
            user_id INTEGER REFERENCES users(id),
            title VARCHAR(100) NOT NULL,
            content TEXT NOT NULL,
            views INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE TABLE comments (
            id SERIAL PRIMARY KEY,
            post_id INTEGER REFERENCES posts(id),
            user_id INTEGER REFERENCES users(id),
            content TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Индексы создаём ПОСЛЕ вставки данных (так честнее)

    conn.commit()
    cursor.close()
    conn.close()

    print(f"{Colors.GREEN}✓ Таблицы созданы{Colors.END}")


def create_indexes():
    """Создание индексов после вставки данных"""
    print(f"{Colors.YELLOW}📇 Создание индексов...{Colors.END}")

    conn = get_connection(autocommit=True)
    cursor = conn.cursor()

    start = time.time()

    cursor.execute("CREATE INDEX idx_posts_user ON posts(user_id)")
    cursor.execute("CREATE INDEX idx_comments_post ON comments(post_id)")
    cursor.execute("CREATE INDEX idx_comments_user ON comments(user_id)")
    cursor.execute("CREATE INDEX idx_users_score ON users(score)")
    cursor.execute("CREATE INDEX idx_posts_views ON posts(views)")

    elapsed = time.time() - start

    cursor.close()
    conn.close()

    print(f"{Colors.GREEN}✓ Индексы созданы за {elapsed:.2f} сек{Colors.END}")
    return elapsed


def run_inserts():
    """
    Фаза 1: INSERT операции
    Вставляем ТОЧНОЕ количество записей
    """
    print_header("📥 ФАЗА 1: INSERT ОПЕРАЦИИ")

    local_random = random.Random(RANDOM_SEED)

    conn = get_connection()
    cursor = conn.cursor()

    results = {
        'users': {'count': 0, 'time': 0, 'times': []},
        'posts': {'count': 0, 'time': 0, 'times': []},
        'comments': {'count': 0, 'time': 0, 'times': []}
    }

    # INSERT Users
    print(f"{Colors.CYAN}Вставка {TOTAL_USERS:,} пользователей...{Colors.END}")
    start = time.time()

    for i in range(0, TOTAL_USERS, BATCH_SIZE):
        batch_start = time.time()
        batch_count = min(BATCH_SIZE, TOTAL_USERS - i)

        users = [(generate_random_string(10),
                  f"{generate_random_string(8)}@example.com",
                  local_random.randint(0, 1000))
                 for _ in range(batch_count)]

        execute_batch(cursor,
            "INSERT INTO users (username, email, score) VALUES (%s, %s, %s)",
            users
        )
        conn.commit()

        results['users']['times'].append(time.time() - batch_start)
        results['users']['count'] += batch_count

        # Прогресс
        if (i + batch_count) % 10000 == 0 or i + batch_count == TOTAL_USERS:
            pct = (i + batch_count) / TOTAL_USERS * 100
            print(f"\r  Прогресс: {pct:.0f}% ({i + batch_count:,}/{TOTAL_USERS:,})", end='', flush=True)

    results['users']['time'] = time.time() - start
    print(f"\n{Colors.GREEN}  ✓ Пользователи: {results['users']['time']:.2f} сек{Colors.END}")

    # INSERT Posts
    print(f"{Colors.CYAN}Вставка {TOTAL_POSTS:,} постов...{Colors.END}")
    start = time.time()

    for i in range(0, TOTAL_POSTS, BATCH_SIZE):
        batch_start = time.time()
        batch_count = min(BATCH_SIZE, TOTAL_POSTS - i)

        posts = [(local_random.randint(1, TOTAL_USERS),
                  generate_random_string(30),
                  generate_random_string(200),
                  local_random.randint(0, 10000))
                 for _ in range(batch_count)]

        execute_batch(cursor,
            "INSERT INTO posts (user_id, title, content, views) VALUES (%s, %s, %s, %s)",
            posts
        )
        conn.commit()

        results['posts']['times'].append(time.time() - batch_start)
        results['posts']['count'] += batch_count

        if (i + batch_count) % 5000 == 0 or i + batch_count == TOTAL_POSTS:
            pct = (i + batch_count) / TOTAL_POSTS * 100
            print(f"\r  Прогресс: {pct:.0f}% ({i + batch_count:,}/{TOTAL_POSTS:,})", end='', flush=True)

    results['posts']['time'] = time.time() - start
    print(f"\n{Colors.GREEN}  ✓ Посты: {results['posts']['time']:.2f} сек{Colors.END}")

    # INSERT Comments
    print(f"{Colors.CYAN}Вставка {TOTAL_COMMENTS:,} комментариев...{Colors.END}")
    start = time.time()

    for i in range(0, TOTAL_COMMENTS, BATCH_SIZE):
        batch_start = time.time()
        batch_count = min(BATCH_SIZE, TOTAL_COMMENTS - i)

        comments = [(local_random.randint(1, TOTAL_POSTS),
                     local_random.randint(1, TOTAL_USERS),
                     generate_random_string(100))
                    for _ in range(batch_count)]

        execute_batch(cursor,
            "INSERT INTO comments (post_id, user_id, content) VALUES (%s, %s, %s)",
            comments
        )
        conn.commit()

        results['comments']['times'].append(time.time() - batch_start)
        results['comments']['count'] += batch_count

        if (i + batch_count) % 10000 == 0 or i + batch_count == TOTAL_COMMENTS:
            pct = (i + batch_count) / TOTAL_COMMENTS * 100
            print(f"\r  Прогресс: {pct:.0f}% ({i + batch_count:,}/{TOTAL_COMMENTS:,})", end='', flush=True)

    results['comments']['time'] = time.time() - start
    print(f"\n{Colors.GREEN}  ✓ Комментарии: {results['comments']['time']:.2f} сек{Colors.END}")

    cursor.close()
    conn.close()

    return results


def run_selects():
    """
    Фаза 2: SELECT операции
    Выполняем ТОЧНОЕ количество запросов
    """
    print_header("📖 ФАЗА 2: SELECT ОПЕРАЦИИ")

    # Предопределённые запросы (идентичны для обеих БД)
    queries = [
        # Простые SELECT
        ("SELECT * FROM users WHERE score > %s LIMIT 100", lambda r: (r.randint(0, 500),)),
        ("SELECT * FROM posts WHERE views > %s LIMIT 100", lambda r: (r.randint(0, 5000),)),
        ("SELECT * FROM users WHERE id = %s", lambda r: (r.randint(1, TOTAL_USERS),)),
        ("SELECT * FROM posts WHERE id = %s", lambda r: (r.randint(1, TOTAL_POSTS),)),

        # JOIN запросы
        ("""
        SELECT u.username, COUNT(p.id) as post_count
        FROM users u
        LEFT JOIN posts p ON u.id = p.user_id
        WHERE u.id BETWEEN %s AND %s
        GROUP BY u.id, u.username
        LIMIT 50
        """, lambda r: (r.randint(1, TOTAL_USERS - 1000), r.randint(TOTAL_USERS - 999, TOTAL_USERS))),

        ("""
        SELECT p.title, u.username, COUNT(c.id) as comment_count
        FROM posts p
        JOIN users u ON p.user_id = u.id
        LEFT JOIN comments c ON p.id = c.post_id
        WHERE p.id BETWEEN %s AND %s
        GROUP BY p.id, p.title, u.username
        ORDER BY comment_count DESC
        LIMIT 30
        """, lambda r: (r.randint(1, TOTAL_POSTS - 500), r.randint(TOTAL_POSTS - 499, TOTAL_POSTS))),

        # Агрегация
        ("SELECT AVG(score), MAX(score), MIN(score), COUNT(*) FROM users WHERE score > %s",
         lambda r: (r.randint(0, 500),)),
        ("SELECT COUNT(*) FROM posts WHERE views > %s", lambda r: (r.randint(0, 5000),)),

        # Подзапросы
        ("""
        SELECT * FROM users
        WHERE id IN (
            SELECT user_id FROM posts WHERE views > %s LIMIT 100
        )
        LIMIT 50
        """, lambda r: (r.randint(1000, 5000),)),

        ("""
        SELECT p.*,
               (SELECT COUNT(*) FROM comments c WHERE c.post_id = p.id) as comment_count
        FROM posts p
        WHERE p.views > %s
        LIMIT 20
        """, lambda r: (r.randint(5000, 9000),))
    ]

    # Распределяем запросы по потокам
    queries_per_thread = SELECT_QUERIES // NUM_READ_THREADS

    def worker(thread_id, num_queries):
        local_random = random.Random(RANDOM_SEED + 100 + thread_id)
        conn = get_connection()
        cursor = conn.cursor()

        times = []

        for i in range(num_queries):
            query, param_gen = local_random.choice(queries)
            params = param_gen(local_random)

            start = time.time()
            try:
                cursor.execute(query, params)
                cursor.fetchall()
                times.append(time.time() - start)
            except psycopg2.Error as e:
                print(f"{Colors.RED}Ошибка SELECT: {e}{Colors.END}")

        cursor.close()
        conn.close()
        return times

    print(f"{Colors.CYAN}Выполнение {SELECT_QUERIES:,} SELECT запросов в {NUM_READ_THREADS} потоках...{Colors.END}")

    all_times = []
    start = time.time()

    with ThreadPoolExecutor(max_workers=NUM_READ_THREADS) as executor:
        futures = [executor.submit(worker, i, queries_per_thread) for i in range(NUM_READ_THREADS)]

        for future in as_completed(futures):
            all_times.extend(future.result())

    total_time = time.time() - start

    print(f"{Colors.GREEN}✓ SELECT завершён за {total_time:.2f} сек{Colors.END}")

    return {
        'count': len(all_times),
        'total_time': total_time,
        'times': all_times
    }


def run_updates():
    """
    Фаза 3: UPDATE операции
    Выполняем ТОЧНОЕ количество обновлений
    """
    print_header("✏️ ФАЗА 3: UPDATE ОПЕРАЦИИ")

    local_random = random.Random(RANDOM_SEED + 200)

    conn = get_connection()
    cursor = conn.cursor()

    times = []

    print(f"{Colors.CYAN}Выполнение {UPDATE_OPERATIONS:,} UPDATE операций...{Colors.END}")

    start = time.time()

    for i in range(UPDATE_OPERATIONS):
        op_start = time.time()

        # Чередуем разные типы UPDATE
        op_type = i % 4

        if op_type == 0:
            # Обновление одной записи по ID
            cursor.execute(
                "UPDATE users SET score = score + %s WHERE id = %s",
                (local_random.randint(1, 50), local_random.randint(1, TOTAL_USERS))
            )
        elif op_type == 1:
            # Обновление одной записи по ID
            cursor.execute(
                "UPDATE posts SET views = views + %s WHERE id = %s",
                (local_random.randint(1, 100), local_random.randint(1, TOTAL_POSTS))
            )
        elif op_type == 2:
            # Обновление нескольких записей
            cursor.execute(
                "UPDATE users SET score = score + %s WHERE score BETWEEN %s AND %s",
                (local_random.randint(1, 10), local_random.randint(0, 400), local_random.randint(500, 1000))
            )
        else:
            # Обновление нескольких записей
            cursor.execute(
                "UPDATE posts SET views = views + %s WHERE views BETWEEN %s AND %s",
                (local_random.randint(1, 50), local_random.randint(0, 4000), local_random.randint(5000, 10000))
            )

        conn.commit()
        times.append(time.time() - op_start)

        if (i + 1) % 200 == 0 or i + 1 == UPDATE_OPERATIONS:
            pct = (i + 1) / UPDATE_OPERATIONS * 100
            print(f"\r  Прогресс: {pct:.0f}% ({i + 1:,}/{UPDATE_OPERATIONS:,})", end='', flush=True)

    total_time = time.time() - start

    cursor.close()
    conn.close()

    print(f"\n{Colors.GREEN}✓ UPDATE завершён за {total_time:.2f} сек{Colors.END}")

    return {
        'count': len(times),
        'total_time': total_time,
        'times': times
    }


def run_mixed_workload():
    """
    Фаза 4: Смешанная нагрузка
    Одновременно читаем и пишем (конкурентный доступ)
    """
    print_header("🔀 ФАЗА 4: СМЕШАННАЯ НАГРУЗКА")

    MIXED_DURATION = 10  # секунд

    results = {
        'inserts': {'count': 0, 'times': []},
        'selects': {'count': 0, 'times': []},
        'updates': {'count': 0, 'times': []},
        'duration': MIXED_DURATION
    }

    stop_flag = {'stop': False}

    def insert_worker():
        local_random = random.Random(RANDOM_SEED + 300)
        conn = get_connection()
        cursor = conn.cursor()

        count = 0
        times = []

        while not stop_flag['stop']:
            start = time.time()
            try:
                cursor.execute(
                    "INSERT INTO users (username, email, score) VALUES (%s, %s, %s)",
                    (generate_random_string(10), f"{generate_random_string(8)}@example.com",
                     local_random.randint(0, 1000))
                )
                conn.commit()
                times.append(time.time() - start)
                count += 1
            except:
                conn.rollback()

        cursor.close()
        conn.close()
        return count, times

    def select_worker(thread_id):
        local_random = random.Random(RANDOM_SEED + 400 + thread_id)
        conn = get_connection()
        cursor = conn.cursor()

        count = 0
        times = []

        while not stop_flag['stop']:
            start = time.time()
            try:
                cursor.execute(
                    "SELECT * FROM users WHERE score > %s LIMIT 50",
                    (local_random.randint(0, 500),)
                )
                cursor.fetchall()
                times.append(time.time() - start)
                count += 1
            except:
                pass

        cursor.close()
        conn.close()
        return count, times

    def update_worker():
        local_random = random.Random(RANDOM_SEED + 500)
        conn = get_connection()
        cursor = conn.cursor()

        count = 0
        times = []

        while not stop_flag['stop']:
            start = time.time()
            try:
                cursor.execute(
                    "UPDATE users SET score = score + %s WHERE id = %s",
                    (local_random.randint(1, 10), local_random.randint(1, TOTAL_USERS))
                )
                conn.commit()
                times.append(time.time() - start)
                count += 1
            except:
                conn.rollback()

        cursor.close()
        conn.close()
        return count, times

    print(f"{Colors.CYAN}Смешанная нагрузка {MIXED_DURATION} секунд...{Colors.END}")
    print(f"  • 1 поток INSERT")
    print(f"  • 1 поток UPDATE")
    print(f"  • {NUM_READ_THREADS} потоков SELECT")

    with ThreadPoolExecutor(max_workers=NUM_READ_THREADS + 2) as executor:
        insert_future = executor.submit(insert_worker)
        update_future = executor.submit(update_worker)
        select_futures = [executor.submit(select_worker, i) for i in range(NUM_READ_THREADS)]

        # Ждём указанное время
        for i in range(MIXED_DURATION):
            time.sleep(1)
            print(f"\r  Осталось: {MIXED_DURATION - i - 1} сек", end='', flush=True)

        stop_flag['stop'] = True

        # Собираем результаты
        ins_count, ins_times = insert_future.result()
        results['inserts']['count'] = ins_count
        results['inserts']['times'] = ins_times

        upd_count, upd_times = update_future.result()
        results['updates']['count'] = upd_count
        results['updates']['times'] = upd_times

        for f in select_futures:
            count, times = f.result()
            results['selects']['count'] += count
            results['selects']['times'].extend(times)

    print(f"\n{Colors.GREEN}✓ Смешанная нагрузка завершена{Colors.END}")
    print(f"  • INSERT: {results['inserts']['count']:,} операций")
    print(f"  • UPDATE: {results['updates']['count']:,} операций")
    print(f"  • SELECT: {results['selects']['count']:,} операций")

    return results


def get_db_stats():
    """Получение статистики базы данных"""
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM users")
    users = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM posts")
    posts = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM comments")
    comments = cursor.fetchone()[0]

    cursor.execute(f"SELECT pg_database_size('{DB_CONFIG['database']}') / (1024.0 * 1024.0)")
    db_size = float(cursor.fetchone()[0])

    # Размер только таблиц (без системных)
    cursor.execute("""
        SELECT SUM(pg_total_relation_size(quote_ident(tablename))) / (1024.0 * 1024.0)
        FROM pg_tables
        WHERE schemaname = 'public'
    """)
    tables_size = float(cursor.fetchone()[0] or 0)

    cursor.close()
    conn.close()

    return {
        'users': users,
        'posts': posts,
        'comments': comments,
        'db_size_mb': db_size,
        'tables_size_mb': tables_size
    }


def safe_percentile(data, percentile):
    """Безопасный расчёт перцентиля"""
    if not data:
        return 0
    sorted_data = sorted(data)
    idx = int(len(sorted_data) * percentile / 100)
    idx = min(idx, len(sorted_data) - 1)
    return sorted_data[idx]


def run_benchmark():
    """Запуск полного бенчмарка"""
    print_header("🐘 ЧЕСТНЫЙ ТЕСТ PostgreSQL")

    print(f"{Colors.CYAN}Параметры теста:{Colors.END}")
    print(f"  • Пользователей: {TOTAL_USERS:,}")
    print(f"  • Постов: {TOTAL_POSTS:,}")
    print(f"  • Комментариев: {TOTAL_COMMENTS:,}")
    print(f"  • SELECT запросов: {SELECT_QUERIES:,}")
    print(f"  • UPDATE операций: {UPDATE_OPERATIONS:,}")
    print(f"  • Размер батча: {BATCH_SIZE}")
    print(f"  • Потоков чтения: {NUM_READ_THREADS}")
    print(f"  • Durability: {DURABILITY_MODE.upper()}")
    print(f"  • Random seed: {RANDOM_SEED}")

    random.seed(RANDOM_SEED)

    # Проверка подключения
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT version()")
        version = cursor.fetchone()[0].split(',')[0]
        print(f"\n{Colors.GREEN}✓ {version}{Colors.END}\n")
        cursor.close()
        conn.close()
    except Exception as e:
        print(f"{Colors.RED}❌ Ошибка подключения: {e}{Colors.END}")
        return

    total_start = time.time()

    # Инициализация
    setup_database()

    # Фаза 1: INSERT
    insert_results = run_inserts()

    # Создание индексов
    index_time = create_indexes()

    # Фаза 2: SELECT
    select_results = run_selects()

    # Фаза 3: UPDATE
    update_results = run_updates()

    # Фаза 4: Mixed
    mixed_results = run_mixed_workload()

    total_time = time.time() - total_start

    # Статистика БД
    db_stats = get_db_stats()

    # Вывод результатов
    print_header("📊 РЕЗУЛЬТАТЫ")

    print(f"{Colors.BOLD}{Colors.BLUE}▶ INSERT:{Colors.END}")
    total_insert_time = (insert_results['users']['time'] +
                         insert_results['posts']['time'] +
                         insert_results['comments']['time'])
    total_records = TOTAL_USERS + TOTAL_POSTS + TOTAL_COMMENTS
    print_stat("Всего записей", f"{total_records:,}")
    print_stat("Общее время", f"{total_insert_time:.2f}", " сек")
    print_stat("Записей/сек", f"{total_records/total_insert_time:,.0f}")

    all_insert_times = (insert_results['users']['times'] +
                        insert_results['posts']['times'] +
                        insert_results['comments']['times'])
    if all_insert_times:
        print_stat("Латентность батча avg", f"{statistics.mean(all_insert_times)*1000:.2f}", " ms")
        print_stat("Латентность батча p95", f"{safe_percentile(all_insert_times, 95)*1000:.2f}", " ms")
        print_stat("Латентность батча p99", f"{safe_percentile(all_insert_times, 99)*1000:.2f}", " ms")

    print(f"\n{Colors.BOLD}{Colors.BLUE}▶ SELECT:{Colors.END}")
    print_stat("Всего запросов", f"{select_results['count']:,}")
    print_stat("Общее время", f"{select_results['total_time']:.2f}", " сек")
    print_stat("Запросов/сек", f"{select_results['count']/select_results['total_time']:,.0f}")
    if select_results['times']:
        print_stat("Латентность avg", f"{statistics.mean(select_results['times'])*1000:.2f}", " ms")
        print_stat("Латентность p95", f"{safe_percentile(select_results['times'], 95)*1000:.2f}", " ms")
        print_stat("Латентность p99", f"{safe_percentile(select_results['times'], 99)*1000:.2f}", " ms")

    print(f"\n{Colors.BOLD}{Colors.BLUE}▶ UPDATE:{Colors.END}")
    print_stat("Всего операций", f"{update_results['count']:,}")
    print_stat("Общее время", f"{update_results['total_time']:.2f}", " сек")
    print_stat("Операций/сек", f"{update_results['count']/update_results['total_time']:,.0f}")
    if update_results['times']:
        print_stat("Латентность avg", f"{statistics.mean(update_results['times'])*1000:.2f}", " ms")
        print_stat("Латентность p95", f"{safe_percentile(update_results['times'], 95)*1000:.2f}", " ms")
        print_stat("Латентность p99", f"{safe_percentile(update_results['times'], 99)*1000:.2f}", " ms")

    print(f"\n{Colors.BOLD}{Colors.BLUE}▶ MIXED WORKLOAD ({mixed_results['duration']}s):{Colors.END}")
    print_stat("INSERT операций", f"{mixed_results['inserts']['count']:,}")
    print_stat("UPDATE операций", f"{mixed_results['updates']['count']:,}")
    print_stat("SELECT операций", f"{mixed_results['selects']['count']:,}")
    total_mixed = (mixed_results['inserts']['count'] +
                   mixed_results['updates']['count'] +
                   mixed_results['selects']['count'])
    print_stat("Всего ops/sec", f"{total_mixed/mixed_results['duration']:,.0f}")

    print(f"\n{Colors.BOLD}{Colors.BLUE}▶ БАЗА ДАННЫХ:{Colors.END}")
    print_stat("Пользователей", f"{db_stats['users']:,}")
    print_stat("Постов", f"{db_stats['posts']:,}")
    print_stat("Комментариев", f"{db_stats['comments']:,}")
    print_stat("Размер таблиц", f"{db_stats['tables_size_mb']:.2f}", " MB")
    print_stat("Размер БД (всего)", f"{db_stats['db_size_mb']:.2f}", " MB")
    print_stat("Время создания индексов", f"{index_time:.2f}", " сек")

    print(f"\n{Colors.BOLD}{Colors.BLUE}▶ ИТОГО:{Colors.END}")
    print_stat("Общее время теста", f"{total_time:.2f}", " сек")

    # Экспорт в JSON
    results = {
        'timestamp': datetime.now().isoformat(),
        'database': 'PostgreSQL',
        'config': {
            'total_users': TOTAL_USERS,
            'total_posts': TOTAL_POSTS,
            'total_comments': TOTAL_COMMENTS,
            'select_queries': SELECT_QUERIES,
            'update_operations': UPDATE_OPERATIONS,
            'batch_size': BATCH_SIZE,
            'num_read_threads': NUM_READ_THREADS,
            'durability_mode': DURABILITY_MODE,
            'random_seed': RANDOM_SEED
        },
        'insert': {
            'total_records': total_records,
            'total_time_sec': total_insert_time,
            'records_per_sec': total_records / total_insert_time,
            'latency_avg_ms': statistics.mean(all_insert_times) * 1000 if all_insert_times else 0,
            'latency_p95_ms': safe_percentile(all_insert_times, 95) * 1000,
            'latency_p99_ms': safe_percentile(all_insert_times, 99) * 1000
        },
        'select': {
            'total_queries': select_results['count'],
            'total_time_sec': select_results['total_time'],
            'queries_per_sec': select_results['count'] / select_results['total_time'],
            'latency_avg_ms': statistics.mean(select_results['times']) * 1000 if select_results['times'] else 0,
            'latency_p95_ms': safe_percentile(select_results['times'], 95) * 1000,
            'latency_p99_ms': safe_percentile(select_results['times'], 99) * 1000
        },
        'update': {
            'total_operations': update_results['count'],
            'total_time_sec': update_results['total_time'],
            'operations_per_sec': update_results['count'] / update_results['total_time'],
            'latency_avg_ms': statistics.mean(update_results['times']) * 1000 if update_results['times'] else 0,
            'latency_p95_ms': safe_percentile(update_results['times'], 95) * 1000,
            'latency_p99_ms': safe_percentile(update_results['times'], 99) * 1000
        },
        'mixed': {
            'duration_sec': mixed_results['duration'],
            'insert_count': mixed_results['inserts']['count'],
            'update_count': mixed_results['updates']['count'],
            'select_count': mixed_results['selects']['count'],
            'total_ops_per_sec': total_mixed / mixed_results['duration']
        },
        'database_stats': db_stats,
        'index_creation_time_sec': index_time,
        'total_benchmark_time_sec': total_time
    }

    with open(RESULTS_FILE, 'w', encoding='utf-8') as f:
        json.dump(results, f, indent=2, ensure_ascii=False)

    print(f"\n{Colors.CYAN}📁 Результаты сохранены в {RESULTS_FILE}{Colors.END}")

    print(f"\n{Colors.BOLD}{Colors.GREEN}{'='*70}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.GREEN}{'✓ ТЕСТ ЗАВЕРШЁН'.center(70)}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.GREEN}{'='*70}{Colors.END}\n")


if __name__ == "__main__":
    try:
        run_benchmark()
    except KeyboardInterrupt:
        print(f"\n\n{Colors.YELLOW}⚠️  Тест прерван{Colors.END}\n")
    except Exception as e:
        print(f"\n{Colors.RED}❌ Ошибка: {e}{Colors.END}\n")
        import traceback
        traceback.print_exc()
