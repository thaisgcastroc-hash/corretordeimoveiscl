# Agente de Inteligência Comercial Imobiliária — Niterói/RJ

Sistema **semiautônomo** de operação comercial para uma corretora de imóveis em Niterói. Não é um chatbot: é um conjunto de agentes com ferramentas, memória persistente, ciclo de planejamento e execução, avaliação de resultados e **supervisão humana obrigatória** para decisões críticas.

> **Estado atual: MVP funcional (Fase 2) com interfaces das integrações da Fase 3.**
> WhatsApp, Kommo e Google Calendar estão implementados como interfaces com **mocks identificados**: sem credenciais, nada sai do sistema. A Claude API é opcional; sem chave, as mensagens usam templates determinísticos.
> A base incluída é **fictícia** (30 imóveis, 50 leads) e o painel avisa isso. Nenhuma métrica dela é resultado real.

## O que já funciona (com testes)

| Área | Situação |
|---|---|
| Cadastro e deduplicação de leads de fontes autorizadas | ✅ |
| Carteira de imóveis, histórico de preço, confirmação de disponibilidade | ✅ |
| Qualificação progressiva em português (orçamento, entrada, financiamento/FGTS, bairros, quartos, vagas, metragem, prazo, decisores, objeções, opt-out) | ✅ determinística |
| Lead scoring 0–100 explicável (25/25/20/15/15), sem atributos sensíveis | ✅ |
| Matching comprador ⇄ imóvel com % de compatibilidade, motivos, pontos de atenção, diferenças, custos e próxima ação; busca reversa quando um imóvel entra | ✅ |
| Pipeline de 13 etapas atualizado por evidência e auditado | ✅ |
| Follow-up adaptativo (sem resposta, queda de preço, pós-visita, proposta pendente, compra futura, reativação) com limites de frequência, janela de horário e interrupção automática | ✅ |
| Captação: pontuação de oportunidades (preço, localização, demanda, liquidez, qualidade) e abordagem para aprovação | ✅ |
| Negociação: análise de objeções, argumentos éticos e rascunho de proposta (sempre com aprovação) | ✅ |
| 4 modos de permissão (padrão: Copiloto) e ações críticas sempre com aprovação | ✅ |
| Ciclo OBSERVAR → ANALISAR → PLANEJAR → VALIDAR → EXECUTAR → REGISTRAR → AVALIAR, fila persistente, retry, idempotência e botão de interrupção emergencial | ✅ |
| Painel web responsivo: KPIs, funil, aprovação, edição e rejeição de ações, leads, imóveis, mercado, comando em linguagem natural, execuções e auditoria | ✅ |
| Proteção contra prompt injection em mensagens, anúncios e saída do LLM | ✅ |
| WhatsApp Cloud API (Meta), Kommo, Google Calendar | 🟡 interface + mock; ativação depende de credenciais |
| Busca semântica (pgvector), n8n, Next.js | ⏳ ROADMAP |

## Como rodar

### Local (SQLite, sem dependências externas)
```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload
# abra http://localhost:8000
```

### Docker (PostgreSQL + app)
```bash
cp .env.example .env    # preencha o que tiver; o resto fica em mock
docker compose up --build
```

### Testes
```bash
cd backend && python -m pytest -q
# contra PostgreSQL:
TEST_DATABASE_URL=postgresql+psycopg://usuario@host:5432/banco python -m pytest -q
```

## Uso rápido

1. **Visão geral** → "Executar ciclo do agente". O orquestrador analisa a base e propõe ações.
2. **Ações pendentes** → revise cada mensagem: edite o texto, aprove e envie, ou rejeite. Cada ação mostra objetivo, dados usados, permissão exigida e riscos.
3. **Leads** → clique num lead para ver o score explicado, a memória (preferências e objeções), os imóveis recomendados e a conversa. Dá para simular uma mensagem recebida.
4. **Comando** → peça em português, por exemplo: "Quais clientes estão mais próximos de comprar?" ou "Encontre compradores compatíveis com NIT-001".
5. **Configurações** → modo operacional (1–4) e interrupção emergencial.

Principais endpoints (documentação interativa em `/docs`): `POST /api/webhooks/lead`, `POST /api/webhooks/listing`, `GET|POST /api/webhooks/whatsapp`, `POST /api/agent/cycle`, `GET /api/actions`, `POST /api/actions/{id}/decision`, `POST /api/command`, `GET /api/dashboard`.

## Documentação

- [ARCHITECTURE.md](ARCHITECTURE.md): arquitetura, modelo de dados, decisões e custos
- [AGENTS.md](AGENTS.md): os 9 agentes, responsabilidades e limites
- [SECURITY.md](SECURITY.md): LGPD, permissões, CRECI, prompt injection
- [ROADMAP.md](ROADMAP.md): fases e pendências (credenciais externas)
- [TEST_REPORT.md](TEST_REPORT.md): o que foi testado e como
- [DEVLOG.md](DEVLOG.md): registro de desenvolvimento

O agente é uma ferramenta de apoio à corretora responsável; não atua como profissional habilitado independente.
