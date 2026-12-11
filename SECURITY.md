# Segurança

## Modelo de ameaça (resumo)

Este servidor acessa contas de Google Ads e pode **gastar dinheiro** (ativar campanhas, subir orçamento). Leitura é livre; **toda mudança passa por prévia validada no Google, código e confirmação**.

| Risco | Defesa |
|---|---|
| Acesso sem credencial | `MCP_SECRET` com no mínimo 24 caracteres; sem ele o servidor **recusa subir**. Comparação em tempo constante (`hmac.compare_digest`). Qualquer caminho sem o segredo responde 404; `/health` devolve só status |
| Mudança executada sem querer | `preparar_*` só valida (`validateOnly`) e nunca grava; só `confirmar_acao` executa. Código de **uso único**, expira em 15 min, cancelável. Coberto por testes |
| Gasto inesperado | Campanha, anúncio e palavra nascem pausados; ativar é ação separada que mostra o orçamento diário. Orçamento diário e CPC acima dos limites configurados são recusados |
| Remoção irreversível | `REMOVED`, criação de conta de cliente e operações avançadas com `remove` exigem `confirmo_irreversivel=true` |
| Consulta que altera dados | `consulta_gaql` só aceita `SELECT` |
| Troca de autorização por terceiro (OAuth) | O `state` é aleatório, de uso único e expira em 15 min; `/oauth/start` exige o segredo |
| Vazamento de credenciais | Segredos só em variável de ambiente; tokens do Google mascarados em saídas, logs e auditoria; refresh token salvo com permissão 600 |
| Texto de terceiros virar instrução | Nomes de campanha, termos de pesquisa e textos de anúncio são dados |
| Container com privilégio demais | Roda como usuário sem privilégios (uid 10001) |

## O que **não** está coberto

- **O Google Ads só oferece um escopo OAuth** (`adwords`), sem versão somente leitura. Quem tem o refresh token pode ler e alterar tudo que a conta Google administra. Proteja o volume `/data` e use uma conta Google dedicada, com o acesso que você aceitaria dar a este servidor.
- **A confirmação é uma convenção, não uma barreira técnica.** O servidor não sabe se uma pessoa aprovou a prévia: quem chama `confirmar_acao` com o código correto executa. A proteção depende de o cliente (o Claude) só confirmar após o OK explícito do usuário e de o `MCP_SECRET` estar protegido. Um agente induzido por texto malicioso poderia tentar confirmar sozinho. As travas de orçamento e CPC e o início pausado limitam o estrago, mas não o eliminam.
- O segredo vai na URL (`/<MCP_SECRET>/mcp`) por compatibilidade com clientes que não enviam cabeçalho. Logs de proxy podem registrar a URL: trate-a como senha. O cabeçalho `Authorization: Bearer` também é aceito.
- A proteção contra DNS rebinding do SDK está desligada (atrás de proxy com domínio próprio); o segredo é a defesa.
- Não há TLS embutido nem limite de requisições de entrada: use proxy reverso. O segredo é único, sem rotação automática (troque `MCP_SECRET` e reinicie).
- `/oauth/callback` é público por exigência do OAuth; só aceita um `state` emitido por este servidor.

## Desligar em emergência

Pare o serviço, ou revogue o app em `myaccount.google.com/permissions`. Para trocar de conta, apague `GOOGLE_TOKEN_FILE` e autorize de novo.

## Reportar uma vulnerabilidade

Abra uma *security advisory* privada em **Security → Report a vulnerability** neste repositório. Não abra issue pública com detalhes de exploração.
