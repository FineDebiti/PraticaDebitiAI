"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  clarifyCase,
  deleteDoc,
  docFileUrl,
  getCaseWorkspace,
  getCciiReviewPack,
  getCurrentUser,
  openAuthenticatedBlob,
  patchCase,
  runAutonomousAnalysis,
  submitHumanApproval,
  uploadDocumentsBatch,
} from "../api";

const PHASE_TABS = [
  { id: "A", label: "A · Anagrafica", icon: "badge" },
  { id: "B", label: "B · Documentazione", icon: "upload_file" },
  { id: "C", label: "C · Analisi automatica", icon: "auto_awesome" },
  { id: "D", label: "D · Controlli", icon: "fact_check" },
  { id: "E", label: "E · Risultati e Firma", icon: "verified" },
  { id: "F", label: "F · Aggiornamento e Storico", icon: "history" },
];

const DOC_STATUS_LABELS = {
  caricato: { label: "In coda", tone: "info" },
  in_elaborazione: { label: "Analisi in corso", tone: "info" },
  analizzato: { label: "Estratto", tone: "warn" },
  normalizzato: { label: "Acquisito e verificato", tone: "ok" },
  elaborato: { label: "Acquisito e verificato", tone: "ok" },
  errore: { label: "Non leggibile / Errore", tone: "danger" },
};

const CONTROL_BUCKETS = [
  { key: "verificati", label: "Verificati", tone: "ok" },
  { key: "stimati", label: "Stimati", tone: "warn" },
  { key: "mancanti", label: "Mancanti", tone: "neutral" },
  { key: "non_riconciliati", label: "Non riconciliati", tone: "danger" },
  { key: "contestati", label: "Contestati", tone: "warn" },
];

const PUB_LABELS = {
  BOZZA_INTERNA_NON_APPROVATA: { label: "Bozza interna non approvata", tone: "warn" },
  APPROVATO_USO_INTERNO_NON_AUTENTICATO: { label: "Approvato uso interno", tone: "info" },
  APPROVATO_INTERNO_AUTENTICATO: { label: "Approvato uso interno (autenticato)", tone: "info" },
  APPROVATO_CON_CONSEGNA_CLIENTE: { label: "Approvato per consegna cliente", tone: "ok" },
  RESPINTO_DA_INTEGRARE: { label: "Respinto — da integrare", tone: "danger" },
  SUPERATO_DA_FONTI_AGGIORNATE: { label: "Superato da nuovi documenti", tone: "warn" },
};

