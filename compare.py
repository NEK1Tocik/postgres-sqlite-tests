#!/usr/bin/env python3
"""
Сравнение результатов веб-нагрузки PostgreSQL vs SQLite
"""

import json
import os
from datetime import datetime

PG_RESULTS = "benchmark_postgresql_web_results.json"
SQLITE_RESULTS = "benchmark_sqlite_web_results.json"


class Colors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    BOLD = '\033[1m'
    END = '\033[0m'


def load_results():
    """Загрузка результатов обоих тестов"""
    pg_data = None
    sqlite_data = None

    if os.path.exists(PG_RESULTS):
        with open(PG_RESULTS, 'r') as f:
            pg_data = json.load(f)
    else:
        print(f"{Colors.RED}❌ Файл {PG_RESULTS} не найден{Colors.END}")

    if os.path.exists(SQLITE_RESULTS):
        with open(SQLITE_RESULTS, 'r') as f:
            sqlite_data = json.load(f)
    else:
        print(f"{Colors.RED}❌ Файл {SQLITE_RESULTS} не найден{Colors.END}")

    return pg_data, sqlite_data


def format_winner(pg_val, sqlite_val, higher_is_better=True):
    """Определяем победителя и форматируем"""
    if pg_val == 0 and sqlite_val == 0:
        return "—", ""

    if higher_is_better:
        if pg_val > sqlite_val:
            diff = ((pg_val - sqlite_val) / sqlite_val * 100) if sqlite_val > 0 else 100
            return "🐘 PG", f"+{diff:.1f}%"
        elif sqlite_val > pg_val:
            diff = ((sqlite_val - pg_val) / pg_val * 100) if pg_val > 0 else 100
            return "📦 SQLite", f"+{diff:.1f}%"
    else:
        # Lower is better (latency, errors)
        if pg_val < sqlite_val:
            diff = ((sqlite_val - pg_val) / pg_val * 100) if pg_val > 0 else 100
            return "🐘 PG", f"+{diff:.1f}%"
        elif sqlite_val < pg_val:
            diff = ((pg_val - sqlite_val) / sqlite_val * 100) if sqlite_val > 0 else 100
            return "📦 SQLite", f"+{diff:.1f}%"

    return "Ничья", ""


def print_comparison_row(label, pg_val, sqlite_val, unit="", higher_is_better=True):
    """Печать строки сравнения"""
    winner, diff = format_winner(pg_val, sqlite_val, higher_is_better)

    if isinstance(pg_val, float):
        pg_str = f"{pg_val:,.2f}"
        sqlite_str = f"{sqlite_val:,.2f}"
    else:
        pg_str = f"{pg_val:,}"
        sqlite_str = f"{sqlite_val:,}"

    print(f"{label:<40} │ {pg_str:>15}{unit} │ {sqlite_str:>15}{unit} │ {winner} {diff}")


