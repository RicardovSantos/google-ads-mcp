<p align="center"><img src="docs/images/banner.svg" alt="google-ads-mcp" width="100%"></p>

<p align="center">
  <a href="https://github.com/RicardovSantos/google-ads-mcp/actions/workflows/ci.yml"><img src="https://github.com/RicardovSantos/google-ads-mcp/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.12-3776ab" alt="Python 3.12">
  <img src="https://img.shields.io/badge/licen%C3%A7a-MIT-green" alt="MIT">
</p>

Servidor [MCP](https://modelcontextprotocol.io) que dá ao Claude (ou a qualquer cliente MCP) acesso ao **Google Ads** de uma conta de administrador (MCC): ler e analisar todas as contas da carteira, pesquisar palavras-chave, diagnosticar problemas e propor melhorias. **Mudanças só acontecem com prévia validada pelo próprio Google e confirmação.**

<p align="center"><img src="docs/images/fluxo-confirmacao.svg" alt="Prévia validada no Google, código e confirmação" width="90%"></p>

```
Claude --(MCP)--> google-ads-mcp --(OAuth da sua conta Google)--> Google Ads API
                                   └─ login-customer-id = MCC -> contas dos clientes
```

> **Atenção:** campanhas gastam dinheiro. Leia o [SECURITY.md](SECURITY.md) antes de usar com contas reais.

## Por que eu fiz este MCP

| Problema | Solução |
|---|---|
| Gerir as contas de clientes numa conta administradora (MCC) e entender índice de qualidade e termos de pesquisa no painel tomava tempo. | 46 ferramentas, com cada mudança validada no próprio Google antes da prévia, teto de orçamento e de CPC, e tudo nascendo pausado. |

## Ferramentas (46)

| Área | Ferramentas |
|---|---|
| Sistema | `status_do_servico`, `historico_acoes`, `acoes_pendentes`, `confirmar_acao`, `cancelar_acao` |
| Carteira | `carteira` (todas as contas da MCC com gasto e conversões), `contas_acessiveis`, `ver_conta`, `saude_da_conta` |
| Estrutura | `campanhas`, `grupos_de_anuncios`, `anuncios`, `palavras_chave` (com índice de qualidade), `negativas`, `recursos`, `conversoes`, `orcamentos`, `segmentacao` |
| Análise | `termos_de_pesquisa`, `desempenho` (por dispositivo, hora, dia da semana, rede, mês), `desempenho_por_dia`, `comparar_periodos`, `desempenho_por_local`, `publico_demografico`, `historico_alteracoes`, `recomendacoes`, `consulta_gaql` |
| Pesquisa | `pesquisar_palavras_chave` (volume, concorrência e lance; exige acesso Basic), `pesquisar_localizacao` |
| Ajustes (prévia + OK) | `preparar_status`, `preparar_orcamento`, `preparar_estrategia_lance`, `preparar_lance`, `preparar_palavras_chave`, `preparar_negativas`, `preparar_remover_criterio`, `preparar_anuncio`, `preparar_locais`, `preparar_agenda`, `preparar_recursos`, `preparar_renomear`, `preparar_recomendacao`, `preparar_operacao_avancada` |
| Criação | `preparar_criar_campanha` (Pesquisa completa numa operação), `preparar_criar_conta_cliente` (conta nova na MCC; Basic), `preparar_vincular_conta` |

`saude_da_conta` é o diagnóstico para propor melhorias: orçamento limitando, impressões perdidas por orçamento e por classificação, anúncios reprovados, palavras com índice de qualidade baixo e gasto, termos que gastaram sem converter, campanhas sem conversão, rastreamento e auto-tagging.

## Proteções embutidas

- Toda mudança em duas etapas: `preparar_*` **valida no próprio Google** (`validateOnly`, nada muda) e devolve prévia + código `EP-XXXXX` (uso único, 15 min). Só `confirmar_acao` executa.
- Campanha, anúncio e palavra-chave novos nascem **pausados**. Ativar é uma ação à parte e mostra o orçamento diário que vai começar a gastar.
- Excluir (`REMOVED`), criar conta de cliente e operações avançadas com `remove` exigem `confirmo_irreversivel=true`.
- Travas: orçamento diário acima de `LIMITE_ORCAMENTO_DIARIO_REAIS` (padrão R$ 200) e CPC acima de `LIMITE_CPC_REAIS` (padrão R$ 30) são recusados.
- `consulta_gaql` só aceita `SELECT`. Tokens do Google mascarados em saída, log e auditoria.

O que **não** faz: faturamento das contas (é no painel do Google Ads); criação pronta de campanhas Performance Max, Display e vídeo (há leitura e ajustes gerais; para o resto, `preparar_operacao_avancada`).

## Configuração no Google (uma vez)

1. **Google Cloud**: crie um projeto, ative a **Google Ads API** e configure a tela de permissão OAuth (público *Externo*; publique o app, senão a autorização vence a cada 7 dias).
2. **Cliente OAuth**: *Clientes → Criar → Aplicativo da Web*, com redirecionamento `<PUBLIC_URL>/oauth/callback`. Guarde ID e chave: vão em `GOOGLE_CLIENT_ID` e `GOOGLE_CLIENT_SECRET` (painel de segredos do host, **nunca** no repositório).
3. **Acesso à API**: o nível (Test, Explorer, Basic) vem do projeto dono do cliente OAuth. Com acesso só de teste, contas reais respondem `CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION` e o servidor explica isso na resposta. O planejador de palavras-chave e a criação de contas exigem Basic.
4. **MCC**: confirme que a conta Google usada é administradora da MCC e coloque o ID em `GOOGLE_ADS_LOGIN_CUSTOMER_ID`.
5. **Autorizar**: suba o servidor, abra `<PUBLIC_URL>/<MCP_SECRET>/oauth/start`, entre com a conta Google e aceite. O refresh token fica em `GOOGLE_TOKEN_FILE` (permissão 600).
6. **Conector no Claude**: `<PUBLIC_URL>/<MCP_SECRET>/mcp`; rode `status_do_servico` e depois `carteira`.

## Começando

```bash
git clone https://github.com/RicardovSantos/google-ads-mcp
cd google-ads-mcp
cp .env.example .env        # preencha (tabela abaixo)
docker compose up --build   # ou: pip install -r requirements.txt && python -m app.server
```

Na porta 8000, só em `127.0.0.1`. Para expor na internet use proxy reverso com HTTPS (o redirecionamento OAuth precisa de HTTPS fora de localhost). **A URL com o segredo é a senha do MCP**: se vazar, troque `MCP_SECRET` e reinicie. Clientes que enviam cabeçalho também podem usar `Authorization: Bearer <MCP_SECRET>`.

### Variáveis de ambiente

| Variável | Obrigatória | Onde obter / para quê |
|---|---|---|
| `MCP_SECRET` | **sim** | Mínimo 24 caracteres: `python -c "import secrets;print(secrets.token_urlsafe(32))"`. Sem ele o servidor não sobe |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | **sim** | Google Cloud → *Clientes* (passo 2 acima). Segredos: só no painel do host |
| `PUBLIC_URL` | **sim** | Endereço público do serviço; precisa bater com o redirecionamento OAuth |
| `GOOGLE_ADS_LOGIN_CUSTOMER_ID` | **sim** (para MCC) | ID da conta de administrador, com ou sem traços |
| `GOOGLE_ADS_API_VERSION` | não | Padrão `v26` |
| `GOOGLE_ADS_DEVELOPER_TOKEN` | não | Opcional; deixe vazio |
| `LIMITE_ORCAMENTO_DIARIO_REAIS` / `LIMITE_CPC_REAIS` | não | Travas em R$ (padrão 200 / 30) |
| `GOOGLE_TOKEN_FILE` / `AUDITORIA_ARQUIVO` | não | Caminhos no volume `/data` |
| `PORT` | não | Padrão `8000` |

## Testes

```bash
pip install -r requirements.txt pytest
python -m pytest -q          # ou: python -m unittest discover -s tests
```

Os 22 testes rodam sem rede nem credencial (cliente do Google simulado). Cobrem prévia validada sem escrita, código de uso único e expiração, travas de orçamento, pausa por padrão, `SELECT`-only, mascaramento, fluxo OAuth (`state` de uso único, token salvo com permissão 600) e autenticação por caminho. O CI roda testes e varredura de segredos (gitleaks).

## Segurança e limitações

Veja [SECURITY.md](SECURITY.md).

## Licença

[MIT](LICENSE) · Ricardo Santos
