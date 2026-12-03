# Roadmap

Legenda: ✅ concluído com teste · 🟡 parcial / interface pronta · ⏳ a fazer · 🔑 depende de credencial ou decisão da corretora

## Fase 1: Planejamento ✅
Arquitetura, requisitos, modelo de dados, integrações, custos e critérios de aceitação em [ARCHITECTURE.md](ARCHITECTURE.md).

## Fase 2: MVP ✅
- ✅ Cadastro de leads com deduplicação e origem; carteira de imóveis
- ✅ Pipeline de 13 etapas por evidência
- ✅ Lead scoring explicável
- ✅ Matching explicável e busca reversa
- ✅ Geração de mensagens (templates + Claude opcional)
- ✅ Painel de aprovação (aprovar, editar, rejeitar), dashboard e interface de comando
- ✅ Base fictícia (30 imóveis, 50 leads) e 96 testes automatizados

## Fase 3: Integrações 🟡🔑
| Integração | Situação | Pendência |
|---|---|---|
| Claude API | 🟡 cliente pronto (`integrations/llm.py`), controle de custo e fallback | 🔑 `ANTHROPIC_API_KEY`; validar a qualidade dos textos com a corretora |
| WhatsApp Cloud API (Meta) | 🟡 envio de texto, verificação e assinatura do webhook, recebimento → SDR | 🔑 conta WhatsApp Business verificada, `WHATSAPP_*`; ⏳ **templates aprovados** para mensagens fora da janela de 24h (follow-up/reativação); ⏳ status de entrega/leitura |
| Kommo CRM | 🟡 esqueleto `KommoCRM.upsert_lead` | 🔑 `KOMMO_*`; ⏳ mapear funil e campos personalizados; sincronização bidirecional |
| Google Calendar | 🟡 interface + mock | 🔑 conta de serviço e `GOOGLE_CALENDAR_ID`; ⏳ implementar criação, checagem de conflito e confirmação ao cliente |
| Meta / Google Lead Ads, formulários, landing pages | 🟡 `POST /api/webhooks/lead` pronto | ⏳ fluxos n8n que encaminhem os leads ao webhook com `consent` |
| Portais / construtoras / parceiros | 🟡 `POST /api/webhooks/listing` pronto | 🔑 contratos e APIs autorizadas com cada fonte (sem scraping) |
| Dados de mercado | 🟡 `POST /api/market/import` com fonte e confiabilidade obrigatórias | 🔑 escolher fontes (ex.: índices públicos, ITBI, laudos) e cadência de atualização |

## Fase 4: Autonomia 🟡
- ✅ Fila persistente, retry, dedupe, recuperação após reinício
- ✅ Ciclo agendado (`AGENT_LOOP_ENABLED=true`)
- ✅ Follow-up inteligente com limites e interrupção automática
- ✅ Memória estruturada persistente
- ⏳ Busca semântica (pgvector) sobre conversas, documentos de imóveis e convenções de condomínio. A imagem `pgvector/pgvector:pg16` já está no compose
- ⏳ Política de retenção automática (prazo a definir pela corretora 🔑)
- ⏳ Confirmação de visitas na véspera e no-show
- ✅ Login multiusuário com perfis (admin, corretora, assistente)
- ✅ App web mobile-first instalável (PWA)
- 🟡🔑 Implantação gratuita (Render free + Neon free + GitHub Actions como agendador): pronta; falta executar com as contas
- 🟡🔑 Implantação Fly.io São Paulo (`fly.toml`, DEPLOY.md, GitHub Actions): pronta; falta executar com a conta Fly
- ⏳ Notificações push no celular quando houver ação aguardando aprovação
- ⏳ Recuperação de senha por e-mail (hoje o administrador define uma senha provisória em Configurações → Usuários)

## Máquina de oportunidades ✅
- ✅ Formulário público com origem rastreada e consentimento; indicação; interesse por imóvel
- ✅ Vitrine pública de imóveis publicados; página "Quero vender" (captação)
- ✅ Importação de planilha; cadastro de lead e imóvel no app; "Avisar compatíveis"
- ✅ Lista "Hoje"; WhatsApp com um toque
- ⏳ Fotos dos imóveis na vitrine (exige armazenamento de arquivos; no plano gratuito, um serviço externo como Cloudinary ou Supabase Storage)
- ⏳ Notificação no celular quando chegar lead novo
- ⏳ Leitura automática das respostas do WhatsApp (exige a API oficial da Meta)

## Integrações de captação
- ✅ CRM C2S da imobiliária (leitura periódica dos leads; falta só o token)
- ✅ Instagram oficial: "comente QUERO" → direct automático e resposta a directs (falta a conta/app da Meta e a análise)
- ⏳ Instagram Lead Ads e resposta pública ao comentário
- ⏳ WhatsApp Cloud API oficial: resposta automática a quem chama (exige verificação da empresa; mensagens iniciadas pela empresa são cobradas)

## Fase 5: Otimização ⏳
- ⏳ Testes A/B de abordagens (template × variações) com métrica de resposta e de visita
- ⏳ Calibração dos pesos de score e matching com dados reais de conversão
- ⏳ Relatório mensal automático (PDF/e-mail)
- ⏳ Migração do painel para Next.js + Tailwind, se a equipe crescer (a API já é independente)
- ⏳ Migrações de banco versionadas (Alembic) antes da primeira atualização em produção

## Decisões que dependem da corretora 🔑
0. Conta Fly.io (quem paga) e plano do banco: Developer para começar, Basic para operação com suporte
1. Nome comercial, CRECI e texto de identificação do assistente
2. Quais tipos de ação pré-autorizar no Modo 3 (padrão: responder, follow-up, aviso de imóvel compatível)
3. Janela de horário e limites de frequência definitivos
4. Prazo de retenção de dados de leads inativos
5. Fontes de dados de mercado e parceiros de captação autorizados
6. Orçamento mensal para Claude API e WhatsApp
