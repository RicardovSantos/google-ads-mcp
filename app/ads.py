"""Cliente da API do Google Ads (REST) com OAuth do Google (conta Google do administrador).

Desde 09-09-2026 o nível de acesso vem do projeto do Google Cloud dono do cliente OAuth; o
developer token virou opcional (só é enviado se GOOGLE_ADS_DEVELOPER_TOKEN estiver definido).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx

ESCOPOS = "https://www.googleapis.com/auth/adwords openid email"
URL_AUTORIZAR = "https://accounts.google.com/o/oauth2/v2/auth"
URL_TOKEN = "https://oauth2.googleapis.com/token"
URL_USUARIO = "https://openidconnect.googleapis.com/v1/userinfo"


class ErroAds(Exception):
    """Erro já traduzido para português, seguro de mostrar."""


def cid(valor: Any, campo: str = "conta") -> str:
    """Normaliza o ID de conta do Google Ads: '123-456-7890' -> '1234567890'."""
    v = re.sub(r"[\s-]", "", str(valor or "")).removeprefix("customers/")
    if not re.fullmatch(r"\d{10}", v):
        raise ErroAds(f"{campo} inválida: '{valor}'. Use o ID de 10 dígitos (ex.: 123-456-7890); veja em `carteira`.")
    return v


def id_num(valor: Any, campo: str = "id") -> str:
    v = str(valor or "").strip()
    if "/" in v:  # aceita resource name e pega o último pedaço (ex.: ...adGroupCriteria/123~456)
        v = v.rsplit("/", 1)[1]
    if not re.fullmatch(r"\d{1,20}(~\d{1,20})?", v):
        raise ErroAds(f"{campo} inválido: '{valor}'.")
    return v


def formatar_cid(v: str) -> str:
    v = str(v)
    return f"{v[:3]}-{v[3:6]}-{v[6:]}" if len(v) == 10 else v


# ------------------------------------------------------------------ OAuth

class AutorizacaoGoogle:
    def __init__(self, client_id: str, client_secret: str, url_publica: str, arquivo_token: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self.url_publica = url_publica.rstrip("/")
        self.arquivo = arquivo_token
        self._estados: dict[str, float] = {}
        self._access: str = ""
        self._expira: float = 0.0
        self._lock = asyncio.Lock()

    @property
    def configurado(self) -> bool:
        return bool(self.client_id and self.client_secret and self.url_publica)

    @property
    def redirecionamento(self) -> str:
        return f"{self.url_publica}/oauth/callback"

    def salvo(self) -> dict:
        try:
            with open(self.arquivo, encoding="utf-8") as f:
                return json.load(f)
        except (FileNotFoundError, ValueError):
            return {}

    @property
    def autorizado(self) -> bool:
        return bool(self.salvo().get("refresh_token"))

    def url_inicio(self) -> str:
        if not self.configurado:
            raise ErroAds("Faltam GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET ou PUBLIC_URL no ambiente.")
        agora = time.time()
        self._estados = {k: t for k, t in self._estados.items() if agora - t < 900}
        estado = secrets.token_urlsafe(24)
        self._estados[estado] = agora
        return URL_AUTORIZAR + "?" + urlencode({
            "client_id": self.client_id, "redirect_uri": self.redirecionamento, "response_type": "code",
            "scope": ESCOPOS, "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true",
            "state": estado})

    async def concluir(self, codigo: str, estado: str) -> str:
        if not estado or self._estados.pop(estado, None) is None:
            raise ErroAds("Pedido de autorização expirado ou inválido. Abra o link de início de novo.")
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(URL_TOKEN, data={
                "code": codigo, "client_id": self.client_id, "client_secret": self.client_secret,
                "redirect_uri": self.redirecionamento, "grant_type": "authorization_code"})
            dados = r.json() if r.content else {}
            if r.status_code != 200 or not dados.get("refresh_token"):
                raise ErroAds(f"O Google não devolveu a autorização ({dados.get('error') or r.status_code}). "
                              "Tente de novo; se repetir, revogue o app em myaccount.google.com/permissions e autorize outra vez.")
            email = ""
            try:
                u = await c.get(URL_USUARIO, headers={"Authorization": f"Bearer {dados['access_token']}"})
                email = (u.json() or {}).get("email", "")
            except (httpx.HTTPError, ValueError):
                pass
        os.makedirs(os.path.dirname(self.arquivo) or ".", exist_ok=True)
        tmp = self.arquivo + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"refresh_token": dados["refresh_token"], "email": email,
                       "obtido_em": time.strftime("%Y-%m-%d %H:%M:%S")}, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.arquivo)
        self._access, self._expira = dados["access_token"], time.time() + int(dados.get("expires_in", 3600)) - 120
        return email

    async def access_token(self) -> str:
        async with self._lock:
            if self._access and time.time() < self._expira:
                return self._access
            if not self.configurado:
                raise ErroAds("O MCP ainda não está configurado: faltam GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET/PUBLIC_URL "
                              "no ambiente (veja o README, seção Configuração).")
            refresh = self.salvo().get("refresh_token")
            if not refresh:
                raise ErroAds("Ainda não autorizado. Abra https://<domínio>/<MCP_SECRET>/oauth/start no navegador, "
                              "entre com a conta Google do administrador e aceite.")
            async with httpx.AsyncClient(timeout=30) as c:
                r = await c.post(URL_TOKEN, data={"client_id": self.client_id, "client_secret": self.client_secret,
                                                  "refresh_token": refresh, "grant_type": "refresh_token"})
            dados = r.json() if r.content else {}
            if r.status_code != 200:
                if dados.get("error") == "invalid_grant":
                    raise ErroAds("A autorização do Google venceu ou foi revogada. Autorize de novo em "
                                  "/<MCP_SECRET>/oauth/start (se o app estiver em 'Teste' no Google Cloud, ela vence em "
                                  "7 dias: publique o app em Público-alvo).")
                raise ErroAds(f"Falha ao renovar o acesso no Google ({dados.get('error') or r.status_code}).")
            self._access, self._expira = dados["access_token"], time.time() + int(dados.get("expires_in", 3600)) - 120
            return self._access


# ------------------------------------------------------------------ API

DICAS_ERRO = {
    "CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION": (
        "o projeto do Google Cloud ainda não tem acesso a contas reais (está em 'Test'). Peça o acesso Explorer/Basic "
        "na página 'Google Ads API' do projeto no Google Cloud (veja o README)."),
    "ACTION_NOT_PERMITTED": "o nível de acesso do projeto não permite essa ação (Explorer não cria contas nem usa o planejador de palavras-chave; precisa de Basic).",
    "USER_PERMISSION_DENIED": "a conta Google autorizada não tem acesso a essa conta de anúncios. Confira se ela está vinculada à MCC e se GOOGLE_ADS_LOGIN_CUSTOMER_ID é a MCC.",
    "CUSTOMER_NOT_ENABLED": "essa conta de anúncios não está ativa (cancelada ou ainda sem configuração de faturamento).",
    "DEVELOPER_TOKEN_NOT_APPROVED": "o token de desenvolvedor não tem aprovação; remova GOOGLE_ADS_DEVELOPER_TOKEN (ele é opcional desde 09-09-2026).",
    "RESOURCE_EXHAUSTED": "a cota diária de operações da API acabou (Explorer: 2.880/dia; Basic: 15.000/dia). Tente amanhã.",
    "QUOTA_ERROR": "a cota diária de operações da API acabou. Tente amanhã.",
}


def traduzir_erro(status: int, corpo: Any) -> str:
    erro = (corpo or {}).get("error", {}) if isinstance(corpo, dict) else {}
    msgs: list[str] = []
    codigos: list[str] = []
    for det in erro.get("details") or []:
        for e in det.get("errors") or []:
            cod = e.get("errorCode") or {}
            for _, v in cod.items():
                codigos.append(str(v))
            local = ".".join(str(p.get("fieldName")) + (f"[{p['index']}]" if "index" in p else "")
                             for p in (e.get("location") or {}).get("fieldPathElements") or [])
            msgs.append((e.get("message") or "") + (f" (campo: {local})" if local else ""))
    texto = "; ".join(m for m in msgs if m) or erro.get("message") or f"HTTP {status}"
    dicas = [DICAS_ERRO[c] for c in codigos if c in DICAS_ERRO]
    if not dicas and erro.get("status") in DICAS_ERRO:
        dicas.append(DICAS_ERRO[erro["status"]])
    sufixo = f" Códigos: {', '.join(dict.fromkeys(codigos))}." if codigos else ""
    return f"Google Ads recusou ({status}): {texto}.{sufixo}" + (f" O que fazer: {dicas[0]}" if dicas else "")


class GoogleAds:
    def __init__(self, auth: AutorizacaoGoogle, versao: str = "v26", mcc: str = "", developer_token: str = ""):
        self.auth = auth
        self.versao = versao
        self.mcc = re.sub(r"\D", "", mcc or "")
        self.developer_token = developer_token
        self.base = f"https://googleads.googleapis.com/{versao}"

    async def _headers(self, login: str | None = None) -> dict[str, str]:
        h = {"Authorization": f"Bearer {await self.auth.access_token()}", "Content-Type": "application/json"}
        login = self.mcc if login is None else login
        if login:
            h["login-customer-id"] = login
        if self.developer_token:
            h["developer-token"] = self.developer_token
        return h

    async def chamar(self, metodo: str, caminho: str, corpo: dict | None = None, login: str | None = None) -> Any:
        url = f"{self.base}/{caminho.lstrip('/')}"
        for tentativa in range(3):
            async with httpx.AsyncClient(timeout=90) as c:
                r = await c.request(metodo, url, headers=await self._headers(login), json=corpo)
            if r.status_code in (429, 500, 503) and tentativa < 2:
                await asyncio.sleep(2 * (tentativa + 1))
                continue
            break
        try:
            dados = r.json() if r.content else {}
        except ValueError:
            dados = {"error": {"message": r.text[:300]}}
        if r.status_code >= 400:
            raise ErroAds(traduzir_erro(r.status_code, dados))
        return dados

    async def buscar(self, conta: str, consulta: str, limite: int = 2000, login: str | None = None) -> list[dict]:
        """GAQL (GoogleAdsService.Search) com paginação até `limite` linhas."""
        linhas: list[dict] = []
        token = ""
        while True:
            corpo: dict[str, Any] = {"query": consulta}
            if token:
                corpo["pageToken"] = token
            dados = await self.chamar("POST", f"customers/{cid(conta)}/googleAds:search", corpo, login)
            linhas.extend(dados.get("results") or [])
            token = dados.get("nextPageToken") or ""
            if not token or len(linhas) >= limite:
                return linhas[:limite]

    async def mutar(self, conta: str, operacoes: list[dict], validar: bool = False) -> dict:
        return await self.chamar("POST", f"customers/{cid(conta)}/googleAds:mutate", {
            "mutateOperations": operacoes, "validateOnly": validar, "partialFailure": False,
            "responseContentType": "RESOURCE_NAME_ONLY"})

    async def contas_acessiveis(self) -> list[str]:
        dados = await self.chamar("GET", "customers:listAccessibleCustomers", login="")
        return [n.split("/")[-1] for n in dados.get("resourceNames") or []]
