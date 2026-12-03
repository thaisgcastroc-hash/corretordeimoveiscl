# Registro de desenvolvimento

## 30/11/2026: sessão 1 (inspeção, planejamento e MVP)

**Inspeção do ambiente**
- Repositório vazio (apenas README). Nenhum projeto anterior para reaproveitar.
- Disponíveis: Python 3.13, Node 22, Chromium/Playwright, PostgreSQL 16 (binários), Docker CLI (sem daemon).
- Sem credenciais de Claude, Meta, Kommo ou Google, então todas as integrações começam em mock.

**Decisões** (detalhes em ARCHITECTURE.md, D1–D10)
- FastAPI + SQLAlchemy; SQLite/Postgres com o mesmo código.
- Agentes como módulos num único processo; fila em tabela.
- O LLM apenas redige; extração, score, matching e permissões são determinísticos e testáveis.
- Painel estático servido pelo backend (sem build). Next.js adiado.

**Construído**
- Modelo de dados (13 tabelas), permissões em 4 modos, Supervisor, Executor, fila.
- 9 agentes + interface de comando.
- Painel web completo.
- Base fictícia e 96 testes; validação em SQLite e PostgreSQL.

**Problemas encontrados → correções**: ver TEST_REPORT.md, "Defeitos encontrados".

**Próximos passos sugeridos**
1. A corretora revisar textos de templates, janelas e limites (ROADMAP, "Decisões").
2. Configurar `ANTHROPIC_API_KEY` e avaliar a qualidade das mensagens.
3. WhatsApp Cloud API: número verificado e templates aprovados.
4. Migrações com Alembic antes de ir para produção.

## 30/11/2026: sessão 1b (app web hospedado, mobile-first)

**Motivo:** o computador do cliente é fraco, então rodar localmente não é opção.
- Interface reescrita como **mobile-first**: navegação inferior, cartões em vez de tabelas, telas de detalhe em tela cheia, toques de 44 px ou mais. Instalável como **PWA** (manifest, ícones, service worker que não guarda dados de clientes).
- **Login obrigatório**: scrypt, cookie assinado HttpOnly/Secure, perfis, gestão de usuários, troca de senha com revogação de sessões, limite de tentativas.
- Webhooks protegidos por `WEBHOOK_SECRET`; cabeçalhos de segurança (CSP, HSTS…).
- `render.yaml` para publicar app + PostgreSQL a partir do GitHub; `DATABASE_URL` `postgres://` normalizada.
- Dados fictícios desligados por padrão em produção, mais um botão de admin para apagá-los.
- Testes: 105 (9 novos de autenticação). Arranque de produção simulado contra PostgreSQL.

## 30/11/2026: sessão 1c (Fly.io, São Paulo)
- `backend/fly.toml` com região `gru`, máquina única sempre ligada (ciclo do agente), health check `/api/health`.
- Banco: Fly Managed Postgres em `gru` (o Postgres não gerenciado da Fly foi descontinuado). Driver ajustado para PgBouncer.
- `DEPLOY.md` com passo a passo; `.github/workflows/fly.yml` com testes em todo push e deploy na `main` quando `FLY_API_TOKEN` existir.
- Render mantido como alternativa (sem região no Brasil).

## 30/11/2026: sessão 1d (caminho gratuito)
- Limites conferidos nas páginas oficiais: Render free (dorme após 15 min; Postgres gratuito expira em 30 dias), Neon free (1 GB, não pausa), Supabase free (pausa após 1 semana), GitHub Actions.
- Escolha: Render free + Neon free + GitHub Actions chamando `POST /api/cron/cycle` (protegido por `CRON_SECRET`) a cada 30 min, seg–sáb, 7h–20h30.
- `render.yaml` passou a ser a opção gratuita; Fly.io continua como opção paga com dados no Brasil.

## 01/12/2026: sessão 2 (máquina de oportunidades)
- Problema relatado: app no ar só com dados fictícios, sem como receber leads de fora e sem envio real.
- Entradas de oportunidade: `/f` (compradores, origem rastreada, indicação, interesse por imóvel), `/imoveis` (vitrine), `/vender` (captação de imóveis), importação CSV, cadastro no app.
- Saída: WhatsApp com um toque (modo manual, padrão), "Avisar compatíveis", lista "Hoje".
- Segurança: no modo manual nada é marcado como enviado sem a corretora; vitrine sem dados privados; limite por IP nos formulários.
- Migração aditiva automática para não quebrar o banco já em produção (testada em SQLite e PostgreSQL).
- 123 testes.

## 01/12/2026: sessão 2b (funções do MVP sem tela)
- Auditoria: funções da API sem botão no app (etapa/venda/perda, negociação, visita manual, edição de imóvel/preço, LGPD, dados de mercado).
- Tudo exposto no app; novos endpoints: PATCH de lead e imóvel, anotação, criação de visita, renomear usuário.
- Correção: datas com fuso vindas do celular normalizadas para UTC.
- 132 testes.

## 01/12/2026: sessão 3 (fotos, divulgar, modo simples)
- Fotos no próprio banco (tabela `property_photos`, coluna adiada para não pesar listagens), comprimidas no navegador; acesso público só para imóveis publicados.
- "📣 Divulgar": legendas para Instagram, status e cliente, com link rastreado; compartilhamento com foto no celular.
- Modo simples (padrão) e "Primeiros passos" no Início; "Leads" virou "Clientes".
- WhatsApp: no computador abre direto o WhatsApp Web (PR anterior).
- 138 testes (SQLite e PostgreSQL).

## 02/12/2026: sessão 4 (CRM C2S)
- Documentação oficial do C2S lida (docs-api-leads.c2sapp.com): GET /leads paginado com updated_gte; webhook único por token.
- Leitura periódica (não webhook) para não apagar a integração da imobiliária; roda no ciclo do despertador e por botão.
- Instagram/WhatsApp automáticos: só pelas APIs oficiais (comentário → direct, resposta a quem chama). Robôs não oficiais e mensagens frias recusados (banimento + LGPD).
- 145 testes.

## 03/12/2026: sessão 5 (Instagram oficial)
- Docs da Meta lidas: resposta privada a comentário (1 por comentário, até 7 dias) e directs (janela de 24 h); host graph.instagram.com.
- Regras de palavra-chave configuráveis no app (salvar = aprovar o texto); envio imediato auditado como `regra:<palavra>`.
- Directs entram pelo SDR com canal Instagram; executor envia pela API; guardrails de 24 h.
- Token de 60 dias renovado no ciclo; webhook com assinatura e dedupe.
- 154 testes.

- Sessão 5b: opção "Responder directs sozinho" (grátis, API oficial), desligada por padrão; 156 testes.

## 03/12/2026: sessão 6
- Dados de demonstração não voltam depois de apagados (seed protegido; SEED_ON_START=false).
- Importação de imóveis por planilha (CSV) com modelo para baixar; 167 testes.

## 03/12/2026: sessão 7
- Gerador de artes no aparelho (canvas): feed 4:5 e story 9:16, 2 modelos, 5 cores; briefing pronto para arte personalizada no Claude + download das fotos originais.
