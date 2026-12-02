from __future__ import annotations

import re
import unicodedata
from typing import Literal

from app.db.models import Bot

RoutingMode = Literal["mentions", "coordinator", "no_target"]

_ALL_MENTION_RE = re.compile(r"(?:^|[\s(])@(?:todos|all)(?=$|[\s.,;:!?)])", re.IGNORECASE)
_TOKEN_MENTION_RE = re.compile(r"(?:^|[\s(])@([^\s@.,;:!?)]+)")


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def normalize_handle(name: str) -> str:
    """Normaliza o nome de um bot para matching de @menção (sem acento, minúsculo, espaços -> _)."""
    cleaned = _strip_accents(name.strip()).lower()
    cleaned = re.sub(r"[^a-z0-9]+", "_", cleaned)
    return cleaned.strip("_")


def _normalized_plain(text: str) -> str:
    return re.sub(r"\s+", " ", _strip_accents(text.strip()).lower())


def parse_mentioned_bots(content: str, participants: list[Bot]) -> list[Bot]:
    """Identifica quais bots participantes foram citados com @menção, preservando a ordem da mensagem."""
    if not content or not participants:
        return []

    if _ALL_MENTION_RE.search(content):
        return list(participants)

    # 1. Verifica menções de nome completo com espaços (ex.: "@Ana Silva")
    plain_content = _strip_accents(content).lower()
    found_positions: dict[object, tuple[int, Bot]] = {}

    for bot in participants:
        plain_name = _normalized_plain(bot.name)
        if not plain_name:
            continue
        pattern = re.compile(rf"(?:^|[\s(])@{re.escape(plain_name)}(?=$|[\s.,;:!?)])")
        match = pattern.search(plain_content)
        if match:
            found_positions[bot.id] = (match.start(), bot)

    # 2. Verifica tokens simples após @ (ex.: "@pesquisador", "@ana_silva", "@ana")
    by_handle: dict[str, Bot] = {}
    by_first_word: dict[str, list[Bot]] = {}
    for bot in participants:
        handle = normalize_handle(bot.name)
        if handle:
            by_handle[handle] = bot
            first_word = handle.split("_")[0]
            by_first_word.setdefault(first_word, []).append(bot)

    for match in _TOKEN_MENTION_RE.finditer(content):
        token = normalize_handle(match.group(1))
        if not token:
            continue
        matched_bot = by_handle.get(token)
        if matched_bot is None:
            candidates = by_first_word.get(token, [])
            if len(candidates) == 1:
                matched_bot = candidates[0]
        if matched_bot is not None and matched_bot.id not in found_positions:
            found_positions[matched_bot.id] = (match.start(), matched_bot)

    ordered = sorted(found_positions.values(), key=lambda item: item[0])
    return [bot for _, bot in ordered]


def resolve_target_bots(
    content: str,
    participants: list[Bot],
    coordinator: Bot | None,
) -> tuple[list[Bot], RoutingMode]:
    """Resolve quem deve responder em uma sala em grupo:
    - Se houver @menção, respondem só os bots mencionados (ou @todos).
    - Sem @menção e com Chief of Staff, o coordenador assume automaticamente.
    - Sem @menção e sem Chief of Staff, retorna vazio para orientar o usuário.
    """
    mentioned = parse_mentioned_bots(content, participants)
    if mentioned:
        return mentioned, "mentions"
    if coordinator is not None:
        return [coordinator], "coordinator"
    return [], "no_target"


def find_participant_by_name(bot_name: str, participants: list[Bot]) -> Bot | None:
    """Resolve o bot especialista citado pelo Chief of Staff na ferramenta delegate_to_bot."""
    raw = bot_name.strip().lstrip("@").strip()
    if not raw:
        return None
    target_handle = normalize_handle(raw)
    target_plain = _normalized_plain(raw)

    for bot in participants:
        if _normalized_plain(bot.name) == target_plain or normalize_handle(bot.name) == target_handle:
            return bot

    # Fallback por primeiro nome único
    first_matches = [
        bot for bot in participants if normalize_handle(bot.name).split("_")[0] == target_handle
    ]
    if len(first_matches) == 1:
        return first_matches[0]
    return None
