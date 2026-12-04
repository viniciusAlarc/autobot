from __future__ import annotations

import base64
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from google import genai
from google.genai import types

from app.core.config import Settings, get_settings
from app.db.models import EMBEDDING_DIMENSIONS

ToolExecutor = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass
class ChatTurn:
    role: str  # "user" | "assistant"
    content: str


@dataclass
class StreamEvent:
    delta: str = ""
    done: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    steps: int = 1
    interaction_id: str | None = None
    tool_call: dict[str, Any] | None = None
    tool_result: dict[str, Any] | None = None


class ModelGateway(Protocol):
    """Contrato interno para desacoplar o núcleo do SDK do Gemini (facilita testes e Vertex AI)."""

    async def stream_chat(
        self,
        *,
        model: str,
        system_instruction: str,
        history: list[ChatTurn],
        user_message: str,
        previous_interaction_id: str | None = None,
    ) -> AsyncIterator[StreamEvent]: ...

    async def embed_text(self, text: str) -> tuple[list[float] | None, int]: ...


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, len(text) // 4)


def _sandbox_tool_declarations() -> types.Tool:
    """Declaração das ferramentas de terminal, arquivos e navegador (Computer Use) do sandbox."""
    return types.Tool(
        function_declarations=[
            types.FunctionDeclaration(
                name="run_shell",
                description="Executa um comando bash no terminal persistente do bot em /data/workspace.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "command": types.Schema(type=types.Type.STRING, description="Comando bash a executar."),
                        "timeout_seconds": types.Schema(type=types.Type.INTEGER, description="Tempo limite (1-120s)."),
                    },
                    required=["command"],
                ),
            ),
            types.FunctionDeclaration(
                name="list_files",
                description="Lista arquivos e pastas dentro de /data/workspace do bot.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "path": types.Schema(type=types.Type.STRING, description="Subcaminho opcional relativo."),
                    },
                ),
            ),
            types.FunctionDeclaration(
                name="read_file",
                description="Lê o conteúdo de um arquivo texto em /data/workspace.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "path": types.Schema(type=types.Type.STRING, description="Caminho relativo do arquivo."),
                    },
                    required=["path"],
                ),
            ),
            types.FunctionDeclaration(
                name="write_file",
                description="Cria ou sobrescreve um arquivo texto em /data/workspace.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "path": types.Schema(type=types.Type.STRING, description="Caminho relativo do arquivo."),
                        "content": types.Schema(type=types.Type.STRING, description="Conteúdo completo do arquivo."),
                    },
                    required=["path", "content"],
                ),
            ),
            types.FunctionDeclaration(
                name="browser_open",
                description="Abre uma URL no navegador Chromium persistente (1280x800) e retorna um screenshot da tela.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "url": types.Schema(type=types.Type.STRING, description="URL completa (ex.: https://exemplo.com)."),
                    },
                    required=["url"],
                ),
            ),
            types.FunctionDeclaration(
                name="browser_screenshot",
                description="Captura um screenshot atualizado da tela do computador do bot (1280x800).",
                parameters=types.Schema(type=types.Type.OBJECT, properties={}),
            ),
            types.FunctionDeclaration(
                name="browser_click",
                description="Clica nas coordenadas (x, y) da tela 1280x800 e retorna um novo screenshot.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "x": types.Schema(type=types.Type.INTEGER, description="Coordenada X (0 a 1280)."),
                        "y": types.Schema(type=types.Type.INTEGER, description="Coordenada Y (0 a 800)."),
                        "button": types.Schema(type=types.Type.STRING, description="left, right ou double."),
                    },
                    required=["x", "y"],
                ),
            ),
            types.FunctionDeclaration(
                name="browser_type",
                description="Digita texto no elemento focado no navegador e retorna um novo screenshot.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "text": types.Schema(type=types.Type.STRING, description="Texto a digitar."),
                        "press_enter": types.Schema(type=types.Type.BOOLEAN, description="Pressionar Enter ao final."),
                    },
                    required=["text"],
                ),
            ),
            types.FunctionDeclaration(
                name="browser_key",
                description="Pressiona uma tecla ou atalho (ex.: Return, Tab, Escape, ctrl+l) e retorna screenshot.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "key": types.Schema(type=types.Type.STRING, description="Nome da tecla xdotool."),
                    },
                    required=["key"],
                ),
            ),
            types.FunctionDeclaration(
                name="browser_scroll",
                description="Rola a tela na posição (x, y). clicks negativo rola para baixo, positivo para cima.",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties={
                        "x": types.Schema(type=types.Type.INTEGER, description="Coordenada X."),
                        "y": types.Schema(type=types.Type.INTEGER, description="Coordenada Y."),
                        "clicks": types.Schema(type=types.Type.INTEGER, description="Quantidade de rolagem (-20 a 20)."),
                    },
                ),
            ),
            types.FunctionDeclaration(
                name="browser_recycle",
                description="Reinicia o Chromium liberando RAM e mantendo cookies/sessões salvas.",
                parameters=types.Schema(type=types.Type.OBJECT, properties={}),
            ),
        ]
    )


