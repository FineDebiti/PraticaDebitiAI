export function getApiBase() {
  if (typeof window !== "undefined") {
    const host = window.location?.hostname;
    if (window.location?.protocol === "https:") {
      return "";
    }
    if (host && window.location?.port === "3001") {
      return `http://${host}:8000`;
    }
    return "";
  }
  return process.env.BACKEND_INTERNAL_URL || process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
}

let _inMemorySessionToken = "";
let _inMemoryUserToken = "";

export function setSessionToken(token) {
  const clean = (token || "").trim();
  _inMemorySessionToken = clean;
  if (typeof window !== "undefined" && clean) {
    window.__DOSSIERLEX_SESSION__ = clean;
  }
}

export function getSessionToken() {
  if (!_inMemorySessionToken && typeof window !== "undefined") {
    const injected = typeof window.__DOSSIERLEX_SESSION__ === "string" ? window.__DOSSIERLEX_SESSION__.trim() : "";
    if (injected) {
      _inMemorySessionToken = injected;
    }
  }
  return _inMemorySessionToken;
}

export function setUserToken(token) {
  const clean = (token || "").trim();
  _inMemoryUserToken = clean;
  if (typeof window !== "undefined") {
    if (clean) {
      window.__DOSSIERLEX_USER_SESSION__ = clean;
      try { window.sessionStorage.setItem("dossierlex_user_token", clean); } catch {}
    } else {
      delete window.__DOSSIERLEX_USER_SESSION__;
      try { window.sessionStorage.removeItem("dossierlex_user_token"); } catch {}
    }
  }
}

export function clearUserToken() {
  setUserToken("");
}

export function getUserToken() {
  if (!_inMemoryUserToken && typeof window !== "undefined") {
    const injected = typeof window.__DOSSIERLEX_USER_SESSION__ === "string"
      ? window.__DOSSIERLEX_USER_SESSION__.trim()
      : "";
    if (injected) {
      _inMemoryUserToken = injected;
    } else {
      try {
        const stored = window.sessionStorage.getItem("dossierlex_user_token") || "";
        if (stored) _inMemoryUserToken = stored.trim();
      } catch {}
    }
  }
  return _inMemoryUserToken;
}

export async function apiFetch(url, options = {}) {
  const nextOptions = {
    credentials: "include",
    ...options,
  };
  const headers = new Headers(options.headers || {});
  const sessionToken = getSessionToken();
  if (sessionToken && !headers.has("X-DossierLex-Session")) {
    headers.set("X-DossierLex-Session", sessionToken);
  }
  const userToken = getUserToken();
  if (userToken) {
    if (!headers.has("Authorization")) {
      headers.set("Authorization", `Bearer ${userToken}`);
    }
    if (!headers.has("X-DossierLex-User-Session")) {
      headers.set("X-DossierLex-User-Session", userToken);
    }
  }
  nextOptions.headers = headers;
  const response = await fetch(url, nextOptions);
  if (
    response.status === 401
    && typeof window !== "undefined"
    && !String(url).includes("/api/auth/login")
    && !String(url).includes("/api/auth/bootstrap")
    && !String(url).includes("/api/auth/bootstrap-status")
  ) {
    window.dispatchEvent(new CustomEvent("dossierlex-auth-required"));
  }
  return response;
}

async function _readErrorDetail(res, fallback) {
  try {
    const body = await res.json();
    if (typeof body?.detail === "string" && body.detail.trim()) return body.detail;
    if (body?.detail && typeof body.detail === "object") {
      return body.detail.message || body.detail.code || fallback;
    }
    if (Array.isArray(body?.detail) && body.detail[0]?.msg) return body.detail[0].msg;
    if (body?.message) return body.message;
  } catch {}
  return fallback;
}

