"""Mascaramento de segredos, ações pendentes (prévia + código) e trilha de auditoria."""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

CHAVE_SENSIVEL = re.compile(
    r"(pass|pwd|secret|token|api[_-]?key|private|credential|authorization|cookie|session_id|signature)",
    re.IGNORECASE,
)

PADROES_TEXTO = [
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}"), r"\1••••"),
    (re.compile(r"\bya29\.[A-Za-z0-9._-]{10,}"), "••••(access token google)"),
    (re.compile(r"\b1//[A-Za-z0-9._-]{10,}"), "••••(refresh token google)"),
    (re.compile(r"\bGOCSPX-[A-Za-z0-9_-]{10,}"), "••••(client secret)"),
    (re.compile(r"(?i)(access_token=|refresh_token=|client_secret=)[^&\s\"']+"), r"\1••••"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "••••(jwt)"),
]


def mascarar_texto(texto: str) -> str:
    for padrao, troca in PADROES_TEXTO:
        texto = padrao.sub(troca, texto)
    return texto


def valor_mascarado(v: str) -> str:
    return f"•••• ({len(v)} caracteres)" if v else ""


def mascarar(obj: Any) -> Any:
    """Percorre JSON e esconde segredos (chaves sensíveis e padrões de token em texto)."""
    if isinstance(obj, dict):
        saida = {}
        for k, v in obj.items():
            if isinstance(v, (str, int, float)) and not isinstance(v, bool) and v != "" and CHAVE_SENSIVEL.search(str(k)) \
                    and not str(v).startswith("••••"):
                saida[k] = valor_mascarado(str(v))
            else:
                saida[k] = mascarar(v)
        return saida
    if isinstance(obj, list):
        return [mascarar(v) for v in obj]
    if isinstance(obj, str):
        return mascarar_texto(obj)
    return obj


@dataclass
class Acao:
    codigo: str
    titulo: str
    detalhes: dict[str, Any]
    executar: Callable[[], Awaitable[Any]]
    irreversivel: bool = False
    criada_em: float = field(default_factory=time.time)


class Pendencias:
    def __init__(self, validade_s: int = 900):
        self.validade_s = validade_s
        self._acoes: dict[str, Acao] = {}
        self._lock = threading.Lock()

    def _limpar(self) -> None:
        agora = time.time()
        for c in [c for c, a in self._acoes.items() if agora - a.criada_em > self.validade_s]:
            del self._acoes[c]

    def criar(self, titulo: str, detalhes: dict, executar: Callable[[], Awaitable[Any]],
              irreversivel: bool = False) -> Acao:
        with self._lock:
            self._limpar()
            codigo = "EP-" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(5))
            acao = Acao(codigo, titulo, detalhes, executar, irreversivel)
            self._acoes[codigo] = acao
            return acao

    def retirar(self, codigo: str) -> Acao | None:
        with self._lock:
            self._limpar()
            return self._acoes.pop((codigo or "").strip().upper(), None)

    def devolver(self, acao: Acao) -> None:
        with self._lock:
            self._acoes[acao.codigo] = acao

    def cancelar(self, codigo: str) -> bool:
        return self.retirar(codigo) is not None

    def listar(self) -> list[Acao]:
        with self._lock:
            self._limpar()
            return list(self._acoes.values())


class Auditoria:
    def __init__(self, caminho: str):
        self.caminho = caminho
        try:
            os.makedirs(os.path.dirname(caminho) or ".", exist_ok=True)
        except OSError:
            pass
        self._lock = threading.Lock()

    def registrar(self, evento: str, **dados: Any) -> None:
        linha = {"quando": datetime.now(timezone.utc).isoformat(timespec="seconds"), "evento": evento,
                 **mascarar(dados)}
        try:
            with self._lock, open(self.caminho, "a", encoding="utf-8") as f:
                f.write(json.dumps(linha, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass  # auditoria é melhor-esforço; nunca derruba a ação

    def ultimos(self, n: int) -> list[dict]:
        try:
            with open(self.caminho, encoding="utf-8") as f:
                linhas = f.readlines()[-n:]
        except FileNotFoundError:
            return []
        saida = []
        for l in linhas:
            try:
                saida.append(json.loads(l))
            except ValueError:
                pass
        return saida