def compare_results():
    """Сравнение результатов"""
    pg, sqlite = load_results()

    if not pg or not sqlite:
        print(f"\n{Colors.RED}Запустите оба бенчмарка перед сравнением:{Colors.END}")
        print(f"  python benchmark_postgresql_web.py")
        print(f"  python benchmark_sqlite_web.py")
        return

    print(f"""
{'='*100}
{Colors.BOLD}{Colors.CYAN}{'📊 СРАВНЕНИЕ ВЕБ-НАГРУЗКИ: PostgreSQL vs SQLite'.center(100)}{Colors.END}
{'='*100}

{Colors.CYAN}🐘 PostgreSQL тест:{Colors.END} {pg['timestamp']}
{Colors.CYAN}📦 SQLite тест:{Colors.END}     {sqlite['timestamp']}

{Colors.BOLD}⚙️  Конфигурация теста:{Colors.END}
   ✓ Конкурентных писателей: {pg['config']['concurrent_writers']}
   ✓ Конкурентных читателей: {pg['config']['concurrent_readers']}
   ✓ Операций на писателя: {pg['config']['operations_per_writer']}
   ✓ Операций на читателя: {pg['config']['operations_per_reader']}
   ✓ Веб-нагрузка: {pg['config']['web_load_duration']} сек ({pg['config']['web_writers']} писателей, {pg['config']['web_readers']} читателей)
   ✓ Транзакций: {pg['config']['transaction_threads']} потоков × {pg['config']['transactions_per_thread']} транзакций
   ✓ Durability: {pg['config']['durability_mode'].upper()}
""")

    print(f"{'Метрика':<40} │ {'PostgreSQL':>18} │ {'SQLite':>18} │ Победитель")
    print(f"{'─'*40}─┼─{'─'*18}─┼─{'─'*18}─┼─{'─'*20}")

    # Фаза 1: Конкурентные операции
    print(f"\n{Colors.BOLD}{Colors.BLUE}▶ КОНКУРЕНТНЫЕ ОПЕРАЦИИ (Фаза 1){Colors.END}")
    print(f"{'─'*40}─┼─{'─'*18}─┼─{'─'*18}─┼─{'─'*20}")

    print_comparison_row("Время выполнения",
                         pg['concurrent_operations']['total_time'],
                         sqlite['concurrent_operations']['total_time'],
                         " сек", higher_is_better=False)

    print_comparison_row("Записей/сек",
                         pg['concurrent_operations']['writes_per_sec'],
                         sqlite['concurrent_operations']['writes_per_sec'])

    print_comparison_row("Чтений/сек",
                         pg['concurrent_operations']['reads_per_sec'],
                         sqlite['concurrent_operations']['reads_per_sec'])

    print_comparison_row("Латентность записи (avg)",
                         pg['concurrent_operations']['write_latency_avg_ms'],
                         sqlite['concurrent_operations']['write_latency_avg_ms'],
                         " ms", higher_is_better=False)

    print_comparison_row("Латентность записи (p95)",
                         pg['concurrent_operations']['write_latency_p95_ms'],
                         sqlite['concurrent_operations']['write_latency_p95_ms'],
                         " ms", higher_is_better=False)

    print_comparison_row("Латентность чтения (avg)",
                         pg['concurrent_operations']['read_latency_avg_ms'],
                         sqlite['concurrent_operations']['read_latency_avg_ms'],
                         " ms", higher_is_better=False)

    print_comparison_row("Ошибки записи",
                         pg['concurrent_operations']['write_errors'],
                         sqlite['concurrent_operations']['write_errors'],
                         "", higher_is_better=False)

    print_comparison_row("Ошибки чтения",
                         pg['concurrent_operations']['read_errors'],
                         sqlite['concurrent_operations']['read_errors'],
                         "", higher_is_better=False)

    # Фаза 2: Веб-нагрузка
    print(f"\n{Colors.BOLD}{Colors.BLUE}▶ ВЕБ-НАГРУЗКА ({pg['web_load']['duration']} сек){Colors.END}")
    print(f"{'─'*40}─┼─{'─'*18}─┼─{'─'*18}─┼─{'─'*20}")

    print_comparison_row("Всего записей",
                         pg['web_load']['total_writes'],
                         sqlite['web_load']['total_writes'])

    print_comparison_row("Записей/сек",
                         pg['web_load']['writes_per_sec'],
                         sqlite['web_load']['writes_per_sec'])

    print_comparison_row("Всего чтений",
                         pg['web_load']['total_reads'],
                         sqlite['web_load']['total_reads'])

    print_comparison_row("Чтений/сек",
                         pg['web_load']['reads_per_sec'],
                         sqlite['web_load']['reads_per_sec'])

    print_comparison_row("ВСЕГО ops/sec",
                         pg['web_load']['total_ops_per_sec'],
                         sqlite['web_load']['total_ops_per_sec'])

    print_comparison_row("Латентность записи (avg)",
                         pg['web_load']['write_latency_avg_ms'],
                         sqlite['web_load']['write_latency_avg_ms'],
                         " ms", higher_is_better=False)

    print_comparison_row("Латентность чтения (avg)",
                         pg['web_load']['read_latency_avg_ms'],
                         sqlite['web_load']['read_latency_avg_ms'],
                         " ms", higher_is_better=False)

    # Фаза 3: Транзакции
    print(f"\n{Colors.BOLD}{Colors.BLUE}▶ ТРАНЗАКЦИИ (E-COMMERCE){Colors.END}")
    print(f"{'─'*40}─┼─{'─'*18}─┼─{'─'*18}─┼─{'─'*20}")

    print_comparison_row("Время выполнения",
                         pg['transactions']['total_time'],
                         sqlite['transactions']['total_time'],
                         " сек", higher_is_better=False)

    print_comparison_row("Успешных транзакций",
                         pg['transactions']['successful'],
                         sqlite['transactions']['successful'])

    print_comparison_row("Неудачных транзакций",
                         pg['transactions']['failed'],
                         sqlite['transactions']['failed'],
                         "", higher_is_better=False)

    print_comparison_row("Транзакций/сек (TPS)",
                         pg['transactions']['tps'],
                         sqlite['transactions']['tps'])

    print_comparison_row("Латентность (avg)",
                         pg['transactions']['latency_avg_ms'],
                         sqlite['transactions']['latency_avg_ms'],
                         " ms", higher_is_better=False)

    print_comparison_row("Латентность (p95)",
                         pg['transactions']['latency_p95_ms'],
                         sqlite['transactions']['latency_p95_ms'],
                         " ms", higher_is_better=False)

    print_comparison_row("Латентность (p99)",
                         pg['transactions']['latency_p99_ms'],
                         sqlite['transactions']['latency_p99_ms'],
                         " ms", higher_is_better=False)

    # База данных
    print(f"\n{Colors.BOLD}{Colors.BLUE}▶ БАЗА ДАННЫХ{Colors.END}")
    print(f"{'─'*40}─┼─{'─'*18}─┼─{'─'*18}─┼─{'─'*20}")

    print_comparison_row("Размер БД",
                         pg['database_stats']['db_size_mb'],
                         sqlite['database_stats']['db_size_mb'],
                         " MB", higher_is_better=False)

    print_comparison_row("Время индексации",
                         pg['index_time'],
                         sqlite['index_time'],
                         " сек", higher_is_better=False)

    print_comparison_row("Общее время теста",
                         pg['total_benchmark_time'],
                         sqlite['total_benchmark_time'],
                         " сек", higher_is_better=False)

    # Итоговый анализ
    print(f"""
{'='*100}
{Colors.BOLD}{Colors.CYAN}{'📈 ИТОГОВЫЙ АНАЛИЗ'.center(100)}{Colors.END}
{'='*100}
""")

    # Подсчёт побед
    metrics = [
        # Concurrent
        (pg['concurrent_operations']['writes_per_sec'], sqlite['concurrent_operations']['writes_per_sec'], True),
        (pg['concurrent_operations']['reads_per_sec'], sqlite['concurrent_operations']['reads_per_sec'], True),
        (pg['concurrent_operations']['write_latency_avg_ms'], sqlite['concurrent_operations']['write_latency_avg_ms'], False),
        (pg['concurrent_operations']['write_errors'], sqlite['concurrent_operations']['write_errors'], False),
        # Web load
        (pg['web_load']['writes_per_sec'], sqlite['web_load']['writes_per_sec'], True),
        (pg['web_load']['reads_per_sec'], sqlite['web_load']['reads_per_sec'], True),
        (pg['web_load']['total_ops_per_sec'], sqlite['web_load']['total_ops_per_sec'], True),
        # Transactions
        (pg['transactions']['tps'], sqlite['transactions']['tps'], True),
        (pg['transactions']['failed'], sqlite['transactions']['failed'], False),
        (pg['transactions']['latency_avg_ms'], sqlite['transactions']['latency_avg_ms'], False),
    ]

    pg_wins = 0
    sqlite_wins = 0

    for pg_val, sqlite_val, higher_is_better in metrics:
        if higher_is_better:
            if pg_val > sqlite_val:
                pg_wins += 1
            elif sqlite_val > pg_val:
                sqlite_wins += 1
        else:
            if pg_val < sqlite_val:
                pg_wins += 1
            elif sqlite_val < pg_val:
                sqlite_wins += 1

    print(f"   🐘 PostgreSQL победил в {pg_wins} из {len(metrics)} ключевых метрик")
    print(f"   📦 SQLite победил в {sqlite_wins} из {len(metrics)} ключевых метрик")

    print(f"\n{Colors.BOLD}Ключевые показатели веб-нагрузки:{Colors.END}")

    # Расчёт множителей
    if sqlite['web_load']['total_ops_per_sec'] > 0:
        web_ratio = pg['web_load']['total_ops_per_sec'] / sqlite['web_load']['total_ops_per_sec']
        if web_ratio > 1:
            print(f"   • PostgreSQL обрабатывает веб-нагрузку в {web_ratio:.1f}x раз быстрее")
        else:
            print(f"   • SQLite обрабатывает веб-нагрузку в {1/web_ratio:.1f}x раз быстрее")

    if sqlite['transactions']['tps'] > 0:
        tps_ratio = pg['transactions']['tps'] / sqlite['transactions']['tps']
        if tps_ratio > 1:
            print(f"   • PostgreSQL выполняет транзакции в {tps_ratio:.1f}x раз быстрее")
        else:
            print(f"   • SQLite выполняет транзакции в {1/tps_ratio:.1f}x раз быстрее")

    # Ошибки
    pg_total_errors = (pg['concurrent_operations']['write_errors'] +
                       pg['concurrent_operations']['read_errors'] +
                       pg['transactions']['failed'])
    sqlite_total_errors = (sqlite['concurrent_operations']['write_errors'] +
                           sqlite['concurrent_operations']['read_errors'] +
                           sqlite['transactions']['failed'])

    print(f"   • PostgreSQL: {pg_total_errors} ошибок всего")
    print(f"   • SQLite: {sqlite_total_errors} ошибок всего")

    # Рекомендация
    print(f"""
{Colors.BOLD}{Colors.YELLOW}📋 РЕКОМЕНДАЦИЯ:{Colors.END}
""")

    if pg_wins > sqlite_wins and pg['transactions']['failed'] <= sqlite['transactions']['failed']:
        print(f"""   {Colors.GREEN}Для веб-приложения с конкурентным доступом рекомендуется PostgreSQL.{Colors.END}

   PostgreSQL показал лучшую производительность при:
   • Множестве одновременных писателей
   • Сложных транзакциях (e-commerce checkout)
   • Высокой конкурентной нагрузке

   SQLite по-прежнему отличный выбор для:
   • Мобильных/desktop приложений
   • Embedded систем
   • Read-heavy нагрузок с редкой записью
   • Прототипирования и разработки
""")
    elif sqlite_wins > pg_wins:
        print(f"""   {Colors.GREEN}SQLite показал хорошие результаты даже при конкурентной нагрузке.{Colors.END}

   Однако обратите внимание на:
   • Количество ошибок при записи
   • Латентность при высокой конкуренции
   • Ограничения при масштабировании

   Для production веб-приложений с > 10 одновременными
   пользователями всё же рекомендуется PostgreSQL.
""")
    else:
        print(f"""   Результаты близки. Выбор зависит от конкретных требований:

   PostgreSQL — если важна конкурентная запись, транзакции, масштабирование
   SQLite — если важна простота развёртывания и read-heavy нагрузка
""")

    print(f"{'='*100}\n")


if __name__ == "__main__":
    compare_results()
