# Arquitetura

## Visão geral

```
                ┌────────── App web mobile-first / PWA (celular), com login, servido pelo backend ───────────┐
                │ KPIs · Funil · Aprovações · Leads · Imóveis · Mercado · Comando · Execuções · Config │
                └──────────────────────────────────────┬───────────────────────────────────────────────┘
                                                       │ REST /api
Fontes autorizadas ──webhooks──►  FastAPI  ──►  Agentes (módulos lógicos, mesmo processo)
(formulários, Lead Ads,                          Orquestrador ─ Hunter ─ SDR ─ Imobiliário ─ Mercado
 WhatsApp, portais parceiros,                    Follow-up ─ Negociação ─ Analista ─ Supervisor
 indicações, CRM)                                        │ propõem Actions
                                                         ▼
                                            Supervisor.review()  (permissão, consentimento,
                                                         │         frequência, riscos, injection)
                              ┌──────────────────────────┼──────────────────────────┐
                        pending_approval            approved (auto)             blocked/recorded
                              │ corretora aprova/edita     │
                              └──────────────► Executor ◄──┘ (revalida, janela de horário,
                                                         │      idempotência, retry)
                                       Integrações: WhatsApp · CRM · Calendar · Claude
                                       (interfaces; Mock quando sem credencial)
                                                         ▼
                                PostgreSQL / SQLite — memória persistente + auditoria + fila
```

## Decisões arquiteturais (reversíveis)

| # | Decisão | Motivo | Como reverter |
|---|---|---|---|
| D1 | **Backend Python + FastAPI + SQLAlchemy 2** | Pedido do projeto; tipagem e testes simples | — |
| D2 | **SQLite no desenvolvimento, PostgreSQL em produção** (mesmo código; testado nos dois) | Zero setup para rodar e testar; Postgres no Docker | Trocar `DATABASE_URL` |
| D3 | **Agentes como módulos de um único processo** | Volume esperado (dezenas a centenas de leads/dia) não justifica filas distribuídas | Fila (`tasks`) já é persistente; workers separados podem consumi-la |
| D4 | **Fila própria em tabela** (`tasks`) em vez de Celery/Redis | Uma dependência a menos; sobrevive a reinício; deduplicação por chave | Substituir `core/queue.py` |
| D5 | **Orquestração própria** em vez de LangGraph | O fluxo é determinístico e auditável; o LLM só redige texto e não decide ações | Fases do `orchestrator.run_cycle` mapeiam 1:1 para nós de um grafo |
| D6 | **App web mobile-first em HTML/JS estático + PWA** em vez de Next.js | O cliente usa pelo celular, sem computador potente. Sem build e sem `node_modules`; servido pelo backend; instalável na tela inicial; leve em redes móveis | `/api` é independente do front |
| D11 | **Hospedagem na Fly.io, região São Paulo (`gru`)**, com Fly Managed Postgres na mesma região; deploy por GitHub Actions | Dados no Brasil (LGPD), baixa latência para Niterói, HTTPS incluso, sem servidor para administrar. Máquina sempre ligada e única, para o ciclo do agente | `render.yaml` como alternativa; a imagem Docker roda em qualquer provedor |
| D13 | **Driver Postgres compatível com PgBouncer** (`prepare_threshold=None`, `pool_pre_ping`) | O Managed Postgres usa pool de conexões em modo transação | — |
| D14 | **Ciclo do agente acionável por agendador externo** (`POST /api/cron/cycle` + `CRON_SECRET`, GitHub Actions) | Hospedagens gratuitas dormem; um ciclo de verdade não pode depender de processo sempre ligado. O ciclo é idempotente, então chamadas extras ou atrasadas são seguras | `AGENT_LOOP_ENABLED=true` quando houver máquina sempre ligada |
| D15 | **WhatsApp manual (wa.me) como padrão** | Funciona hoje, sem custo e sem verificação de empresa na Meta; mantém a corretora no controle de cada envio | `WHATSAPP_TOKEN` ativa a Cloud API |
| D16 | **Migração aditiva automática** (`db.add_missing_columns`) | O app em produção já tem banco; colunas novas são criadas no arranque, sem apagar dados | Alembic quando houver mudanças destrutivas |
| D12 | **Autenticação própria** (scrypt + cookie assinado), sem serviço externo | Nenhuma dependência nova; suficiente para uma equipe pequena | Trocar por OAuth/SSO se a equipe crescer |
| D7 | **Extração e score determinísticos; LLM só para redação** | Explicável, testável, sem custo e sem risco de alucinar números | LLM pode complementar a extração depois |
| D8 | **Claude API opcional** (`claude-opus-5-5`, effort baixo, fallback no servidor em caso de recusa) | Qualidade da redação; orçamento diário configurável; template sempre como alternativa | `CLAUDE_MODEL`, `LLM_ENABLED` |
| D9 | **Datas em UTC "naive"**, janela de contato calculada em America/Sao_Paulo | Portabilidade SQLite/Postgres | — |
| D10 | **Mock explícito** para cada integração sem credencial (`provider="mock"` visível no painel e em cada envio) | Desenvolvimento seguro; nunca finge envio real | Configurar credenciais no `.env` |

## Estrutura de arquivos

