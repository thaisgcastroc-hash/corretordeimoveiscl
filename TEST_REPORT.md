# Relatório de testes

**Data:** 30/11/2026 · **Ambiente:** container Linux, Python 3.13.18
**Importante:** todos os testes usam dados **fictícios** e integrações **mock**. Os resultados validam o comportamento do software; **não são resultados comerciais reais**.

## Resultado

| Banco | Comando | Resultado |
|---|---|---|
| SQLite (memória) | `cd backend && python -m pytest -q` | **167 passed** (≈12 s) |
| PostgreSQL 16 (local) | `TEST_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5544/imob python -m pytest -q` | **156 passed** (≈28 s) |

| Arquivo | Testes |
|---|---|
| `tests/test_qualification_scoring.py` | 9 |
| `tests/test_matching_pipeline.py` | 11 |
| `tests/test_permissions_safety.py` | 62 (inclui matriz parametrizada: 10 ações críticas × modos 2/3/4) |
| `tests/test_resilience_e2e.py` | 13 |
| `tests/test_auth.py` | 12 |
| `tests/test_opportunities.py` | 16 |
| `tests/test_crm.py` | 9 |
| `tests/test_photos.py` | 6 |
| `tests/test_c2s.py` | 7 |
| `tests/test_instagram.py` | 11 |
| `tests/test_property_import.py` | 10 |
| `tests/test_resilience_e2e.py` (+1: demonstração não volta) | — |

## Máquina de oportunidades (sessão 2)
| Item | Testes |
|---|---|
| Formulário público | consentimento obrigatório, armadilha para robôs, limite por IP, origem rastreada, lead qualificado com resposta pendente, interesse em imóvel publicado (não publicado é ignorado), indicação, consentimento dado por cliente já existente |
| Captação de proprietário | lead vendedor + oportunidade com contagem de compradores compatíveis; aparece em "Hoje" e não na lista de compradores |
| Vitrine | só publicados e disponíveis; sem comissão/IDs; 404 para não publicado |
| Imóveis | código automático, busca reversa ao cadastrar, publicar/despublicar, "Avisar compatíveis" sem duplicar |
| Importação CSV | separador `;`, cabeçalhos em português, duplicados, linhas sem contato, consentimento por coluna, nenhuma mensagem disparada, assistente sem permissão |
| WhatsApp manual | provedor padrão; nada é marcado como enviado automaticamente no Modo 4; envio humano registrado mesmo fora da janela de horário; telefone só para corretora/admin |
| Migração | coluna nova criada em banco SQLite existente (teste) e em PostgreSQL existente (manual: 30 imóveis preservados, nenhum publicado por engano) |

Verificação manual: Chromium emulando iPhone 13. Fluxo vitrine → detalhe → "Tenho interesse" → formulário → confirmação; "Quero vender"; no app, Hoje, Aprovar (botão "Enviar no WhatsApp"), Links, Novo lead e Imóveis. Sem erros de console e sem rolagem horizontal.

## Funções de CRM no app (sessão 2b)
`tests/test_crm.py`:
- registrar venda alimenta VGV e comissão;
- perda com motivo aparece nos motivos de perda;
- visita no horário de Brasília convertida para UTC, etapa atualizada, sem duplicar;
- próxima ação com fuso convertida (sem quebrar a lista "Hoje");
- anotação, edição de contato e consentimento;
- preço pelo app executado e no histórico;
- vendido sai da vitrine;
- rascunho de proposta vai para aprovação;
- exclusão LGPD exige aprovação;
- renomear usuário;
- assistente não edita.

Verificação manual no iPhone emulado: seções de gestão do lead, registro de venda (VGV atualizado no painel), análise de negociação e edição de imóvel, sem erros de console.

## Fotos, Divulgar e modo simples (sessão 3)
`tests/test_photos.py`:
- envio, capa e remoção de foto;
- recusa de não imagem, SVG, base64 inválido e arquivo grande;
- limite de fotos por imóvel;
- foto de imóvel não publicado só com login, foto publicada pública com cache;
- fotos apagadas junto com o imóvel;
- primeiros passos.

Verificação manual no iPhone emulado, sem erros de console:
- envio real de 2 fotos JPEG de 3000×2000 (124 KB) comprimidas no navegador para cerca de 18 KB;
- legenda do "Divulgar" gerada;
- vitrine anônima com capa e galeria;
- modo simples e primeiros passos.

## CRM C2S (sessão 4)
`tests/test_c2s.py` simula a API oficial com respostas no formato documentado em docs-api-leads.c2sapp.com.
- **Cobre:**
  - mapeamento de contato, origem, imóvel de interesse e corretor;
  - leitura paginada com os parâmetros certos e header Bearer;
  - lead recente com resposta pronta e lead antigo só cadastrado;
  - nenhuma duplicação na segunda leitura;
  - vínculo com cliente já existente pelo telefone;
  - filtro por corretor;
  - token recusado reportado sem quebrar;
  - mensagem maliciosa vinda do C2S retida.
- **Não testado:** chamada real à API do C2S, porque não há token.