export async function openAuthenticatedBlob(urlOrPath, { download = false, filename = "documento.pdf" } = {}) {
  const url = String(urlOrPath || "").startsWith("/")
    ? `${getApiBase()}${urlOrPath}`
    : String(urlOrPath || "");
  const res = await apiFetch(url, { cache: "no-store" });
  if (!res.ok) {
    throw new Error(await _readErrorDetail(res, `Errore apertura file (HTTP ${res.status})`));
  }
  const disp = res.headers.get("Content-Disposition") || "";
  const match = /filename="?([^";]+)"?/i.exec(disp);
  const resolvedName = (match && match[1]) ? match[1] : filename;
  const blob = await res.blob();
  const blobUrl = window.URL.createObjectURL(blob);
  if (download) {
    const a = document.createElement("a");
    a.href = blobUrl;
    a.download = resolvedName;
    document.body.appendChild(a);
    a.click();
    a.remove();
  } else {
    window.open(blobUrl, "_blank", "noopener,noreferrer");
  }
  window.setTimeout(() => {
    try { window.URL.revokeObjectURL(blobUrl); } catch {}
  }, 60000);
}

export async function listCases() {
  const r = await apiFetch(`${getApiBase()}/api/cases`, { cache: "no-store" });
  return r.json();
}

export async function listEmbedCases() {
  const r = await apiFetch("/api/embed/cases", {
    cache: "no-store",
    credentials: "same-origin",
  });
  if (!r.ok) {
    let detail = "Accesso embed non autorizzato o sessione scaduta.";
    try {
      const body = await r.json();
      detail = body.detail || detail;
    } catch {}
    const err = new Error(detail);
    err.status = r.status;
    throw err;
  }
  return r.json();
}
export async function checkHealth() {
  try {
    const r = await apiFetch(`${getApiBase()}/api/health`, { cache: "no-store" });
    return r.ok;
  } catch {
    return false;
  }
}
export async function createCase(payload) {
  const r = await apiFetch(`${getApiBase()}/api/cases`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) {
    // backend valida il codice fiscale: in caso di errore risponde 422 con { detail }
    let detail = "Errore nella creazione della pratica.";
    try {
      const body = await r.json();
      if (typeof body?.detail === "string" && body.detail.trim()) {
        detail = body.detail;
      } else if (Array.isArray(body?.detail) && body.detail[0]?.msg) {
        detail = body.detail[0].msg;
      }
    } catch {}
    return { error: detail };
  }
  return r.json();
}
export async function getCase(id) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${id}`, { cache: "no-store" });
  return r.json();
}
export async function deleteCase(id) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${id}`, { method: "DELETE" });
  if (!r.ok) {
    let detail = "Errore durante l'eliminazione della pratica.";
    try { const body = await r.json(); detail = body.detail || detail; } catch {}
    throw new Error(detail);
  }
  return r.json();
}
export async function uploadDoc(caseId, file, docType = "") {
  const fd = new FormData();
  fd.append("file", file);
  if (docType) fd.append("doc_type", docType);   // upload mirato: tipo già noto
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/documents`, { method: "POST", body: fd });
  if (!r.ok) {
    let detail = `Errore durante il caricamento (${r.status}).`;
    try {
      const body = await r.json();
      detail = body?.detail || body?.message || detail;
    } catch {}
    throw new Error(detail);
  }
  return r.json();
}

// ---------- Estratto di ruolo AER ----------
export async function uploadAer(caseId, file, ownerKind = "person", entityId = "") {
  const fd = new FormData();
  fd.append("file", file);
  const q = new URLSearchParams({ owner_kind: ownerKind, entity_id: entityId || "" });
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/aer/upload?${q}`, { method: "POST", body: fd });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Errore upload AER");
  return r.json();
}

export async function deleteAer(caseId, stmtId) {
  await apiFetch(`${getApiBase()}/api/cases/${caseId}/aer/${stmtId}`, { method: "DELETE" });
}

// ---------- Correzione tracciata dei dati estratti ----------
export async function patchRecord(caseId, entityType, entityId, changes, reason = "") {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/records/${entityType}/${entityId}`, {
    method: "PATCH", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ changes, reason }),
  });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Errore correzione");
  return r.json();
}

export async function getEdits(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/edits`, { cache: "no-store" });
  if (!r.ok) return [];
  return r.json();
}

export async function deleteDoc(caseId, docId) {
  await apiFetch(`${getApiBase()}/api/cases/${caseId}/documents/${docId}`, { method: "DELETE" });
}

