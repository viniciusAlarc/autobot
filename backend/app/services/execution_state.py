from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from enum import StrEnum


class ExecutionState(StrEnum):
    """Estados formais de execução de um bot (guardrail G10)."""

    IDLE = "IDLE"
    AGENT_ACTIVE = "AGENT_ACTIVE"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    HUMAN_TAKEOVER = "HUMAN_TAKEOVER"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


ALLOWED_TRANSITIONS: dict[ExecutionState, set[ExecutionState]] = {
    ExecutionState.IDLE: {
        ExecutionState.AGENT_ACTIVE,
        ExecutionState.HUMAN_TAKEOVER,
    },
    ExecutionState.AGENT_ACTIVE: {
        ExecutionState.WAITING_APPROVAL,
        ExecutionState.HUMAN_TAKEOVER,
        ExecutionState.COMPLETED,
        ExecutionState.FAILED,
    },
    ExecutionState.WAITING_APPROVAL: {
        ExecutionState.AGENT_ACTIVE,
        ExecutionState.HUMAN_TAKEOVER,
        ExecutionState.FAILED,
    },
    ExecutionState.HUMAN_TAKEOVER: {
        ExecutionState.AGENT_ACTIVE,
        ExecutionState.IDLE,
        ExecutionState.FAILED,
    },
    ExecutionState.COMPLETED: set(),
    ExecutionState.FAILED: set(),
}


class InvalidStateTransitionError(ValueError):
    """Disparada quando uma transição viola a tabela formal de estados (G10)."""


def validate_transition(current: ExecutionState, target: ExecutionState) -> ExecutionState:
    """Valida se a transição `current -> target` é permitida pela tabela G10."""
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidStateTransitionError(
            f"Transição inválida de estado: {current.value} -> {target.value}"
        )
    return target


