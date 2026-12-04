"use client";

import { useEffect, useState } from "react";
import {
  bootstrapAdmin,
  changePassword,
  createUser,
  listUsers,
  loginUser,
  updateUser,
} from "../api";

export function AuthScreen({ mode = "login", onSuccess }) {
  const isBootstrap = mode === "bootstrap";
  const [username, setUsername] = useState("");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const res = isBootstrap
        ? await bootstrapAdmin({ username, full_name: fullName, email, password })
        : await loginUser({ username, password });
      if (onSuccess) await onSuccess(res.user);
    } catch (err) {
      setError(err?.message || "Autenticazione non riuscita.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: 24,
        background: "var(--pd-bg, #f7f5f0)",
      }}
    >
      <form
        onSubmit={handleSubmit}
        className="pd-card"
        style={{ width: 440, maxWidth: "100%", padding: 28 }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 16 }}>
          <span className="material-symbols-outlined" style={{ fontSize: 32, color: "var(--pd-primary)" }}>
            verified_user
          </span>
          <div>
            <h1 style={{ margin: 0, fontSize: 20, color: "var(--pd-primary)" }}>
              {isBootstrap ? "Primo Accesso Amministratore" : "Accesso Studio DossierLex"}
            </h1>
            <p style={{ margin: "4px 0 0", fontSize: 13, color: "var(--pd-text-muted)" }}>
              {isBootstrap
                ? "Configura la prima utenza amministratore locale per attivare i ruoli applicativi."
                : "Autenticazione locale sicura con tracciabilità degli accessi."}
            </p>
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <label className="pd-field">
            <span className="pd-field__label">Nome utente</span>
            <input
              className="pd-input"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="es. avv.rossi"
              required
              autoFocus
            />
          </label>

          {isBootstrap && (
            <>
              <label className="pd-field">
                <span className="pd-field__label">Nome completo</span>
                <input
                  className="pd-input"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="es. Avv. Mario Rossi"
                  required
                />
              </label>
              <label className="pd-field">
                <span className="pd-field__label">Email (opzionale)</span>
                <input
                  className="pd-input"
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="studio@esempio.it"
                />
              </label>
            </>
          )}

          <label className="pd-field">
            <span className="pd-field__label">
              {isBootstrap ? "Password iniziale (min. 10 caratteri)" : "Password"}
            </span>
            <input
              className="pd-input"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Inserisci password"
              required
              minLength={isBootstrap ? 10 : 1}
            />
          </label>

          {error && <div className="pd-badge pd-badge--danger">{error}</div>}

          <button className="pd-btn pd-btn--primary" type="submit" disabled={busy}>
            <span className="material-symbols-outlined">login</span>
            {busy ? "Verifica in corso..." : isBootstrap ? "Crea Amministratore e Accedi" : "Accedi"}
          </button>
        </div>
      </form>
    </div>
  );
}