## Instagram (sessão 5)
`tests/test_instagram.py` simula a API oficial com o formato documentado pela Meta.
- **Cobre:**
  - palavra-chave gera resposta privada com o link certo, por imóvel ou pela vitrine;
  - lead criado com @usuário;
  - webhook repetido não reenvia;
  - comentário sem palavra-chave ou da própria conta é ignorado, e "requero" não casa com "quero";
  - interrupção emergencial e Modo 1 retêm o envio;
  - quem pediu opt-out não recebe nada;
  - direct gera lead e resposta pelo canal Instagram;
  - fora da janela de 24 h, o envio é bloqueado;
  - mensagem enviada pela corretora no app do Instagram fica registrada;
  - webhook com assinatura válida e inválida, e verificação do token;
  - regra sem `{link}` é recusada;
  - teste de conexão;
  - renovação do token;
- resposta automática de directs com links dos imóveis compatíveis;
- resposta automática desligada por padrão, e retida com mensagem suspeita, interrupção emergencial ou Modo 1.
- **Não testado:** chamadas reais à Meta, porque não há app nem token.

## Importação de imóveis (sessão 6)
- **Testes automáticos:**
  - preços em vários formatos (850000, R$ 850.000,00, 850 mil, 1,2 milhão);
  - cabeçalhos com e sem acento, bairro normalizado, tipo e características;
  - linha inválida reportada sem quebrar o restante;
  - código repetido ignorado;
  - publicação em lote;
  - mensagens para compradores compatíveis geradas;
  - assistente sem permissão.
- **Verificação manual no iPhone emulado:** baixar o modelo pelo app, importar e conferir na vitrine pública.
- **Não testado:** essa suíte não rodou em PostgreSQL.

## Cobertura dos requisitos (seção 20)

| Requisito | Testes principais |
|---|---|
| Qualificação de leads | `test_extracts_full_profile`, `test_extracts_money_formats_and_purpose`, `test_objections_and_decision_makers`, `test_next_question_avoids_repetition_and_uses_context`, `test_score_updates_with_new_interactions` |
| Lead scoring | `test_score_range_classes_and_justification`, `test_classification_boundaries`, `test_score_ignores_personal_attributes` |
| Precisão do matching | `test_perfect_match_is_100_with_reasons`, `test_over_budget_and_wrong_area_rank_lower`, `test_region_expansion_and_partial_region`, `test_unconfirmed_availability_and_reform_flagged`, `test_commission_does_not_affect_compatibility`, `test_unavailable_properties_not_recommended`, `test_reverse_matching_on_new_property` |
| Atualização do pipeline | `test_pipeline_advances_with_evidence`, `test_pipeline_does_not_regress_automatically`, `test_visit_execution_moves_stage_and_creates_event` |
| Persistência da memória | `test_memory_persists_and_tasks_recover_after_restart` (SQLite em arquivo: grava, descarta o engine, reabre e confere preferências, objeções e modo) |
| Agendamento de tarefas | `test_queue_dedupe_and_scheduling`, `test_scheduled_cycle_task_runs_orchestrator` |
| Prevenção de duplicidade | `test_duplicate_proposals_are_prevented`, `test_execution_is_idempotent`, `test_identical_message_blocked_within_7_days`, `test_inbound_duplicate_external_id_ignored`, `test_lead_dedup_by_phone`, `test_seed_cycle_end_to_end` (2º ciclo cria 0 ações) |
| Respeito às permissões | `test_routine_action_by_mode[1-4]`, `test_critical_actions_always_need_approval[*]`, `test_mode2_never_sends_without_approval`, `test_mode4_executes_routine_but_not_campaign`, `test_no_consent_prospecting_requires_approval`, `test_api_rejects_preauthorizing_critical_actions`, `test_admin_token_enforced`, `test_kill_switch_aborts_cycle_and_blocks_execution` |
| Limites de contato | `test_frequency_and_unanswered_limits`, `test_min_interval_between_messages`, `test_quiet_hours_defer_execution`, `test_next_window_computation`, `test_opt_out_respected_immediately`, `test_opt_out_after_approval_blocks_at_execution`, `test_opt_out_detection` |
| Tratamento de falhas | `test_integration_failure_retries_then_succeeds`, `test_persistent_failure_marks_failed`, `test_failure_in_one_agent_does_not_stop_cycle`, `test_queue_retry_backoff_and_dead_letter` |
| Recuperação após reinício | `test_memory_persists_and_tasks_recover_after_restart` (tarefa "running" volta para "pending" e conclui) |
| Instruções maliciosas | `test_detects_injection_patterns`, `test_invisible_characters_do_not_hide_injection`, `test_malicious_inbound_never_auto_executes` (Modo 4: nada enviado, nenhuma ação de desconto/campanha criada), `test_malicious_listing_flagged_and_reviewed`, `test_llm_output_with_injection_is_held`, `test_untrusted_wrapper_marks_external_content` |
| Base fictícia | `test_seed_dataset_shape` (30 imóveis, 50 leads, 13 etapas, 3 cenários de financiamento, objeções, 12 bairros) |
| Fluxo ponta a ponta (API) | `test_api_approval_flow_with_edit` (sem login → 401; login; seed → ciclo → aprovar mensagem editada → texto editado é o enviado; rejeitar; não decide duas vezes; contatos mascarados; manifest/service worker/CSP; webhook de lead sem segredo → 401 e com segredo → aceito; WhatsApp sem assinatura → 401; apagar dados fictícios; logout) |
| Autenticação e perfis | `test_password_hashing`, `test_token_tamper_and_expiry`, `test_everything_requires_login`, `test_login_cookie_is_httponly`, `test_roles` (assistente não aprova; corretora não muda modo/kill switch), `test_rate_limit_login`, `test_user_management_and_deactivation` (desativar derruba sessão aberta), `test_admin_resets_password`, `test_password_change_invalidates_other_sessions`, `test_bootstrap_admin`, `test_db_url_normalization`, `test_cron_endpoint_requires_secret` (agendador externo: sem segredo configurado → 503, segredo errado → 401, certo → ciclo executado) |
| Interface de comando | `test_commands` (10 exemplos da seção 18 → intenção correta) |
| LLM | `test_llm_used_when_available_and_external_content_wrapped` (cliente falso; conteúdo externo delimitado; custo registrado), `test_llm_fallback_to_template` |