@dataclass
class BotRuntimeState:
    """Estado vivo de execução e takeover de um bot em memória."""

    state: ExecutionState = ExecutionState.IDLE
    active_run_id: uuid.UUID | None = None
    takeover_active: bool = False
    paused_for_takeover: bool = False
    takeover_released: asyncio.Event = field(default_factory=asyncio.Event)
    pending_approvals: dict[uuid.UUID, asyncio.Future[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Evento sinalizado por padrão quando NÃO está em takeover
        if not self.takeover_active:
            self.takeover_released.set()


class ExecutionCoordinator:
    """Coordena estado vivo, aprovações pendentes e Human Takeover por bot_id."""

    def __init__(self) -> None:
        self._bots: dict[uuid.UUID, BotRuntimeState] = {}

    def _get(self, bot_id: uuid.UUID) -> BotRuntimeState:
        runtime = self._bots.get(bot_id)
        if runtime is None:
            runtime = BotRuntimeState()
            self._bots[bot_id] = runtime
        return runtime

    def get_snapshot(self, bot_id: uuid.UUID) -> dict[str, object]:
        runtime = self._get(bot_id)
        return {
            "bot_id": str(bot_id),
            "state": runtime.state.value,
            "active_run_id": str(runtime.active_run_id) if runtime.active_run_id else None,
            "takeover_active": runtime.takeover_active,
            "pending_approval_ids": [str(aid) for aid in runtime.pending_approvals],
        }

    def start_run(self, bot_id: uuid.UUID, run_id: uuid.UUID) -> ExecutionState:
        """Transiciona IDLE -> AGENT_ACTIVE (recusa se bot está em takeover ou já ativo)."""
        runtime = self._get(bot_id)
        if runtime.state in (ExecutionState.COMPLETED, ExecutionState.FAILED):
            runtime.state = ExecutionState.IDLE
            runtime.active_run_id = None
        new_state = validate_transition(runtime.state, ExecutionState.AGENT_ACTIVE)
        runtime.state = new_state
        runtime.active_run_id = run_id
        return new_state

    def transition(self, bot_id: uuid.UUID, target: ExecutionState) -> ExecutionState:
        """Aplica uma transição validada pela tabela G10."""
        runtime = self._get(bot_id)
        new_state = validate_transition(runtime.state, target)
        runtime.state = new_state
        if new_state in (ExecutionState.COMPLETED, ExecutionState.FAILED, ExecutionState.IDLE):
            runtime.active_run_id = None
            runtime.paused_for_takeover = False
            runtime.pending_approvals.clear()
        return new_state

    def register_approval(self, bot_id: uuid.UUID, approval_id: uuid.UUID) -> asyncio.Future[str]:
        """Transiciona AGENT_ACTIVE -> WAITING_APPROVAL e retorna o Future da decisão humana."""
        runtime = self._get(bot_id)
        validate_transition(runtime.state, ExecutionState.WAITING_APPROVAL)
        runtime.state = ExecutionState.WAITING_APPROVAL
        loop = asyncio.get_running_loop()
        future: asyncio.Future[str] = loop.create_future()
        runtime.pending_approvals[approval_id] = future
        return future

    def resolve_approval(self, bot_id: uuid.UUID, approval_id: uuid.UUID, decision: str) -> bool:
        """Desbloqueia um Future de aprovação pendente (idempotente)."""
        runtime = self._get(bot_id)
        future = runtime.pending_approvals.pop(approval_id, None)
        if future is None or future.done():
            return False
        future.set_result(decision)
        return True

    def start_takeover(self, bot_id: uuid.UUID) -> tuple[bool, list[uuid.UUID], ExecutionState]:
        """Ativa Human Takeover (idempotente: retorna changed=False se já ativo)."""
        runtime = self._get(bot_id)
        if runtime.takeover_active:
            return False, [], runtime.state

        if runtime.state in (ExecutionState.COMPLETED, ExecutionState.FAILED):
            runtime.state = ExecutionState.IDLE
            runtime.active_run_id = None

        had_active_run = runtime.state in (ExecutionState.AGENT_ACTIVE, ExecutionState.WAITING_APPROVAL)
        new_state = validate_transition(runtime.state, ExecutionState.HUMAN_TAKEOVER)
        runtime.state = new_state
        runtime.takeover_active = True
        runtime.paused_for_takeover = had_active_run
        runtime.takeover_released.clear()

        cancelled_ids: list[uuid.UUID] = []
        for approval_id, future in list(runtime.pending_approvals.items()):
            cancelled_ids.append(approval_id)
            if not future.done():
                future.set_result("cancelled_by_takeover")
        runtime.pending_approvals.clear()

        return True, cancelled_ids, new_state

    def release_takeover(self, bot_id: uuid.UUID) -> tuple[bool, ExecutionState]:
        """Devolve o controle ao bot (idempotente: desfazer só roda se takeover estiver ativo)."""
        runtime = self._get(bot_id)
        if not runtime.takeover_active:
            return False, runtime.state

        target = ExecutionState.AGENT_ACTIVE if runtime.paused_for_takeover else ExecutionState.IDLE
        new_state = validate_transition(runtime.state, target)
        runtime.state = new_state
        runtime.takeover_active = False
        runtime.paused_for_takeover = False
        runtime.takeover_released.set()
        return True, new_state

    async def wait_if_takeover(self, bot_id: uuid.UUID) -> bool:
        """Se o humano assumiu a tela, pausa o loop até clicar 'Devolver ao bot'."""
        runtime = self._get(bot_id)
        if not runtime.takeover_active:
            return False
        await runtime.takeover_released.wait()
        return True

    def reset_bot(self, bot_id: uuid.UUID) -> None:
        """Limpa o estado em memória de um bot (usado em testes e limpeza)."""
        self._bots.pop(bot_id, None)


_coordinator = ExecutionCoordinator()


def get_execution_coordinator() -> ExecutionCoordinator:
    return _coordinator