export function ChangePasswordModal({ onClose }) {
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function onSubmit(e) {
    e.preventDefault();
    setErr("");
    setMsg("");
    setBusy(true);
    try {
      await changePassword({ current_password: currentPassword, new_password: newPassword });
      setMsg("Password aggiornata con successo.");
      setCurrentPassword("");
      setNewPassword("");
    } catch (e2) {
      setErr(e2?.message || "Impossibile aggiornare la password.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      style={{ position: "fixed", inset: 0, zIndex: 110, background: "rgba(0,0,0,0.5)", display: "flex", alignItems: "center", justifyContent: "center" }}
      onClick={onClose}
    >
      <div className="pd-card" style={{ width: 420, maxWidth: "92vw" }} onClick={(e) => e.stopPropagation()}>
        <div className="pd-card__head">
          <h3 className="pd-card__title">
            <span className="material-symbols-outlined">key</span>
            Cambio password
          </h3>
          <button type="button" className="pd-btn pd-btn--ghost" onClick={onClose}>
            <span className="material-symbols-outlined">close</span>
          </button>
        </div>
        <form onSubmit={onSubmit} style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 12 }}>
          <label className="pd-field">
            <span className="pd-field__label">Password attuale</span>
            <input className="pd-input" type="password" value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} required />
          </label>
          <label className="pd-field">
            <span className="pd-field__label">Nuova password (min. 10 caratteri)</span>
            <input className="pd-input" type="password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} required minLength={10} />
          </label>
          {err && <div className="pd-badge pd-badge--danger">{err}</div>}
          {msg && <div className="pd-badge pd-badge--ok">{msg}</div>}
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
            <button type="button" className="pd-btn pd-btn--secondary" onClick={onClose}>Chiudi</button>
            <button type="submit" className="pd-btn pd-btn--primary" disabled={busy}>
              {busy ? "Salvataggio..." : "Aggiorna"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export function UserManagementModal({ onClose }) {
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [username, setUsername] = useState("");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("Collaboratore");
  const [password, setPassword] = useState("");
  const [creating, setCreating] = useState(false);

  async function refresh() {
    setLoading(true);
    setErr("");
    try {
      const rows = await listUsers();
      setUsers(Array.isArray(rows) ? rows : []);
    } catch (e) {
      setErr(e?.message || "Impossibile caricare gli utenti.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { refresh(); }, []);

  async function handleCreate(e) {
    e.preventDefault();
    setErr("");
    setCreating(true);
    try {
      await createUser({ username, full_name: fullName, email, role, password });
      setUsername("");
      setFullName("");
      setEmail("");
      setPassword("");
      setRole("Collaboratore");
      await refresh();
    } catch (e2) {
      setErr(e2?.message || "Errore creazione utenza.");
    } finally {
      setCreating(false);
    }
  }

  async function toggleActive(u) {
    setErr("");
    try {
      await updateUser(u.id, { is_active: !u.is_active });
      await refresh();
    } catch (e2) {
      setErr(e2?.message || "Errore aggiornamento stato.");
    }
  }

  async function changeRole(u, nextRole) {
    setErr("");
    try {
      await updateUser(u.id, { role: nextRole });
      await refresh();
    } catch (e2) {
      setErr(e2?.message || "Errore aggiornamento ruolo.");
    }
  }

  return (
    <div
      style={{ position: "fixed", inset: 0, zIndex: 110, background: "rgba(0,0,0,0.5)", display: "flex", alignItems: "center", justifyContent: "center" }}
      onClick={onClose}
    >
      <div className="pd-card" style={{ width: 760, maxWidth: "95vw", maxHeight: "90vh", overflowY: "auto" }} onClick={(e) => e.stopPropagation()}>
        <div className="pd-card__head">
          <h3 className="pd-card__title">
            <span className="material-symbols-outlined">group</span>
            Gestione Utenti e Ruoli Studio
          </h3>
          <button type="button" className="pd-btn pd-btn--ghost" onClick={onClose}>
            <span className="material-symbols-outlined">close</span>
          </button>
        </div>

        <form onSubmit={handleCreate} className="pd-grid pd-grid--3" style={{ gap: 10, marginTop: 12, paddingBottom: 14, borderBottom: "1px solid var(--pd-border)" }}>
          <input className="pd-input" placeholder="Username *" value={username} onChange={(e) => setUsername(e.target.value)} required />
          <input className="pd-input" placeholder="Nome completo *" value={fullName} onChange={(e) => setFullName(e.target.value)} required />
          <select className="pd-select" value={role} onChange={(e) => setRole(e.target.value)}>
            <option value="Collaboratore">Collaboratore</option>
            <option value="Professionista">Professionista</option>
            <option value="Amministratore">Amministratore</option>
          </select>
          <input className="pd-input" type="email" placeholder="Email (opzionale)" value={email} onChange={(e) => setEmail(e.target.value)} />
          <input className="pd-input" type="password" placeholder="Password iniziale (min 10 car.) *" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={10} />
          <button type="submit" className="pd-btn pd-btn--primary" disabled={creating}>
            {creating ? "Creazione..." : "+ Aggiungi Utente"}
          </button>
        </form>

        {err && <div className="pd-badge pd-badge--danger" style={{ marginTop: 10 }}>{err}</div>}

        <div className="pd-table-wrap" style={{ marginTop: 12 }}>
          <table className="pd-table">
            <thead>
              <tr>
                <th>Utente</th>
                <th>Ruolo</th>
                <th>Stato</th>
                <th className="pd-num">Azioni</th>
              </tr>
            </thead>
            <tbody>
              {loading && <tr><td colSpan={4}>Caricamento utenze...</td></tr>}
              {!loading && users.map((u) => (
                <tr key={u.id}>
                  <td>
                    <strong>{u.full_name || u.username}</strong>
                    <div className="pd-faint" style={{ fontSize: 12 }}>{u.username}{u.email ? ` · ${u.email}` : ""}</div>
                  </td>
                  <td>
                    <select className="pd-select" value={u.role} onChange={(e) => changeRole(u, e.target.value)} style={{ minWidth: 140 }}>
                      <option value="Collaboratore">Collaboratore</option>
                      <option value="Professionista">Professionista</option>
                      <option value="Amministratore">Amministratore</option>
                    </select>
                  </td>
                  <td>
                    <span className={`pd-badge pd-badge--${u.is_active ? "ok" : "danger"}`}>
                      {u.is_active ? "Attivo" : "Disabilitato"}
                    </span>
                  </td>
                  <td className="pd-num">
                    <button type="button" className="pd-btn pd-btn--secondary" onClick={() => toggleActive(u)} style={{ fontSize: 12, padding: "4px 8px" }}>
                      {u.is_active ? "Disabilita" : "Riattiva"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
