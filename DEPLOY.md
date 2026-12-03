# Implantação

| | Opção 1: **Gratuita** | Opção 2: Paga, dados no Brasil |
|---|---|---|
| App | Render, plano free (EUA) | Fly.io, São Paulo |
| Banco | Neon, plano free | Fly Managed Postgres, São Paulo |
| Ciclo automático do agente | GitHub Actions acorda o app a cada 30 min, seg–sáb, 7h–20h30 | Roda dentro do app, 24h |
| Custo | R$ 0 (sem cartão no Render free e no Neon free) | Banco a partir de US$ 4/mês + máquina |
| Limitação principal | O app "dorme" após 15 min sem uso: **o primeiro acesso depois disso leva ~1 minuto** | — |

Limites conferidos nas páginas oficiais em 30/11/2026. Planos gratuitos mudam sem aviso; confira antes.

---

## Opção 1: Gratuita (Render + Neon + GitHub Actions)

### Limites dos planos gratuitos que importam aqui
- **Render free:** dorme após 15 min sem tráfego, acorda em ~1 min; 750 horas/mês por conta (suficiente para 1 app); arquivos locais são apagados ao dormir (o sistema não depende deles: tudo fica no banco); o Render pode reiniciar o serviço a qualquer momento. O Postgres gratuito do Render **expira em 30 dias**, por isso o banco fica no Neon.
- **Neon free:** 1 GB por projeto (sobra para milhares de leads), 100 CU-horas de processamento/mês, desliga sozinho após 5 min sem uso e religa em fração de segundo, **não pausa o projeto por inatividade** e não pede cartão.
- **GitHub Actions:** repositórios públicos não pagam; nos privados há um crédito mensal gratuito (≈2.000 minutos, pela minha conta a partir do valor informado pelo GitHub). O agendamento roda 26 dias × 28 vezes/dia ≈ 730 execuções/mês, de 1–2 min cada. Agendamentos podem atrasar em horários de pico do GitHub.

### Onde ficam os dados
Recomendado: banco Neon na região **AWS US East (N. Virginia)**, a mesma do app no Render. Assim as páginas ficam rápidas. Isso é transferência internacional de dados, permitida pela LGPD com salvaguardas (ver SECURITY.md). O Neon também tem **São Paulo (aws-sa-east-1)**, mas com o app nos EUA cada consulta cruzaria o continente e as telas ficariam mais lentas (não medido). Se precisar dos dados no Brasil, use a Opção 2.

### Passo a passo (cerca de 20 minutos, tudo pelo navegador, sem instalar nada)