// URL del file originale di un documento (per aprirlo/scaricarlo in una nuova scheda).
export function docFileUrl(caseId, docId) {
  return `${getApiBase()}/api/cases/${caseId}/documents/${docId}/file`;
}

// Documenti di reddito della pratica con il dettaglio estratto (per il pannello dettaglio).
export async function getIncomeDocuments(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/income/documents`, { cache: "no-store" });
  if (!r.ok) return [];
  return r.json();
}

// Riepilogo reddito consolidato (fonti normalizzate a mensile + proposta).
export async function getIncomeSummary(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/income/summary`, { cache: "no-store" });
  if (!r.ok) return null;
  return r.json();
}

export async function getIndicators(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/indicators`, { cache: "no-store" });
  if (!r.ok) return null;
  return r.json();
}

// ---------- Indice CF cross-pratica (correlati) ----------
export async function relatedCases(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/related`, { cache: "no-store" });
  if (!r.ok) return [];
  return r.json();
}

export async function openRelated(caseId, toCaseId) {
  await apiFetch(`${getApiBase()}/api/cases/${caseId}/related/open`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ to_case_id: toCaseId }),
  });
}

// ---------- Scheda cliente ----------
export async function getCard(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/card`, { cache: "no-store" });
  return r.json();
}
export async function saveDebtor(caseId, data) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/debtor`, {
    method: "PATCH", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return r.json();
}
export async function addRealEstate(caseId, data) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/real-estates`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
  });
  return r.json();
}
export async function createCompany(caseId, company) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/companies`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(company),
  });
  const b = await r.json().catch(() => ({}));
  if (!r.ok) return { error: b.detail || "Errore nel salvataggio dell'azienda." };
  return b;
}
export async function updateCompany(caseId, cid, company) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/companies/${cid}`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(company),
  });
  const b = await r.json().catch(() => ({}));
  if (!r.ok) return { error: b.detail || "Errore nel salvataggio dell'azienda." };
  return b;
}
export async function deleteCompany(caseId, cid) {
  await apiFetch(`${getApiBase()}/api/cases/${caseId}/companies/${cid}`, { method: "DELETE" });
}
export async function promoteCompany(caseId, cid) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/companies/${cid}/promote`, { method: "POST" });
  const b = await r.json().catch(() => ({}));
  if (!r.ok) return { error: b.detail || "Errore nella promozione dell'azienda." };
  return b;
}
export async function delRealEstate(caseId, id) {
  await apiFetch(`${getApiBase()}/api/cases/${caseId}/real-estates/${id}`, { method: "DELETE" });
}
export async function addVehicle(caseId, data) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/vehicles`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
  });
  return r.json();
}
export async function delVehicle(caseId, id) {
  await apiFetch(`${getApiBase()}/api/cases/${caseId}/vehicles/${id}`, { method: "DELETE" });
}


export async function setPrimaryResidence(caseId, reId, isPrimary) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/real-estates/${reId}/primary-residence`, {
    method: "PATCH", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_primary_residence: isPrimary }),
  });
  return r.json();
}

// ---------- Ricerca Openapi asincrona (visure camerali reali) ----------
export async function openapiSearch(caseId, source, query, params = {}) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/openapi/search`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ source, query, params }),
  });
  return r.json();
}
export async function openapiRequests(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/openapi/requests`, { cache: "no-store" });
  return r.json();
}
export async function openapiRequest(caseId, reqId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/openapi/requests/${reqId}`, { cache: "no-store" });
  return r.json();
}

// ---------- Openapi Company (dati azienda, sincrono) ----------
export async function companyFill(caseId, identifier = "", level = "advanced") {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/company/fill`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ identifier, level }),
  });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) return { error: body.detail || "Errore nel recupero dati aziendali." };
  return body; // { identifier, level, data }
}
export async function companyImport(caseId, data) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/company/import`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ data }),
  });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) return { error: body.detail || "Errore nel salvataggio dell'azienda." };
  return body; // { ok, company_id }
}

// ---------- Super-Analisi Trasversale (Qwen) ----------
export async function runCrossAnalysis(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/cross-analysis`, {
    method: "POST", headers: { "Content-Type": "application/json" },
  });
  if (!r.ok) {
    const body = await r.json().catch(() => ({}));
    throw new Error(body.detail || "Errore durante l'analisi trasversale.");
  }
  return r.json();
}