def _delegation_tool_declaration() -> types.FunctionDeclaration:
    """Ferramenta exclusiva do Chief of Staff para delegar subtarefas a especialistas da sala."""
    return types.FunctionDeclaration(
        name="delegate_to_bot",
        description=(
            "Delega uma subtarefa específica para outro bot especialista participante desta sala "
            "e retorna a resposta produzida por ele."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "bot_name": types.Schema(
                    type=types.Type.STRING,
                    description="Nome exato do bot especialista participante da sala.",
                ),
                "task": types.Schema(
                    type=types.Type.STRING,
                    description="Instrução clara e objetiva da subtarefa a executar.",
                ),
            },
            required=["bot_name", "task"],
        ),
    )


def _mcp_tool_declarations(mcp_tools: list[Any]) -> list[types.FunctionDeclaration]:
    """Converte ferramentas MCP descobertas em FunctionDeclarations para o Gemini."""
    decls: list[types.FunctionDeclaration] = []
    for tool in mcp_tools:
        raw_schema = getattr(tool, "input_schema", None) or {}
        props: dict[str, types.Schema] = {}
        raw_props = raw_schema.get("properties", {}) if isinstance(raw_schema, dict) else {}
        if isinstance(raw_props, dict):
            for key, meta in raw_props.items():
                if not isinstance(meta, dict):
                    continue
                t_name = str(meta.get("type", "string")).lower()
                g_type = {
                    "integer": types.Type.INTEGER,
                    "number": types.Type.NUMBER,
                    "boolean": types.Type.BOOLEAN,
                    "array": types.Type.ARRAY,
                    "object": types.Type.OBJECT,
                }.get(t_name, types.Type.STRING)
                props[str(key)] = types.Schema(
                    type=g_type,
                    description=str(meta.get("description", "") or ""),
                )
        required = raw_schema.get("required", []) if isinstance(raw_schema, dict) else []
        decls.append(
            types.FunctionDeclaration(
                name=str(getattr(tool, "qualified_name")),
                description=f"[MCP {getattr(tool, 'connector_name', '')}] {getattr(tool, 'description', '')}",
                parameters=types.Schema(
                    type=types.Type.OBJECT,
                    properties=props,
                    required=[str(r) for r in required] if isinstance(required, list) else [],
                ),
            )
        )
    return decls


def _summarize_tool_result(result: dict[str, Any]) -> str:
    if "error" in result:
        return str(result["error"])[:240]
    if "delegated_bot" in result:
        return f"delegado para {result['delegated_bot']}"
    if "mcp_result" in result:
        return "ferramenta MCP executada"
    if "exit_code" in result:
        out = str(result.get("stdout", "")).strip()
        err = str(result.get("stderr", "")).strip()
        snippet = out or err or "(sem saída)"
        return f"exit={result['exit_code']} · {snippet[:200]}"
    if "entries" in result:
        return f"{len(result['entries'])} itens listados"
    if "bytes" in result:
        return f"arquivo salvo ({result['bytes']} bytes)"
    if "content" in result:
        return f"arquivo lido ({len(str(result['content']))} caracteres)"
    if "screenshot_base64" in result:
        url = result.get("url")
        return f"tela capturada ({url})" if url else "tela capturada (1280x800)"
    return "executado com sucesso"


