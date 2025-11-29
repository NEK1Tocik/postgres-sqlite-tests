#!/usr/bin/env python3
"""
SQLite Web Load Performance Test
Тест с имитацией реальной веб-нагрузки: много конкурентных писателей и читателей
"""

import sqlite3
import time
import random
import string
import json
import os
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import statistics
import threading

# ============================================================================
# КОНФИГУРАЦИЯ - ИДЕНТИЧНА ДЛЯ ОБОИХ ТЕСТОВ
# ============================================================================

DB_FILE = "benchmark_sqlite_web.db"

# === БАЗОВЫЕ ДАННЫЕ (как в оригинале) ===
TOTAL_USERS = 50_000
TOTAL_POSTS = 20_000
TOTAL_COMMENTS = 30_000
BATCH_SIZE = 100
RANDOM_SEED = 42
DURABILITY_MODE = 'safe'

# === ВЕБ-НАГРУЗКА ===
# Имитация веб-приложения: много пользователей одновременно

# Фаза 1: Конкурентные операции (фиксированное количество)
CONCURRENT_WRITERS = 10          # Потоков, делающих INSERT/UPDATE одновременно
CONCURRENT_READERS = 20          # Потоков, делающих SELECT одновременно
OPERATIONS_PER_WRITER = 500      # Каждый писатель делает 500 операций
OPERATIONS_PER_READER = 1000     # Каждый читатель делает 1000 запросов

# Фаза 2: Смешанная веб-нагрузка (по времени, для сравнения throughput)
WEB_LOAD_DURATION = 30           # Секунд
WEB_WRITERS = 10                 # Писателей
WEB_READERS = 30                 # Читателей (типично читателей больше)

# Фаза 3: Стресс-тест транзакций
TRANSACTION_THREADS = 20         # Потоков с транзакциями
TRANSACTIONS_PER_THREAD = 100    # Транзакций на поток

RESULTS_FILE = "benchmark_sqlite_web_results.json"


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


def get_connection(readonly=False):
    """Создание подключения к SQLite"""
    if readonly:
        uri = f"file:{DB_FILE}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=60.0, check_same_thread=False)
    else:
        conn = sqlite3.connect(DB_FILE, timeout=60.0, check_same_thread=False)

    cursor = conn.cursor()

    # WAL mode для лучшей конкурентности
    cursor.execute("PRAGMA journal_mode=WAL")

    if DURABILITY_MODE == 'fast':
        cursor.execute("PRAGMA synchronous=OFF")
    else:
        cursor.execute("PRAGMA synchronous=FULL")

    cursor.execute("PRAGMA cache_size=-64000")
    cursor.execute("PRAGMA temp_store=MEMORY")

    # Важно для конкурентности - уменьшаем время ожидания блокировки
    cursor.execute("PRAGMA busy_timeout=60000")  # 60 секунд

    cursor.close()
    return conn