export async function getCrossAnalysis(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/cross-analysis`, { cache: "no-store" });
  if (!r.ok) return null;
  return r.json();
}

export async function getPreanalysisReport(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/preanalysis-report`, { cache: "no-store" });
  if (!r.ok) return null;
  return r.json();
}

export async function reanalyzeCase(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/reanalyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    cache: "no-store",
  });
  if (!r.ok) {
    const err = await r.json().catch(() => ({}));
    throw new Error(err.detail || "Errore durante la riesecuzione della pre-analisi");
  }
  return r.json();
}

export function getPreanalysisReportPdfUrl(caseId, orientation = "portrait", action = "download") {
  return `${getApiBase()}/api/cases/${caseId}/preanalysis-report/pdf?orientation=${orientation}&action=${action}`;
}

export function getTechnicalDossierPdfUrl(caseId, action = "download") {
  return `${getApiBase()}/api/cases/${caseId}/preanalysis-report/dossier-pdf?action=${action}`;
}

export function getAuditExportUrl(caseId, format = "json") {
  return `${getApiBase()}/api/cases/${caseId}/preanalysis-report/audit-export?format=${format}`;
}

// ---------- Chat e Assistente AI di Pratica ----------
export async function getCaseChat(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/chat`, { cache: "no-store" });
  if (!r.ok) return { total: 0, messages: [] };
  return r.json();
}

export async function sendCaseChatMessage(caseId, message) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message }),
    cache: "no-store",
  });
  if (!r.ok) {
    const err = await r.json().catch(() => ({}));
    throw new Error(err.detail || "Errore durante l'invio del messaggio all'AI");
  }
  return r.json();
}

export async function streamCaseChatMessage(caseId, message, { onDelta, onDone, onError }) {
  try {
    const response = await apiFetch(`${getApiBase()}/api/cases/${caseId}/chat/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
      cache: "no-store",
    });

    if (!response.ok) {
      const err = await response.json().catch(() => ({}));
      throw new Error(err.detail || `Errore HTTP ${response.status}`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const lines = buffer.split("\n");
      buffer = lines.pop() || "";

      for (const line of lines) {
        const trimmed = line.trim();
        if (trimmed.startsWith("data: ")) {
          const jsonStr = trimmed.slice(6).trim();
          if (!jsonStr) continue;
          try {
            const data = JSON.parse(jsonStr);
            if (data.type === "delta" && data.delta) {
              onDelta(data.delta);
            } else if (data.type === "done") {
              onDone(data);
            } else if (data.type === "error") {
              onError(new Error(data.error));
            }
          } catch (e) {
            console.warn("Parse error SSE chunk:", e);
          }
        }
      }
    }
  } catch (err) {
    onError(err);
  }
}

export async function clearCaseChat(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/chat`, {
    method: "DELETE",
    cache: "no-store",
  });
  if (!r.ok) return { success: false };
  return r.json();
}

// ---------- Classificazione tridimensionale & Gate 0 (Fase 1 Protocolli A/B) ----------
export async function getProtocolAssessment(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/protocol-assessment`, {
    cache: "no-store",
  });
  if (!r.ok) {
    let detail = "Errore caricamento inquadramento metodologico";
    try { detail = (await r.json()).detail || detail; } catch {}
    throw new Error(detail);
  }
  return r.json();
}

export async function confirmCaseProtocol(caseId, payload) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/protocol-confirmation`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) {
    let detail = "Errore salvataggio conferma protocollo";
    try { detail = (await r.json()).detail || detail; } catch {}
    throw new Error(detail);
  }
  return r.json();
}

// ---------- Autenticazione Locale & Utenti (Fase 9A) ----------
export async function getBootstrapStatus() {
  const r = await apiFetch(`${getApiBase()}/api/auth/bootstrap-status`, { cache: "no-store" });
  if (!r.ok) return { needs_bootstrap: false, bootstrap_required: false, auth_enforced: false, users_count: 0 };
  return r.json();
}

export async function bootstrapAdmin(payload) {
  const r = await apiFetch(`${getApiBase()}/api/auth/bootstrap`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Errore creazione primo amministratore"));
  const data = await r.json();
  if (data?.access_token) setUserToken(data.access_token);
  return data;
}

export async function loginUser(payload) {
  const r = await apiFetch(`${getApiBase()}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Credenziali non valide"));
  const data = await r.json();
  if (data?.access_token) setUserToken(data.access_token);
  return data;
}

