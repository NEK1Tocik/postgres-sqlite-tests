#!/usr/bin/env python3
"""
Честное сравнение PostgreSQL vs SQLite
Читает JSON результаты обоих тестов и выводит сравнительную таблицу
"""

import json
import sys
from datetime import datetime


class Colors:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    BOLD = '\033[1m'
    END = '\033[0m'


PG_FILE = "benchmark_postgresql_fair_results.json"
SQLITE_FILE = "benchmark_sqlite_fair_results.json"


def load_results():
    """Загрузка результатов из JSON файлов"""
    try:
        with open(PG_FILE, 'r') as f:
            pg = json.load(f)
    except FileNotFoundError:
        print(f"{Colors.RED}❌ Файл {PG_FILE} не найден{Colors.END}")
        print(f"   Сначала запустите: python test_postgresql_fair.py")
        sys.exit(1)

    try:
        with open(SQLITE_FILE, 'r') as f:
            sqlite = json.load(f)
    except FileNotFoundError:
        print(f"{Colors.RED}❌ Файл {SQLITE_FILE} не найден{Colors.END}")
        print(f"   Сначала запустите: python test_sqlite_fair.py")
        sys.exit(1)

    return pg, sqlite


def format_value(value, unit="", precision=2):
    """Форматирование значения"""
    if isinstance(value, float):
        if value >= 1000:
            return f"{value:,.0f}{unit}"
        return f"{value:.{precision}f}{unit}"
    return f"{value:,}{unit}"


def compare_metric(pg_val, sqlite_val, higher_is_better=True):
    """
    Сравнение метрик
    Возвращает: (winner, diff_percent)
    winner: 'pg', 'sqlite', 'tie'
    """
    if pg_val == 0 and sqlite_val == 0:
        return 'tie', 0

    if pg_val == 0:
        return ('sqlite' if higher_is_better else 'pg'), 100
    if sqlite_val == 0:
        return ('pg' if higher_is_better else 'sqlite'), 100

    diff = ((pg_val - sqlite_val) / sqlite_val) * 100

    if abs(diff) < 1:  # Менее 1% разницы - ничья
        return 'tie', abs(diff)

    if higher_is_better:
        winner = 'pg' if pg_val > sqlite_val else 'sqlite'
    else:
        winner = 'pg' if pg_val < sqlite_val else 'sqlite'

    return winner, abs(diff)


def print_header(text):
    print(f"\n{Colors.BOLD}{Colors.CYAN}{'='*80}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.CYAN}{text.center(80)}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.CYAN}{'='*80}{Colors.END}\n")


def print_comparison_row(label, pg_val, sqlite_val, unit="", higher_is_better=True, precision=2):
    """Вывод строки сравнения"""
    winner, diff = compare_metric(pg_val, sqlite_val, higher_is_better)

    pg_str = format_value(pg_val, unit, precision)
    sqlite_str = format_value(sqlite_val, unit, precision)

    if winner == 'pg':
        winner_str = f"{Colors.GREEN}🐘 PG (+{diff:.1f}%){Colors.END}"
    elif winner == 'sqlite':
        winner_str = f"{Colors.BLUE}📦 SQLite (+{diff:.1f}%){Colors.END}"
    else:
        winner_str = f"{Colors.YELLOW}≈ Равны{Colors.END}"

    print(f"{label:<35} {pg_str:>18} │ {sqlite_str:>18} │ {winner_str}")


def print_section(title):
    print(f"\n{Colors.BOLD}{Colors.BLUE}▶ {title}{Colors.END}")
    print(f"{'─'*35}─{'─'*18}─┼─{'─'*18}─┼─{'─'*20}")


