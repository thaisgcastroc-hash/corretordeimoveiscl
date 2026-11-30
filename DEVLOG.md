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