**1. Banco no Neon**
1. Crie uma conta em [neon.com](https://neon.com) (plano Free).
2. Crie um projeto, escolha a região **AWS US East (N. Virginia)** e a versão mais recente do Postgres.
3. Em **Connect**, copie a *connection string* com **Connection pooling ligado**. Ela começa com `postgresql://` e termina com `?sslmode=require`.

**2. App no Render**
1. Crie uma conta em [render.com](https://render.com) e conecte o GitHub.
2. **New → Blueprint**, escolha este repositório. O arquivo `render.yaml` já está configurado para o plano **free**.
3. Preencha:
   - `DATABASE_URL`: a connection string do Neon
   - `ADMIN_EMAIL` e `ADMIN_PASSWORD` (10+ caracteres): o primeiro acesso de administrador
   - `BROKERAGE_NAME`: nome da corretora
   - `ANTHROPIC_API_KEY`: **deixe vazio** para custo zero (as mensagens usam modelos de texto prontos)
4. Aguarde o deploy e anote o endereço: `https://imob-niteroi-xxxx.onrender.com`.
5. No painel do serviço, em **Environment**, copie o valor gerado de `CRON_SECRET`.

**3. "Despertador" do agente no GitHub**
1. No repositório: **Settings → Secrets and variables → Actions → New repository secret**:
   - `APP_URL` = o endereço do passo 2.4 (sem barra no final)
   - `CRON_SECRET` = o valor do passo 2.5
2. O workflow `.github/workflows/agent-cron.yml` passa a rodar sozinho. **Ele só funciona a partir da branch `main`.** Para testar na hora: aba **Actions → "Agente - ciclo agendado" → Run workflow**.

**4. Primeiro uso**
1. Abra o endereço no celular (pode levar ~1 min na primeira vez) e entre com o e-mail e a senha de administrador.
2. **Mais → Configurações → Trocar senha.** Depois cadastre a equipe em **Usuários**.
3. Instale na tela inicial: Android (Mais → Instalar), iPhone (Compartilhar → Adicionar à Tela de Início).
4. **Antes de usar com clientes reais:** Configurações → **Apagar dados fictícios**. Depois, no Render, mude `SEED_ON_START` para `false`.

### Leads da imobiliária pelo C2S (opcional)
No Render → serviço → **Environment**, adicione:
- `C2S_TOKEN`: token da API do C2S, que a imobiliária gera numa conta master.
- `C2S_SELLER_EMAIL` (opcional): o e-mail da corretora no C2S, para importar só os leads dela.
- `C2S_INITIAL_DAYS` (opcional, padrão 7): quantos dias para trás buscar na primeira vez.

### Instagram (opcional)
Siga o passo a passo que aparece no app em Configurações → Instagram. No Render → **Environment**:
- `IG_ACCESS_TOKEN`, `IG_ACCOUNT_ID`, `IG_APP_SECRET`: vêm do app criado em developers.facebook.com.
- `IG_VERIFY_TOKEN`: o Render gera; use o mesmo valor ao configurar o webhook na Meta.
- `PUBLIC_URL`: o endereço do app, por exemplo `https://imob-niteroi.onrender.com`.
- URL do webhook na Meta: `PUBLIC_URL/api/webhooks/instagram`, assinando os campos **comments** e **messages**.

### Dicas para o plano gratuito
- O app acorda sozinho a cada 30 min no horário comercial, então durante o dia ele normalmente já está acordado ou acorda rápido. À noite e aos domingos, o primeiro acesso leva ~1 min.
- O WhatsApp (quando ativado) também acorda o app; a Meta reenvia mensagens se a primeira tentativa demorar.
- Para mudar o horário do despertador, edite a linha `cron:` em `.github/workflows/agent-cron.yml` (horário em UTC; Brasília = UTC−3).
- Quando o cliente crescer, migre para a Opção 2 sem mudar o código: é só apontar para outro provedor.

---

## Opção 2: Paga, Fly.io em São Paulo (`gru`)

Resultado: o app em `https://<nome-do-app>.fly.dev`, com HTTPS, rodando em São Paulo, mais um **PostgreSQL gerenciado (Fly Managed Postgres) também em São Paulo**. Os dados ficam no Brasil.

Quem faz a implantação é você (desenvolvedor), uma única vez. O cliente só usa o endereço no celular.

## O que você precisa
- Conta na [Fly.io](https://fly.io) com cartão cadastrado
- `flyctl` instalado na sua máquina:
  - macOS/Linux: `curl -L https://fly.io/install.sh | sh`
  - Windows (PowerShell): `iwr https://fly.io/install.ps1 -useb | iex`
- Este repositório clonado

## Custos (conferir na página de preços da Fly antes de contratar)
| Item | Plano sugerido | Observação |
|---|---|---|
| Banco (Managed Postgres) | **Developer** (`dev-256`), US$ 4/mês segundo a documentação da Fly em 30/11/2026 | 256 MB, sem PgBouncer e sem suporte. Bom para demonstração e início. Para operação com clientes reais, considere **Basic** (US$ 38/mês, com suporte e pool de conexões) |
| App | 1 máquina `shared-cpu-1x`, 512 MB, sempre ligada | Preço por hora na página de preços da Fly. Precisa ficar ligada para o ciclo automático do agente rodar |

## Passo a passo

Todos os comandos rodam **dentro da pasta `backend/`**.

**1. Login e criação do app.** Escolha um nome único, por exemplo `imob-niteroi-suaempresa`.
```bash
cd backend
fly auth login
fly apps create imob-niteroi-suaempresa
```
Depois edite `backend/fly.toml` e troque `app = "imob-niteroi"` pelo nome criado.

**2. Banco de dados em São Paulo**
```bash
fly mpg create --name imob-db --region gru --plan dev-256
```
Para operar com clientes reais, considere `--plan Basic`.

**3. Ligar o banco ao app.** Isso cria o segredo `DATABASE_URL` automaticamente.
```bash
fly mpg list
```
```bash
fly mpg attach <ID_DO_CLUSTER> -a imob-niteroi-suaempresa
```

**4. Segredos.** Nunca coloque esses valores no `fly.toml` nem no GitHub.
```bash
fly secrets set -a imob-niteroi-suaempresa \
  SECRET_KEY="$(python3 -c 'import secrets;print(secrets.token_hex(32))')" \
  WEBHOOK_SECRET="$(python3 -c 'import secrets;print(secrets.token_hex(24))')" \
  ADMIN_EMAIL="email-da-corretora@exemplo.com" \
  ADMIN_PASSWORD="uma-senha-provisoria-longa" \
  BROKERAGE_NAME="Nome da Corretora"
```
Opcionais, quando houver: `ANTHROPIC_API_KEY`, `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`, `KOMMO_BASE_URL`, `KOMMO_TOKEN`.

**5. Primeira implantação**
```bash
fly deploy
```

**6. Manter uma única máquina.** O agente roda o ciclo automático dentro do app; com uma máquina só, ele não roda em duplicidade.
```bash
fly scale count 1 -a imob-niteroi-suaempresa
```

**7. Testar**
- Abra `https://imob-niteroi-suaempresa.fly.dev` no celular e entre com `ADMIN_EMAIL` / `ADMIN_PASSWORD`.
- Vá em **Mais → Configurações → Trocar senha** e defina a senha definitiva.
- Cadastre os usuários da equipe (corretora/assistente) em **Usuários**.
- Instale na tela inicial: Android (Mais → Instalar), iPhone (Compartilhar → Adicionar à Tela de Início).

**8. Antes de usar com clientes reais**
- Em **Configurações → Dados de demonstração**, apague os dados fictícios.
- Em `fly.toml`, mude `SEED_ON_START = "false"` e rode `fly deploy`.

## Implantação automática pelo GitHub (opcional)
O workflow `.github/workflows/fly.yml` roda os testes a cada push e implanta automaticamente a cada push na `main`, se o token existir:
```bash
fly tokens create deploy -x 999999h
```
Copie a saída inteira (incluindo o prefixo `FlyV1 `) e salve em GitHub → Settings → Secrets and variables → Actions → **New repository secret** → nome `FLY_API_TOKEN`. Sem o token, o workflow só roda os testes.

## Operação
| Tarefa | Comando |
|---|---|
| Ver logs | `fly logs -a <app>` |
| Status | `fly status -a <app>` |
| Interromper o agente imediatamente | Pelo app: Configurações → **Interromper agora** (não precisa de terminal) |
| Alterar um segredo | `fly secrets set CHAVE=valor -a <app>` (reinicia o app) |

## Webhooks (quando forem ativados)
- Formulários, n8n e Lead Ads: `POST https://<app>.fly.dev/api/webhooks/lead` com o header `X-Webhook-Secret: <WEBHOOK_SECRET>`.
- WhatsApp (Meta): URL de callback `https://<app>.fly.dev/api/webhooks/whatsapp` e token de verificação = `WHATSAPP_VERIFY_TOKEN`.

