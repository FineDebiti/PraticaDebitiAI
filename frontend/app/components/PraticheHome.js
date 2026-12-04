"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { createCase, deleteCase, listCases, listEmbedCases, listSubjects } from "../api";

export const STATUS_TONE = {
  completata: "ok",
  completato: "ok",
  pronto_export: "ok",
  "pronto export": "ok",
  in_lavorazione: "warn",
  "in lavorazione": "warn",
  incompleta: "warn",
  da_verificare: "warn",
  "da verificare": "warn",
  critica: "danger",
  critico: "danger",
  caricamento: "info",
};

export function statusLabel(value) {
  return String(value || "").replace(/_/g, " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

export function StatusBadge({ status }) {
  const key = (status || "incompleta").toLowerCase();
  const tone = STATUS_TONE[key] || "neutral";
  return <span className={`pd-badge pd-badge--${tone}`}>{statusLabel(status || "incompleta")}</span>;
}

export function Kpi({ label, value, note, tone }) {
  return (
    <div className="pd-kpi">
      <div className="pd-kpi__label">{label}</div>
      <div className="pd-kpi__value" style={tone === "accent" ? { color: "var(--pd-accent)" } : undefined}>{value}</div>
      <div className="pd-kpi__note">{note}</div>
    </div>
  );
}

export function Field({ label, children }) {
  return <label className="pd-field"><span className="pd-field__label">{label}</span>{children}</label>;
}

export function NewCaseForm({
  subjects = [],
  selectedSubjectId,
  setSelectedSubjectId,
  kind,
  changeKind,
  firstName,
  setFirstName,
  lastName,
  setLastName,
  denomination,
  setDenomination,
  tax,
  setTax,
  vat,
  setVat,
  taxValid,
  canSubmit,
  err,
  setErr,
  add,
}) {
  const taxClass = tax && !taxValid ? "pd-input" : "pd-input";

  return (
    <form onSubmit={add} className="pd-card">
      <div className="pd-card__head">
        <h2 className="pd-card__title">
          <span className="material-symbols-outlined" aria-hidden="true">add_circle</span>
          Nuova pratica
        </h2>
      </div>
      {subjects.length > 0 && (
        <div style={{ marginBottom: 14 }}>
          <Field label="Anagrafica cliente esistente (opzionale — evita reinserimenti)">
            <select
              className="pd-select"
              value={selectedSubjectId}
              onChange={(e) => { setSelectedSubjectId(e.target.value); setErr(""); }}
            >
              <option value="">— Nuovo soggetto / Nuova anagrafica —</option>
              {subjects.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.display_name} · {s.tax_code || s.vat} ({s.cases_count} pratiche)
                </option>
              ))}
            </select>
          </Field>
        </div>
      )}
      {!selectedSubjectId && (
        <div className="pd-segmented" role="tablist" aria-label="Tipo cliente">
          <button type="button" role="tab" aria-selected={kind === "persona"} onClick={() => changeKind("persona")}>Persona fisica</button>
          <button type="button" role="tab" aria-selected={kind === "impresa_individuale"} onClick={() => changeKind("impresa_individuale")}>Impresa individuale</button>
          <button type="button" role="tab" aria-selected={kind === "azienda"} onClick={() => changeKind("azienda")}>Società</button>
        </div>
      )}
      <div className="pd-grid" style={{ marginTop: 18 }}>
        {!selectedSubjectId && kind === "persona" && (
          <>
            <Field label="Nome"><input className="pd-input" value={firstName} onChange={(e) => setFirstName(e.target.value)} placeholder="Inserisci nome" /></Field>
            <Field label="Cognome"><input className="pd-input" value={lastName} onChange={(e) => { setLastName(e.target.value); setErr(""); }} placeholder="Inserisci cognome" /></Field>
            <Field label="Codice fiscale"><input className={taxClass} value={tax} onChange={(e) => { setTax(e.target.value); setErr(""); }} placeholder="XXXXXX00X00X000X" style={tax && !taxValid ? { borderColor: "var(--pd-danger)" } : undefined} /></Field>
          </>
        )}
        {!selectedSubjectId && kind === "impresa_individuale" && (
          <>
            <Field label="Nome titolare"><input className="pd-input" value={firstName} onChange={(e) => setFirstName(e.target.value)} placeholder="Nome titolare" /></Field>
            <Field label="Cognome titolare"><input className="pd-input" value={lastName} onChange={(e) => { setLastName(e.target.value); setErr(""); }} placeholder="Cognome titolare" /></Field>
            <Field label="Denominazione ditta (opzionale)"><input className="pd-input" value={denomination} onChange={(e) => { setDenomination(e.target.value); setErr(""); }} placeholder="es. Officina Rossi di Mario Rossi" /></Field>
            <Field label="Codice fiscale titolare (16 car.)"><input className={taxClass} value={tax} onChange={(e) => { setTax(e.target.value); setErr(""); }} placeholder="XXXXXX00X00X000X" style={tax && !taxValid ? { borderColor: "var(--pd-danger)" } : undefined} /></Field>
            <Field label="Partita IVA (11 cifre, opzionale)"><input className="pd-input" value={vat} onChange={(e) => { setVat(e.target.value); setErr(""); }} placeholder="00000000000" /></Field>
          </>
        )}
        {!selectedSubjectId && kind === "azienda" && (
          <>
            <Field label="Ragione sociale"><input className="pd-input" value={denomination} onChange={(e) => { setDenomination(e.target.value); setErr(""); }} placeholder="Inserisci ragione sociale" /></Field>
            <Field label="Partita IVA / Codice fiscale società"><input className={taxClass} value={tax} onChange={(e) => { setTax(e.target.value); setErr(""); }} placeholder="11 cifre" style={tax && !taxValid ? { borderColor: "var(--pd-danger)" } : undefined} /></Field>
          </>
        )}
        <button className="pd-btn pd-btn--primary" type="submit" disabled={!canSubmit}>
          <span className="material-symbols-outlined" aria-hidden="true">save</span>
          {selectedSubjectId ? "Apri nuova pratica per anagrafica" : "Crea anagrafica e pratica"}
        </button>
        {err && <div className="pd-badge pd-badge--danger" style={{ justifySelf: "start" }}>{err}</div>}
      </div>
    </form>
  );
}

