from flask import Flask, render_template, request, jsonify, redirect, url_for, session, Response
import sqlite3
import time
import json
import os
import requests
import psycopg2
from psycopg2.extras import RealDictCursor
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, timedelta
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "roxo_glass_restaurante_9988_prod")

# ==============================================================================
# CONFIGURAÇÕES DE PAGAMENTO E BANCO (SUPABASE / PAYPAL)
# ==============================================================================
VALOR_MENSALIDADE = 79.90
PAYPAL_CLIENT_ID = os.environ.get("PAYPAL_CLIENT_ID", "")
PAYPAL_SECRET = os.environ.get("PAYPAL_SECRET", "")
PAYPAL_API_BASE = os.environ.get("PAYPAL_API_BASE", "https://api-m.sandbox.paypal.com")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

USAR_POSTGRES = bool(DATABASE_URL)

# Adaptador para manter compatibilidade total de chamadas entre PostgreSQL (Supabase) e SQLite
class ConexaoHibrida:
    def __init__(self):
        if USAR_POSTGRES:
            self.conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
            self.is_pg = True
        else:
            pasta_db = "/data" if os.path.exists("/data") else os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
            os.makedirs(pasta_db, exist_ok=True)
            self.conn = sqlite3.connect(os.path.join(pasta_db, "banco.db"))
            self.conn.row_factory = sqlite3.Row
            self.is_pg = False

    def _adaptar_sql(self, sql):
        if self.is_pg:
            # Escapa sinais de % literais (como LIKE 'Dinheiro%') para %% antes de trocar ? por %s
            return sql.replace("%", "%%").replace("?", "%s")
        return sql

    def execute(self, sql, params=()):
        cur = self.conn.cursor()
        cur.execute(self._adaptar_sql(sql), params)
        return cur

    def cursor(self):
        return CursorHibrido(self.conn.cursor(), self.is_pg)

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()

class CursorHibrido:
    def __init__(self, cur, is_pg):
        self.cur = cur
        self.is_pg = is_pg

    def execute(self, sql, params=()):
        if self.is_pg:
            sql = sql.replace("%", "%%").replace("?", "%s")
        self.cur.execute(sql, params)
        return self

    def fetchone(self):
        return self.cur.fetchone()

    def fetchall(self):
        return self.cur.fetchall()

def conectar_banco():
    return ConexaoHibrida()

