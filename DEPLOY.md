# Implantação — Fly.io, região São Paulo (`gru`)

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

## Alternativa: Render
`render.yaml` continua no repositório (New → Blueprint). Observação: o Render não tem região no Brasil (usa os EUA).
