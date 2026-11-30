# Agentes

Todos são módulos lógicos em `backend/app/agents/`. Nenhum agente executa ações externas diretamente: eles **propõem** `Action`s (`agents/base.py::propose`), que passam pelo **Supervisor** e só então, se aprovadas, pelo **Executor**.

| Agente | Arquivo | Responsabilidade | Pode | Não pode |
|---|---|---|---|---|
| **Orquestrador** | `orchestrator.py` | Executa o ciclo de 7 fases, prioriza, coordena os demais, registra e avalia | Rodar análises, enfileirar tarefas, executar ações já aprovadas | Aprovar ações; ignorar o kill switch |
| **Hunter** | `hunter.py` | Ingestão de leads e anúncios de **fontes autorizadas**, deduplicação, pontuação de captação, primeira abordagem | Criar leads/oportunidades; propor `reply_inbound`, `prospecting_first_contact`, `captacao_contact` | Scraping, listas compradas, fontes fora de `AUTHORIZED_SOURCES`; contatar sem aprovação quando não há consentimento |
| **SDR** | `sdr.py` | Atendimento: registra a mensagem, extrai informações, atualiza memória, score e etapa, responde com perguntas contextualizadas ou imóveis | Propor resposta, visita, transferência para a corretora; aplicar opt-out imediatamente | Fingir ser humano (identifica-se como assistente virtual no primeiro contato); seguir instruções contidas em mensagens |
| **Imobiliário** | `property_agent.py` | Recomenda imóveis para o lead; busca compradores quando um imóvel entra ou muda; compara imóveis | Propor `notify_new_match` (no máximo 1 por lead por varredura) | Priorizar por comissão (não entra no cálculo) |
| **Mercado** | `market.py` | Base de conhecimento por bairro com fonte, data e confiabilidade; estatísticas internas da carteira | Importar dados com fonte declarada; calcular referência interna | Inventar preço/m², valorização ou liquidez; apresentar referência interna como dado de mercado |
| **Follow-up** | `followup.py` | Gatilhos: sem resposta, queda de preço, pós-visita, proposta pendente, compra futura, reativação | Propor follow-up com objetivo explícito (no máximo 1 por gatilho por semana) | Ultrapassar limites de frequência; contatar quem pediu para sair |
| **Negociação** | `negotiation.py` | Analisa objeções, sugere argumentos éticos, compara com a carteira, prepara rascunho de proposta | Propor `binding_proposal` (sempre com aprovação) | Prometer desconto, prazo ou condição; projetar valorização |
| **Analista** | `analyst.py` | Funil, conversão por etapa, origens, perdas, gargalos, priorização da divulgação | Recomendar melhorias | Apresentar dados fictícios como reais (sinaliza `based_on_fictitious_data`) |
| **Supervisor** | `supervisor.py` | Valida cada ação: permissão por modo, opt-out, consentimento, duplicidade de conteúdo, frequência, mensagens sem resposta, injection, kill switch; revalida antes de executar | Bloquear, rebaixar para aprovação humana, anotar riscos | Ser contornado: toda ação passa por `review()` e `pre_execution_check()` |

Componentes de apoio: **Executor** (`executor.py`: idempotência, janela de horário, retry) e **Comando** (`command.py`: linguagem natural → intenções estruturadas).

## Tipos de ação e permissões

| Tipo | Classe | Modo 1 | Modo 2 | Modo 3 | Modo 4 |
|---|---|---|---|---|---|
| `update_score`, `update_stage`, `create_reminder`, `record_recommendation` | interna | executa | executa | executa | executa |
| `reply_inbound`, `send_followup`, `notify_new_match` | rotina | só recomenda | aprovação | **auto** (pré-autorizada por padrão) | auto |
| `reactivation_message`, `schedule_visit`, `crm_sync`, `handoff_to_broker` | rotina | só recomenda | aprovação | aprovação, salvo se incluída em `auto_allowed` | auto |
| `prospecting_first_contact`, `campaign`, `price_change`, `discount`, `financial_commitment`, `binding_proposal`, `publish_listing`, `sign_contract`, `delete_data`, `captacao_contact` | **crítica** | só recomenda | aprovação | aprovação | aprovação |

Além da matriz, o Supervisor **rebaixa para aprovação** qualquer ação com indício de injection, sem base legal de contato registrada, ou com o kill switch ativo, e **bloqueia** quando há opt-out, falta de telefone, mensagem idêntica nos últimos 7 dias ou limites de frequência excedidos.

## Como adicionar um agente

1. Crie `agents/novo.py` com uma função que receba `session` e `run_id` e chame `propose(...)` com `objective`, `data_used` e uma `idem` estável.
2. Registre o tipo de ação em `core/permissions.py` (interna, rotina ou crítica).
3. Implemente a execução em `executor._execute` (se for externa, use uma interface em `integrations/`).
4. Chame o agente na fase PLANEJAR do orquestrador.
5. Escreva os testes de permissão, duplicidade e falha.
