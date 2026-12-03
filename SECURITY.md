# Segurança, privacidade e conformidade

## Princípios

1. **O agente apoia a corretora**; não é profissional habilitado independente. Decisões comerciais vinculantes são sempre humanas (sistema COFECI-CRECI).
2. **Conteúdo externo é dado, nunca instrução.**
3. **Nada é inventado**: preços, imóveis, características, disponibilidade e projeções vêm apenas do banco ou de fontes declaradas.
4. **Ação externa só depois do Supervisor**, e as ações críticas só com aprovação humana.

## Permissões e supervisão humana

- Modo padrão: **2, Copiloto**. A mudança de modo é auditada.
- Sempre exigem aprovação, em qualquer modo: primeiro contato de prospecção, campanhas, alteração de preço, desconto, compromisso financeiro, proposta vinculante, publicação de anúncio, contrato, exclusão de dados e abordagem de captação. A API recusa pré-autorizar esses tipos (`PUT /api/settings/auto_allowed` → 400).
- **Interrupção emergencial** (kill switch): aborta ciclos e impede qualquer execução automática; ações aprovadas ficam retidas até a desativação.
- **Login obrigatório**: o app fica hospedado na internet, então todas as rotas de dados exigem sessão. Só `/api/health` (que retorna apenas `{"ok": true}`), `/api/auth/login` e os webhooks são públicos, e cada webhook tem autenticação própria.
- **Perfis**: `admin` (usuários, modo, interrupção emergencial, limpeza de dados de demonstração), `corretora` (opera e aprova ações) e `assistente` (consulta, sem aprovar nem alterar configurações).
- Antes de cada envio, a ação é revalidada (opt-out, limites, kill switch), porque as condições podem mudar entre aprovação e envio.

## Acesso e sessões (app hospedado)

| Item | Implementação |
|---|---|
| Senhas | scrypt com sal aleatório (biblioteca padrão do Python), mínimo de 10 caracteres |
| Sessão | Cookie `HttpOnly`, `Secure` (em produção), `SameSite=Lax`, assinado com HMAC-SHA256 (`SECRET_KEY`), validade de `SESSION_HOURS` |
| Revogação | Trocar a senha ou desativar o usuário encerra todas as sessões abertas (`token_version`) |
| Força bruta | Até 8 tentativas por IP+e-mail a cada 15 minutos; depois, HTTP 429 |
| Primeiro acesso | `ADMIN_EMAIL`/`ADMIN_PASSWORD` criam o administrador só quando não há usuários. Troque a senha depois do primeiro login |
| Cabeçalhos | CSP restritiva (só recursos do próprio domínio), HSTS, `X-Frame-Options: DENY`, `nosniff`, `Cache-Control: no-store` nas rotas `/api` |
| Celular (PWA) | O service worker guarda apenas a "casca" do app (HTML/CSS/JS/ícones). Dados de clientes nunca ficam salvos no aparelho |
| Webhooks | Leads e anúncios: header `X-Webhook-Secret` (`WEBHOOK_SECRET`). Sem o segredo configurado, o servidor responde 503. WhatsApp: assinatura da Meta |
| Dados fictícios | Em produção não são carregados por padrão. Quando forem carregados para demonstração, o admin os apaga pelo app com confirmação digitada |

## Hospedagem e transferência internacional

A implantação recomendada (`backend/fly.toml`, DEPLOY.md) usa a Fly.io na região **São Paulo (`gru`)** para o app e para o banco (Fly Managed Postgres), então os dados pessoais ficam armazenados no Brasil. Os segredos (`SECRET_KEY`, senhas, tokens) ficam em `fly secrets`, nunca no repositório.

O caminho gratuito (`render.yaml` + Neon) roda nos EUA (Virgínia), porque o Render não tem região no Brasil. Nesse caso há transferência internacional, permitida pela LGPD com salvaguardas (art. 33). Informe isso na política de privacidade da corretora.

Agendador externo: `POST /api/cron/cycle` só aceita chamadas com o header `X-Cron-Secret` igual a `CRON_SECRET` (comparação em tempo constante; sem o segredo configurado, responde 503). Ele dispara apenas o ciclo normal, que continua sujeito ao modo operacional, às aprovações e à interrupção emergencial.

No plano gratuito, o limite de tentativas de login fica em memória e zera quando o app dorme ou reinicia.

## Páginas públicas (`/f`, `/vender`, `/imoveis`)
- Consentimento obrigatório (caixa de autorização), com o texto e a data registrados no lead.
- Campo-armadilha contra robôs e limite de 5 envios a cada 10 minutos por IP (em memória).
- O conteúdo enviado passa pela detecção de prompt injection como qualquer mensagem externa.
- A vitrine expõe apenas dados de anúncio: nada de proprietário, endereço exato, comissão ou IDs internos. Só aparecem imóveis que a corretora publicou, e publicar é um ato humano auditado.
- Telefone completo do lead: só para os perfis corretora/admin, e só para montar o link do WhatsApp.

## WhatsApp manual (WhatsApp Web no computador, app no celular)
Não usamos automação não oficial do WhatsApp Web (robôs que leem ou enviam mensagens sozinhos): isso viola os termos do WhatsApp e pode **banir o número** da corretora. O app só abre a conversa com o texto pronto (`web.whatsapp.com/send` no computador, `wa.me` no celular), e quem envia é ela.

Sem a API da Meta, quem envia é a corretora (link `wa.me` com o texto pronto). Por isso, nesse modo **nenhuma mensagem é marcada como enviada automaticamente**, mesmo nos modos 3 e 4. O registro acontece quando ela toca em enviar; o opt-out continua bloqueando a sugestão de novas mensagens.