export async function logoutUser() {
  try {
    await apiFetch(`${getApiBase()}/api/auth/logout`, { method: "POST" });
  } finally {
    clearUserToken();
  }
}

export async function getCurrentUser() {
  const r = await apiFetch(`${getApiBase()}/api/auth/me`, { cache: "no-store" });
  if (r.status === 401) return { authenticated: false, status: 401 };
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Errore verifica sessione"));
  return r.json();
}

export async function changePassword(payload) {
  const r = await apiFetch(`${getApiBase()}/api/auth/change-password`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Errore cambio password"));
  return r.json();
}

export async function listUsers() {
  const r = await apiFetch(`${getApiBase()}/api/auth/users`, { cache: "no-store" });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Accesso negato o errore elenco utenti"));
  return r.json();
}

export async function createUser(payload) {
  const r = await apiFetch(`${getApiBase()}/api/auth/users`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Errore creazione utente"));
  return r.json();
}

export async function updateUser(userId, payload) {
  const r = await apiFetch(`${getApiBase()}/api/auth/users/${userId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Errore aggiornamento utente"));
  return r.json();
}

// ---------- Anagrafiche Riusabili (Subject), Upload Batch & Orchestratore (Fase 8 / 9B) ----------
export async function listSubjects(q = "") {
  const qs = q ? `?q=${encodeURIComponent(q)}` : "";
  const r = await apiFetch(`${getApiBase()}/api/subjects${qs}`, { cache: "no-store" });
  if (!r.ok) return [];
  return r.json();
}

export async function createSubject(payload) {
  const r = await apiFetch(`${getApiBase()}/api/subjects`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Errore salvataggio anagrafica"));
  return r.json();
}

export async function updateSubject(subjectId, payload) {
  const r = await apiFetch(`${getApiBase()}/api/subjects/${subjectId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Errore aggiornamento anagrafica"));
  return r.json();
}

export async function patchCase(caseId, payload) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Errore aggiornamento pratica"));
  return r.json();
}

export async function uploadDocumentsBatch(caseId, files, docType = "") {
  const fd = new FormData();
  for (const f of files) {
    fd.append("files", f);
  }
  if (docType) fd.append("doc_type", docType);
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/documents/batch`, {
    method: "POST",
    body: fd,
  });
  if (!r.ok) throw new Error(await _readErrorDetail(r, `Errore caricamento multiplo (${r.status})`));
  return r.json();
}

export async function getCaseWorkspace(caseId, refresh = false) {
  const qs = refresh ? "?refresh=true" : "";
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/workspace${qs}`, { cache: "no-store" });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Errore caricamento workspace pratica"));
  return r.json();
}

export async function runAutonomousAnalysis(caseId, payload = {}) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/run-autonomous-analysis`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Errore esecuzione analisi automatica"));
  return r.json();
}

export async function clarifyCase(caseId, payload) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/clarify`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Errore salvataggio chiarimento"));
  return r.json();
}

export async function listUnifiedDossiers(caseId) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/unified-dossier/versions`, { cache: "no-store" });
  if (!r.ok) return [];
  return r.json();
}

export async function getUnifiedDossier(caseId, version) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/unified-dossier/${version}`, { cache: "no-store" });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Errore caricamento snapshot Dossier Unico"));
  return r.json();
}

export async function submitHumanApproval(caseId, version, payload) {
  const r = await apiFetch(`${getApiBase()}/api/cases/${caseId}/unified-dossier/${version}/human-approval`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Errore registrazione approvazione professionale"));
  return r.json();
}

export async function getCciiReviewPack() {
  const r = await apiFetch(`${getApiBase()}/api/ccii/review-pack`, { cache: "no-store" });
  if (!r.ok) throw new Error(await _readErrorDetail(r, "Errore caricamento schede CCII"));
  return r.json();
}