export default function CaseWorkspaceAtoF({ caseId }) {
  const [ws, setWs] = useState(null);
  const [user, setUser] = useState(null);
  const [activePhase, setActivePhase] = useState("A");
  const [activeControlTab, setActiveControlTab] = useState("verificati");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [infoMsg, setInfoMsg] = useState("");

  // Fase A — campi organizzativi modificabili
  const [editStatus, setEditStatus] = useState("nuova");
  const [editPriority, setEditPriority] = useState("media");
  const [editReferent, setEditReferent] = useState("");
  const [editDeadline, setEditDeadline] = useState("");

  // Fase E — firma / approvazione professionale & review pack CCII
  const [profName, setProfName] = useState("");
  const [profSummary, setProfSummary] = useState("");
  const [clientNote, setClientNote] = useState("");
  const [dataConfirmed, setDataConfirmed] = useState(false);
  const [cciiAck, setCciiAck] = useState(false);
  const [allowClientDelivery, setAllowClientDelivery] = useState(true);
  const [ackCodes, setAckCodes] = useState([]);
  const [showCciiPack, setShowCciiPack] = useState(false);
  const [cciiPack, setCciiPack] = useState(null);

  const loadWorkspace = useCallback(async () => {
    if (!caseId) return;
    try {
      const [data, me] = await Promise.all([
        getCaseWorkspace(caseId, false),
        getCurrentUser().catch(() => null),
      ]);
      setWs(data);
      setUser(me);
      setEditStatus(data.status || "nuova");
      setEditPriority(data.priority || "media");
      setEditReferent(data.referent || "");
      setEditDeadline(data.next_deadline || "");
      if (me?.full_name || me?.username) {
        setProfName((prev) => prev || me.full_name || me.username || "");
      }
      const anomalies = data?.phase_e_risultati?.blocking_anomalies || [];
      setAckCodes(anomalies.map((a) => a.code).filter(Boolean));
      setErr("");
    } catch (e) {
      setErr(e?.message || "Impossibile caricare la pratica.");
    } finally {
      setLoading(false);
    }
  }, [caseId]);

  useEffect(() => {
    loadWorkspace();
  }, [loadWorkspace]);

  // Polling automatico leggero finché ci sono documenti in elaborazione
  useEffect(() => {
    const inProg = ws?.phase_b_documentazione?.in_progress || 0;
    if (inProg <= 0) return;
    const t = window.setInterval(() => {
      loadWorkspace();
    }, 3500);
    return () => window.clearInterval(t);
  }, [ws?.phase_b_documentazione?.in_progress, loadWorkspace]);

  async function handleSaveMeta(e) {
    e.preventDefault();
    setBusy(true);
    setErr("");
    setInfoMsg("");
    try {
      await patchCase(caseId, {
        status: editStatus,
        priority: editPriority,
        referent: editReferent,
        next_deadline: editDeadline,
      });
      await loadWorkspace();
      setInfoMsg("Dati pratica aggiornati e tracciati nel registro storico.");
    } catch (e2) {
      setErr(e2?.message || "Errore salvataggio pratica.");
    } finally {
      setBusy(false);
    }
  }

  async function handleBatchUpload(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    setBusy(true);
    setErr("");
    setInfoMsg("");
    try {
      const res = await uploadDocumentsBatch(caseId, files);
      setInfoMsg(
        `Caricati ${res.uploaded || 0} nuovi documenti` +
          (res.duplicates ? ` (${res.duplicates} duplicati già presenti ignorati).` : ".")
      );
      await loadWorkspace();
    } catch (e2) {
      setErr(e2?.message || "Errore durante il caricamento documenti.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteDoc(doc) {
    if (!window.confirm(`Rimuovere il documento "${doc.original_filename}"?`)) return;
    setBusy(true);
    setErr("");
    try {
      await deleteDoc(caseId, doc.id);
      await loadWorkspace();
    } catch (e2) {
      setErr(e2?.message || "Errore rimozione documento.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRunAnalysis(forceRegenerate = false) {
    setBusy(true);
    setErr("");
    setInfoMsg("");
    try {
      const res = await runAutonomousAnalysis(caseId, {
        include_qwen: true,
        force_regenerate: forceRegenerate,
      });
      if (res?.workspace) setWs(res.workspace);
      const qwenWarn = res?.execution?.qwen_degraded
        ? " Nota: assistente AI locale offline, preanalisi deterministica completata regolarmente."
        : "";
      setInfoMsg(
        res?.execution?.snapshot_generated
          ? `Generata nuova versione v${res.execution.latest_version} della preanalisi.${qwenWarn}`
          : `Analisi allineata alle fonti correnti.${qwenWarn}`
      );
    } catch (e2) {
      setErr(e2?.message || "Errore esecuzione analisi.");
    } finally {
      setBusy(false);
    }
  }

  async function handleClarify(patch) {
    setBusy(true);
    setErr("");
    setInfoMsg("");
    try {
      const updated = await clarifyCase(caseId, patch);
      setWs(updated);
      setInfoMsg("Chiarimento registrato e preanalisi aggiornata.");
    } catch (e2) {
      setErr(e2?.message || "Errore salvataggio chiarimento.");
    } finally {
      setBusy(false);
    }
  }

  async function handleOpenArtifact(path, download, fallbackName) {
    setErr("");
    try {
      await openAuthenticatedBlob(path, { download, filename: fallbackName });
    } catch (e2) {
      setErr(e2?.message || "Impossibile aprire il documento richiesto.");
    }
  }

  async function handleApprove(decision) {
    const ver = ws?.phase_e_risultati?.latest_version;
    const sha = ws?.phase_e_risultati?.dossier_sha256;
    if (!ver || !sha) return;
    setBusy(true);
    setErr("");
    setInfoMsg("");
    try {
      await submitHumanApproval(caseId, ver, {
        professionista_dichiarato: profName.trim() || user?.full_name || user?.username || "Professionista",
        decision,
        expected_dossier_sha256: sha,
        anomalies_acknowledged_codes: ackCodes,
        anomalies_notes: "Verifica istruttoria su anomalie rilevate",
        documented_data_confirmed: dataConfirmed,
        documented_data_notes: "Conferma dati su documentazione acquisita",
        professional_summary: profSummary.trim(),
        preliminary_conclusions_note: clientNote.trim() || null,
        ccii_pending_acknowledged: cciiAck,
        request_client_delivery_authorization:
          decision === "APPROVATO_CON_IDENTITA_AUTENTICATA" && allowClientDelivery,
      });
      await loadWorkspace();
      setInfoMsg(
        decision === "RESPINTO_DA_INTEGRARE"
          ? "Versione respinta per integrazione documentale."
          : "Approvazione professionale registrata con tracciabilità dell'identità."
      );
    } catch (e2) {
      setErr(e2?.message || "Impossibile registrare l'approvazione.");
    } finally {
      setBusy(false);
    }
  }

  async function toggleCciiPack() {
    if (!showCciiPack && !cciiPack) {
      try {
        const pack = await getCciiReviewPack();
        setCciiPack(pack);
      } catch (e2) {
        setErr(e2?.message || "Impossibile caricare le schede istruttorie CCII.");
        return;
      }
    }
    setShowCciiPack((v) => !v);
  }

  if (loading) {
    return <div className="pd-card">Caricamento flusso operativo della pratica...</div>;
  }

  if (!ws) {
    return <div className="pd-card pd-badge--danger">{err || "Pratica non disponibile."}</div>;
  }

  const phaseA = ws.phase_a_anagrafica || {};
  const phaseB = ws.phase_b_documentazione || {};
  const phaseC = ws.phase_c_analisi_automatica || {};
  const phaseD = ws.phase_d_controlli || {};
  const phaseE = ws.phase_e_risultati || {};
  const phaseF = ws.phase_f_versioni || {};

  const canSignApproval = Boolean(
    user?.authenticated && (user.role === "Amministratore" || user.role === "Professionista")
  );
  const pubMeta = PUB_LABELS[phaseE.publication_status] || PUB_LABELS.BOZZA_INTERNA_NON_APPROVATA;
  const controlItems = phaseD[activeControlTab] || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      {/* HEADER COMPATTO PRATICA */}
      <div className="pd-page-head" style={{ marginBottom: 0 }}>
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <Link href="/" className="pd-btn pd-btn--ghost" style={{ padding: "4px 8px" }}>
              ← Pratiche
            </Link>
            <h1 className="pd-h1" style={{ margin: 0 }}>
              #{ws.case_code} — {phaseA.display_name}
            </h1>
            <span className={`pd-badge pd-badge--${pubMeta.tone}`}>{pubMeta.label}</span>
          </div>
          <p style={{ marginTop: 6 }}>
            CF/P.IVA: <strong>{phaseA.tax_code || "Dato non disponibile"}</strong>
            {phaseA.vat ? ` · P.IVA ${phaseA.vat}` : ""}
            {" · "}
            Inquadramento rilevato: <strong>{phaseA.classification_label}</strong>
          </p>
        </div>

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <Link href={`/pratiche/${caseId}/scheda`} className="pd-btn pd-btn--secondary">
            <span className="material-symbols-outlined">table_view</span>
            Dettaglio analitico
          </Link>
          <button
            type="button"
            className="pd-btn pd-btn--primary"
            disabled={busy}
            onClick={() => handleRunAnalysis(false)}
          >
            <span className="material-symbols-outlined">sync</span>
            {busy ? "Elaborazione..." : "Aggiorna analisi"}
          </button>
        </div>
      </div>

      {err && <div className="pd-badge pd-badge--danger">{err}</div>}
      {infoMsg && <div className="pd-badge pd-badge--ok">{infoMsg}</div>}

      {/* BARRA LINEARE 6 FASI (A -> F) */}
      <div className="pd-card pd-card--tight">
        <div className="pd-segmented" role="tablist" aria-label="Fasi operative A-F" style={{ flexWrap: "wrap" }}>
          {PHASE_TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={activePhase === t.id}
              onClick={() => setActivePhase(t.id)}
              style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: 16 }}>{t.icon}</span>
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* A · ANAGRAFICA */}
      {activePhase === "A" && (
        <section className="pd-card" aria-label="Fase A Anagrafica">
          <div className="pd-card__head">
            <h2 className="pd-card__title">A · Anagrafica e Inquadramento Soggetto</h2>
            <span className="pd-badge pd-badge--info">{phaseA.classification_label}</span>
          </div>
          <div className="pd-grid pd-grid--3" style={{ marginTop: 12 }}>
            <div>
              <div className="pd-faint" style={{ fontSize: 12 }}>Intestatario / Debitore</div>
              <strong>{phaseA.display_name}</strong>
            </div>
            <div>
              <div className="pd-faint" style={{ fontSize: 12 }}>Regime contabile rilevato</div>
              <strong>{phaseA.accounting_regime_label || "Dato non disponibile"}</strong>
            </div>
            <div>
              <div className="pd-faint" style={{ fontSize: 12 }}>Dimensione aziendale CCII</div>
              <strong>{phaseA.ccii_size_label || "In attesa di bilancio"}</strong>
            </div>
          </div>

          <form onSubmit={handleSaveMeta} className="pd-grid pd-grid--4" style={{ gap: 12, marginTop: 18, paddingTop: 16, borderTop: "1px solid var(--pd-border)" }}>
            <label className="pd-field">
              <span className="pd-field__label">Stato lavorazione</span>
              <select className="pd-select" value={editStatus} onChange={(e) => setEditStatus(e.target.value)}>
                <option value="nuova">Nuova</option>
                <option value="in_lavorazione">In lavorazione</option>
                <option value="in_revisione">In revisione</option>
                <option value="completata">Completata</option>
              </select>
            </label>
            <label className="pd-field">
              <span className="pd-field__label">Priorità</span>
              <select className="pd-select" value={editPriority} onChange={(e) => setEditPriority(e.target.value)}>
                <option value="bassa">Bassa</option>
                <option value="media">Media</option>
                <option value="alta">Alta</option>
              </select>
            </label>
            <label className="pd-field">
              <span className="pd-field__label">Referente di Studio</span>
              <input className="pd-input" value={editReferent} onChange={(e) => setEditReferent(e.target.value)} placeholder="es. Avv. Rossi" />
            </label>
            <label className="pd-field">
              <span className="pd-field__label">Prossima scadenza</span>
              <input className="pd-input" type="date" value={editDeadline} onChange={(e) => setEditDeadline(e.target.value)} />
            </label>
            <div>
              <button type="submit" className="pd-btn pd-btn--primary" disabled={busy}>Salva dati pratica</button>
            </div>
          </form>
        </section>
      )}

      {/* B · DOCUMENTAZIONE */}
      {activePhase === "B" && (
        <section className="pd-card" aria-label="Fase B Documentazione">
          <div className="pd-card__head">
            <div>
              <h2 className="pd-card__title">B · Caricamento e Stato Documentazione</h2>
              <p className="pd-card__subtitle">
                Carica uno o più file PDF o immagini: il sistema riconosce automaticamente i documenti ed evita duplicati.
              </p>
            </div>
            <label className="pd-btn pd-btn--primary" style={{ cursor: "pointer" }}>
              <span className="material-symbols-outlined">upload_file</span>
              {busy ? "Caricamento..." : "Carica documenti (multipli)"}
              <input
                type="file"
                multiple
                accept=".pdf,.png,.jpg,.jpeg,.tiff"
                style={{ display: "none" }}
                onChange={(e) => handleBatchUpload(e.target.files)}
              />
            </label>
          </div>

          {Array.isArray(phaseB.missing_essential) && phaseB.missing_essential.length > 0 && (
            <div style={{ marginTop: 12, padding: 12, borderRadius: 8, background: "var(--pd-warn-bg)", border: "1px solid var(--pd-border)" }}>
              <strong style={{ fontSize: 13 }}>Documenti essenziali mancanti o ancora da completare:</strong>
              <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: 13 }}>
                {phaseB.missing_essential.map((m, i) => <li key={i}>{m}</li>)}
              </ul>
            </div>
          )}

          <div className="pd-table-wrap" style={{ marginTop: 14 }}>
            <table className="pd-table">
              <thead>
                <tr>
                  <th>Documento</th>
                  <th>Tipologia rilevata</th>
                  <th>Stato elaborazione</th>
                  <th className="pd-num">Azioni</th>
                </tr>
              </thead>
              <tbody>
                {(phaseB.documents || []).length === 0 && (
                  <tr><td colSpan={4}>Nessun documento caricato. Usa il pulsante in alto per iniziare.</td></tr>
                )}
                {(phaseB.documents || []).map((d) => {
                  const st = DOC_STATUS_LABELS[d.status] || { label: d.status, tone: "neutral" };
                  return (
                    <tr key={d.id}>
                      <td>
                        <button
                          type="button"
                          onClick={() => handleOpenArtifact(docFileUrl(caseId, d.id), false, d.original_filename)}
                          style={{ background: "none", border: 0, padding: 0, cursor: "pointer", fontWeight: 700, color: "var(--pd-primary)", textAlign: "left" }}
                        >
                          {d.original_filename}
                        </button>
                        {d.error && <div className="pd-badge pd-badge--danger" style={{ marginTop: 4 }}>{d.error}</div>}
                      </td>
                      <td>{String(d.doc_type || "da_classificare").replace(/_/g, " ")}</td>
                      <td><span className={`pd-badge pd-badge--${st.tone}`}>{st.label}</span></td>
                      <td className="pd-num">
                        <button
                          type="button"
                          className="pd-btn pd-btn--ghost"
                          onClick={() => handleOpenArtifact(docFileUrl(caseId, d.id), false, d.original_filename)}
                          title="Apri originale"
                        >
                          <span className="material-symbols-outlined">open_in_new</span>
                        </button>
                        <button
                          type="button"
                          className="pd-btn pd-btn--ghost-danger"
                          onClick={() => handleDeleteDoc(d)}
                          title="Elimina documento"
                        >
                          <span className="material-symbols-outlined">delete</span>
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* C · ANALISI AUTOMATICA */}
      {activePhase === "C" && (
        <section className="pd-card" aria-label="Fase C Analisi automatica">
          <div className="pd-card__head">
            <h2 className="pd-card__title">C · Analisi Automatica e Chiarimenti Fattuali</h2>
            <button type="button" className="pd-btn pd-btn--primary" disabled={busy} onClick={() => handleRunAnalysis(true)}>
              <span className="material-symbols-outlined">play_arrow</span>
              Rielabora snapshot completo
            </button>
          </div>

          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 12 }}>
            <span className="pd-badge pd-badge--info">
              Livello di evidenza: {String(phaseC.conclusivity_level || "Preliminare").replace(/_/g, " ")}
            </span>
            <span className="pd-badge pd-badge--neutral">
              Assistente AI locale: {phaseC.ai_status || "NON ESEGUITO"}
            </span>
          </div>

          <p style={{ marginTop: 12, fontSize: 13.5, color: "var(--pd-text-muted)" }}>{phaseC.ccii_notice}</p>

          {(phaseC.clarifications_needed || []).length > 0 ? (
            <div style={{ marginTop: 16, padding: 14, borderRadius: 8, background: "var(--pd-surface-low)", border: "1px solid var(--pd-border)" }}>
              <strong>Chiarimenti richiesti per completare l'inquadramento</strong>
              <div style={{ display: "flex", flexDirection: "column", gap: 14, marginTop: 10 }}>
                {phaseC.clarifications_needed.map((c) => (
                  <div key={c.field}>
                    <div style={{ fontWeight: 600, fontSize: 14 }}>{c.title}</div>
                    <div style={{ fontSize: 12.5, color: "var(--pd-text-muted)", marginBottom: 8 }}>{c.description}</div>
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      {(c.options || []).map((opt) => (
                        <button
                          key={opt.value}
                          type="button"
                          className="pd-btn pd-btn--secondary"
                          disabled={busy}
                          onClick={() =>
                            handleClarify(
                              c.field === "legal_form"
                                ? { legal_form_profile: opt.value }
                                : { accounting_regime: opt.value }
                            )
                          }
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <div className="pd-badge pd-badge--ok" style={{ marginTop: 12 }}>
              Nessun chiarimento ambiguo richiesto allo stato dei documenti.
            </div>
          )}
        </section>
      )}

      {/* D · CONTROLLI */}
      {activePhase === "D" && (
        <section className="pd-card" aria-label="Fase D Controlli">
          <div className="pd-card__head">
            <h2 className="pd-card__title">D · Controlli su Esposizioni, Dati e Anomalie</h2>
          </div>

          <div className="pd-segmented" role="tablist" style={{ marginTop: 10, flexWrap: "wrap" }}>
            {CONTROL_BUCKETS.map((b) => {
              const cnt = phaseD?.counts?.[b.key] ?? (phaseD[b.key] || []).length;
              return (
                <button
                  key={b.key}
                  type="button"
                  role="tab"
                  aria-selected={activeControlTab === b.key}
                  onClick={() => setActiveControlTab(b.key)}
                >
                  {b.label} ({cnt})
                </button>
              );
            })}
          </div>

          <div className="pd-table-wrap" style={{ marginTop: 14 }}>
            <table className="pd-table">
              <thead>
                <tr>
                  <th>Voce / Indicatore</th>
                  <th>Valore rilevato</th>
                  <th>Periodo</th>
                  <th>Fonti e note</th>
                </tr>
              </thead>
              <tbody>
                {controlItems.length === 0 && (
                  <tr><td colSpan={4}>Nessun elemento in questa categoria.</td></tr>
                )}
                {controlItems.map((item, idx) => (
                  <tr key={`${item.code}-${idx}`}>
                    <td><strong>{item.label}</strong></td>
                    <td>{item.display_value || "Dato non disponibile"}</td>
                    <td>{item.period || "—"}</td>
                    <td style={{ fontSize: 12.5, color: "var(--pd-text-muted)" }}>
                      {Array.isArray(item.sources) && item.sources.length > 0 ? item.sources.join(", ") : "Fascicolo"}
                      {item.notes ? ` · ${item.notes}` : ""}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* E · RISULTATI E FIRMA PROFESSIONALE */}
      {activePhase === "E" && (
        <section className="pd-card" aria-label="Fase E Risultati e Approvazione">
          <div className="pd-card__head">
            <div>
              <h2 className="pd-card__title">E · Risultati, Relazioni PDF e Approvazione Professionale</h2>
              <p className="pd-card__subtitle">
                {phaseE.has_snapshot
                  ? `Snapshot corrente v${phaseE.latest_version} — stato fonti: ${phaseE.source_state_current_match ? "Aggiornato" : "Superato da modifiche recenti"}`
                  : "Nessuna versione generata: avvia l'analisi dalla fase C."}
              </p>
            </div>
            <button type="button" className="pd-btn pd-btn--secondary" onClick={toggleCciiPack}>
              <span className="material-symbols-outlined">gavel</span>
              {showCciiPack ? "Nascondi Schede CCII" : "Consulta 14 Schede CCII (solo lettura)"}
            </button>
          </div>

          {phaseE.has_snapshot && (
            <>
              <p style={{ marginTop: 12, fontSize: 14 }}>{phaseE.preliminary_summary}</p>

              <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 14 }}>
                <button
                  type="button"
                  className="pd-btn pd-btn--primary"
                  onClick={() =>
                    handleOpenArtifact(
                      `/api/cases/${caseId}/unified-dossier/${phaseE.latest_version}/technical-pdf?action=download`,
                      true,
                      `Dossier_Tecnico_${ws.case_code}_v${phaseE.latest_version}.pdf`
                    )
                  }
                >
                  <span className="material-symbols-outlined">picture_as_pdf</span>
                  Dossier Tecnico Completo (PDF)
                </button>
                <button
                  type="button"
                  className="pd-btn pd-btn--secondary"
                  onClick={() =>
                    handleOpenArtifact(
                      `/api/cases/${caseId}/unified-dossier/${phaseE.latest_version}/client-pdf?mode=draft&action=download`,
                      true,
                      `Relazione_Cliente_${ws.case_code}_v${phaseE.latest_version}_BOZZA.pdf`
                    )
                  }
                >
                  <span className="material-symbols-outlined">draft</span>
                  Bozza Cliente (PDF con filigrana)
                </button>
                <button
                  type="button"
                  className="pd-btn pd-btn--primary"
                  disabled={!phaseE.client_release_authorized || !phaseE.source_state_current_match}
                  title={
                    phaseE.client_release_authorized && phaseE.source_state_current_match
                      ? "Scarica la Relazione Cliente Finale approvata"
                      : "Richiede approvazione autenticata del Professionista sullo snapshot corrente"
                  }
                  onClick={() =>
                    handleOpenArtifact(
                      `/api/cases/${caseId}/unified-dossier/${phaseE.latest_version}/client-pdf?mode=final&action=download`,
                      true,
                      `Relazione_Cliente_${ws.case_code}_v${phaseE.latest_version}_FINALE.pdf`
                    )
                  }
                >
                  <span className="material-symbols-outlined">verified</span>
                  Relazione Cliente Finale (PDF)
                </button>
              </div>

              {/* PANNELLO APPROVAZIONE PROFESSIONALE */}
              <div style={{ marginTop: 20, padding: 16, borderRadius: 8, border: "1px solid var(--pd-border)", background: "var(--pd-surface-low)" }}>
                <h3 style={{ margin: "0 0 8px", fontSize: 16, color: "var(--pd-primary)" }}>
                  Validazione e Firma del Professionista
                </h3>
                {!canSignApproval ? (
                  <p style={{ margin: 0, fontSize: 13.5, color: "var(--pd-text-muted)" }}>
                    L'approvazione finale e lo sblocco della Relazione Cliente richiedono autenticazione personale con ruolo <strong>Professionista</strong> o <strong>Amministratore</strong>.
                  </p>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                    <label className="pd-field">
                      <span className="pd-field__label">Professionista firmatario</span>
                      <input className="pd-input" value={profName} onChange={(e) => setProfName(e.target.value)} placeholder="Nome e titolo professionista" />
                    </label>
                    <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13.5 }}>
                      <input type="checkbox" checked={dataConfirmed} onChange={(e) => setDataConfirmed(e.target.checked)} />
                      Confermo la corrispondenza dei dati documentati estratti rispetto agli atti acquisiti.
                    </label>
                    <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13.5 }}>
                      <input type="checkbox" checked={cciiAck} onChange={(e) => setCciiAck(e.target.checked)} />
                      Prendo atto che le 14 regole CCII restano in stato PENDING_APPROVAL e non sono attive automaticamente.
                    </label>
                    <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13.5 }}>
                      <input type="checkbox" checked={allowClientDelivery} onChange={(e) => setAllowClientDelivery(e.target.checked)} />
                      Autorizza l'emissione del PDF finale consegnabile al cliente per questa versione v{phaseE.latest_version}.
                    </label>
                    <label className="pd-field">
                      <span className="pd-field__label">Valutazione sintetica professionale (obbligatoria)</span>
                      <textarea className="pd-input" rows={3} value={profSummary} onChange={(e) => setProfSummary(e.target.value)} placeholder="Inserisci valutazione professionale..." />
                    </label>
                    <label className="pd-field">
                      <span className="pd-field__label">Note conclusive per il cliente (opzionale)</span>
                      <textarea className="pd-input" rows={2} value={clientNote} onChange={(e) => setClientNote(e.target.value)} placeholder="Prossimi passi condivisi con il cliente..." />
                    </label>
                    <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                      <button
                        type="button"
                        className="pd-btn pd-btn--primary"
                        disabled={busy || !phaseE.source_state_current_match}
                        onClick={() => handleApprove("APPROVATO_CON_IDENTITA_AUTENTICATA")}
                      >
                        Approva con identità autenticata
                      </button>
                      <button
                        type="button"
                        className="pd-btn pd-btn--ghost-danger"
                        disabled={busy}
                        onClick={() => handleApprove("RESPINTO_DA_INTEGRARE")}
                      >
                        Respingi per integrazione
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </>
          )}

          {showCciiPack && cciiPack && (
            <div style={{ marginTop: 18, paddingTop: 14, borderTop: "1px solid var(--pd-border)" }}>
              <strong>Schede normative CCII — Istruttoria Fase 7 ({cciiPack.pending_approval_count}/{cciiPack.total_rules} in attesa validazione legale)</strong>
              <div className="pd-table-wrap" style={{ marginTop: 10 }}>
                <table className="pd-table">
                  <thead>
                    <tr>
                      <th>Codice</th>
                      <th>Istituto CCII</th>
                      <th>Riferimento</th>
                      <th>Stato</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(cciiPack.rules || []).map((r) => (
                      <tr key={r.rule_code}>
                        <td><strong>{r.rule_code}</strong></td>
                        <td>{r.procedure_or_instrument}</td>
                        <td>{r.normative_reference}</td>
                        <td><span className="pd-badge pd-badge--warn">{r.professional_approval_status}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </section>
      )}

      {/* F · AGGIORNAMENTO E STORICO VERSIONI */}
      {activePhase === "F" && (
        <section className="pd-card" aria-label="Fase F Storico Versioni">
          <div className="pd-card__head">
            <h2 className="pd-card__title">F · Aggiornamento e Storico Versioni Immutabili</h2>
          </div>
          <div className="pd-table-wrap" style={{ marginTop: 12 }}>
            <table className="pd-table">
              <thead>
                <tr>
                  <th>Versione</th>
                  <th>Data valutazione</th>
                  <th>Stato pubblicazione</th>
                  <th>Fonti correnti</th>
                  <th className="pd-num">Esporta</th>
                </tr>
              </thead>
              <tbody>
                {(phaseF.versions || []).length === 0 && (
                  <tr><td colSpan={5}>Nessuna versione salvata nello storico.</td></tr>
                )}
                {(phaseF.versions || []).map((v) => (
                  <tr key={v.version}>
                    <td><strong>v{v.version}</strong></td>
                    <td>{v.assessment_date}</td>
                    <td>{PUB_LABELS[v.publication_status]?.label || v.publication_status}</td>
                    <td>
                      <span className={`pd-badge pd-badge--${v.source_state_current_match ? "ok" : "warn"}`}>
                        {v.source_state_current_match ? "Allineato" : "Superato da aggiornamenti"}
                      </span>
                    </td>
                    <td className="pd-num">
                      <button
                        type="button"
                        className="pd-btn pd-btn--secondary"
                        style={{ fontSize: 12, padding: "4px 8px" }}
                        onClick={() =>
                          handleOpenArtifact(
                            `/api/cases/${caseId}/unified-dossier/${v.version}/technical-pdf?action=download`,
                            true,
                            `Dossier_Tecnico_${ws.case_code}_v${v.version}.pdf`
                          )
                        }
                      >
                        PDF Tecnico
                      </button>{" "}
                      <button
                        type="button"
                        className="pd-btn pd-btn--ghost"
                        style={{ fontSize: 12, padding: "4px 8px" }}
                        onClick={() =>
                          handleOpenArtifact(
                            `/api/cases/${caseId}/unified-dossier/${v.version}/export-json`,
                            true,
                            `Dossier_${ws.case_code}_v${v.version}.json`
                          )
                        }
                      >
                        JSON
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
