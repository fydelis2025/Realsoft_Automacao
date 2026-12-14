# 🍕 Realsoft Automação — Sistema SaaS de Gestão para Restaurantes, Bares e Varejo (PDV + NFC-e)

Sistema web completo em arquitetura **Multi-Tenant (SaaS)** desenvolvido em **Python (Flask)** e **PostgreSQL (Supabase)** para gestão de restaurantes, pizzarias, lanchonetes e estabelecimentos comerciais. Inclui Frente de Caixa (PDV) com leitor de código de barras, controle de mesas e cozinha em tempo real, cadastro fiscal preparado para **NFC-e (SEFAZ-BA)** e motor automático de licenciamento com checkout via **PayPal**.

🌐 **Aplicação em Produção:** [https://realsoft-automacao.fly.dev](https://realsoft-automacao.fly.dev)

---

## ✨ Funcionalidades Principais

* **🏢 Arquitetura Multi-Tenant (SaaS):** Isolamento completo de dados por empresa (`empresa_id`), permitindo que múltiplos estabelecimentos operem simultaneamente na mesma infraestrutura.
* **🔐 Motor de Licenciamento & Assinaturas:**
  * Cadastro público (`/cadastro`) com geração automática de **30 dias de licença**.
  * Alertas preventivos no painel **7 dias antes do vencimento**.
  * **Período de carência de 2 dias** após o vencimento sem interromper o atendimento em horário de pico.
  * Bloqueio automático após o prazo de carência com redirecionamento para renovação.
* **💳 Pagamento Automatizado (PayPal Checkout):** Integração com a API REST v2 do PayPal para pagamento via conta PayPal ou cartão de crédito, renovando automaticamente `+30 dias` na licença após validação no servidor.
* **🛒 Frente de Caixa (PDV) & Estoque Integrado:**
  * Busca instantânea por **nome** ou **leitor de código de barras (GTIN/EAN)**.
  * Filtro dinâmico por categorias e baixa automática no estoque a cada venda concluída.
* **👨‍🍳 Gestão de Salão & Cozinha em Tempo Real (SSE):**
  * Painel de mesas para garçons com lançamento de pedidos e impressão de comanda.
  * Tela de produção da cozinha/bar atualizada em tempo real via *Server-Sent Events* (`EventSource`).
* **📑 Cadastro Fiscal Padrão NFC-e (SEFAZ-BA):**
  * Estrutura de produtos preparada para emissão fiscal na Bahia: **SKU**, **GTIN/EAN**, **NCM**, **CEST**, **Origem**, **CFOP (`5102`, `5405`, `5101`)**, **CRT (Simples Nacional / Regime Normal)**, **CSOSN / CST ICMS (19% BA)** e **CST PIS/COFINS**.
  * Cadastro de clientes com **CPF/CNPJ** para identificação do consumidor na nota.
* **📊 Retaguarda & Financeiro:** Dashboard com KPIs em tempo real, gráficos (Chart.js), fluxo de contas a pagar/receber e controle de permissões (`admin`, `garcom`, `cozinha`).

---

## 🛠️ Tecnologias Utilizadas

* **Back-end:** Python 3, Flask, Gunicorn, Werkzeug Security
* **Banco de Dados:** PostgreSQL (Supabase) com fallback híbrido para SQLite
* **Front-end:** HTML5, CSS3, JavaScript (Vanilla), Chart.js, EventSource (SSE)
* **Pagamentos:** PayPal REST API v2 (OAuth2 + Checkout SDK)
* **Infraestrutura / Deploy:** Fly.io & GitHub

---

## 🚀 Como Executar Localmente

### 1. Clonar o repositório
```bash
git clone https://github.com/seu-usuario/seu-repositorio.git
cd seu-repositorio
```

### 2. Instalar as dependências
```bash
pip install -r requirements.txt
```

### 3. Configurar as variáveis de ambiente
Crie um arquivo `.env` na raiz do projeto (nunca envie este arquivo para o GitHub):
```env
SECRET_KEY=sua_chave_secreta_aleatoria_aqui
DATABASE_URL=postgresql://usuario:senha@host:6543/postgres
PAYPAL_CLIENT_ID=seu_client_id_paypal
PAYPAL_SECRET=seu_secret_paypal
PAYPAL_API_BASE=https://api-m.sandbox.paypal.com
```
*(Caso `DATABASE_URL` não seja informado, o sistema criará automaticamente um banco SQLite local em `./data/banco.db`).*

### 4. Iniciar o servidor
```bash
python3 app.py
```
Acesse no navegador: `http://127.0.0.1:5000`

---

## ☁️ Deploy em Produção (Fly.io + Supabase)

Configure as variáveis secretas diretamente no cofre do Fly.io antes de publicar:

```bash
fly secrets set \
  SECRET_KEY="sua_chave_secreta_forte" \
  DATABASE_URL="sua_uri_transaction_pooler_supabase" \
  PAYPAL_CLIENT_ID="seu_client_id_live" \
  PAYPAL_SECRET="seu_secret_live" \
  PAYPAL_API_BASE="https://api-m.paypal.com"

fly deploy
```

---

## 🔑 Acesso Inicial Padrão

Na primeira execução em um banco vazio, o sistema cria automaticamente a conta matriz:
* **Usuário:** `admin`
* **Senha:** `admin123`

> ⚠️ **Importante:** Altere a senha do administrador imediatamente após o primeiro login em ambiente de produção.

---

## 🗺️ Próximos Passos (Roadmap)

* [ ] Integração de emissão e transmissão XML de **NFC-e (Modelo 65)** via API fiscal (SEFAZ-BA).
* [ ] Impressão térmica direta (ESC/POS) de cupons não-fiscais e DANFE NFC-e.
* [ ] Relatório de fechamento de caixa cego por operador.
