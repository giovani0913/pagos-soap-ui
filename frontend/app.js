// =================== Config & Utils ===================
const NS_PAG = "urn:pagos:v1";
function $(id){ return document.getElementById(id); }
function escapeXml(s){ return s.replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'}[c])); }
function setOut(xmlText, msg){
  $("xmlOut").textContent = formatXml(xmlText || "—");
  $("outMsg").textContent = msg || "—";
}
function setPagoId(v){ $("outPagoId").textContent = v || "—"; $("pagoId").value = v || ""; }
function genUUID(){ return (crypto && crypto.randomUUID) ? crypto.randomUUID() : (Date.now().toString(36)+Math.random().toString(36).slice(2)); }
function newIdem(){ const v = "auto-" + genUUID(); $("idem").value = v; return v; }

function buildEnvelope(inner, withHeader=true){
  const idem = $("idem").value.trim();
  const header = withHeader && idem
    ? `<soap12:Header><pag:Idempotency-Key>${escapeXml(idem)}</pag:Idempotency-Key></soap12:Header>`
    : (withHeader ? "<soap12:Header/>" : "");
  return `<?xml version="1.0" encoding="UTF-8"?>
<soap12:Envelope xmlns:soap12="http://www.w3.org/2003/05/soap-envelope" xmlns:pag="${NS_PAG}">
  ${header}
  <soap12:Body>
    ${inner}
  </soap12:Body>
</soap12:Envelope>`;
}

async function callSoap(xml){
  const endpoint = $("endpoint").value.trim();
  const resp = await fetch(endpoint, { method: "POST", headers: { "Content-Type": "application/soap+xml" }, body: xml });
  const txt = await resp.text();
  if (!resp.ok) throw new Error("HTTP " + resp.status + ": " + txt);
  return txt;
}

function formatXml(xml) {
  try {
    const PADDING = "  ";
    const reg = /(>)(<)(\/*)/g;
    let xmlStr = xml.replace(reg, '$1\r\n$2$3');
    let pad = 0;
    return xmlStr.split('\r\n').map((node) => {
      if (node.match(/.+<\/\w[^>]*>$/)) return PADDING.repeat(pad) + node;
      if (node.match(/^<\/\w/)) { pad = Math.max(pad - 1, 0); return PADDING.repeat(pad) + node; }
      if (node.match(/^<\w[^>]*[^\/]>.*$/)) { const line = PADDING.repeat(pad) + node; pad += 1; return line; }
      return PADDING.repeat(pad) + node;
    }).join('\n');
  } catch { return xml; }
}

function parsePagoIdFromCreate(xmlText){
  const doc = new DOMParser().parseFromString(xmlText, "text/xml");
  const nodes = doc.getElementsByTagNameNS(NS_PAG, "pagoId");
  return nodes && nodes.length ? nodes[0].textContent : "";
}

// =================== Tabla helpers ===================
let lastListXml = "";
let allRows = [];      // datos crudos de backend
let filtered = [];     // datos tras filtro
let currentPage = 1;
let pageSize = 10;

function xmlToPayments(xmlText) {
  const doc = new DOMParser().parseFromString(xmlText, "text/xml");
  const payments = Array.from(doc.getElementsByTagNameNS(NS_PAG, "payments"));
  if (payments.length === 0) {
    const all = Array.from(doc.getElementsByTagName("payments"));
    return all.map(p => ({
      pagoId:       (p.getElementsByTagName("pagoId")[0]||{}).textContent || "",
      usuarioId:    (p.getElementsByTagName("usuarioId")[0]||{}).textContent || "",
      monto:        (p.getElementsByTagName("monto")[0]||{}).textContent || "",
      moneda:       (p.getElementsByTagName("moneda")[0]||{}).textContent || "",
      medioPago:    (p.getElementsByTagName("medioPago")[0]||{}).textContent || "",
      descripcion:  (p.getElementsByTagName("descripcion")[0]||{}).textContent || "",
      estado:       (p.getElementsByTagName("estado")[0]||{}).textContent || "",
      creadoEn:     (p.getElementsByTagName("creadoEn")[0]||{}).textContent || "",
    }));
  }
  return payments.map(p => ({
    pagoId:       (p.getElementsByTagNameNS(NS_PAG, "pagoId")[0]||{}).textContent || "",
    usuarioId:    (p.getElementsByTagNameNS(NS_PAG, "usuarioId")[0]||{}).textContent || "",
    monto:        (p.getElementsByTagNameNS(NS_PAG, "monto")[0]||{}).textContent || "",
    moneda:       (p.getElementsByTagNameNS(NS_PAG, "moneda")[0]||{}).textContent || "",
    medioPago:    (p.getElementsByTagNameNS(NS_PAG, "medioPago")[0]||{}).textContent || "",
    descripcion:  (p.getElementsByTagNameNS(NS_PAG, "descripcion")[0]||{}).textContent || "",
    estado:       (p.getElementsByTagNameNS(NS_PAG, "estado")[0]||{}).textContent || "",
    creadoEn:     (p.getElementsByTagNameNS(NS_PAG, "creadoEn")[0]||{}).textContent || "",
  }));
}

function renderTable() {
  const tbody = $("tblBody");
  tbody.innerHTML = "";

  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  if (currentPage > totalPages) currentPage = totalPages;

  const start = (currentPage - 1) * pageSize;
  const end   = start + pageSize;
  const pageRows = filtered.slice(start, end);

  if (pageRows.length === 0) {
    const tr = document.createElement("tr");
    tr.className = "empty";
    const td = document.createElement("td");
    td.colSpan = 8;
    td.className = "muted";
    td.textContent = "Sin datos.";
    tr.appendChild(td);
    tbody.appendChild(tr);
  } else {
    for (const r of pageRows) {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td class="mono">${r.pagoId}</td>
        <td>${r.usuarioId}</td>
        <td class="mono">${r.monto}</td>
        <td>${r.moneda}</td>
        <td>${r.medioPago}</td>
        <td>${r.descripcion}</td>
        <td>${r.estado}</td>
        <td class="mono">${r.creadoEn}</td>
      `;
      tbody.appendChild(tr);
    }
  }

  $("pageInfo").textContent = `Página ${filtered.length ? currentPage : 0}/${filtered.length ? totalPages : 0}`;
}

function applyFilter() {
  const q = $("tblSearch").value.trim().toLowerCase();
  if (!q) {
    filtered = [...allRows];
  } else {
    filtered = allRows.filter(r =>
      (r.pagoId||"").toLowerCase().includes(q) ||
      (r.usuarioId||"").toLowerCase().includes(q) ||
      (r.monto||"").toLowerCase().includes(q) ||
      (r.moneda||"").toLowerCase().includes(q) ||
      (r.medioPago||"").toLowerCase().includes(q) ||
      (r.descripcion||"").toLowerCase().includes(q) ||
      (r.estado||"").toLowerCase().includes(q) ||
      (r.creadoEn||"").toLowerCase().includes(q)
    );
  }
  currentPage = 1;
  renderTable();
}

function exportCsv(rows) {
  const headers = ["pagoId","usuarioId","monto","moneda","medioPago","descripcion","estado","creadoEn"];
  const sep = ";";
  const esc = (v) => {
    const s = (v ?? "").toString().replace(/\r?\n/g," ");
    return /[",;\n]/.test(s) ? `"${s.replace(/"/g,'""')}"` : s;
  };
  const lines = [headers.join(sep)];
  for (const r of rows) lines.push(headers.map(h => esc(r[h])).join(sep));
  const csv = lines.join("\n");

  const blob = new Blob([csv], {type: "text/csv;charset=utf-8"});
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  const when = new Date().toISOString().replace(/[:.]/g,"-");
  a.download = `pagos_${when}.csv`;
  document.body.appendChild(a);
  a.click();
  URL.revokeObjectURL(url);
  a.remove();
}

// =================== Eventos UI (acciones existentes) ===================
window.addEventListener('DOMContentLoaded', () => {
  newIdem();
  // Controles tabla
  $("tblSearch").addEventListener("input", applyFilter);
  $("pageSize").addEventListener("change", () => {
    pageSize = parseInt($("pageSize").value, 10) || 10;
    currentPage = 1;
    renderTable();
  });
  $("prevPage").addEventListener("click", () => {
    if (currentPage > 1) { currentPage--; renderTable(); }
  });
  $("nextPage").addEventListener("click", () => {
    const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
    if (currentPage < totalPages) { currentPage++; renderTable(); }
  });
});

// Crear pago
$("btnCreate").onclick = async () => {
  newIdem();
  const inner = `<pag:CreatePaymentRequest>
  <pag:usuarioId>${escapeXml($("usuarioId").value)}</pag:usuarioId>
  <pag:monto>${escapeXml($("monto").value)}</pag:monto>
  <pag:moneda>${escapeXml($("moneda").value)}</pag:moneda>
  <pag:medioPago>${escapeXml($("medioPago").value)}</pag:medioPago>
  <pag:descripcion>${escapeXml($("descripcion").value)}</pag:descripcion>
</pag:CreatePaymentRequest>`;
  const xml = buildEnvelope(inner, true);
  try {
    const out = await callSoap(xml);
    setOut(out, "CreatePayment ejecutado");
    const id = parsePagoIdFromCreate(out);
    if (id) setPagoId(id);
  } catch (e){ setOut(String(e), "Error"); }
};

// Crear otro
$("btnRepeat").onclick = async () => {
  newIdem();
  $("btnCreate").click();
};

// Estado
$("btnStatus").onclick = async () => {
  const id = $("pagoId").value.trim();
  if (!id) { setOut("", "No hay pagoId (crea un pago primero)"); return; }
  const inner = `<pag:GetPaymentStatusRequest><pag:pagoId>${escapeXml(id)}</pag:pagoId></pag:GetPaymentStatusRequest>`;
  const xml = buildEnvelope(inner, false);
  try {
    const out = await callSoap(xml);
    setOut(out, "GetPaymentStatus ejecutado");
  } catch (e){ setOut(String(e), "Error"); }
};

// Listar (llena tabla, soporta TODOS)
$("btnList").onclick = async () => {
  const estado = $("estado").value;
  const inner = `<pag:ListPaymentsByStatusRequest><pag:estado>${escapeXml(estado)}</pag:estado></pag:ListPaymentsByStatusRequest>`;
  const xml = buildEnvelope(inner, false);
  try {
    const out = await callSoap(xml);
    setOut(out, `ListPaymentsByStatus ejecutado (${estado})`);
    lastListXml = out;
    allRows = xmlToPayments(out);
    applyFilter();     // refresca tabla con filtro actual (o sin filtro)
  } catch (e){
    setOut(String(e), "Error");
    lastListXml = "";
    allRows = [];
    applyFilter();
  }
};

// Exportar CSV (de lo filtrado actualmente)
$("btnExport").onclick = () => {
  if (!filtered.length) {
    setOut("", "No hay filas para exportar. Ejecuta 'Listar' primero.");
    return;
  }
  exportCsv(filtered);
};
