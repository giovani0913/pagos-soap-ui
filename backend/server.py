# -*- coding: utf-8 -*-
from wsgiref.simple_server import make_server
import sqlite3, os, hashlib, re
import datetime as dt
import xml.etree.ElementTree as ET

# === Rutas fijas (siempre usa la carpeta donde está este archivo) ===
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH  = os.path.join(BASE_DIR, "data.db")

# === Namespaces SOAP ===
SOAP_NS = "http://www.w3.org/2003/05/soap-envelope"
PAG_NS  = "urn:pagos:v1"
WSA_NS  = "http://www.w3.org/2005/08/addressing"
NS = {"soap12": SOAP_NS, "pag": PAG_NS, "wsa": WSA_NS}
ET.register_namespace('soap12', SOAP_NS)
ET.register_namespace('pag', PAG_NS)
ET.register_namespace('wsa', WSA_NS)

# === Validaciones ===
VALID_MEDIOS  = {'TC','PSE','EFECTIVO'}
VALID_ESTADOS = {'TODOS','APROBADO','RECHAZADO','PENDIENTE','DUPLICADO'}
VALID_MONEDA  = re.compile(r'^[A-Z]{3}$')

# === Utilidades ===
def now_iso():
    # ISO-8601 en UTC con 'Z' (timezone-aware)
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

def quant_2(v):
    return f"{float(v):.2f}"

def make_id():
    return "pg_" + hashlib.sha1(os.urandom(16)).hexdigest()[:10]

def payload_hash(u,m,mo,mp,d):
    return hashlib.sha256(f"{u}|{m}|{mo}|{mp}|{d or ''}".encode()).hexdigest()

# === DB helpers ===
def db_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    os.makedirs(BASE_DIR, exist_ok=True)
    c = db_conn(); cur = c.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS payments (
            pago_id     TEXT PRIMARY KEY,
            usuario_id  TEXT NOT NULL,
            monto       TEXT NOT NULL,
            moneda      TEXT NOT NULL,
            medio_pago  TEXT NOT NULL,
            descripcion TEXT,
            estado      TEXT NOT NULL,
            creado_en   TEXT NOT NULL
        );
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS idem_keys (
            key          TEXT NOT NULL,
            usuario_id   TEXT NOT NULL,
            payload_hash TEXT NOT NULL,
            pago_id      TEXT NOT NULL,
            creado_en    TEXT NOT NULL,
            PRIMARY KEY (key, usuario_id)
        );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_payments_estado ON payments(estado);")
    c.commit()
    # Diagnóstico mínimo
    cur.execute("PRAGMA table_info(payments)")
    cols = [r[1] for r in cur.fetchall()]
    print("DB_PATH:", DB_PATH)
    print("Tabla payments columnas:", cols)
    c.close()

def purge_old_idem(ttl_hours=72):
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=ttl_hours)) \
                .replace(microsecond=0).isoformat().replace("+00:00", "Z")
    c = db_conn(); cur = c.cursor()
    cur.execute("DELETE FROM idem_keys WHERE creado_en < ?", (cutoff,))
    c.commit(); c.close()

def parse_text(node, name, ns=PAG_NS):
    el = node.find(f'{{{ns}}}{name}')
    return el.text if el is not None else None

# === Builders de XML ===
def build_fault(reason_txt, detail=None):
    env = ET.Element(f'{{{SOAP_NS}}}Envelope')
    body = ET.SubElement(env, f'{{{SOAP_NS}}}Body')
    fault = ET.SubElement(body, f'{{{SOAP_NS}}}Fault')
    code = ET.SubElement(fault, f'{{{SOAP_NS}}}Code')
    ET.SubElement(code, f'{{{SOAP_NS}}}Value').text = "soap12:Sender"
    reason = ET.SubElement(fault, f'{{{SOAP_NS}}}Reason')
    ET.SubElement(reason, f'{{{SOAP_NS}}}Text', {"xml:lang":"es"}).text = reason_txt
    if detail:
        det = ET.SubElement(fault, f'{{{SOAP_NS}}}Detail')
        cf = ET.SubElement(det, f'{{{PAG_NS}}}ConflictFault')
        for k,v in detail.items():
            ET.SubElement(cf, f'{{{PAG_NS}}}{k}').text = v
    return env

def build_create_payment_response(row, idem, replay=False):
    env = ET.Element(f'{{{SOAP_NS}}}Envelope')
    body = ET.SubElement(env, f'{{{SOAP_NS}}}Body')
    resp = ET.SubElement(body, f'{{{PAG_NS}}}CreatePaymentResponse')

    payment = ET.SubElement(resp, f'{{{PAG_NS}}}payment')
    mapping = [
        ('pagoId', 'pago_id'),
        ('usuarioId', 'usuario_id'),
        ('monto', 'monto'),
        ('moneda', 'moneda'),
        ('medioPago', 'medio_pago'),
        ('descripcion', 'descripcion'),
        ('estado', 'estado'),
        ('creadoEn', 'creado_en'),
    ]

    row_keys = set(getattr(row, 'keys', lambda: [])())
    for tag, col in mapping:
        if row_keys:
            val = row[col] if col in row_keys else ""
        elif isinstance(row, dict):
            val = row.get(col, "")
        else:
            try:
                val = row[col]
            except Exception:
                val = ""
        ET.SubElement(payment, f'{{{PAG_NS}}}{tag}').text = "" if val is None else str(val)

    if idem:
        ET.SubElement(resp, f'{{{PAG_NS}}}idempotencyKey').text = idem
    ET.SubElement(resp, f'{{{PAG_NS}}}mensaje').text = (
        "Respuesta idempotente reutilizada" if replay else "Pago registrado"
    )
    return env

