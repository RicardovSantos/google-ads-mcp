import asyncio
import json
import os
import tempfile
import unittest

os.environ.setdefault("MCP_SECRET", "x" * 32)
os.environ.setdefault("GOOGLE_CLIENT_ID", "cliente.apps.googleusercontent.com")
os.environ.setdefault("GOOGLE_CLIENT_SECRET", "GOCSPX-segredo-de-teste-123")
os.environ.setdefault("PUBLIC_URL", "https://google-ads-mcp.exemplo.uk")
os.environ.setdefault("GOOGLE_ADS_LOGIN_CUSTOMER_ID", "111-222-3333")
os.environ["AUDITORIA_ARQUIVO"] = os.path.join(tempfile.mkdtemp(), "aud.jsonl")
os.environ["GOOGLE_TOKEN_FILE"] = os.path.join(tempfile.mkdtemp(), "tok.json")

from app import server  # noqa: E402
from app.ads import ErroAds, cid, traduzir_erro  # noqa: E402
from app.seguranca import mascarar  # noqa: E402


def rodar(c):
    return asyncio.run(c)


class Falso:
    """Substitui o cliente da API: guarda as chamadas e devolve respostas prontas."""

    def __init__(self):
        self.mutacoes = []
        self.buscas = []
        self.versao, self.mcc = "v26", "1112223333"

    async def buscar(self, conta, consulta, limite=2000, login=None):
        self.buscas.append(consulta)
        if "currency_code FROM customer" in consulta:
            return [{"customer": {"currencyCode": "BRL"}}]
        if "campaign_budget.resource_name" in consulta:
            return [{"campaign": {"name": "Exemplo"}, "campaignBudget": {
                "resourceName": "customers/1234567890/campaignBudgets/9", "amountMicros": "30000000", "explicitlyShared": False}}]
        return []

    async def mutar(self, conta, operacoes, validar=False):
        self.mutacoes.append((conta, operacoes, validar))
        return {"mutateOperationResponses": [{"campaignResult": {"resourceName": "customers/1234567890/campaigns/1"}}]}

    async def chamar(self, *a, **k):
        return {}


class TestAjudantes(unittest.TestCase):
    def test_cid(self):
        self.assertEqual(cid("123-456-7890"), "1234567890")
        self.assertEqual(cid("customers/1234567890"), "1234567890")
        with self.assertRaises(ErroAds):
            cid("12345")

    def test_periodo(self):
        a, b = server._periodo("7d")
        self.assertEqual((server.date.fromisoformat(b) - server.date.fromisoformat(a)).days, 6)
        with self.assertRaises(ErroAds):
            server._periodo("semana_que_vem")

    def test_metricas(self):
        m = server.metricas({"impressions": "1000", "clicks": "50", "ctr": 0.05, "costMicros": "123450000",
                             "averageCpc": "2469000", "conversions": 5, "costPerConversion": "24690000"})
        self.assertEqual(m["custo"], "R$ 123,45")
        self.assertEqual(m["taxa_conversao"], "10,0%")
        self.assertEqual(m["custo_por_conversao"], "R$ 24,69")

    def test_textos_anuncio(self):
        with self.assertRaises(ErroAds):
            server._rsa("https://a.com", ["a", "b"], ["d1", "d2"], "", "")
        with self.assertRaises(ErroAds):
            server._rsa("https://a.com", ["x" * 31, "b", "c"], ["d1", "d2"], "", "")
        ad = server._rsa("https://a.com", ["Ar condicionado", "Instalação", "Manutenção"], ["Desc 1", "Desc 2"], "ar", "")
        self.assertEqual(len(ad["responsiveSearchAd"]["headlines"]), 3)

    def test_mascarar(self):
        t = mascarar({"refresh_token": "1//abcdefghijklmnop", "x": "ya29.abcdefghijklmnopqrst"})
        self.assertNotIn("1//", json.dumps(t))
        self.assertNotIn("ya29.abc", json.dumps(t))

    def test_traduzir_erro(self):
        corpo = {"error": {"details": [{"errors": [{"errorCode": {"authorizationError": "CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION"},
                                                    "message": "not approved"}]}]}}
        msg = traduzir_erro(403, corpo)
        self.assertIn("Explorer", msg)

    def test_auth_url(self):
        url = server.auth.url_inicio()
        self.assertIn("auth%2Fadwords", url)
        self.assertIn("access_type=offline", url)