def iniciar_banco():
    conn = conectar_banco()
    cur = conn.cursor()

    pk = "SERIAL PRIMARY KEY" if USAR_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"

    # 1. Empresas (Multi-Tenant + Licença)
    cur.execute(f"""
    CREATE TABLE IF NOT EXISTS empresas (
        id {pk},
        nome_empresa TEXT NOT NULL,
        email_contato TEXT UNIQUE NOT NULL,
        data_criacao TEXT NOT NULL,
        data_vencimento TEXT NOT NULL,
        status_licenca TEXT DEFAULT 'Ativa'
    )""")

    # 2. Usuários
    cur.execute(f"""
    CREATE TABLE IF NOT EXISTS usuarios (
        id {pk},
        empresa_id INTEGER NOT NULL REFERENCES empresas(id),
        nome_usuario TEXT UNIQUE NOT NULL,
        senha_hash TEXT NOT NULL,
        perfil TEXT NOT NULL
    )""")

    # 3. Categorias
    cur.execute(f"""
    CREATE TABLE IF NOT EXISTS categorias (
        id {pk},
        empresa_id INTEGER NOT NULL REFERENCES empresas(id),
        nome TEXT NOT NULL,
        UNIQUE(empresa_id, nome)
    )""")

    # 4. Produtos (Padrão Fiscal NFC-e Bahia + Controle de Estoque Integrado)
    cur.execute(f"""
    CREATE TABLE IF NOT EXISTS produtos (
        id {pk},
        empresa_id INTEGER NOT NULL REFERENCES empresas(id),
        sku TEXT,
        codigo_barras TEXT DEFAULT 'SEM GTIN',
        nome TEXT NOT NULL,
        categoria TEXT DEFAULT 'GERAL',
        unidade TEXT DEFAULT 'UN',
        preco REAL NOT NULL,
        valor_custo REAL DEFAULT 0.0,
        quantidade_estoque REAL DEFAULT 0.0,
        ncm TEXT NOT NULL DEFAULT '21069090',
        cest TEXT DEFAULT '',
        origem TEXT DEFAULT '0',
        cfop TEXT NOT NULL DEFAULT '5102',
        regime_tributario TEXT DEFAULT '1',
        csosn TEXT DEFAULT '102',
        cst_icms TEXT DEFAULT '00',
        aliquota_icms REAL DEFAULT 19.0,
        cst_pis TEXT DEFAULT '49',
        cst_cofins TEXT DEFAULT '49'
    )""")

    # 5. Mesas
    cur.execute(f"""
    CREATE TABLE IF NOT EXISTS mesas (
        id {pk},
        empresa_id INTEGER NOT NULL REFERENCES empresas(id),
        numero INTEGER NOT NULL,
        status TEXT DEFAULT 'Livre',
        UNIQUE(empresa_id, numero)
    )""")

    # 6. Pedidos
    cur.execute(f"""
    CREATE TABLE IF NOT EXISTS pedidos (
        id {pk},
        empresa_id INTEGER NOT NULL REFERENCES empresas(id),
        mesa_id INTEGER REFERENCES mesas(id),
        item TEXT,
        preco REAL,
        quantidade INTEGER,
        status TEXT DEFAULT 'Aguardando',
        data_hora TEXT DEFAULT CURRENT_TIMESTAMP
    )""")

    # 7. Clientes
    cur.execute(f"""
    CREATE TABLE IF NOT EXISTS clientes (
        id {pk},
        empresa_id INTEGER NOT NULL REFERENCES empresas(id),
        nome TEXT NOT NULL,
        cpf_cnpj TEXT,
        telefone TEXT,
        email TEXT
    )""")

    # 8. Financeiro
    cur.execute(f"""
    CREATE TABLE IF NOT EXISTS financeiro (
        id {pk},
        empresa_id INTEGER NOT NULL REFERENCES empresas(id),
        tipo TEXT,
        descricao TEXT,
        valor REAL,
        vencimento TEXT,
        status TEXT DEFAULT 'Pendente'
    )""")

    # 9. Estoque (Insumos / Movimentações)
    cur.execute(f"""
    CREATE TABLE IF NOT EXISTS estoque (
        id {pk},
        empresa_id INTEGER NOT NULL REFERENCES empresas(id),
        produto TEXT,
        quantidade REAL,
        unidade TEXT,
        valor_custo REAL
    )""")

    # 10. Vendas
    cur.execute(f"""
    CREATE TABLE IF NOT EXISTS vendas (
        id {pk},
        empresa_id INTEGER NOT NULL REFERENCES empresas(id),
        mesa_numero INTEGER,
        valor_total REAL,
        forma_pagamento TEXT,
        data_hora TEXT DEFAULT CURRENT_TIMESTAMP
    )""")

    # 11. Pagamentos de Licença
    cur.execute(f"""
    CREATE TABLE IF NOT EXISTS pagamentos_licenca (
        id {pk},
        empresa_id INTEGER NOT NULL REFERENCES empresas(id),
        valor REAL,
        metodo TEXT,
        status TEXT,
        transacao_id TEXT,
        data_pagamento TEXT
    )""")

    # Cria apenas o usuário admin inicial se não existir (sem produtos simulados)
    cur.execute("SELECT * FROM usuarios WHERE nome_usuario = ?", ("admin",))
    if not cur.fetchone():
        agora = datetime.now()
        vencimento = agora + timedelta(days=30)
        if USAR_POSTGRES:
            cur.execute("""
                INSERT INTO empresas (nome_empresa, email_contato, data_criacao, data_vencimento, status_licenca)
                VALUES (?, ?, ?, ?, 'Ativa') RETURNING id
            """, ("Restaurante Matriz", "admin@sistema.com", agora.strftime("%Y-%m-%d %H:%M:%S"), vencimento.strftime("%Y-%m-%d %H:%M:%S")))
            emp_id = cur.fetchone()["id"]
        else:
            cur.execute("""
                INSERT INTO empresas (nome_empresa, email_contato, data_criacao, data_vencimento, status_licenca)
                VALUES (?, ?, ?, ?, 'Ativa')
            """, ("Restaurante Matriz", "admin@sistema.com", agora.strftime("%Y-%m-%d %H:%M:%S"), vencimento.strftime("%Y-%m-%d %H:%M:%S")))
            emp_id = cur.cur.lastrowid

        senha_admin = generate_password_hash("admin123")
        cur.execute("INSERT INTO usuarios(empresa_id, nome_usuario, senha_hash, perfil) VALUES(?,?,?,?)",
                    (emp_id, "admin", senha_admin, "admin"))

    conn.commit()
    conn.close()

iniciar_banco()