def setup_database():
    """Инициализация базы данных"""
    print(f"{Colors.YELLOW}📦 Инициализация SQLite базы данных...{Colors.END}")

    # Удаляем старые файлы
    for f in [DB_FILE, f"{DB_FILE}-wal", f"{DB_FILE}-shm"]:
        if os.path.exists(f):
            os.remove(f)

    conn = get_connection()
    cursor = conn.cursor()

    # Основные таблицы
    cursor.execute("""
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            email TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            score INTEGER DEFAULT 0,
            balance REAL DEFAULT 0.00
        )
    """)

    cursor.execute("""
        CREATE TABLE posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER REFERENCES users(id),
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            views INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE TABLE comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id INTEGER REFERENCES posts(id),
            user_id INTEGER REFERENCES users(id),
            content TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Таблицы для тестирования транзакций (как в e-commerce)
    cursor.execute("""
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER REFERENCES users(id),
            total REAL NOT NULL,
            status TEXT DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE TABLE order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER REFERENCES orders(id),
            product_name TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            price REAL NOT NULL
        )
    """)

    conn.commit()
    cursor.close()
    conn.close()

    print(f"{Colors.GREEN}✓ Таблицы созданы{Colors.END}")


def seed_initial_data():
    """Заполнение начальных данных (как в оригинальном тесте)"""
    print(f"{Colors.YELLOW}📥 Заполнение начальных данных...{Colors.END}")

    local_random = random.Random(RANDOM_SEED)
    conn = get_connection()
    cursor = conn.cursor()

    # Users
    print(f"  Вставка {TOTAL_USERS:,} пользователей...", end='', flush=True)
    start = time.time()
    for i in range(0, TOTAL_USERS, BATCH_SIZE):
        batch_count = min(BATCH_SIZE, TOTAL_USERS - i)
        users = [(generate_random_string(10),
                  f"{generate_random_string(8)}@example.com",
                  local_random.randint(0, 1000),
                  round(local_random.uniform(0, 10000), 2))
                 for _ in range(batch_count)]
        cursor.executemany(
            "INSERT INTO users (username, email, score, balance) VALUES (?, ?, ?, ?)",
            users)
        conn.commit()
    print(f" {time.time()-start:.1f}s")

    # Posts
    print(f"  Вставка {TOTAL_POSTS:,} постов...", end='', flush=True)
    start = time.time()
    for i in range(0, TOTAL_POSTS, BATCH_SIZE):
        batch_count = min(BATCH_SIZE, TOTAL_POSTS - i)
        posts = [(local_random.randint(1, TOTAL_USERS),
                  generate_random_string(30),
                  generate_random_string(200),
                  local_random.randint(0, 10000))
                 for _ in range(batch_count)]
        cursor.executemany(
            "INSERT INTO posts (user_id, title, content, views) VALUES (?, ?, ?, ?)",
            posts)
        conn.commit()
    print(f" {time.time()-start:.1f}s")

    # Comments
    print(f"  Вставка {TOTAL_COMMENTS:,} комментариев...", end='', flush=True)
    start = time.time()
    for i in range(0, TOTAL_COMMENTS, BATCH_SIZE):
        batch_count = min(BATCH_SIZE, TOTAL_COMMENTS - i)
        comments = [(local_random.randint(1, TOTAL_POSTS),
                     local_random.randint(1, TOTAL_USERS),
                     generate_random_string(100))
                    for _ in range(batch_count)]
        cursor.executemany(
            "INSERT INTO comments (post_id, user_id, content) VALUES (?, ?, ?)",
            comments)
        conn.commit()
    print(f" {time.time()-start:.1f}s")

    cursor.close()
    conn.close()

    print(f"{Colors.GREEN}✓ Данные загружены{Colors.END}")


def create_indexes():
    """Создание индексов"""
    print(f"{Colors.YELLOW}📇 Создание индексов...{Colors.END}")

    conn = get_connection()
    cursor = conn.cursor()

    start = time.time()
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_posts_user ON posts(user_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_comments_post ON comments(post_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_comments_user ON comments(user_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_users_score ON users(score)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_posts_views ON posts(views)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_order_items_order ON order_items(order_id)")
    conn.commit()
    elapsed = time.time() - start

    cursor.close()
    conn.close()

    print(f"{Colors.GREEN}✓ Индексы созданы за {elapsed:.2f} сек{Colors.END}")
    return elapsed


# ============================================================================
# ФАЗА 1: КОНКУРЕНТНЫЕ ОПЕРАЦИИ (фиксированное количество)
# ============================================================================

def run_concurrent_operations():
    """
    Много потоков одновременно пишут и читают
    Каждый поток выполняет ФИКСИРОВАННОЕ количество операций
    """
    print_header("🌐 ФАЗА 1: КОНКУРЕНТНЫЕ ОПЕРАЦИИ")

    print(f"{Colors.CYAN}Конфигурация:{Colors.END}")
    print(f"  • Писателей: {CONCURRENT_WRITERS} × {OPERATIONS_PER_WRITER} = {CONCURRENT_WRITERS * OPERATIONS_PER_WRITER:,} операций")
    print(f"  • Читателей: {CONCURRENT_READERS} × {OPERATIONS_PER_READER} = {CONCURRENT_READERS * OPERATIONS_PER_READER:,} запросов")

    results = {
        'writers': {'times': [], 'errors': 0},
        'readers': {'times': [], 'errors': 0}
    }

    results_lock = threading.Lock()

    def writer_worker(thread_id):
        """Поток-писатель: INSERT и UPDATE операции"""
        local_random = random.Random(RANDOM_SEED + thread_id)
        conn = get_connection()
        cursor = conn.cursor()

        times = []
        errors = 0

        for i in range(OPERATIONS_PER_WRITER):
            op_start = time.time()
            try:
                op_type = i % 3

                if op_type == 0:
                    # INSERT user
                    cursor.execute(
                        "INSERT INTO users (username, email, score, balance) VALUES (?, ?, ?, ?)",
                        (generate_random_string(10),
                         f"{generate_random_string(8)}@example.com",
                         local_random.randint(0, 1000),
                         round(local_random.uniform(0, 1000), 2))
                    )
                elif op_type == 1:
                    # UPDATE user score
                    cursor.execute(
                        "UPDATE users SET score = score + ? WHERE id = ?",
                        (local_random.randint(1, 50), local_random.randint(1, TOTAL_USERS))
                    )
                else:
                    # INSERT comment
                    cursor.execute(
                        "INSERT INTO comments (post_id, user_id, content) VALUES (?, ?, ?)",
                        (local_random.randint(1, TOTAL_POSTS),
                         local_random.randint(1, TOTAL_USERS),
                         generate_random_string(100))
                    )

                conn.commit()
                times.append(time.time() - op_start)

            except sqlite3.Error as e:
                try:
                    conn.rollback()
                except:
                    pass
                errors += 1

        cursor.close()
        conn.close()
        return times, errors

    def reader_worker(thread_id):
        """Поток-читатель: SELECT операции"""
        local_random = random.Random(RANDOM_SEED + 1000 + thread_id)
        conn = get_connection(readonly=True)
        cursor = conn.cursor()

        queries = [
            ("SELECT * FROM users WHERE score > ? LIMIT 50", lambda r: (r.randint(0, 500),)),
            ("SELECT * FROM posts WHERE views > ? LIMIT 50", lambda r: (r.randint(0, 5000),)),
            ("SELECT u.username, COUNT(p.id) FROM users u LEFT JOIN posts p ON u.id = p.user_id WHERE u.id BETWEEN ? AND ? GROUP BY u.id LIMIT 30",
             lambda r: (r.randint(1, TOTAL_USERS-100), r.randint(TOTAL_USERS-99, TOTAL_USERS))),
            ("SELECT p.title, COUNT(c.id) as cnt FROM posts p LEFT JOIN comments c ON p.id = c.post_id WHERE p.id BETWEEN ? AND ? GROUP BY p.id ORDER BY cnt DESC LIMIT 20",
             lambda r: (r.randint(1, TOTAL_POSTS-100), r.randint(TOTAL_POSTS-99, TOTAL_POSTS))),
            ("SELECT * FROM users WHERE id = ?", lambda r: (r.randint(1, TOTAL_USERS),)),
        ]

        times = []
        errors = 0

        for i in range(OPERATIONS_PER_READER):
            query, param_gen = local_random.choice(queries)
            params = param_gen(local_random)

            op_start = time.time()
            try:
                cursor.execute(query, params)
                cursor.fetchall()
                times.append(time.time() - op_start)
            except sqlite3.Error:
                errors += 1

        cursor.close()
        conn.close()
        return times, errors

    # Запускаем все потоки ОДНОВРЕМЕННО
    print(f"\n{Colors.CYAN}Запуск {CONCURRENT_WRITERS + CONCURRENT_READERS} потоков...{Colors.END}")

    start_time = time.time()

    with ThreadPoolExecutor(max_workers=CONCURRENT_WRITERS + CONCURRENT_READERS) as executor:
        writer_futures = [executor.submit(writer_worker, i) for i in range(CONCURRENT_WRITERS)]
        reader_futures = [executor.submit(reader_worker, i) for i in range(CONCURRENT_READERS)]

        # Собираем результаты писателей
        for future in as_completed(writer_futures):
            times, errors = future.result()
            results['writers']['times'].extend(times)
            results['writers']['errors'] += errors

        # Собираем результаты читателей
        for future in as_completed(reader_futures):
            times, errors = future.result()
            results['readers']['times'].extend(times)
            results['readers']['errors'] += errors

    total_time = time.time() - start_time

    # Статистика
    print(f"\n{Colors.GREEN}✓ Завершено за {total_time:.2f} сек{Colors.END}")

    total_writes = len(results['writers']['times'])
    total_reads = len(results['readers']['times'])

    print(f"\n{Colors.BOLD}Писатели:{Colors.END}")
    print_stat("Операций выполнено", f"{total_writes:,}")
    print_stat("Ошибок", f"{results['writers']['errors']}")
    print_stat("Операций/сек", f"{total_writes/total_time:,.0f}")
    if results['writers']['times']:
        print_stat("Латентность avg", f"{statistics.mean(results['writers']['times'])*1000:.2f}", " ms")
        print_stat("Латентность p95", f"{safe_percentile(results['writers']['times'], 95)*1000:.2f}", " ms")
        print_stat("Латентность p99", f"{safe_percentile(results['writers']['times'], 99)*1000:.2f}", " ms")

    print(f"\n{Colors.BOLD}Читатели:{Colors.END}")
    print_stat("Запросов выполнено", f"{total_reads:,}")
    print_stat("Ошибок", f"{results['readers']['errors']}")
    print_stat("Запросов/сек", f"{total_reads/total_time:,.0f}")
    if results['readers']['times']:
        print_stat("Латентность avg", f"{statistics.mean(results['readers']['times'])*1000:.2f}", " ms")
        print_stat("Латентность p95", f"{safe_percentile(results['readers']['times'], 95)*1000:.2f}", " ms")
        print_stat("Латентность p99", f"{safe_percentile(results['readers']['times'], 99)*1000:.2f}", " ms")

    results['total_time'] = total_time
    results['writes_per_sec'] = total_writes / total_time
    results['reads_per_sec'] = total_reads / total_time

    return results


# ============================================================================
# ФАЗА 2: ВЕБ-НАГРУЗКА ПО ВРЕМЕНИ (throughput test)
# ============================================================================

def run_web_load_test():
    """
    Имитация реальной веб-нагрузки в течение фиксированного времени
    Измеряем максимальный throughput
    """
    print_header(f"🌐 ФАЗА 2: ВЕБ-НАГРУЗКА ({WEB_LOAD_DURATION} сек)")

    print(f"{Colors.CYAN}Конфигурация:{Colors.END}")
    print(f"  • Писателей: {WEB_WRITERS}")
    print(f"  • Читателей: {WEB_READERS}")
    print(f"  • Длительность: {WEB_LOAD_DURATION} сек")

    stop_flag = {'stop': False}
    results = {
        'writes': {'count': 0, 'times': [], 'errors': 0},
        'reads': {'count': 0, 'times': [], 'errors': 0}
    }
    results_lock = threading.Lock()

    def writer_worker(thread_id):
        local_random = random.Random(RANDOM_SEED + 2000 + thread_id)
        conn = get_connection()
        cursor = conn.cursor()

        local_times = []
        local_count = 0
        local_errors = 0

        while not stop_flag['stop']:
            op_start = time.time()
            try:
                op_type = local_random.randint(0, 2)

                if op_type == 0:
                    cursor.execute(
                        "INSERT INTO users (username, email, score) VALUES (?, ?, ?)",
                        (generate_random_string(10),
                         f"{generate_random_string(8)}@example.com",
                         local_random.randint(0, 1000))
                    )
                elif op_type == 1:
                    cursor.execute(
                        "UPDATE users SET score = score + ? WHERE id = ?",
                        (local_random.randint(1, 50), local_random.randint(1, TOTAL_USERS))
                    )
                else:
                    cursor.execute(
                        "UPDATE posts SET views = views + 1 WHERE id = ?",
                        (local_random.randint(1, TOTAL_POSTS),)
                    )

                conn.commit()
                local_times.append(time.time() - op_start)
                local_count += 1

            except sqlite3.Error:
                try:
                    conn.rollback()
                except:
                    pass
                local_errors += 1

        cursor.close()
        conn.close()

        with results_lock:
            results['writes']['count'] += local_count
            results['writes']['times'].extend(local_times)
            results['writes']['errors'] += local_errors

    def reader_worker(thread_id):
        local_random = random.Random(RANDOM_SEED + 3000 + thread_id)
        conn = get_connection(readonly=True)
        cursor = conn.cursor()

        queries = [
            ("SELECT * FROM users WHERE score > ? LIMIT 50", lambda r: (r.randint(0, 500),)),
            ("SELECT * FROM posts WHERE views > ? LIMIT 50", lambda r: (r.randint(0, 5000),)),
            ("SELECT * FROM users WHERE id = ?", lambda r: (r.randint(1, TOTAL_USERS),)),
            ("SELECT * FROM posts WHERE id = ?", lambda r: (r.randint(1, TOTAL_POSTS),)),
            ("SELECT COUNT(*) FROM comments WHERE post_id = ?", lambda r: (r.randint(1, TOTAL_POSTS),)),
        ]

        local_times = []
        local_count = 0
        local_errors = 0

        while not stop_flag['stop']:
            query, param_gen = local_random.choice(queries)
            params = param_gen(local_random)

            op_start = time.time()
            try:
                cursor.execute(query, params)
                cursor.fetchall()
                local_times.append(time.time() - op_start)
                local_count += 1
            except sqlite3.Error:
                local_errors += 1

        cursor.close()
        conn.close()

        with results_lock:
            results['reads']['count'] += local_count
            results['reads']['times'].extend(local_times)
            results['reads']['errors'] += local_errors

    print(f"\n{Colors.CYAN}Запуск нагрузки...{Colors.END}")

    threads = []

    # Запускаем писателей
    for i in range(WEB_WRITERS):
        t = threading.Thread(target=writer_worker, args=(i,))
        t.start()
        threads.append(t)

    # Запускаем читателей
    for i in range(WEB_READERS):
        t = threading.Thread(target=reader_worker, args=(i,))
        t.start()
        threads.append(t)

    # Ждём
    for i in range(WEB_LOAD_DURATION):
        time.sleep(1)
        print(f"\r  Прогресс: {i+1}/{WEB_LOAD_DURATION} сек | Записей: {results['writes']['count']:,} | Чтений: {results['reads']['count']:,}", end='', flush=True)

    stop_flag['stop'] = True

    for t in threads:
        t.join()

    print(f"\n\n{Colors.GREEN}✓ Тест завершён{Colors.END}")

    # Статистика
    print(f"\n{Colors.BOLD}Результаты:{Colors.END}")
    print_stat("Записей", f"{results['writes']['count']:,}")
    print_stat("Записей/сек", f"{results['writes']['count']/WEB_LOAD_DURATION:,.0f}")
    print_stat("Ошибок записи", f"{results['writes']['errors']}")

    print()
    print_stat("Чтений", f"{results['reads']['count']:,}")
    print_stat("Чтений/сек", f"{results['reads']['count']/WEB_LOAD_DURATION:,.0f}")
    print_stat("Ошибок чтения", f"{results['reads']['errors']}")

    total_ops = results['writes']['count'] + results['reads']['count']
    print()
    print_stat("ВСЕГО операций", f"{total_ops:,}")
    print_stat("ВСЕГО ops/sec", f"{total_ops/WEB_LOAD_DURATION:,.0f}")

    if results['writes']['times']:
        print(f"\n{Colors.BOLD}Латентность записи:{Colors.END}")
        print_stat("avg", f"{statistics.mean(results['writes']['times'])*1000:.2f}", " ms")
        print_stat("p95", f"{safe_percentile(results['writes']['times'], 95)*1000:.2f}", " ms")
        print_stat("p99", f"{safe_percentile(results['writes']['times'], 99)*1000:.2f}", " ms")

    if results['reads']['times']:
        print(f"\n{Colors.BOLD}Латентность чтения:{Colors.END}")
        print_stat("avg", f"{statistics.mean(results['reads']['times'])*1000:.2f}", " ms")
        print_stat("p95", f"{safe_percentile(results['reads']['times'], 95)*1000:.2f}", " ms")
        print_stat("p99", f"{safe_percentile(results['reads']['times'], 99)*1000:.2f}", " ms")

    return results


# ============================================================================
# ФАЗА 3: ТРАНЗАКЦИИ (e-commerce сценарий)
# ============================================================================

def run_transaction_test():
    """
    Тест сложных транзакций - имитация checkout в e-commerce
    Каждая транзакция: проверка баланса -> создание заказа -> добавление items -> списание

    ВАЖНО: SQLite не поддерживает SELECT FOR UPDATE, поэтому используем
    IMMEDIATE транзакции для гарантии эксклюзивной блокировки
    """
    print_header("💳 ФАЗА 3: ТРАНЗАКЦИИ (E-COMMERCE)")

    print(f"{Colors.CYAN}Конфигурация:{Colors.END}")
    print(f"  • Потоков: {TRANSACTION_THREADS}")
    print(f"  • Транзакций на поток: {TRANSACTIONS_PER_THREAD}")
    print(f"  • Всего транзакций: {TRANSACTION_THREADS * TRANSACTIONS_PER_THREAD:,}")

    results = {
        'successful': 0,
        'failed': 0,
        'times': []
    }
    results_lock = threading.Lock()

    def transaction_worker(thread_id):
        local_random = random.Random(RANDOM_SEED + 5000 + thread_id)
        conn = get_connection()
        cursor = conn.cursor()

        local_times = []
        local_success = 0
        local_failed = 0

        for _ in range(TRANSACTIONS_PER_THREAD):
            user_id = local_random.randint(1, TOTAL_USERS)
            order_total = round(local_random.uniform(10, 500), 2)
            num_items = local_random.randint(1, 5)

            tx_start = time.time()

            try:
                # Начало транзакции с IMMEDIATE для эксклюзивной блокировки записи
                cursor.execute("BEGIN IMMEDIATE")

                # 1. Проверяем баланс пользователя
                # SQLite не имеет FOR UPDATE, но IMMEDIATE гарантирует блокировку
                cursor.execute(
                    "SELECT balance FROM users WHERE id = ?",
                    (user_id,)
                )
                row = cursor.fetchone()
                if not row:
                    raise Exception("User not found")

                balance = float(row[0])

                # 2. Проверяем достаточность средств
                if balance < order_total:
                    # Добавляем недостающую сумму
                    cursor.execute(
                        "UPDATE users SET balance = balance + ? WHERE id = ?",
                        (order_total - balance + 100, user_id)
                    )

                # 3. Создаём заказ
                cursor.execute(
                    "INSERT INTO orders (user_id, total, status) VALUES (?, ?, 'processing')",
                    (user_id, order_total)
                )
                order_id = cursor.lastrowid

                # 4. Добавляем позиции заказа
                for i in range(num_items):
                    cursor.execute(
                        "INSERT INTO order_items (order_id, product_name, quantity, price) VALUES (?, ?, ?, ?)",
                        (order_id,
                         f"Product_{local_random.randint(1, 1000)}",
                         local_random.randint(1, 3),
                         round(order_total / num_items, 2))
                    )

                # 5. Списываем средства
                cursor.execute(
                    "UPDATE users SET balance = balance - ? WHERE id = ?",
                    (order_total, user_id)
                )

                # 6. Обновляем статус заказа
                cursor.execute(
                    "UPDATE orders SET status = 'completed' WHERE id = ?",
                    (order_id,)
                )

                # Коммит транзакции
                conn.commit()

                local_times.append(time.time() - tx_start)
                local_success += 1

            except Exception as e:
                try:
                    conn.rollback()
                except:
                    pass
                local_failed += 1

        cursor.close()
        conn.close()

        with results_lock:
            results['successful'] += local_success
            results['failed'] += local_failed
            results['times'].extend(local_times)

    print(f"\n{Colors.CYAN}Запуск транзакций...{Colors.END}")

    start_time = time.time()

    threads = []
    for i in range(TRANSACTION_THREADS):
        t = threading.Thread(target=transaction_worker, args=(i,))
        t.start()
        threads.append(t)

    for t in threads:
        t.join()

    total_time = time.time() - start_time

    print(f"\n{Colors.GREEN}✓ Завершено за {total_time:.2f} сек{Colors.END}")

    # Статистика
    print(f"\n{Colors.BOLD}Результаты:{Colors.END}")
    print_stat("Успешных транзакций", f"{results['successful']:,}")
    print_stat("Неудачных транзакций", f"{results['failed']}")
    print_stat("Транзакций/сек", f"{results['successful']/total_time:,.0f}")

    if results['times']:
        print(f"\n{Colors.BOLD}Латентность транзакции:{Colors.END}")
        print_stat("avg", f"{statistics.mean(results['times'])*1000:.2f}", " ms")
        print_stat("p95", f"{safe_percentile(results['times'], 95)*1000:.2f}", " ms")
        print_stat("p99", f"{safe_percentile(results['times'], 99)*1000:.2f}", " ms")
        print_stat("max", f"{max(results['times'])*1000:.2f}", " ms")

    results['total_time'] = total_time
    results['tps'] = results['successful'] / total_time

    return results


def safe_percentile(data, percentile):
    if not data:
        return 0
    sorted_data = sorted(data)
    idx = int(len(sorted_data) * percentile / 100)
    idx = min(idx, len(sorted_data) - 1)
    return sorted_data[idx]


def get_db_stats():
    """Статистика базы данных"""
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM users")
    users = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM posts")
    posts = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM comments")
    comments = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM orders")
    orders = cursor.fetchone()[0]

    cursor.execute("SELECT page_count * page_size FROM pragma_page_count(), pragma_page_size()")
    db_size = cursor.fetchone()[0] / (1024.0 * 1024.0)

    cursor.close()
    conn.close()

    # Размер файлов
    total_file_size = 0
    for f in [DB_FILE, f"{DB_FILE}-wal", f"{DB_FILE}-shm"]:
        if os.path.exists(f):
            total_file_size += os.path.getsize(f)

    return {
        'users': users,
        'posts': posts,
        'comments': comments,
        'orders': orders,
        'db_size_mb': db_size,
        'total_file_size_mb': total_file_size / (1024.0 * 1024.0)
    }


def run_benchmark():
    """Запуск полного бенчмарка"""
    print_header("📦 SQLite ВЕБ-НАГРУЗКА")

    print(f"{Colors.CYAN}Параметры:{Colors.END}")
    print(f"  • Durability: {DURABILITY_MODE.upper()}")
    print(f"  • Random seed: {RANDOM_SEED}")

    print(f"\n{Colors.GREEN}✓ SQLite версия: {sqlite3.sqlite_version}{Colors.END}\n")

    total_start = time.time()

    # Подготовка
    setup_database()
    seed_initial_data()
    index_time = create_indexes()

    # Тесты
    concurrent_results = run_concurrent_operations()
    web_results = run_web_load_test()
    transaction_results = run_transaction_test()

    total_time = time.time() - total_start

    # Итоговая статистика
    db_stats = get_db_stats()

    print_header("📊 ИТОГИ")

    print(f"{Colors.BOLD}База данных:{Colors.END}")
    print_stat("Пользователей", f"{db_stats['users']:,}")
    print_stat("Постов", f"{db_stats['posts']:,}")
    print_stat("Комментариев", f"{db_stats['comments']:,}")
    print_stat("Заказов", f"{db_stats['orders']:,}")
    print_stat("Размер БД", f"{db_stats['db_size_mb']:.2f}", " MB")

    print(f"\n{Colors.BOLD}Общее время теста: {total_time:.2f} сек{Colors.END}")

    # Сохраняем результаты
    results = {
        'timestamp': datetime.now().isoformat(),
        'database': 'SQLite',
        'config': {
            'durability_mode': DURABILITY_MODE,
            'random_seed': RANDOM_SEED,
            'concurrent_writers': CONCURRENT_WRITERS,
            'concurrent_readers': CONCURRENT_READERS,
            'operations_per_writer': OPERATIONS_PER_WRITER,
            'operations_per_reader': OPERATIONS_PER_READER,
            'web_load_duration': WEB_LOAD_DURATION,
            'web_writers': WEB_WRITERS,
            'web_readers': WEB_READERS,
            'transaction_threads': TRANSACTION_THREADS,
            'transactions_per_thread': TRANSACTIONS_PER_THREAD
        },
        'concurrent_operations': {
            'total_time': concurrent_results['total_time'],
            'writes_per_sec': concurrent_results['writes_per_sec'],
            'reads_per_sec': concurrent_results['reads_per_sec'],
            'write_latency_avg_ms': statistics.mean(concurrent_results['writers']['times']) * 1000 if concurrent_results['writers']['times'] else 0,
            'write_latency_p95_ms': safe_percentile(concurrent_results['writers']['times'], 95) * 1000,
            'read_latency_avg_ms': statistics.mean(concurrent_results['readers']['times']) * 1000 if concurrent_results['readers']['times'] else 0,
            'read_latency_p95_ms': safe_percentile(concurrent_results['readers']['times'], 95) * 1000,
            'write_errors': concurrent_results['writers']['errors'],
            'read_errors': concurrent_results['readers']['errors']
        },
        'web_load': {
            'duration': WEB_LOAD_DURATION,
            'total_writes': web_results['writes']['count'],
            'total_reads': web_results['reads']['count'],
            'writes_per_sec': web_results['writes']['count'] / WEB_LOAD_DURATION,
            'reads_per_sec': web_results['reads']['count'] / WEB_LOAD_DURATION,
            'total_ops_per_sec': (web_results['writes']['count'] + web_results['reads']['count']) / WEB_LOAD_DURATION,
            'write_latency_avg_ms': statistics.mean(web_results['writes']['times']) * 1000 if web_results['writes']['times'] else 0,
            'read_latency_avg_ms': statistics.mean(web_results['reads']['times']) * 1000 if web_results['reads']['times'] else 0
        },
        'transactions': {
            'total_time': transaction_results['total_time'],
            'successful': transaction_results['successful'],
            'failed': transaction_results['failed'],
            'tps': transaction_results['tps'],
            'latency_avg_ms': statistics.mean(transaction_results['times']) * 1000 if transaction_results['times'] else 0,
            'latency_p95_ms': safe_percentile(transaction_results['times'], 95) * 1000,
            'latency_p99_ms': safe_percentile(transaction_results['times'], 99) * 1000
        },
        'database_stats': db_stats,
        'index_time': index_time,
        'total_benchmark_time': total_time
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
