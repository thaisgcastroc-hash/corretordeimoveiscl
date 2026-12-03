# Agente de Inteligência Comercial Imobiliária — Niterói/RJ

Sistema **semiautônomo** de operação comercial para uma corretora de imóveis em Niterói. Não é um chatbot: é um conjunto de agentes com ferramentas, memória persistente, ciclo de planejamento e execução, avaliação de resultados e **supervisão humana obrigatória** para decisões críticas.

> **Estado atual: MVP funcional (Fase 2) com interfaces das integrações da Fase 3.**
> WhatsApp, Kommo e Google Calendar estão implementados como interfaces com **mocks identificados**: sem credenciais, nada sai do sistema. A Claude API é opcional; sem chave, as mensagens usam templates determinísticos.
> A base incluída é **fictícia** (30 imóveis, 50 leads) e o painel avisa isso. Nenhuma métrica dela é resultado real.

## Como o app gera oportunidades
- **Captação de compradores:** formulário público `/f` com origem rastreada (`?origem=instagram|status|anuncio|indicacao`) e consentimento LGPD. O lead chega qualificado pelo agente, com resposta pronta.
- **Vitrine `/imoveis`:** catálogo dos imóveis que a corretora publicar. "Tenho interesse" vira lead ligado ao imóvel.
- **Captação de imóveis `/vender`:** proprietário pede avaliação e vira oportunidade de captação, com o número de compradores compatíveis na base.
- **Leads da imobiliária (CRM C2S):** leitura automática pela API oficial do C2S a cada ciclo, sem duplicar, com filtro opcional por corretor (`C2S_TOKEN`, `C2S_SELLER_EMAIL`).
- **Instagram (API oficial):** "comente QUERO" → direct automático com o link (regra aprovada pela corretora), resposta a directs pelo agente na janela de 24 h; sem mensagens frias.
- **Base antiga:** importação de planilha CSV, sem disparar mensagens.
- **Imóvel novo → compradores:** busca reversa e "Avisar compatíveis".
- **Lista "Hoje":** o que fazer agora para gerar negócio.
- **WhatsApp com um toque:** sem API e sem custo (modo `manual`); a API oficial da Meta continua opcional.

Guia de uso para a corretora: **[GUIA_DA_CORRETORA.md](GUIA_DA_CORRETORA.md)**.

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
| App web **mobile-first** e instalável (PWA): KPIs, funil, aprovação, edição e rejeição de ações, leads, imóveis, visitas, mercado, assistente em linguagem natural, execuções e auditoria | ✅ |
| Login, perfis (admin, corretora, assistente), gestão de usuários, troca de senha, proteção contra força bruta | ✅ |
| Implantação em nuvem: **gratuita** (Render free + Neon free + GitHub Actions como agendador) ou paga em São Paulo (Fly.io) | 🟡 configuração pronta e arranque de produção simulado; publicação depende da sua conta |
| Proteção contra prompt injection em mensagens, anúncios e saída do LLM | ✅ |
| WhatsApp: envio com um toque pelo WhatsApp da corretora (padrão, grátis); Cloud API da Meta opcional | ✅ manual / 🟡 API depende de credenciais |
| Kommo, Google Calendar | 🟡 interface + mock; ativação depende de credenciais |
| Busca semântica (pgvector), n8n, Next.js | ⏳ ROADMAP |

## Acesso pelo celular (app web, sem instalar nada no computador)

O sistema é hospedado na nuvem e usado pelo navegador do celular, tablet ou computador. A interface é **mobile-first** e pode ser **instalada na tela inicial** como um app (PWA):
- **Android/Chrome:** Mais → "📲 Instalar na tela inicial" (ou menu do Chrome → "Instalar app").
- **iPhone/Safari:** botão Compartilhar → "Adicionar à Tela de Início".

O acesso exige **login** (e-mail e senha). Há três perfis: administrador, corretora e assistente.

### Publicar na nuvem
Passo a passo completo em **[DEPLOY.md](DEPLOY.md)**:
- **Opção 1, gratuita:** app no Render (free) + banco no Neon (free) + GitHub Actions acordando o agente a cada 30 min em horário comercial. Custo zero; o primeiro acesso depois de 15 min parado leva ~1 minuto.
- **Opção 2, paga e com dados no Brasil:** Fly.io em São Paulo (app + Managed Postgres), sempre ligado.

O código é o mesmo nas duas opções: dá para começar grátis e migrar depois.

## Desenvolvimento

### Local (SQLite, sem dependências externas)
```bash
cd backend
pip install -r requirements.txt
APP_ENV=dev ADMIN_EMAIL=voce@exemplo.com ADMIN_PASSWORD=uma-senha-longa uvicorn app.main:app --reload
# abra http://localhost:8000 e entre com o e-mail/senha acima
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
3. **Leads** → toque num lead para ver o score explicado, a memória (preferências e objeções), os imóveis recomendados e a conversa. Dá para simular uma mensagem recebida.
4. **Comando** → peça em português, por exemplo: "Quais clientes estão mais próximos de comprar?" ou "Encontre compradores compatíveis com NIT-001".
5. **Mais → Configurações** → modo operacional (1–4), interrupção emergencial, usuários, senha e remoção dos dados de demonstração.

Principais endpoints (documentação interativa em `/docs`): `POST /api/webhooks/lead`, `POST /api/webhooks/listing`, `GET|POST /api/webhooks/whatsapp`, `POST /api/agent/cycle`, `GET /api/actions`, `POST /api/actions/{id}/decision`, `POST /api/command`, `GET /api/dashboard`.

## Documentação

- [ARCHITECTURE.md](ARCHITECTURE.md): arquitetura, modelo de dados, decisões e custos
- [AGENTS.md](AGENTS.md): os 9 agentes, responsabilidades e limites
- [SECURITY.md](SECURITY.md): LGPD, permissões, CRECI, prompt injection
- [DEPLOY.md](DEPLOY.md): como publicar (gratuito ou Fly.io São Paulo)
- [ROADMAP.md](ROADMAP.md): fases e pendências (credenciais externas)
- [TEST_REPORT.md](TEST_REPORT.md): o que foi testado e como
- [DEVLOG.md](DEVLOG.md): registro de desenvolvimento

O agente é uma ferramenta de apoio à corretora responsável; não atua como profissional habilitado independente.
