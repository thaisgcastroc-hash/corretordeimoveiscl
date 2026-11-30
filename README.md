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
| App web **mobile-first** e instalável (PWA): KPIs, funil, aprovação, edição e rejeição de ações, leads, imóveis, visitas, mercado, assistente em linguagem natural, execuções e auditoria | ✅ |
| Login, perfis (admin, corretora, assistente), gestão de usuários, troca de senha, proteção contra força bruta | ✅ |
| Implantação em nuvem (Render Blueprint + PostgreSQL gerenciado) | 🟡 configuração pronta e arranque de produção simulado; publicação depende da sua conta |
| Proteção contra prompt injection em mensagens, anúncios e saída do LLM | ✅ |
| WhatsApp Cloud API (Meta), Kommo, Google Calendar | 🟡 interface + mock; ativação depende de credenciais |
| Busca semântica (pgvector), n8n, Next.js | ⏳ ROADMAP |

## Acesso pelo celular (app web, sem instalar nada no computador)

O sistema é hospedado na nuvem e usado pelo navegador do celular, tablet ou computador. A interface é **mobile-first** e pode ser **instalada na tela inicial** como um app (PWA):
- **Android/Chrome:** Mais → "📲 Instalar na tela inicial" (ou menu do Chrome → "Instalar app").
- **iPhone/Safari:** botão Compartilhar → "Adicionar à Tela de Início".

O acesso exige **login** (e-mail e senha). Há três perfis: administrador, corretora e assistente.

### Publicar na nuvem (Render)
1. Coloque o código no GitHub.
2. No [Render](https://render.com): **New → Blueprint** e selecione o repositório. O `render.yaml` cria o app e o PostgreSQL.
3. Preencha os campos que o Render pedir: `ADMIN_EMAIL`, `ADMIN_PASSWORD` (10+ caracteres), `BROKERAGE_NAME` e, opcionalmente, as chaves da Claude API e do WhatsApp. `SECRET_KEY` e `WEBHOOK_SECRET` são gerados automaticamente.
4. Abra o endereço `https://….onrender.com` no celular, entre e troque a senha em Configurações.
5. A primeira publicação vem com dados **fictícios** para demonstração. Antes de usar com clientes reais: Configurações → "Apagar dados fictícios".

Observações: o Render não tem região no Brasil (o blueprint usa a Virgínia, EUA; ver SECURITY.md). Não use o plano gratuito para o app, porque ele hiberna e para o ciclo automático do agente. Confira os preços vigentes no site do Render. O Dockerfile é portátil e também roda em Railway, Fly.io (que tem região em São Paulo) ou numa VPS.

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
- [ROADMAP.md](ROADMAP.md): fases e pendências (credenciais externas)
- [TEST_REPORT.md](TEST_REPORT.md): o que foi testado e como
- [DEVLOG.md](DEVLOG.md): registro de desenvolvimento

O agente é uma ferramenta de apoio à corretora responsável; não atua como profissional habilitado independente.