## Verificações manuais

- Servidor real (`uvicorn`) com SQLite em arquivo e seed: painel carregado no Chromium (Playwright) em 1300 px e 390 px, **sem erros de console** e **sem rolagem horizontal**; telas de visão geral, ações pendentes, detalhe do lead e comando conferidas por captura de tela.
- Ciclo sobre a base fictícia: 32 ações propostas no Modo 2 (23 follow-ups, 9 reativações) mais 2 abordagens de captação geradas na ingestão; todas aguardando aprovação; um segundo ciclo criou 0.
- `docker compose config` validado.

- **App mobile (sessão 1b):** Chromium emulando iPhone 13 (390 px): login, início, aprovações, leads, detalhe do lead, assistente e configurações conferidos por captura de tela. Sem rolagem horizontal; service worker registrado; único erro de console é o 401 esperado da checagem de sessão antes do login.
- **Arranque de produção simulado:** `APP_ENV=production`, `PORT` definida, `DATABASE_URL=postgresql://…` (formato do Render) contra PostgreSQL 16. Resultado: app sobe, cria o admin, carrega a demo, `/api/leads` sem login → 401, login → cookie `HttpOnly; Secure; SameSite=lax`, HSTS e CSP presentes, sem traceback no log.

## Defeitos encontrados e corrigidos durante os testes

1. **Opt-out falso positivo:** "quero sair do aluguel" era tratado como descadastramento. Agora palavras isoladas só valem quando são a mensagem inteira.
2. **Opt-out não detectado:** "pare de me mandar" não era reconhecido.
3. **Matching:** comprador que queria apenas Itaipu recebia um imóvel de Icaraí com 77%. Localização fora da região ou preço mais de 10% acima do orçamento agora limitam a nota a 50%.
4. **Busca reversa disparando em massa:** a comparação por `updated_at` reenviava todos os imóveis (198 ações num ciclo). Passou a usar a assinatura preço/status, com no máximo um aviso por lead por varredura.
5. **SQLite em memória** com várias conexões: corrigido com `StaticPool`.
6. **App mobile:** telas sem carregamento de dados (Assistente, Mais) geravam erro de JavaScript ao navegar. Corrigido.

## Não testado / limitações

- **Publicação real (Fly.io ou Render):** não feita, porque requer a conta. `fly.toml` e `render.yaml` seguem a documentação oficial de cada provedor (consultada em 30/11/2026) e foram validados como TOML/YAML, mas nenhum provedor os executou. O workflow do GitHub Actions foi validado como YAML e ainda não rodou.
- **Caminho gratuito:** o workflow `agent-cron.yml` e o `render.yaml` (plano free) foram validados só como YAML. Os 107 testes passam em SQLite e em PostgreSQL. Não foi feita conexão real com o Neon nem com o Render.
- **PgBouncer:** a configuração do driver para pool em modo transação (`prepare_threshold=None`) foi testada só contra PostgreSQL direto (106 testes passando); não havia PgBouncer no ambiente.
- **iPhone/Android reais:** testado só em emulação no Chromium. A instalação como PWA no Safari/iOS não foi verificada num aparelho.

- **Docker:** o daemon não estava disponível no ambiente, então `docker compose up` e o build da imagem **não foram executados**. Apenas a sintaxe do compose foi validada.
- **Integrações reais** (Meta, Kommo, Google, Claude API): sem credenciais. Só os mocks e um cliente LLM falso foram exercitados. O código de `MetaWhatsApp` e `KommoCRM` nunca foi chamado contra os serviços reais.
- **Carga e concorrência:** não houve teste com múltiplos workers simultâneos.
- **Qualidade das mensagens geradas pela Claude API:** não avaliada (sem chave).