# ==============================================================================
# MOTOR DE LICENCIAMENTO (30 DIAS + AVISO 7 DIAS ANTES + 2 DIAS DE CARÊNCIA)
# ==============================================================================
def verificar_status_licenca(empresa_id):
    conn = conectar_banco()
    emp = conn.execute("SELECT * FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    conn.close()
    if not emp:
        return {"bloqueado": True, "aviso": None, "dias_restantes": 0}

    vencimento = datetime.strptime(emp["data_vencimento"], "%Y-%m-%d %H:%M:%S")
    agora = datetime.now()
    diferenca = vencimento - agora
    dias_restantes = diferenca.days
    segundos_restantes = diferenca.total_seconds()

    if segundos_restantes < -(2 * 86400):
        return {
            "bloqueado": True,
            "aviso": "Sua licença expirou e o prazo de carência de 2 dias terminou. Renove agora para liberar o sistema.",
            "tipo_alerta": "bloqueado",
            "vencimento": vencimento.strftime("%d/%m/%Y")
        }

    if segundos_restantes < 0:
        horas_restantes = int((2 * 86400 + segundos_restantes) // 3600)
        return {
            "bloqueado": False,
            "aviso": f"🚨 LICENÇA VENCIDA! Você está no período de carência (restam {horas_restantes}h antes do bloqueio). Clique para renovar!",
            "tipo_alerta": "critico",
            "vencimento": vencimento.strftime("%d/%m/%Y")
        }

    if dias_restantes <= 7:
        return {
            "bloqueado": False,
            "aviso": f"⚠️ Sua licença vence em {dias_restantes} dia(s) ({vencimento.strftime('%d/%m/%Y')}). Renove antecipadamente para evitar bloqueios.",
            "tipo_alerta": "atencao",
            "vencimento": vencimento.strftime("%d/%m/%Y")
        }

    return {"bloqueado": False, "aviso": None, "tipo_alerta": "ok", "vencimento": vencimento.strftime("%d/%m/%Y")}

@app.context_processor
def injetar_licenca():
    if "empresa_id" in session:
        return {"licenca": verificar_status_licenca(session["empresa_id"])}
    return {"licenca": None}

@app.before_request
def middleware_protecao():
    rotas_livres = ["login", "cadastro_empresa", "sair", "assinatura", "confirmar_pagamento_paypal", "static"]
    if request.endpoint in rotas_livres or request.endpoint is None:
        return

    if "empresa_id" not in session:
        return redirect(url_for("login"))

    status = verificar_status_licenca(session["empresa_id"])
    if status["bloqueado"]:
        return redirect(url_for("assinatura"))

# ==============================================================================
# AUTENTICAÇÃO E CADASTRO DE EMPRESA (30 DIAS DE LICENÇA)
# ==============================================================================
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        usr = request.form.get("nome_usuario", "").strip()
        senha = request.form.get("senha", "").strip()
        if not usr or not senha:
            return render_template("login.html", erro="Informe usuário e senha.")

        conn = conectar_banco()
        usuario = conn.execute("SELECT * FROM usuarios WHERE nome_usuario = ?", (usr,)).fetchone()
        conn.close()
        if usuario and check_password_hash(usuario["senha_hash"], senha):
            session["perfil"] = usuario["perfil"]
            session["usuario_id"] = usuario["id"]
            session["empresa_id"] = usuario["empresa_id"]
            if session["perfil"] == "admin":
                return redirect(url_for("painel_admin"))
            elif session["perfil"] == "garcom":
                return redirect(url_for("garcom"))
            else:
                return redirect(url_for("cozinha"))
        return render_template("login.html", erro="Usuário ou senha inválidos")
    return render_template("login.html")

@app.route("/cadastro", methods=["GET", "POST"])
def cadastro_empresa():
    if request.method == "POST":
        nome_empresa = request.form.get("nome_empresa", "").strip()
        email = request.form.get("email", "").strip()
        nome_usuario = request.form.get("nome_usuario", "").strip()
        senha = request.form.get("senha", "").strip()

        if not nome_empresa or not email or not nome_usuario or not senha:
            return render_template("cadastro.html", erro="Preencha todos os campos obrigatórios.")

        conn = conectar_banco()
        try:
            agora = datetime.now()
            vencimento = agora + timedelta(days=30)
            cur = conn.cursor()

            if USAR_POSTGRES:
                cur.execute("""
                    INSERT INTO empresas (nome_empresa, email_contato, data_criacao, data_vencimento, status_licenca)
                    VALUES (?, ?, ?, ?, 'Ativa') RETURNING id
                """, (nome_empresa, email, agora.strftime("%Y-%m-%d %H:%M:%S"), vencimento.strftime("%Y-%m-%d %H:%M:%S")))
                emp_id = cur.fetchone()["id"]

                cur.execute("""
                    INSERT INTO usuarios(empresa_id, nome_usuario, senha_hash, perfil)
                    VALUES(?,?,?,?) RETURNING id
                """, (emp_id, nome_usuario, generate_password_hash(senha), "admin"))
                usr_id = cur.fetchone()["id"]
            else:
                cur.execute("""
                    INSERT INTO empresas (nome_empresa, email_contato, data_criacao, data_vencimento, status_licenca)
                    VALUES (?, ?, ?, ?, 'Ativa')
                """, (nome_empresa, email, agora.strftime("%Y-%m-%d %H:%M:%S"), vencimento.strftime("%Y-%m-%d %H:%M:%S")))
                emp_id = cur.cur.lastrowid

                cur.execute("INSERT INTO usuarios(empresa_id, nome_usuario, senha_hash, perfil) VALUES(?,?,?,?)",
                            (emp_id, nome_usuario, generate_password_hash(senha), "admin"))
                usr_id = cur.cur.lastrowid

            conn.commit()
            conn.close()

            # Faz o login automático e redireciona direto para o painel!
            session["perfil"] = "admin"
            session["usuario_id"] = usr_id
            session["empresa_id"] = emp_id
            return redirect(url_for("painel_admin"))

        except Exception as e:
            conn.rollback()
            conn.close()
            return render_template("cadastro.html", erro="E-mail ou nome de usuário já cadastrado.")
    return render_template("cadastro.html")

@app.route("/sair")
def sair():
    session.clear()
    return redirect("/login")

# ==============================================================================
# ASSINATURA E PAGAMENTO VIA PAYPAL (+30 DIAS AUTOMÁTICO)
# ==============================================================================
@app.route("/assinatura")
def assinatura():
    if "empresa_id" not in session:
        return redirect("/login")
    conn = conectar_banco()
    empresa = conn.execute("SELECT * FROM empresas WHERE id = ?", (session["empresa_id"],)).fetchone()
    historico = conn.execute("SELECT * FROM pagamentos_licenca WHERE empresa_id = ? ORDER BY id DESC", (session["empresa_id"],)).fetchall()
    conn.close()
    status = verificar_status_licenca(session["empresa_id"])
    return render_template(
        "assinatura.html",
        empresa=empresa,
        status=status,
        valor=VALOR_MENSALIDADE,
        historico=historico,
        paypal_client_id=PAYPAL_CLIENT_ID
    )

@app.route("/confirmar_pagamento_paypal", methods=["POST"])
def confirmar_pagamento_paypal():
    if "empresa_id" not in session:
        return jsonify({"ok": False, "erro": "Sessão expirada"}), 401

    dados = request.get_json()
    order_id = dados.get("orderID")
    if not order_id:
        return jsonify({"ok": False, "erro": "ID do pedido PayPal não informado."}), 400

    try:
        auth_resp = requests.post(
            f"{PAYPAL_API_BASE}/v1/oauth2/token",
            auth=(PAYPAL_CLIENT_ID, PAYPAL_SECRET),
            data={"grant_type": "client_credentials"},
            timeout=10
        )
        access_token = auth_resp.json().get("access_token")

        order_resp = requests.get(
            f"{PAYPAL_API_BASE}/v2/checkout/orders/{order_id}",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10
        )
        order_data = order_resp.json()

        if order_data.get("status") == "COMPLETED":
            renovar_licenca_empresa(session["empresa_id"], VALOR_MENSALIDADE, "PayPal", order_id)
            return jsonify({"ok": True, "mensagem": "Pagamento confirmado via PayPal! Licença renovada por +30 dias."})
        else:
            return jsonify({"ok": False, "erro": f"Pagamento não concluído. Status: {order_data.get('status')}"})

    except Exception as e:
        return jsonify({"ok": False, "erro": f"Erro ao validar pagamento: {str(e)}"}), 500

def renovar_licenca_empresa(empresa_id, valor, metodo, transacao_id):
    conn = conectar_banco()
    emp = conn.execute("SELECT * FROM empresas WHERE id = ?", (empresa_id,)).fetchone()
    agora = datetime.now()
    vencimento_atual = datetime.strptime(emp["data_vencimento"], "%Y-%m-%d %H:%M:%S")

    base_calculo = vencimento_atual if vencimento_atual > agora else agora
    novo_vencimento = base_calculo + timedelta(days=30)

    conn.execute("UPDATE empresas SET data_vencimento = ?, status_licenca = 'Ativa' WHERE id = ?",
                 (novo_vencimento.strftime("%Y-%m-%d %H:%M:%S"), empresa_id))
    conn.execute("""
        INSERT INTO pagamentos_licenca (empresa_id, valor, metodo, status, transacao_id, data_pagamento)
        VALUES (?, ?, ?, 'Aprovado', ?, ?)
    """, (empresa_id, valor, metodo, transacao_id, agora.strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()
    conn.close()

# ==============================================================================
# DASHBOARD PRINCIPAL
# ==============================================================================
@app.route("/")
@app.route("/admin")
@app.route("/index")
def painel_admin():
    if session.get("perfil") != "admin":
        return redirect("/login")

    emp_id = session["empresa_id"]
    conn = conectar_banco()
    lista_vendas = conn.execute("SELECT * FROM vendas WHERE empresa_id = ? ORDER BY data_hora DESC", (emp_id,)).fetchall()

    total_faturamento = conn.execute("SELECT SUM(valor_total) as total FROM vendas WHERE empresa_id = ?", (emp_id,)).fetchone()["total"] or 0.0
    total_dinheiro = conn.execute("SELECT SUM(valor_total) as total FROM vendas WHERE empresa_id = ? AND forma_pagamento LIKE 'Dinheiro%'", (emp_id,)).fetchone()["total"] or 0.0
    total_pix = conn.execute("SELECT SUM(valor_total) as total FROM vendas WHERE empresa_id = ? AND forma_pagamento LIKE 'PIX%'", (emp_id,)).fetchone()["total"] or 0.0
    total_cartao = conn.execute("SELECT SUM(valor_total) as total FROM vendas WHERE empresa_id = ? AND forma_pagamento LIKE '%Cartão%'", (emp_id,)).fetchone()["total"] or 0.0

    conn.close()
    return render_template("index.html",
                           vendas=lista_vendas,
                           total_faturamento=total_faturamento,
                           total_dinheiro=total_dinheiro,
                           total_pix=total_pix,
                           total_cartao=total_cartao)

# ==============================================================================
# PRODUTOS (NFC-e) E ESTOQUE INTEGRADOS
# ==============================================================================
@app.route("/produtos", methods=["GET", "POST"])
def produtos():
    if session.get("perfil") != "admin":
        return redirect("/login")
    emp_id = session["empresa_id"]
    conn = conectar_banco()

    if request.method == "POST":
        acao = request.form.get("acao")
        if acao == "nova_categoria":
            nome_cat = request.form.get("nome_categoria", "").strip().upper()
            if nome_cat:
                try:
                    conn.execute("INSERT INTO categorias(empresa_id, nome) VALUES(?,?)", (emp_id, nome_cat))
                    conn.commit()
                except Exception:
                    conn.rollback()

        elif acao == "novo_produto":
            sku = request.form.get("sku", "").strip() or f"SKU-{int(time.time())}"
            cod = request.form.get("codigo_barras", "").strip() or "SEM GTIN"
            nome = request.form.get("nome", "").strip()
            cat = request.form.get("categoria", "GERAL").strip().upper()
            unid = request.form.get("unidade", "UN").strip().upper()
            preco = float(request.form.get("preco", 0))
            custo = float(request.form.get("valor_custo", 0) or 0)
            qtd_estoque = float(request.form.get("quantidade_estoque", 0) or 0)
            ncm = request.form.get("ncm", "21069090").strip()
            cest = request.form.get("cest", "").strip()
            origem = request.form.get("origem", "0").strip()
            cfop = request.form.get("cfop", "5102").strip()
            regime = request.form.get("regime_tributario", "1").strip()
            csosn = request.form.get("csosn", "102").strip()
            cst_icms = request.form.get("cst_icms", "00").strip()
            icms = float(request.form.get("aliquota_icms", 0) or 0)
            cst_pis = request.form.get("cst_pis", "49").strip()
            cst_cofins = request.form.get("cst_cofins", "49").strip()

            conn.execute("""
                INSERT INTO produtos(
                    empresa_id, sku, codigo_barras, nome, categoria, unidade, preco,
                    valor_custo, quantidade_estoque, ncm, cest, origem, cfop,
                    regime_tributario, csosn, cst_icms, aliquota_icms, cst_pis, cst_cofins
                )
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                emp_id, sku, cod, nome, cat, unid, preco,
                custo, qtd_estoque, ncm, cest, origem, cfop,
                regime, csosn, cst_icms, icms, cst_pis, cst_cofins
            ))
            conn.commit()

    lista_produtos = conn.execute("SELECT * FROM produtos WHERE empresa_id=? ORDER BY id DESC", (emp_id,)).fetchall()
    lista_categorias = conn.execute("SELECT * FROM categorias WHERE empresa_id=? ORDER BY nome", (emp_id,)).fetchall()
    conn.close()
    return render_template("produtos.html", produtos=lista_produtos, categorias=lista_categorias)

@app.route("/excluir_produto/<int:id_prod>")
def excluir_produto(id_prod):
    if session.get("perfil") != "admin":
        return redirect("/login")
    emp_id = session["empresa_id"]
    conn = conectar_banco()
    conn.execute("DELETE FROM produtos WHERE id=? AND empresa_id=?", (id_prod, emp_id))
    conn.commit()
    conn.close()
    return redirect("/produtos")

@app.route("/estoque", methods=["GET", "POST"])
def estoque():
    if session.get("perfil") != "admin":
        return redirect("/login")
    emp_id = session["empresa_id"]
    conn = conectar_banco()

    if request.method == "POST":
        # Permite cadastrar produto completo direto da tela de estoque ou atualizar saldo
        prod = request.form["produto"].strip()
        cod = request.form.get("codigo_barras", "").strip() or "SEM GTIN"
        cat = request.form.get("categoria", "GERAL").strip().upper()
        qtd = float(request.form["quantidade"])
        unid = request.form["unidade"].strip().upper()
        custo = float(request.form["valor_custo"])
        preco_venda = float(request.form.get("preco_venda", custo * 1.5))

        conn.execute("""
            INSERT INTO produtos(empresa_id, codigo_barras, nome, categoria, unidade, preco, valor_custo, quantidade_estoque)
            VALUES(?,?,?,?,?,?,?,?)
        """, (emp_id, cod, prod, cat, unid, preco_venda, custo, qtd))
        conn.commit()

    # Lista os produtos reais cadastrados no sistema (unificando Produtos e Estoque)
    lista_estoque = conn.execute("""
        SELECT id, codigo_barras, nome AS produto, categoria, quantidade_estoque AS quantidade, unidade, valor_custo, preco
        FROM produtos WHERE empresa_id=? ORDER BY nome
    """, (emp_id,)).fetchall()
    conn.close()
    return render_template("estoque.html", estoque=lista_estoque)

@app.route("/atualizar_estoque/<int:id_prod>", methods=["POST"])
def atualizar_estoque(id_prod):
    if session.get("perfil") != "admin":
        return redirect("/login")
    emp_id = session["empresa_id"]
    qtd_nova = float(request.form["qtd"])
    conn = conectar_banco()
    conn.execute("UPDATE produtos SET quantidade_estoque=? WHERE id=? AND empresa_id=?", (qtd_nova, id_prod, emp_id))
    conn.commit()
    conn.close()
    return redirect("/estoque")

# ==============================================================================
# FRENTE DE CAIXA (PDV) CARREGANDO PRODUTOS REAIS E DANDO BAIXA NO ESTOQUE
# ==============================================================================
@app.route("/vendas", methods=["GET", "POST"])
def vendas():
    if session.get("perfil") not in ["admin", "garcom"]:
        return redirect("/login")

    emp_id = session["empresa_id"]
    conn = conectar_banco()

    if request.method == "POST":
        dados = request.get_json()
        itens = dados.get("itens", [])
        forma_pagamento = dados.get("forma_pagamento", "Dinheiro")
        valor_total = sum(item["preco"] * item["qtd"] for item in itens)

        usuario_id = session.get("usuario_id")
        user_row = conn.execute("SELECT nome_usuario FROM usuarios WHERE id = ?", (usuario_id,)).fetchone()
        operador = user_row["nome_usuario"] if user_row else "Caixa"

        if valor_total > 0:
            data_hora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn.execute("INSERT INTO vendas(empresa_id, mesa_numero, valor_total, forma_pagamento, data_hora) VALUES(?,?,?,?,?)",
                         (emp_id, 99, valor_total, f"{forma_pagamento} (Op: {operador})", data_hora))

            # Dá baixa automática no estoque dos produtos vendidos
            for item in itens:
                conn.execute("""
                    UPDATE produtos 
                    SET quantidade_estoque = CASE WHEN quantidade_estoque >= ? THEN quantidade_estoque - ? ELSE 0 END
                    WHERE nome = ? AND empresa_id = ?
                """, (item["qtd"], item["qtd"], item["nome"], emp_id))

            conn.commit()

        conn.close()
        return jsonify({"ok": True, "mensagem": "Venda realizada e estoque atualizado!"})

    usuario_id = session.get("usuario_id")
    user_row = conn.execute("SELECT nome_usuario FROM usuarios WHERE id = ?", (usuario_id,)).fetchone()
    nome_operador = user_row["nome_usuario"] if user_row else "Caixa"

    total_operador = conn.execute("SELECT SUM(valor_total) as total FROM vendas WHERE empresa_id = ? AND forma_pagamento LIKE ?",
                                  (emp_id, f"%Op: {nome_operador}%")).fetchone()["total"] or 0.0

    # Carrega exclusivamente os produtos cadastrados no banco
    produtos_db = conn.execute("SELECT * FROM produtos WHERE empresa_id = ? ORDER BY nome", (emp_id,)).fetchall()
    categorias_db = conn.execute("SELECT * FROM categorias WHERE empresa_id = ? ORDER BY nome", (emp_id,)).fetchall()
    cardapio_lista = [dict(p) for p in produtos_db]

    conn.close()
    return render_template("vendas_pdv.html", cardapio=cardapio_lista, categorias=categorias_db, operador=nome_operador, total_operador=total_operador)

# ==============================================================================
# GARÇOM E COZINHA (TEMPO REAL)
# ==============================================================================
@app.route("/garcom")
def garcom():
    if session.get("perfil") not in ["admin", "garcom"]:
        return redirect("/login")
    return render_template("garcom.html")

@app.route("/cozinha")
def cozinha():
    if session.get("perfil") not in ["admin", "cozinha"]:
        return redirect("/login")
    return render_template("cozinha.html")

@app.route("/stream_garcom")
def stream_garcom():
    emp_id = session.get("empresa_id")
    def eventos():
        while True:
            conn = conectar_banco()
            dados = []
            mesas = conn.execute("SELECT * FROM mesas WHERE empresa_id = ?", (emp_id,)).fetchall()
            for m in mesas:
                total = conn.execute("SELECT SUM(preco*quantidade) AS total FROM pedidos WHERE mesa_id=? AND empresa_id=?", (m["id"], emp_id)).fetchone()
                valor = float(total["total"]) if total["total"] else 0.0
                dados.append({"mesa": dict(m), "valor_total": valor})
            conn.close()
            yield f"data: {json.dumps(dados, default=str)}\n\n"
            time.sleep(2)
    return Response(eventos(), mimetype="text/event-stream")

@app.route("/stream_cozinha")
def stream_cozinha():
    emp_id = session.get("empresa_id")
    def eventos():
        while True:
            conn = conectar_banco()
            res = conn.execute("""
                SELECT p.*, m.numero 
                FROM pedidos p 
                JOIN mesas m ON p.mesa_id = m.id 
                WHERE p.status != 'Entregue' AND p.empresa_id = ?
            """, (emp_id,)).fetchall()
            lista = [dict(r) for r in res]
            conn.close()
            yield f"data: {json.dumps(lista, default=str)}\n\n"
            time.sleep(2)
    return Response(eventos(), mimetype="text/event-stream")

# ==============================================================================
# MESAS, PEDIDOS E COMANDAS
# ==============================================================================
@app.route("/mesa/<int:num_mesa>")
def tela_mesa(num_mesa):
    emp_id = session["empresa_id"]
    conn = conectar_banco()
    mesa = conn.execute("SELECT * FROM mesas WHERE numero=? AND empresa_id=?", (num_mesa, emp_id)).fetchone()
    produtos_db = conn.execute("SELECT * FROM produtos WHERE empresa_id=? ORDER BY nome", (emp_id,)).fetchall()
    conn.close()
    if not mesa:
        return "Mesa não existe", 404
    return render_template("mesa.html", mesa=mesa, cardapio=[dict(p) for p in produtos_db])

@app.route("/enviar_pedido", methods=["POST"])
def enviar_pedido():
    emp_id = session["empresa_id"]
    dados = request.get_json()
    num_mesa = dados["mesa"]
    itens = dados["itens"]
    conn = conectar_banco()
    mesa = conn.execute("SELECT id FROM mesas WHERE numero=? AND empresa_id=?", (num_mesa, emp_id)).fetchone()
    mesa_id = mesa["id"]
    for prod in itens:
        c = conn.execute("SELECT * FROM produtos WHERE nome=? AND empresa_id=?", (prod["nome"], emp_id)).fetchone()
        if c:
            conn.execute("INSERT INTO pedidos(empresa_id, mesa_id, item, preco, quantidade) VALUES(?,?,?,?,?)",
                         (emp_id, mesa_id, prod["nome"], c["preco"], prod["qtd"]))
            # Baixa no estoque ao lançar pedido na mesa
            conn.execute("""
                UPDATE produtos 
                SET quantidade_estoque = CASE WHEN quantidade_estoque >= ? THEN quantidade_estoque - ? ELSE 0 END
                WHERE id = ? AND empresa_id = ?
            """, (prod["qtd"], prod["qtd"], c["id"], emp_id))

    conn.execute("UPDATE mesas SET status='Ocupada' WHERE id=?", (mesa_id,))
    conn.commit()
    conn.close()
    return jsonify({"mensagem": "✅ Pedido enviado para a cozinha!"})

@app.route("/alterar_status/<int:id_pedido>/<status>")
def alterar_status(id_pedido, status):
    emp_id = session["empresa_id"]
    conn = conectar_banco()
    conn.execute("UPDATE pedidos SET status=? WHERE id=? AND empresa_id=?", (status, id_pedido, emp_id))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})

@app.route("/liberar_mesa/<int:num_mesa>", methods=["POST"])
def liberar_mesa(num_mesa):
    emp_id = session["empresa_id"]
    data = request.get_json() if request.is_json else {}
    forma_pagamento = data.get("forma_pagamento", "PIX")

    conn = conectar_banco()
    mesa = conn.execute("SELECT id FROM mesas WHERE numero=? AND empresa_id=?", (num_mesa, emp_id)).fetchone()
    if not mesa:
        conn.close()
        return jsonify({"ok": False})

    total = conn.execute("SELECT SUM(preco*quantidade) AS total FROM pedidos WHERE mesa_id=? AND empresa_id=?", (mesa["id"], emp_id)).fetchone()
    valor_total = float(total["total"]) if total["total"] else 0.0

    if valor_total > 0:
        data_hora = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("INSERT INTO vendas(empresa_id, mesa_numero, valor_total, forma_pagamento, data_hora) VALUES(?,?,?,?,?)",
                     (emp_id, num_mesa, valor_total, f"{forma_pagamento} (Mesa {num_mesa})", data_hora))

        conn.execute("INSERT INTO financeiro(empresa_id, tipo, descricao, valor, vencimento, status) VALUES(?,?,?,?,?,?)",
                     (emp_id, "receber", f"Venda Mesa {num_mesa} ({forma_pagamento})", valor_total, datetime.now().strftime("%Y-%m-%d"), "Pago"))

    conn.execute("DELETE FROM pedidos WHERE mesa_id=? AND empresa_id=?", (mesa["id"], emp_id))
    conn.execute("UPDATE mesas SET status='Livre' WHERE id=?", (mesa["id"],))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})

@app.route("/comanda/<int:num_mesa>")
def comanda(num_mesa):
    emp_id = session["empresa_id"]
    conn = conectar_banco()
    mesa = conn.execute("SELECT * FROM mesas WHERE numero=? AND empresa_id=?", (num_mesa, emp_id)).fetchone()
    pedidos = conn.execute("SELECT * FROM pedidos WHERE mesa_id=? AND empresa_id=?", (mesa["id"], emp_id)).fetchall()
    total = conn.execute("SELECT SUM(preco*quantidade) AS total FROM pedidos WHERE mesa_id=? AND empresa_id=?", (mesa["id"], emp_id)).fetchone()
    valor = float(total["total"]) if total["total"] else 0.0
    conn.close()
    return render_template("comanda_impressao.html", num_mesa=num_mesa, pedidos=pedidos, valor_total=valor)

# ==============================================================================
# CADASTROS ADMINISTRATIVOS (USUÁRIOS, MESAS, CLIENTES, FINANCEIRO)
# ==============================================================================
@app.route("/cadastro_usuarios", methods=["GET", "POST"])
def cadastro_usuarios():
    if session.get("perfil") != "admin":
        return redirect("/login")
    emp_id = session["empresa_id"]
    conn = conectar_banco()
    if request.method == "POST":
        nome_usr = request.form["nome_usuario"]
        senha_usr = request.form["senha"]
        perfil_usr = request.form["perfil"]
        senha_hash = generate_password_hash(senha_usr)
        try:
            conn.execute("INSERT INTO usuarios(empresa_id, nome_usuario, senha_hash, perfil) VALUES(?,?,?,?)",
                         (emp_id, nome_usr, senha_hash, perfil_usr))
            conn.commit()
        except Exception:
            conn.rollback()
    lista_usuarios = conn.execute("SELECT * FROM usuarios WHERE empresa_id=?", (emp_id,)).fetchall()
    conn.close()
    return render_template("cadastro_usuarios.html", usuarios=lista_usuarios)

@app.route("/excluir_usuario/<int:id_usr>")
def excluir_usuario(id_usr):
    if session.get("perfil") != "admin":
        return redirect("/login")
    emp_id = session["empresa_id"]
    conn = conectar_banco()
    conn.execute("DELETE FROM usuarios WHERE id=? AND empresa_id=?", (id_usr, emp_id))
    conn.commit()
    conn.close()
    return redirect("/cadastro_usuarios")

@app.route("/cadastro_mesas", methods=["GET", "POST"])
def cadastro_mesas():
    if session.get("perfil") != "admin":
        return redirect("/login")
    emp_id = session["empresa_id"]
    conn = conectar_banco()
    if request.method == "POST":
        num = request.form["numero_mesa"]
        try:
            conn.execute("INSERT INTO mesas(empresa_id, numero) VALUES(?,?)", (emp_id, num))
            conn.commit()
        except Exception:
            conn.rollback()
    lista_mesas = conn.execute("SELECT * FROM mesas WHERE empresa_id=?", (emp_id,)).fetchall()
    conn.close()
    return render_template("cadastro_mesas.html", mesas=lista_mesas)

@app.route("/excluir_mesa/<int:id_mesa>")
def excluir_mesa(id_mesa):
    if session.get("perfil") != "admin":
        return redirect("/login")
    emp_id = session["empresa_id"]
    conn = conectar_banco()
    conn.execute("DELETE FROM mesas WHERE id=? AND empresa_id=?", (id_mesa, emp_id))
    conn.commit()
    conn.close()
    return redirect("/cadastro_mesas")

@app.route("/cadastro_clientes", methods=["GET", "POST"])
def cadastro_clientes():
    if session.get("perfil") != "admin":
        return redirect("/login")
    emp_id = session["empresa_id"]
    conn = conectar_banco()
    if request.method == "POST":
        nome = request.form["nome"]
        cpf_cnpj = request.form.get("cpf_cnpj", "")
        tel = request.form["telefone"]
        email = request.form["email"]
        conn.execute("INSERT INTO clientes(empresa_id, nome, cpf_cnpj, telefone, email) VALUES(?,?,?,?,?)",
                     (emp_id, nome, cpf_cnpj, tel, email))
        conn.commit()
    lista_clientes = conn.execute("SELECT * FROM clientes WHERE empresa_id=?", (emp_id,)).fetchall()
    conn.close()
    return render_template("cadastro_clientes.html", clientes=lista_clientes)

@app.route("/excluir_cliente/<int:id_cli>")
def excluir_cliente(id_cli):
    if session.get("perfil") != "admin":
        return redirect("/login")
    emp_id = session["empresa_id"]
    conn = conectar_banco()
    conn.execute("DELETE FROM clientes WHERE id=? AND empresa_id=?", (id_cli, emp_id))
    conn.commit()
    conn.close()
    return redirect("/cadastro_clientes")

@app.route("/financeiro", methods=["GET", "POST"])
def financeiro():
    if session.get("perfil") != "admin":
        return redirect("/login")
    emp_id = session["empresa_id"]
    conn = conectar_banco()
    if request.method == "POST":
        tipo = request.form["tipo"]
        desc = request.form["descricao"]
        val = float(request.form["valor"])
        venc = request.form["vencimento"]
        conn.execute("INSERT INTO financeiro(empresa_id, tipo, descricao, valor, vencimento) VALUES(?,?,?,?,?)",
                     (emp_id, tipo, desc, val, venc))
        conn.commit()
    fin = conn.execute("SELECT * FROM financeiro WHERE empresa_id=?", (emp_id,)).fetchall()
    total_receber = conn.execute("SELECT SUM(valor) as s FROM financeiro WHERE empresa_id=? AND tipo='receber' AND status='Pendente'", (emp_id,)).fetchone()
    total_pagar = conn.execute("SELECT SUM(valor) as s FROM financeiro WHERE empresa_id=? AND tipo='pagar' AND status='Pendente'", (emp_id,)).fetchone()
    saldo = (float(total_receber["s"]) if total_receber["s"] else 0.0) - (float(total_pagar["s"]) if total_pagar["s"] else 0.0)
    conn.close()
    return render_template("financeiro.html", financeiro=fin, saldo=saldo)

@app.route("/status_financeiro/<int:id_fin>/<st>")
def status_financeiro(id_fin, st):
    if session.get("perfil") != "admin":
        return redirect("/login")
    emp_id = session["empresa_id"]
    conn = conectar_banco()
    conn.execute("UPDATE financeiro SET status=? WHERE id=? AND empresa_id=?", (st, id_fin, emp_id))
    conn.commit()
    conn.close()
    return redirect("/financeiro")

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