```
backend/
  app/
    main.py                 FastAPI, ciclo agendado opcional, recuperação pós-reinício
    config.py               variáveis de ambiente
    db.py / models.py       engine e modelo relacional
    core/
      permissions.py        catálogo de ações × modos (1–4)
      state.py              modo, kill switch, janelas, limites (persistidos)
      queue.py              fila persistente com retry/backoff/dead-letter/dedupe
      security.py           detecção de prompt injection, sanitização, mascaramento
      audit.py              trilha de auditoria + log estruturado
    services/
      qualification.py      extração pt-BR, perguntas contextualizadas (SPIN adaptado)
      scoring.py            lead score explicável
      matching.py           matching explicável e busca reversa
      pipeline.py           transições de etapa com evidência
      messaging.py          templates + refinamento por LLM
    agents/                 orchestrator, hunter, sdr, property_agent, market, followup,
                            negotiation, analyst, supervisor, executor, command, base
    integrations/
      llm.py                ClaudeLLM / MockLLM + controle de custo
      channels.py           WhatsApp (Meta/Mock), CRM (Kommo/Mock), Calendar (Google/Mock)
    data/neighborhoods.py   13 bairros/regiões (perfil qualitativo, baixa confiabilidade)
    seed.py                 base FICTÍCIA (30 imóveis, 50 leads, conversas, estágios)
    core/auth.py            login, sessões, perfis
    static/                 app web mobile-first (index, app.js, styles, sw.js, manifest, ícones)
  tests/                    105 testes (pytest)
backend/fly.toml            implantação Fly.io (São Paulo)
.github/workflows/fly.yml   testes + deploy automático
render.yaml                 alternativa (Render)
```

## Modelo de dados

| Tabela | Conteúdo |
|---|---|
| `leads` | identificador, nome, contatos, origem, tipo, etapa, `max_stage_index` (funil), score + justificativa, preferências, objeções, imóveis de interesse, responsável, próxima ação/prazo, consentimento (origem, data), opt-out, motivo de perda, valor e comissão da venda, custo de aquisição |
| `properties` | código, bairro, tipo, quartos, suítes, vagas, área, preço, condomínio, IPTU, conservação, características, status, data de confirmação de disponibilidade, comissão, histórico de preço, assinatura de matching |
| `interactions` | histórico de conversa (entrada/saída/nota), extração estruturada, flag de injection, id externo (dedupe) |
| `actions` | decisões do agente: objetivo, dados usados, ação, permissão, status, riscos, resultado, erro, tentativas, quem decidiu, chave de idempotência |
| `tasks` | fila persistente |
| `agent_runs` | cada ciclo com as 7 fases registradas |
| `audit_log` | toda mudança relevante (etapa, aprovação, bloqueio, opt-out, configuração) |
| `market_info` | conhecimento por bairro, sempre com **fonte, data e confiabilidade** |
| `opportunities` | captação e prospecção com score explicado |
| `users` | usuários, perfil, senha (scrypt), versão de sessão |
| `visits`, `outbound_messages`, `settings`, `llm_usage` | agenda, envios (dedupe), estado operacional, custo do LLM |

## Ciclo de autonomia

`orchestrator.run_cycle()` registra em `agent_runs.phases`:

1. **OBSERVAR**: kill switch (aborta se ativo), modo, contagens, pendências, fila.
2. **ANALISAR**: recalcula scores, verifica a saúde dos dados de mercado e os gargalos do funil.
3. **PLANEJAR**: o Agente Imobiliário faz a busca reversa para imóveis novos ou alterados; o Follow-up avalia os gatilhos.
4. **VALIDAR**: cada proposta passa pelo Supervisor; o excedente do limite por ciclo vai para aprovação.
5. **EXECUTAR**: apenas ações `approved` (por regra ou por humano), mais as tarefas vencidas da fila.
6. **REGISTRAR**: resumo e auditoria.
7. **AVALIAR**: pendências, recomendações e próxima ação.

Uma falha num agente é isolada (savepoint) e registrada em `errors`; o ciclo continua.

## Custos estimados (ordem de grandeza; confirmar preços vigentes)

| Item | Estimativa |
|---|---|
| Claude API (`claude-opus-5-5`, US$ 4 / US$ 20 por milhão de tokens de entrada/saída) | cerca de 1.000 tokens de entrada + 200 de saída por mensagem ≈ **US$ 0,01 por mensagem**; 100 mensagens/dia ≈ US$ 30/mês. Limite diário em `LLM_DAILY_BUDGET_USD` (padrão US$ 2). Sem chave: custo zero (templates). |
| WhatsApp Business Cloud API | cobrança por conversa/template conforme a tabela vigente da Meta para o Brasil. Consultar antes de ativar campanhas. |
| Kommo / Google Calendar | conforme o plano contratado; Calendar sem custo adicional numa conta Google Workspace existente |
| Infraestrutura | Fly.io (São Paulo): 1 máquina `shared-cpu-1x`/512 MB sempre ligada (preço por hora no site da Fly) + Managed Postgres: Developer US$ 4/mês ou Basic US$ 38/mês (documentação da Fly em 30/11/2026). Alternativa: Render (EUA) |

## Critérios de aceitação do MVP (situação)

- [x] Leads de fontes autorizadas, deduplicados e com origem registrada
- [x] Score 0–100 com justificativa por componente e reclassificação a cada interação
- [x] Matching com percentual, motivos, atenção, diferenças, custos e próxima ação
- [x] Pipeline de 13 etapas atualizado por evidência
- [x] Nenhuma ação externa sem passar pelo Supervisor; Modo 2 por padrão
- [x] Ações críticas sempre com aprovação, em qualquer modo
- [x] Opt-out imediato, limites de frequência e janela de horário
- [x] Memória persistente após reinício; fila recuperada
- [x] Painel com aprovação, edição e rejeição
- [ ] Envio real por WhatsApp, CRM e agenda: depende de credenciais (ROADMAP Fase 3)