export function CasesTable({ cases, loading, onDelete, readOnly = false }) {
  const [caseToDelete, setCaseToDelete] = useState(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");

  async function handleConfirmDelete() {
    if (readOnly || !caseToDelete || !onDelete) return;
    setIsDeleting(true);
    setDeleteError("");
    try {
      await onDelete(caseToDelete.id);
      setCaseToDelete(null);
    } catch (err) {
      setDeleteError(err.message || "Errore durante l'eliminazione della pratica.");
    } finally {
      setIsDeleting(false);
    }
  }

  return (
    <>
      <div className="pd-table-wrap">
        <table className="pd-table">
          <thead>
            <tr>
              <th>Codice pratica</th>
              <th>Identità cliente</th>
              <th>Stato</th>
              <th>Modulo Attivo</th>
              <th className="pd-num">{readOnly ? "Accesso" : "Azioni Rapide"}</th>
            </tr>
          </thead>
          <tbody>
            {loading && <tr><td colSpan={5}>Caricamento pratiche...</td></tr>}
            {!loading && cases.map((c) => (
              <tr key={c.id}>
                <td><strong style={{ color: "var(--pd-primary)" }}>#{c.code || c.id}</strong></td>
                <td>
                  <strong>{c.client_name || "Cliente da completare"}</strong>
                  <div className="pd-faint" style={{ fontSize: 12 }}>{c.client_tax_code || "CF/P.IVA non disponibile"}</div>
                </td>
                <td><StatusBadge status={c.status} /></td>
                <td><span className="pd-badge pd-badge--neutral">Dossier Istituzionale</span></td>
                <td className="pd-num">
                  {readOnly ? (
                    <span className="pd-badge pd-badge--neutral">Sola lettura</span>
                  ) : (
                    <div style={{ display: "inline-flex", gap: 6, flexWrap: "wrap", justifyContent: "flex-end", alignItems: "center" }}>
                      <Link
                        className="pd-btn pd-btn--ghost"
                        href={`/pratiche/${c.id}/scheda/raccolta`}
                        title="Apri Dati Economici e Raccolta"
                        style={{ fontSize: 12, padding: "4px 8px" }}
                      >
                        <span className="material-symbols-outlined" style={{ fontSize: 16 }}>database</span>
                        Dati
                      </Link>
                      <Link
                        className="pd-btn pd-btn--ghost"
                        href={`/pratiche/${c.id}/scheda/econometria`}
                        title="Apri Valutazione Econometrica"
                        style={{ fontSize: 12, padding: "4px 8px" }}
                      >
                        <span className="material-symbols-outlined" style={{ fontSize: 16 }}>analytics</span>
                        Valutazione
                      </Link>
                      <Link
                        className="pd-btn pd-btn--ghost"
                        href={`/pratiche/${c.id}/scheda/report`}
                        title="Apri Report di Pre-Analisi e Scheda Finale"
                        style={{ fontSize: 12, padding: "4px 8px" }}
                      >
                        <span className="material-symbols-outlined" style={{ fontSize: 16 }}>description</span>
                        Report
                      </Link>
                      <Link
                        className="pd-btn pd-btn--primary"
                        href={`/pratiche/${c.id}`}
                        style={{ fontSize: 12, padding: "4px 10px", minHeight: 30 }}
                        title="Apri flusso operativo guidato A→F"
                      >
                        Apri Pratica <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 16 }}>chevron_right</span>
                      </Link>
                      <Link
                        className="pd-btn pd-btn--secondary"
                        href={`/pratiche/${c.id}/scheda`}
                        style={{ fontSize: 12, padding: "4px 8px", minHeight: 30 }}
                        title="Apri Scheda Dati Completa"
                      >
                        Scheda
                      </Link>
                      <button
                        type="button"
                        className="pd-btn pd-btn--ghost-danger"
                        style={{ fontSize: 12, padding: "4px 8px", minHeight: 30 }}
                        title={`Elimina pratica #${c.code || c.id} e libera il database`}
                        onClick={() => { setCaseToDelete(c); setDeleteError(""); }}
                      >
                        <span className="material-symbols-outlined" style={{ fontSize: 16 }}>delete</span>
                        Elimina
                      </button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
            {!loading && cases.length === 0 && <tr><td colSpan={5}>Nessuna pratica trovata con i filtri correnti.</td></tr>}
          </tbody>
        </table>
      </div>

      {/* MODALE CONFERMA ELIMINAZIONE PRATICA */}
      {!readOnly && caseToDelete && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 1000,
            background: "rgba(0, 0, 0, 0.6)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: 20,
          }}
          onClick={() => !isDeleting && setCaseToDelete(null)}
        >
          <div
            className="pd-card"
            style={{
              width: 520,
              maxWidth: "100%",
              background: "#ffffff",
              boxShadow: "0 20px 25px -5px rgba(0, 0, 0, 0.25)",
              borderRadius: "var(--pd-radius-lg)",
              padding: 24,
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 14, marginBottom: 16 }}>
              <div
                style={{
                  width: 44,
                  height: 44,
                  borderRadius: "50%",
                  background: "var(--pd-danger-bg)",
                  color: "var(--pd-danger)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  flexShrink: 0,
                }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 26 }}>warning</span>
              </div>
              <div>
                <h3 style={{ margin: 0, fontSize: 18, color: "var(--pd-primary)", fontWeight: 700 }}>
                  Conferma eliminazione pratica
                </h3>
                <p style={{ margin: "2px 0 0", fontSize: 13, color: "var(--pd-text-muted)" }}>
                  Azione irreversibile con liberazione completa del database
                </p>
              </div>
            </div>

            <div style={{ fontSize: 14, color: "var(--pd-text)", lineHeight: 1.5, marginBottom: 16 }}>
              <p style={{ margin: "0 0 10px" }}>
                Stai per eliminare definitivamente la pratica:
              </p>
              <div
                style={{
                  padding: 12,
                  background: "var(--pd-surface-low)",
                  borderRadius: "var(--pd-radius)",
                  borderLeft: "4px solid var(--pd-danger)",
                  marginBottom: 12,
                }}
              >
                <strong style={{ color: "var(--pd-primary)", display: "block" }}>
                  #{caseToDelete.code || caseToDelete.id} — {caseToDelete.client_name || "Cliente"}
                </strong>
                <span style={{ fontSize: 12, color: "var(--pd-text-muted)" }}>
                  CF / P.IVA: {caseToDelete.client_tax_code || "Non specificato"}
                </span>
              </div>
              <p style={{ margin: 0, fontSize: 13, color: "var(--pd-text-muted)" }}>
                Verranno eliminati in modo permanente tutti i documenti originali, le visure, i bilanci, i debiti tributari AER, i conti correnti, gli indici di crisi e le relazioni elaborate.
              </p>
            </div>

            {deleteError && (
              <div
                style={{
                  marginBottom: 16,
                  padding: "8px 12px",
                  background: "var(--pd-danger-bg)",
                  color: "var(--pd-danger)",
                  borderRadius: "var(--pd-radius)",
                  fontSize: 13,
                }}
              >
                {deleteError}
              </div>
            )}

            <div style={{ display: "flex", justifyContent: "flex-end", gap: 10 }}>
              <button
                type="button"
                className="pd-btn pd-btn--secondary"
                onClick={() => setCaseToDelete(null)}
                disabled={isDeleting}
              >
                Annulla
              </button>
              <button
                type="button"
                className="pd-btn pd-btn--danger"
                disabled={isDeleting}
                onClick={handleConfirmDelete}
              >
                {isDeleting ? (
                  <>
                    <span className="material-symbols-outlined" style={{ fontSize: 16 }}>sync</span>
                    Eliminazione in corso...
                  </>
                ) : (
                  <>
                    <span className="material-symbols-outlined" style={{ fontSize: 16 }}>delete_forever</span>
                    Elimina definitivamente
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

function normalizeCf(v) { return (v || "").toUpperCase().replace(/\s+/g, ""); }
function isValidPersonaCf(v) { return /^[A-Z0-9]{16}$/.test(normalizeCf(v)); }
function isValidPiva(v) { return /^[0-9]{11}$/.test(normalizeCf(v)); }

export function PraticheDashboard({ readOnly = false, onLoaded = null, onError = null }) {
  const [cases, setCases] = useState([]);
  const [subjects, setSubjects] = useState([]);
  const [selectedSubjectId, setSelectedSubjectId] = useState("");
  const [kind, setKind] = useState("persona");
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [denomination, setDenomination] = useState("");
  const [tax, setTax] = useState("");
  const [vat, setVat] = useState("");
  const [err, setErr] = useState("");
  const [loadErr, setLoadErr] = useState("");
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("tutte");

  async function refresh() {
    setLoading(true);
    setLoadErr("");
    try {
      const [list, subjList] = readOnly
        ? [await listEmbedCases(), []]
        : await Promise.all([listCases(), listSubjects().catch(() => [])]);
      if (Array.isArray(list)) {
        setCases(list);
        if (onLoaded) onLoaded(list);
      }
      if (Array.isArray(subjList)) {
        setSubjects(subjList);
      }
    } catch (e) {
      const msg = e?.message || "Impossibile caricare le pratiche.";
      setCases([]);
      setLoadErr(msg);
      if (onError) onError(msg);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { refresh(); }, [readOnly]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const syncFromUrl = () => {
      const sp = new URLSearchParams(window.location.search);
      const s = sp.get("search");
      if (s !== null) setQuery(s);
    };
    const onGlobalSearch = (ev) => {
      setQuery(typeof ev?.detail === "string" ? ev.detail : "");
    };
    syncFromUrl();
    window.addEventListener("popstate", syncFromUrl);
    window.addEventListener("dossierlex-search", onGlobalSearch);
    return () => {
      window.removeEventListener("popstate", syncFromUrl);
      window.removeEventListener("dossierlex-search", onGlobalSearch);
    };
  }, []);

  function changeKind(k) {
    if (readOnly || k === kind) return;
    setKind(k);
    setFirstName("");
    setLastName("");
    setDenomination("");
    setTax("");
    setVat("");
    setErr("");
  }

  const taxValid = kind === "azienda" ? isValidPiva(tax) : isValidPersonaCf(tax);
  const canSubmit = selectedSubjectId
    ? true
    : kind === "persona"
    ? !!(lastName.trim() && tax.trim())
    : kind === "impresa_individuale"
    ? !!((lastName.trim() || denomination.trim()) && tax.trim())
    : !!(denomination.trim() && tax.trim());

  async function add(e) {
    e.preventDefault();
    if (readOnly) return;
    setErr("");
    let payload;
    if (selectedSubjectId) {
      payload = { subject_id: selectedSubjectId };
    } else if (kind === "persona") {
      if (!lastName.trim()) { setErr("Il cognome e obbligatorio."); return; }
      if (!isValidPersonaCf(tax)) { setErr("Codice fiscale non valido: servono 16 caratteri."); return; }
      payload = { client_kind: "persona", first_name: firstName.trim(), last_name: lastName.trim(), client_tax_code: normalizeCf(tax) };
    } else if (kind === "impresa_individuale") {
      if (!lastName.trim() && !denomination.trim()) { setErr("Indica almeno il cognome o la denominazione."); return; }
      if (!isValidPersonaCf(tax)) { setErr("Codice fiscale titolare non valido: servono 16 caratteri."); return; }
      if (vat.trim() && !isValidPiva(vat)) { setErr("Partita IVA non valida: servono 11 cifre."); return; }
      payload = {
        client_kind: "impresa_individuale",
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        denomination: denomination.trim(),
        client_tax_code: normalizeCf(tax),
        vat: normalizeCf(vat),
      };
    } else {
      if (!denomination.trim()) { setErr("La denominazione e obbligatoria."); return; }
      if (!isValidPiva(tax)) { setErr("Partita IVA non valida: servono 11 cifre."); return; }
      payload = { client_kind: "azienda", denomination: denomination.trim(), client_tax_code: normalizeCf(tax) };
    }

    let res;
    try {
      res = await createCase(payload);
    } catch (e) {
      setErr(e?.message || "Errore di connessione durante la creazione della pratica.");
      return;
    }
    if (!res || res.error) {
      setErr(res?.error || "Impossibile creare la pratica.");
      return;
    }
    setSelectedSubjectId("");
    setFirstName("");
    setLastName("");
    setDenomination("");
    setTax("");
    setVat("");
    setKind("persona");
    refresh();
  }

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return cases.filter((c) => {
      const status = (c.status || "").toLowerCase();
      const matchesStatus = statusFilter === "tutte" || status === statusFilter;
      const haystack = `${c.code || ""} ${c.client_name || ""} ${c.client_tax_code || ""} ${c.status || ""}`.toLowerCase();
      return matchesStatus && (!q || haystack.includes(q));
    });
  }, [cases, query, statusFilter]);

  const statuses = useMemo(() => Array.from(new Set(cases.map(c => (c.status || "").toLowerCase()).filter(Boolean))), [cases]);
  const inProgress = cases.filter(c => /lavor|analisi|verif|incomplet/i.test(c.status || "")).length;
  const ready = cases.filter(c => /complet|export|risolt/i.test(c.status || "")).length;

  async function handleDeleteCase(id) {
    if (readOnly) return;
    await deleteCase(id);
    await refresh();
  }

  return (
    <div>
      <div className="pd-page-head">
        <div>
          <h1 className="pd-h1">Gestione pratiche</h1>
          <p>
            {readOnly
              ? "Vista riepilogativa in sola lettura per consultazione da dashboard direzionale."
              : "Centro operativo per apertura, verifica documentale e avanzamento delle pratiche."}
          </p>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {readOnly && <span className="pd-badge pd-badge--neutral">Sola lettura</span>}
          <button className="pd-btn pd-btn--secondary" type="button" onClick={refresh}>
            <span className="material-symbols-outlined" aria-hidden="true">sync</span>
            Aggiorna
          </button>
        </div>
      </div>

      {loadErr ? (
        <div className="pd-card">
          <div className="pd-badge pd-badge--danger">{loadErr}</div>
        </div>
      ) : (
        <div className="pd-workspace">
          {!readOnly && (
            <section className="pd-grid" aria-label="Nuova pratica">
              <NewCaseForm
                subjects={subjects}
                selectedSubjectId={selectedSubjectId}
                setSelectedSubjectId={setSelectedSubjectId}
                kind={kind}
                changeKind={changeKind}
                firstName={firstName}
                setFirstName={setFirstName}
                lastName={lastName}
                setLastName={setLastName}
                denomination={denomination}
                setDenomination={setDenomination}
                tax={tax}
                setTax={setTax}
                vat={vat}
                setVat={setVat}
                taxValid={taxValid}
                canSubmit={canSubmit}
                err={err}
                setErr={setErr}
                add={add}
              />
            </section>
          )}

          <section className="pd-grid" aria-label="Elenco pratiche">
            <div className="pd-grid pd-grid--3">
              <Kpi label="Pratiche totali" value={cases.length} note={loading ? "Caricamento dati" : "Archivio corrente"} />
              <Kpi label="In analisi" value={inProgress} note="Da completare o verificare" tone="accent" />
              <Kpi label="Pronte export" value={ready} note="Output revisionabile" />
            </div>

            <div className="pd-card pd-card--tight">
              <div className="pd-card__head">
                <div>
                  <h2 className="pd-card__title">
                    <span className="material-symbols-outlined" aria-hidden="true">folder_shared</span>
                    Pratiche esistenti
                  </h2>
                  <p className="pd-card__subtitle">Ricerca per codice, cliente, CF/P.IVA o stato.</p>
                </div>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <input className="pd-input" value={query} onChange={e => setQuery(e.target.value)} placeholder="Cerca pratica..." style={{ width: 260 }} />
                  <select className="pd-select" value={statusFilter} onChange={e => setStatusFilter(e.target.value)} style={{ width: 170 }}>
                    <option value="tutte">Tutti gli stati</option>
                    {statuses.map(s => <option key={s} value={s}>{statusLabel(s)}</option>)}
                  </select>
                </div>
              </div>
              <CasesTable cases={filtered} loading={loading} onDelete={handleDeleteCase} readOnly={readOnly} />
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