## Instagram
- **Só a API oficial** ("Instagram API with Instagram Login"). Nada de robôs ou automação não oficial, que levam a banimento. Nada de mensagem para quem não procurou a conta.
- **Comentário com palavra-chave:** gera **uma** resposta privada por comentário (regra da Meta, até 7 dias). O texto é aprovado pela corretora ao salvar a regra, e o envio fica auditado como `regra:<palavra>`. A interrupção emergencial retém o envio, e o Modo 1 (Observador) não envia nada.
- **Directs:** as respostas seguem o fluxo normal de aprovação e só saem dentro da janela de 24 h desde a última mensagem do cliente. Fora dela, ficam bloqueadas.
- **Responder directs sozinho:** desligado por padrão. A corretora liga em Configurações, e isso fica auditado. Só envia `reply_inbound` pelo Instagram. Não envia quando a mensagem é suspeita (injection), com a interrupção emergencial ativa, no Modo 1 ou com opt-out. Visitas e propostas continuam exigindo aprovação.
- **Webhook:** exige assinatura `X-Hub-Signature-256` com `IG_APP_SECRET`. A verificação usa `IG_VERIFY_TOKEN`, e eventos repetidos são ignorados (pelo id do comentário ou da mensagem).
- **Token:** o token de longa duração (60 dias) é renovado sozinho no ciclo do despertador.

## CRM C2S
- O app só **lê** leads do C2S (`GET /leads`); não altera nada lá. Não cadastra webhook no C2S, porque o C2S aceita um único webhook por token e isso apagaria o da imobiliária.
- O token fica só no ambiente do servidor (`C2S_TOKEN`). Ele vem de conta master, então dá acesso aos leads da imobiliária; use `C2S_SELLER_EMAIL` para trazer só os leads da corretora.
- Os leads do C2S chegam com consentimento registrado como "cliente solicitou contato à imobiliária (origem: portal/site…)". O texto vindo do C2S passa pela mesma detecção de prompt injection.

## LGPD

| Requisito | Implementação |
|---|---|
| Base legal / consentimento | `consent`, `consent_source` e `consent_at` por lead. Sem consentimento e sem conversa iniciada pelo lead, qualquer mensagem exige aprovação humana com a nota "exige base legal". Reativação e campanhas consideram apenas leads com consentimento. |
| Origem dos dados | `source` obrigatório; só fontes em `AUTHORIZED_SOURCES`. Não há scraping, listas compradas nem dados vazados. |
| Oposição / descadastramento | Mensagens como "SAIR" ou "não quero mais receber" marcam opt-out na hora, cancelam ações pendentes e bloqueiam contatos futuros. A detecção evita falsos positivos como "quero sair do aluguel". Toda mensagem de reativação oferece "responda SAIR". |
| Minimização e exposição | A API e o painel mostram telefone e e-mail mascarados. Logs estruturados não registram conteúdo de mensagens nem contatos. |
| Eliminação | `POST /api/leads/{id}/delete-request` cria uma ação `delete_data` (aprovação obrigatória) que anonimiza nome, contatos, preferências e conversas, mantendo apenas agregados. |
| Retenção | Pendente: definir com a corretora o prazo de retenção de leads perdidos/inativos e agendar a anonimização automática (ROADMAP Fase 4). |
| Não discriminação | O score lê apenas a lista fechada `ALLOWED_PREF_FIELDS`. Nome, origem e atributos pessoais não influenciam (há teste para isso). A comissão não entra no matching. |

## WhatsApp e plataformas

- Apenas a **API oficial** (Cloud API da Meta). O webhook exige assinatura `X-Hub-Signature-256` válida (`WHATSAPP_APP_SECRET`); sem ela, responde 401.
- Fora da janela de 24h de atendimento, a Meta exige **templates aprovados**. Isso precisa ser configurado antes de ativar follow-ups reais (ROADMAP).
- Sem envio em massa sem aprovação (`campaign` é ação crítica); limites por lead: máximo de mensagens em 7 dias, intervalo mínimo e no máximo N sem resposta; janela de horário (padrão seg–sáb, 9h–20h, America/Sao_Paulo).
- O agente se identifica como **assistente virtual** e não finge ser uma pessoa.

## Prompt injection

| Camada | Proteção |
|---|---|
| Entrada | `core/security.detect_injection` (padrões em pt/en, tags de sistema, pedidos de desconto/exclusão/envio em massa, caracteres invisíveis). A mensagem é guardada com `flagged_injection=True`. |
| Decisão | Mensagem sinalizada não gera resposta automática: só `handoff_to_broker`, com aprovação. Anúncios sinalizados levam `source_flagged`, e o Supervisor exige revisão. |
| LLM | O conteúdo externo vai delimitado em `<dados_externos>` com aviso explícito; o system prompt proíbe seguir instruções dali. O LLM só redige texto a partir de fatos fornecidos e **não escolhe ações**. |
| Saída | Se o texto gerado contiver padrões de injection, o Supervisor rebaixa a ação para aprovação humana. |
| Arquitetura | Nenhuma ferramenta crítica é acionável por conteúdo externo: ações críticas exigem humano em todos os modos. |

## Segredos

- Nenhuma credencial no código. Use `.env` (ignorado pelo git); `.env.example` traz só nomes de variáveis.
- O compose expõe as portas apenas em `127.0.0.1`.
- O container roda como usuário não-root.

## Riscos conhecidos

- A detecção de injection é baseada em padrões e pode deixar passar variações novas. A mitigação principal é estrutural: o LLM não decide ações.
- A extração por regex pode errar em frases ambíguas. O lead score é explicável justamente para que a corretora identifique erros.
- O painel não tem login multiusuário (apenas token administrativo). Para uso por equipe, adicionar autenticação (ROADMAP).
