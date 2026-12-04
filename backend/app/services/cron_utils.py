from __future__ import annotations

from datetime import datetime, timedelta, timezone


def _parse_field(field: str, min_val: int, max_val: int, *, sunday_seven: bool = False) -> set[int]:
    values: set[int] = set()
    for part in field.split(","):
        part = part.strip()
        if not part:
            raise ValueError(f"Campo cron vazio em '{field}'.")

        step = 1
        if "/" in part:
            base, step_str = part.split("/", 1)
            if not step_str.isdigit() or int(step_str) <= 0:
                raise ValueError(f"Passo inválido '{part}' na expressão cron.")
            step = int(step_str)
        else:
            base = part

        if base == "*":
            start, end = min_val, max_val
        elif "-" in base:
            start_str, end_str = base.split("-", 1)
            if not (start_str.isdigit() and end_str.isdigit()):
                raise ValueError(f"Intervalo inválido '{part}' na expressão cron.")
            start, end = int(start_str), int(end_str)
        elif base.isdigit():
            start = end = int(base)
        else:
            raise ValueError(f"Token inválido '{part}' na expressão cron.")

        if sunday_seven and start == 7:
            start = 0
        if sunday_seven and end == 7:
            end = 7

        if start < min_val or end > (7 if sunday_seven else max_val) or start > end:
            raise ValueError(f"Valor fora do intervalo ({min_val}-{max_val}) em '{part}'.")

        for val in range(start, end + 1, step):
            values.add(0 if (sunday_seven and val == 7) else val)

    if not values:
        raise ValueError(f"Nenhum valor válido em '{field}'.")
    return values


def parse_cron_expr(expr: str) -> tuple[set[int], set[int], set[int], set[int], set[int]]:
    """Valida e faz o parse de expressão cron de 5 campos (min hora dia_mes mes dia_semana)."""
    parts = expr.strip().split()
    if len(parts) != 5:
        raise ValueError("Expressão cron deve ter exatamente 5 campos: 'min hora dia mês dia_semana'.")
    minutes = _parse_field(parts[0], 0, 59)
    hours = _parse_field(parts[1], 0, 23)
    days = _parse_field(parts[2], 1, 31)
    months = _parse_field(parts[3], 1, 12)
    weekdays = _parse_field(parts[4], 0, 6, sunday_seven=True)
    return minutes, hours, days, months, weekdays


def validate_cron_expr(expr: str) -> str:
    cleaned = " ".join(expr.strip().split())
    parse_cron_expr(cleaned)
    return cleaned


def compute_next_run(expr: str, after: datetime | None = None) -> datetime:
    """Calcula a próxima execução UTC correspondente à expressão cron de 5 campos."""
    minutes, hours, days, months, weekdays = parse_cron_expr(expr)
    base = (after or datetime.now(timezone.utc)).astimezone(timezone.utc)
    candidate = base.replace(second=0, microsecond=0) + timedelta(minutes=1)
    limit = candidate + timedelta(days=366)

    while candidate <= limit:
        if candidate.month not in months:
            # Pula para o primeiro dia do mês seguinte
            next_month = candidate.month + 1
            next_year = candidate.year + (1 if next_month > 12 else 0)
            next_month = 1 if next_month > 12 else next_month
            candidate = candidate.replace(year=next_year, month=next_month, day=1, hour=0, minute=0)
            continue

        # Em Python: Monday=0 .. Sunday=6. Em cron: Sunday=0, Monday=1 .. Saturday=6.
        cron_weekday = (candidate.weekday() + 1) % 7
        if candidate.day not in days or cron_weekday not in weekdays:
            candidate = (candidate + timedelta(days=1)).replace(hour=0, minute=0)
            continue

        if candidate.hour not in hours:
            candidate = (candidate + timedelta(hours=1)).replace(minute=0)
            continue

        if candidate.minute not in minutes:
            candidate += timedelta(minutes=1)
            continue

        return candidate

    raise ValueError(f"Não foi possível encontrar próxima execução para '{expr}' nos próximos 366 dias.")