# === Operaciones ===
def create_payment(header, body):
    purge_old_idem()
    idem = None
    if header is not None:
        ide = header.find('pag:Idempotency-Key', NS)
        if ide is not None and ide.text:
            idem = ide.text
        else:
            mid = header.find('wsa:MessageID', NS)
            if mid is not None and mid.text:
                idem = mid.text

    req = body.find('pag:CreatePaymentRequest', NS)
    if req is None:
        return build_fault("Solicitud inválida")

    usuarioId  = parse_text(req,'usuarioId')
    monto_raw  = parse_text(req,'monto')
    moneda     = parse_text(req,'moneda')
    medioPago  = parse_text(req,'medioPago')
    descripcion= parse_text(req,'descripcion')

    if not usuarioId or monto_raw is None or not moneda or not medioPago:
        return build_fault("Datos inválidos: usuarioId, monto, moneda y medioPago son obligatorios.")
    if not VALID_MONEDA.match(moneda):
        return build_fault("moneda debe ser ISO-4217 (3 letras mayúsculas).")
    if medioPago not in VALID_MEDIOS:
        return build_fault("medioPago inválido (TC|PSE|EFECTIVO).")

    # Validación fuerte del monto
    try:
        monto_val = float(monto_raw)
    except Exception:
        return build_fault("monto debe ser numérico.")
    if monto_val < 0:
        return build_fault("monto no puede ser negativo.")
    monto_q = quant_2(monto_val)

    phash = payload_hash(usuarioId, monto_q, moneda, medioPago, descripcion)

    c = db_conn(); cur = c.cursor()
    if idem:
        cur.execute("SELECT payload_hash, pago_id FROM idem_keys WHERE key=? AND usuario_id=?", (idem, usuarioId))
        row = cur.fetchone()
        if row:
            if row["payload_hash"] != phash:
                c.close()
                return build_fault("Conflicto de idempotencia", {
                    "code":"CONFLICT",
                    "message":"Idempotency-Key reutilizada con payload diferente",
                    "idempotencyKey": idem
                })
            cur.execute("SELECT * FROM payments WHERE pago_id=?", (row["pago_id"],))
            p = cur.fetchone(); c.close()
            return build_create_payment_response(p, idem, replay=True)

    pago_id   = make_id()
    creado_en = now_iso()
    estado    = "APROBADO" if (medioPago == "TC" and float(monto_q) <= 500000.00) else "PENDIENTE"

    cur.execute("""
        INSERT INTO payments (pago_id, usuario_id, monto, moneda, medio_pago, descripcion, estado, creado_en)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (pago_id, usuarioId, monto_q, moneda, medioPago, descripcion, estado, creado_en))

    if idem:
        cur.execute("""
            INSERT OR REPLACE INTO idem_keys (key, usuario_id, payload_hash, pago_id, creado_en)
            VALUES (?, ?, ?, ?, ?)
        """, (idem, usuarioId, phash, pago_id, creado_en))

    c.commit()
    cur.execute("SELECT * FROM payments WHERE pago_id=?", (pago_id,))
    p = cur.fetchone()
    c.close()
    return build_create_payment_response(p, idem, replay=False)

def get_payment_status(body):
    req = body.find('pag:GetPaymentStatusRequest', NS)
    if req is None:
        return build_fault("Solicitud inválida")
    pagoId = parse_text(req,'pagoId')
    if not pagoId:
        return build_fault("pagoId es obligatorio.")

    c = db_conn(); cur = c.cursor()
    cur.execute("SELECT * FROM payments WHERE pago_id=?", (pagoId,))
    p = cur.fetchone()
    c.close()
    if not p:
        return build_fault("Pago no encontrado.")

    env = ET.Element(f'{{{SOAP_NS}}}Envelope')
    body_out = ET.SubElement(env, f'{{{SOAP_NS}}}Body')
    resp = ET.SubElement(body_out, f'{{{PAG_NS}}}GetPaymentStatusResponse')
    payment = ET.SubElement(resp, f'{{{PAG_NS}}}payment')
    for tag, col in [('pagoId','pago_id'),('usuarioId','usuario_id'),('monto','monto'),
                     ('moneda','moneda'),('medioPago','medio_pago'),('descripcion','descripcion'),
                     ('estado','estado'),('creadoEn','creado_en')]:
        ET.SubElement(payment, f'{{{PAG_NS}}}{tag}').text = p[col] if p[col] is not None else ""
    return env

def list_payments_by_status(body):
    req = body.find('pag:ListPaymentsByStatusRequest', NS)
    if req is None:
        return build_fault("Solicitud inválida")
    estado = parse_text(req,'estado')
    if not estado:
        return build_fault("estado es obligatorio (APROBADO | RECHAZADO | PENDIENTE | DUPLICADO | TODOS).")
    if estado not in VALID_ESTADOS:
        return build_fault("estado inválido.")

    c = db_conn(); cur = c.cursor()
    if estado == 'TODOS':
        cur.execute("SELECT * FROM payments ORDER BY creado_en DESC")
    else:
        cur.execute("SELECT * FROM payments WHERE estado=? ORDER BY creado_en DESC", (estado,))
    rows = cur.fetchall()
    c.close()

    env = ET.Element(f'{{{SOAP_NS}}}Envelope')
    body_out = ET.SubElement(env, f'{{{SOAP_NS}}}Body')
    resp = ET.SubElement(body_out, f'{{{PAG_NS}}}ListPaymentsByStatusResponse')
    for p in rows:
        payments = ET.SubElement(resp, f'{{{PAG_NS}}}payments')
        for tag, col in [
            ('pagoId','pago_id'),('usuarioId','usuario_id'),('monto','monto'),('moneda','moneda'),
            ('medioPago','medio_pago'),('descripcion','descripcion'),('estado','estado'),('creadoEn','creado_en')
        ]:
            ET.SubElement(payments, f'{{{PAG_NS}}}{tag}').text = p[col] if p[col] is not None else ""
    return env

# === WSGI app (incluye CORS y WSDL estático) ===
def app(environ, start_response):
    def cors_headers(extra=None, code='200 OK', ctype='application/soap+xml; charset=utf-8'):
        headers = [
            ('Access-Control-Allow-Origin', '*'),
            ('Access-Control-Allow-Methods', 'POST, GET, OPTIONS'),
            ('Access-Control-Allow-Headers', 'Content-Type, SOAPAction'),
            ('Access-Control-Max-Age', '86400'),
            ('Content-Type', ctype),
        ]
        if extra: headers.extend(extra)
        start_response(code, headers)

    # Preflight OPTIONS
    if environ['REQUEST_METHOD'] == 'OPTIONS':
        cors_headers(code='204 No Content', ctype='text/plain; charset=utf-8')
        return [b'']

    # GET: ping/WSDL/health
    if environ['REQUEST_METHOD'] == 'GET':
        path = environ.get('PATH_INFO','/') or '/'
        if path == '/health':
            cors_headers(ctype='text/plain; charset=utf-8')
            return [b'OK']
        if environ.get('QUERY_STRING','').lower() == 'wsdl':
            wsdl_path = os.path.join(BASE_DIR, 'pagos.wsdl')
            if os.path.exists(wsdl_path):
                cors_headers(ctype='application/wsdl+xml; charset=utf-8')
                with open(wsdl_path, 'rb') as f:
                    return [f.read()]
            cors_headers(code='404 Not Found', ctype='text/plain; charset=utf-8')
            return [b'WSDL no encontrado']
        cors_headers(ctype='text/plain; charset=utf-8')
        return [b'Pagos SOAP (POST SOAP 1.2 a /) - WSDL en /?wsdl']

    if environ['REQUEST_METHOD'] != 'POST':
        cors_headers(code='405 Method Not Allowed', ctype='text/plain; charset=utf-8')
        return [b'Only POST allowed']

    # Parse SOAP request
    try:
        length = int(environ.get('CONTENT_LENGTH','0') or 0)
        data = environ['wsgi.input'].read(length)
        env = ET.fromstring(data)
    except Exception as e:
        cors_headers(code='400 Bad Request', ctype='text/plain; charset=utf-8')
        return [f'XML invalido: {e}'.encode('utf-8')]

    header = env.find('soap12:Header', NS); body = env.find('soap12:Body', NS)
    if body is None:
        cors_headers(code='400 Bad Request', ctype='text/plain; charset=utf-8')
        return [b'No SOAP Body']

    # Routing
    if body.find('pag:CreatePaymentRequest', NS) is not None:
        resp_env = create_payment(header, body)
    elif body.find('pag:GetPaymentStatusRequest', NS) is not None:
        resp_env = get_payment_status(body)
    elif body.find('pag:ListPaymentsByStatusRequest', NS) is not None:
        resp_env = list_payments_by_status(body)
    else:
        resp_env = build_fault("Operacion no soportada")

    xml_bytes = ET.tostring(resp_env, encoding='utf-8', xml_declaration=True)
    cors_headers()
    return [xml_bytes]

def main():
    print("DB_PATH usado por el servidor:", DB_PATH)
    init_db()
    host, port = "0.0.0.0", 8080
    print(f"Pagos SOAP corriendo en http://{host}:{port}")
    print("WSDL: http://localhost:8080/?wsdl")
    with make_server(host, port, app) as server:
        server.serve_forever()

if __name__ == '__main__':
    main()