class GeminiGateway:
    """Gateway oficial usando google-genai com streaming, embeddings e loop de ferramentas (Computer Use)."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _build_client(self) -> genai.Client:
        if not self._settings.gemini_configured:
            raise RuntimeError(
                "GEMINI_API_KEY não configurada no .env. Preencha a chave para conversar com o Gemini."
            )
        return genai.Client(api_key=self._settings.gemini_api_key)

    def _build_contents(self, history: list[ChatTurn], user_message: str) -> list[types.Content]:
        contents: list[types.Content] = []
        for turn in history:
            genai_role = "model" if turn.role == "assistant" else "user"
            contents.append(
                types.Content(
                    role=genai_role,
                    parts=[types.Part.from_text(text=turn.content)],
                )
            )
        contents.append(
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=user_message)],
            )
        )
        return contents

    async def stream_chat(
        self,
        *,
        model: str,
        system_instruction: str,
        history: list[ChatTurn],
        user_message: str,
        previous_interaction_id: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        client = self._build_client()
        contents = self._build_contents(history, user_message)
        config = types.GenerateContentConfig(system_instruction=system_instruction or None)

        input_tokens = 0
        output_tokens = 0
        collected_text: list[str] = []

        stream = await client.aio.models.generate_content_stream(
            model=model,
            contents=contents,
            config=config,
        )
        async for chunk in stream:
            delta = getattr(chunk, "text", None) or ""
            if delta:
                collected_text.append(delta)
                yield StreamEvent(delta=delta)

            usage = getattr(chunk, "usage_metadata", None)
            if usage is not None:
                prompt_tok = getattr(usage, "prompt_token_count", None)
                cand_tok = getattr(usage, "candidates_token_count", None)
                if prompt_tok is not None:
                    input_tokens = int(prompt_tok)
                if cand_tok is not None:
                    output_tokens = int(cand_tok)

        if input_tokens == 0:
            total_in = system_instruction + "".join(t.content for t in history) + user_message
            input_tokens = _estimate_tokens(total_in)
        if output_tokens == 0:
            output_tokens = _estimate_tokens("".join(collected_text))

        yield StreamEvent(
            done=True,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            steps=1,
            interaction_id=previous_interaction_id,
        )

    async def run_agent_turn(
        self,
        *,
        model: str,
        system_instruction: str,
        history: list[ChatTurn],
        user_message: str,
        tool_executor: ToolExecutor,
        max_steps: int = 10,
        previous_interaction_id: str | None = None,
        allow_delegation: bool = False,
        mcp_tools: list[Any] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Executa um turno com acesso às ferramentas do sandbox (terminal, arquivos e Computer Use)."""
        client = self._build_client()
        contents = self._build_contents(history, user_message)

        tool_hint = (
            "\n\n## Ferramentas do seu computador (Sandbox)\n"
            "Você tem acesso a um computador Linux persistente (arquivos em /data/workspace e navegador Chromium 1280x800). "
            "Use as ferramentas apenas quando a tarefa pedir ação no computador, arquivos, terminal ou navegação web; "
            "para perguntas simples de conversa, responda diretamente sem abrir o sandbox."
        )
        declarations = list(_sandbox_tool_declarations().function_declarations or [])
        if allow_delegation:
            declarations.append(_delegation_tool_declaration())
        if mcp_tools:
            declarations.extend(_mcp_tool_declarations(mcp_tools))

        config = types.GenerateContentConfig(
            system_instruction=(system_instruction or "") + tool_hint,
            tools=[types.Tool(function_declarations=declarations)],
        )

        total_in = 0
        total_out = 0
        steps_used = 0
        final_text = ""

        for step in range(1, max(1, max_steps) + 1):
            steps_used = step
            response = await client.aio.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )

            usage = getattr(response, "usage_metadata", None)
            if usage is not None:
                total_in += int(getattr(usage, "prompt_token_count", 0) or 0)
                total_out += int(getattr(usage, "candidates_token_count", 0) or 0)

            function_calls = getattr(response, "function_calls", None) or []
            if not function_calls:
                final_text = getattr(response, "text", None) or ""
                if final_text:
                    yield StreamEvent(delta=final_text)
                break

            # Adiciona a resposta do modelo (contendo as function_calls) ao contexto do turno
            candidates = getattr(response, "candidates", None) or []
            if candidates and getattr(candidates[0], "content", None) is not None:
                contents.append(candidates[0].content)

            response_parts: list[types.Part] = []
            for fc in function_calls:
                name = str(getattr(fc, "name", ""))
                args = dict(getattr(fc, "args", None) or {})
                yield StreamEvent(tool_call={"name": name, "args": args, "step": step})

                result = await tool_executor(name, args)
                screenshot_b64 = result.get("screenshot_base64")
                clean_result = {k: v for k, v in result.items() if k != "screenshot_base64"}
                if screenshot_b64:
                    clean_result["screenshot_attached"] = True

                yield StreamEvent(
                    tool_result={
                        "name": name,
                        "step": step,
                        "summary": _summarize_tool_result(result),
                        "has_screenshot": bool(screenshot_b64),
                    }
                )

                response_parts.append(
                    types.Part.from_function_response(name=name, response=clean_result)
                )
                if isinstance(screenshot_b64, str) and screenshot_b64:
                    try:
                        img_bytes = base64.b64decode(screenshot_b64)
                        response_parts.append(
                            types.Part.from_bytes(data=img_bytes, mime_type="image/png")
                        )
                    except Exception:
                        pass

            contents.append(types.Content(role="user", parts=response_parts))
        else:
            if not final_text:
                final_text = (
                    f"Limite de {max_steps} passos atingido para este turno. "
                    "Peça para eu continuar se quiser que eu avance mais."
                )
                yield StreamEvent(delta=final_text)

        if total_in == 0:
            total_in = _estimate_tokens(system_instruction + user_message)
        if total_out == 0:
            total_out = _estimate_tokens(final_text)

        yield StreamEvent(
            done=True,
            input_tokens=total_in,
            output_tokens=total_out,
            steps=steps_used,
            interaction_id=previous_interaction_id,
        )

    async def embed_text(self, text: str) -> tuple[list[float] | None, int]:
        if not text.strip() or not self._settings.gemini_configured:
            return None, 0

        try:
            client = self._build_client()
            res = await client.aio.models.embed_content(
                model=self._settings.gemini_embedding_model,
                contents=text,
                config=types.EmbedContentConfig(output_dimensionality=EMBEDDING_DIMENSIONS),
            )
            embeddings = getattr(res, "embeddings", None)
            if embeddings and len(embeddings) > 0:
                values = list(embeddings[0].values)
                return values, _estimate_tokens(text)
        except Exception:
            return None, 0

        return None, 0


def get_model_gateway() -> ModelGateway:
    """Dependência FastAPI para injetar o gateway de modelos."""
    return GeminiGateway(get_settings())