def main():
    pg, sqlite = load_results()

    print_header("📊 ЧЕСТНОЕ СРАВНЕНИЕ: PostgreSQL vs SQLite")

    # Информация о тестах
    print(f"{Colors.CYAN}🐘 PostgreSQL тест: {pg['timestamp']}{Colors.END}")
    print(f"{Colors.CYAN}📦 SQLite тест:     {sqlite['timestamp']}{Colors.END}")

    # Проверка конфигурации
    print(f"\n{Colors.YELLOW}⚙️  Конфигурация теста:{Colors.END}")
    config_match = True
    for key in ['total_users', 'total_posts', 'total_comments', 'select_queries',
                'update_operations', 'batch_size', 'num_read_threads', 'durability_mode', 'random_seed']:
        pg_val = pg['config'].get(key)
        sqlite_val = sqlite['config'].get(key)
        match = "✓" if pg_val == sqlite_val else "✗"
        if pg_val != sqlite_val:
            config_match = False
        print(f"   {match} {key}: PG={pg_val}, SQLite={sqlite_val}")

    if not config_match:
        print(f"\n{Colors.RED}⚠️  ВНИМАНИЕ: Конфигурации тестов различаются!{Colors.END}")
        print(f"{Colors.RED}   Результаты могут быть не сопоставимы.{Colors.END}")

    # Таблица сравнения
    print(f"\n{'Метрика':<35} {'PostgreSQL':>18} │ {'SQLite':>18} │ {'Победитель'}")
    print(f"{'─'*35}─{'─'*18}─┼─{'─'*18}─┼─{'─'*20}")

    # INSERT
    print_section("INSERT (записей/сек - больше лучше)")
    print_comparison_row(
        "Записей/сек",
        pg['insert']['records_per_sec'],
        sqlite['insert']['records_per_sec'],
        " rec/s", True
    )
    print_comparison_row(
        "Общее время",
        pg['insert']['total_time_sec'],
        sqlite['insert']['total_time_sec'],
        " сек", False
    )
    print_comparison_row(
        "Латентность батча avg",
        pg['insert']['latency_avg_ms'],
        sqlite['insert']['latency_avg_ms'],
        " ms", False
    )
    print_comparison_row(
        "Латентность батча p95",
        pg['insert']['latency_p95_ms'],
        sqlite['insert']['latency_p95_ms'],
        " ms", False
    )
    print_comparison_row(
        "Латентность батча p99",
        pg['insert']['latency_p99_ms'],
        sqlite['insert']['latency_p99_ms'],
        " ms", False
    )

    # SELECT
    print_section("SELECT (запросов/сек - больше лучше)")
    print_comparison_row(
        "Запросов/сек",
        pg['select']['queries_per_sec'],
        sqlite['select']['queries_per_sec'],
        " qps", True
    )
    print_comparison_row(
        "Общее время",
        pg['select']['total_time_sec'],
        sqlite['select']['total_time_sec'],
        " сек", False
    )
    print_comparison_row(
        "Латентность avg",
        pg['select']['latency_avg_ms'],
        sqlite['select']['latency_avg_ms'],
        " ms", False
    )
    print_comparison_row(
        "Латентность p95",
        pg['select']['latency_p95_ms'],
        sqlite['select']['latency_p95_ms'],
        " ms", False
    )
    print_comparison_row(
        "Латентность p99",
        pg['select']['latency_p99_ms'],
        sqlite['select']['latency_p99_ms'],
        " ms", False
    )

    # UPDATE
    print_section("UPDATE (операций/сек - больше лучше)")
    print_comparison_row(
        "Операций/сек",
        pg['update']['operations_per_sec'],
        sqlite['update']['operations_per_sec'],
        " ops/s", True
    )
    print_comparison_row(
        "Общее время",
        pg['update']['total_time_sec'],
        sqlite['update']['total_time_sec'],
        " сек", False
    )
    print_comparison_row(
        "Латентность avg",
        pg['update']['latency_avg_ms'],
        sqlite['update']['latency_avg_ms'],
        " ms", False
    )
    print_comparison_row(
        "Латентность p95",
        pg['update']['latency_p95_ms'],
        sqlite['update']['latency_p95_ms'],
        " ms", False
    )
    print_comparison_row(
        "Латентность p99",
        pg['update']['latency_p99_ms'],
        sqlite['update']['latency_p99_ms'],
        " ms", False
    )

    # Mixed workload
    print_section(f"MIXED WORKLOAD ({pg['mixed']['duration_sec']}s)")
    print_comparison_row(
        "INSERT ops",
        pg['mixed']['insert_count'],
        sqlite['mixed']['insert_count'],
        "", True
    )
    print_comparison_row(
        "UPDATE ops",
        pg['mixed']['update_count'],
        sqlite['mixed']['update_count'],
        "", True
    )
    print_comparison_row(
        "SELECT ops",
        pg['mixed']['select_count'],
        sqlite['mixed']['select_count'],
        "", True
    )
    print_comparison_row(
        "Всего ops/sec",
        pg['mixed']['total_ops_per_sec'],
        sqlite['mixed']['total_ops_per_sec'],
        " ops/s", True
    )

    # Database stats
    print_section("БАЗА ДАННЫХ")
    print_comparison_row(
        "Размер таблиц",
        pg['database_stats']['tables_size_mb'],
        sqlite['database_stats']['tables_size_mb'],
        " MB", False
    )
    print_comparison_row(
        "Время индексации",
        pg['index_creation_time_sec'],
        sqlite['index_creation_time_sec'],
        " сек", False
    )
    print_comparison_row(
        "Общее время теста",
        pg['total_benchmark_time_sec'],
        sqlite['total_benchmark_time_sec'],
        " сек", False
    )

    # Подсчёт побед
    metrics = [
        # INSERT
        ('insert_throughput', pg['insert']['records_per_sec'], sqlite['insert']['records_per_sec'], True),
        ('insert_time', pg['insert']['total_time_sec'], sqlite['insert']['total_time_sec'], False),
        ('insert_latency', pg['insert']['latency_avg_ms'], sqlite['insert']['latency_avg_ms'], False),
        # SELECT
        ('select_throughput', pg['select']['queries_per_sec'], sqlite['select']['queries_per_sec'], True),
        ('select_time', pg['select']['total_time_sec'], sqlite['select']['total_time_sec'], False),
        ('select_latency', pg['select']['latency_avg_ms'], sqlite['select']['latency_avg_ms'], False),
        # UPDATE
        ('update_throughput', pg['update']['operations_per_sec'], sqlite['update']['operations_per_sec'], True),
        ('update_time', pg['update']['total_time_sec'], sqlite['update']['total_time_sec'], False),
        ('update_latency', pg['update']['latency_avg_ms'], sqlite['update']['latency_avg_ms'], False),
        # Mixed
        ('mixed_throughput', pg['mixed']['total_ops_per_sec'], sqlite['mixed']['total_ops_per_sec'], True),
    ]

    pg_wins = 0
    sqlite_wins = 0
    ties = 0

    for name, pg_val, sqlite_val, higher_better in metrics:
        winner, _ = compare_metric(pg_val, sqlite_val, higher_better)
        if winner == 'pg':
            pg_wins += 1
        elif winner == 'sqlite':
            sqlite_wins += 1
        else:
            ties += 1

    # Итоговый анализ
    print_header("📈 ИТОГОВЫЙ АНАЛИЗ")

    print(f"{Colors.BOLD}Результаты по ключевым метрикам:{Colors.END}")
    print(f"   🐘 PostgreSQL победил в {pg_wins} из {len(metrics)} метрик")
    print(f"   📦 SQLite победил в {sqlite_wins} из {len(metrics)} метрик")
    if ties > 0:
        print(f"   ≈  Ничья в {ties} метриках")

    print(f"\n{Colors.BOLD}Ключевые показатели:{Colors.END}")

    # INSERT throughput
    insert_ratio = pg['insert']['records_per_sec'] / sqlite['insert']['records_per_sec'] if sqlite['insert']['records_per_sec'] > 0 else float('inf')
    if insert_ratio > 1:
        print(f"   • PostgreSQL INSERT быстрее в {insert_ratio:.1f}x раз")
    else:
        print(f"   • SQLite INSERT быстрее в {1/insert_ratio:.1f}x раз")

    # SELECT throughput
    select_ratio = pg['select']['queries_per_sec'] / sqlite['select']['queries_per_sec'] if sqlite['select']['queries_per_sec'] > 0 else float('inf')
    if select_ratio > 1:
        print(f"   • PostgreSQL SELECT быстрее в {select_ratio:.1f}x раз")
    else:
        print(f"   • SQLite SELECT быстрее в {1/select_ratio:.1f}x раз")

    # UPDATE throughput
    update_ratio = pg['update']['operations_per_sec'] / sqlite['update']['operations_per_sec'] if sqlite['update']['operations_per_sec'] > 0 else float('inf')
    if update_ratio > 1:
        print(f"   • PostgreSQL UPDATE быстрее в {update_ratio:.1f}x раз")
    else:
        print(f"   • SQLite UPDATE быстрее в {1/update_ratio:.1f}x раз")

    # Mixed workload
    mixed_ratio = pg['mixed']['total_ops_per_sec'] / sqlite['mixed']['total_ops_per_sec'] if sqlite['mixed']['total_ops_per_sec'] > 0 else float('inf')
    if mixed_ratio > 1:
        print(f"   • PostgreSQL MIXED быстрее в {mixed_ratio:.1f}x раз")
    else:
        print(f"   • SQLite MIXED быстрее в {1/mixed_ratio:.1f}x раз")

    # Рекомендации
    print(f"\n{Colors.BOLD}💡 Выводы:{Colors.END}")

    print(f"""
   {Colors.GREEN}SQLite лучше подходит для:{Colors.END}
      • Встраиваемых приложений без отдельного сервера
      • Однопользовательских/локальных приложений
      • Мобильных приложений и десктопа
      • Прототипирования и тестирования
      • Приложений с редкими записями
      • Когда важна простота развёртывания

   {Colors.BLUE}PostgreSQL лучше подходит для:{Colors.END}
      • Многопользовательских веб-приложений
      • Высокой конкурентной нагрузки (много писателей)
      • Сложных запросов и аналитики
      • Когда нужен полный ACID с гарантиями
      • Масштабирования и репликации
      • Работы с большими объёмами данных

   {Colors.YELLOW}Важные оговорки:{Colors.END}
      • Тесты проведены на одной машине
      • Результаты зависят от железа и ОС
      • PostgreSQL показывает лучшие результаты при
        увеличении количества конкурентных соединений
      • SQLite блокирует всю БД при записи
    """)

    print(f"{Colors.BOLD}{Colors.CYAN}{'='*80}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.CYAN}{'✓ СРАВНЕНИЕ ЗАВЕРШЕНО'.center(80)}{Colors.END}")
    print(f"{Colors.BOLD}{Colors.CYAN}{'='*80}{Colors.END}\n")


if __name__ == "__main__":
    main()