class TestEscrita(unittest.TestCase):
    def setUp(self):
        self.falso = Falso()
        self.original = server.ads
        server.ads = self.falso
        server._moedas.clear()

    def tearDown(self):
        server.ads = self.original

    def test_orcamento_prepara_valida_e_confirma(self):
        prev = rodar(server.preparar_orcamento("123-456-7890", "1", 50))
        self.assertIn("PRÉVIA", prev)
        self.assertEqual(len(self.falso.mutacoes), 1)
        self.assertTrue(self.falso.mutacoes[0][2])  # validate_only na prévia
        codigo = prev.split("Código: ")[1].split()[0]
        res = rodar(server.confirmar_acao(codigo))
        self.assertIn("Feito", res)
        self.assertFalse(self.falso.mutacoes[1][2])  # execução real só na confirmação
        self.assertIn("inválido", rodar(server.confirmar_acao(codigo)))  # uso único

    def test_limite_orcamento(self):
        res = rodar(server.preparar_orcamento("1234567890", "1", 10_000))
        self.assertIn("limite de segurança", res)
        self.assertEqual(self.falso.mutacoes, [])

    def test_remover_exige_irreversivel(self):
        prev = rodar(server.preparar_status("1234567890", "campanha", ["5"], "REMOVED"))
        codigo = prev.split("Código: ")[1].split()[0]
        self.assertIn("irreversível", rodar(server.confirmar_acao(codigo)))
        self.assertIn("Feito", rodar(server.confirmar_acao(codigo, confirmo_irreversivel=True)))

    def test_palavras_nascem_pausadas(self):
        rodar(server.preparar_palavras_chave("1234567890", "77", ["ar condicionado", "conserto de ar"]))
        ops = self.falso.mutacoes[0][1]
        self.assertTrue(all(o["adGroupCriterionOperation"]["create"]["status"] == "PAUSED" for o in ops))

    def test_campanha_nasce_pausada(self):
        prev = rodar(server.preparar_criar_campanha(
            "1234567890", "Exemplo - Pesquisa", 40, "https://exemplo.com.br", ["ar condicionado"],
            ["Ar Condicionado em Campinas", "Instalação Rápida", "Orçamento Grátis"], ["Técnicos certificados.", "Atendemos hoje."],
            locais=["1001773"]))
        self.assertIn("PRÉVIA", prev)
        ops = self.falso.mutacoes[0][1]
        camp = next(o["campaignOperation"]["create"] for o in ops if "campaignOperation" in o)
        self.assertEqual(camp["status"], "PAUSED")
        self.assertEqual(camp["containsEuPoliticalAdvertising"], "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING")

    def test_gaql_so_leitura(self):
        self.assertIn("Só consultas SELECT", rodar(server.consulta_gaql("1234567890", "DELETE campaign")))

    def test_estrategia_mascara(self):
        rodar(server.preparar_estrategia_lance("1234567890", "1", "MAXIMIZAR_CLIQUES", cpc_max=8))
        op = self.falso.mutacoes[0][1][0]["campaignOperation"]
        self.assertEqual(op["updateMask"], "target_spend.cpc_bid_ceiling_micros")


class TestHttp(unittest.TestCase):
    def chamar(self, caminho, cabecalhos=None):
        app = server.criar_app()
        enviado = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(m):
            enviado.append(m)

        rodar(app({"type": "http", "path": caminho, "query_string": b"", "headers": cabecalhos or [], "method": "GET"}, receive, send))
        return enviado[0]["status"], dict(enviado[0].get("headers") or [])

    def test_health(self):
        self.assertEqual(self.chamar("/health")[0], 200)

    def test_sem_segredo_404(self):
        self.assertEqual(self.chamar("/mcp")[0], 404)
        self.assertEqual(self.chamar("/errado/oauth/start")[0], 404)

    def test_oauth_start_redireciona(self):
        st, cab = self.chamar(f"/{'x' * 32}/oauth/start")
        self.assertEqual(st, 302)
        self.assertTrue(cab[b"location"].startswith(b"https://accounts.google.com/"))

    def test_callback_estado_invalido(self):
        app = server.criar_app()
        enviado = []

        async def receive():
            return {"type": "http.request", "body": b""}

        async def send(m):
            enviado.append(m)

        rodar(app({"type": "http", "path": "/oauth/callback", "query_string": b"code=abc&state=falso", "headers": [],
                   "method": "GET"}, receive, send))
        self.assertEqual(enviado[0]["status"], 400)


class TestConfirmacao(unittest.TestCase):
    def test_codigo_expira(self):
        from app.seguranca import Pendencias

        async def nada():
            return "ok"

        p = Pendencias(validade_s=900)
        acao = p.criar("teste", {}, nada)
        acao.criada_em -= 901
        self.assertIsNone(p.retirar(acao.codigo))

    def test_cancelar_descarta(self):
        from app.seguranca import Pendencias

        async def nada():
            return "ok"

        p = Pendencias()
        acao = p.criar("teste", {}, nada)
        self.assertTrue(p.cancelar(acao.codigo))
        self.assertIsNone(p.retirar(acao.codigo))

    def test_codigo_desconhecido(self):
        self.assertIn("inválido", rodar(server.confirmar_acao("EP-ZZZZZ")))


class TestOAuth(unittest.TestCase):
    def test_estado_de_uso_unico_e_token_600(self):
        import stat
        from unittest import mock

        from app.ads import AutorizacaoGoogle

        pasta = tempfile.mkdtemp()
        arq = os.path.join(pasta, "tok.json")
        aut = AutorizacaoGoogle("id", "segredo", "https://exemplo.uk", arq)
        url = aut.url_inicio()
        estado = url.split("state=")[1].split("&")[0]

        class Resp:
            def __init__(self, status, dados):
                self.status_code, self._d, self.content = status, dados, b"x"

            def json(self):
                return self._d

        class Cli:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, *a, **k):
                return Resp(200, {"refresh_token": "1//refresh-de-teste", "access_token": "ya29.teste", "expires_in": 3600})

            async def get(self, *a, **k):
                return Resp(200, {"email": "admin@exemplo.com"})

        with mock.patch("app.ads.httpx.AsyncClient", Cli):
            self.assertEqual(rodar(aut.concluir("codigo", estado)), "admin@exemplo.com")
            with self.assertRaises(ErroAds):  # o mesmo state não vale duas vezes
                rodar(aut.concluir("codigo", estado))
        self.assertEqual(stat.S_IMODE(os.stat(arq).st_mode), 0o600)
        with self.assertRaises(ErroAds):  # state inventado
            rodar(aut.concluir("codigo", "inventado"))


if __name__ == "__main__":
    unittest.main()
