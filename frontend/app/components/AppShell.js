"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import {
  listCases,
  checkHealth,
  clearUserToken,
  getBootstrapStatus,
  getCurrentUser,
  logoutUser,
} from "../api";
import { AuthScreen, ChangePasswordModal, UserManagementModal } from "./AuthPanels";

const NAV = [
  { id: "pratiche", icon: "gavel", label: "Pratiche", baseHref: "/" },
  { id: "flusso", icon: "checklist", label: "Flusso A→F", baseHref: "/flusso" },
  { id: "dati", icon: "database", label: "Dati economici", baseHref: "/dati-economici" },
  { id: "valutazione", icon: "analytics", label: "Valutazione econometrica", baseHref: "/valutazione" },
  { id: "report", icon: "description", label: "Report", baseHref: "/report" },
];

function AppShellInner({ children }) {
  const pathname = usePathname();
  const router = useRouter();
  const searchParams = useSearchParams();
  const isEmbed = pathname?.startsWith("/embed");
  const [cases, setCases] = useState([]);
  const [isBackendOnline, setIsBackendOnline] = useState(true);
  const [showSettingsModal, setShowSettingsModal] = useState(false);
  const [showSupportModal, setShowSupportModal] = useState(false);
  const [showPasswordModal, setShowPasswordModal] = useState(false);
  const [showUsersModal, setShowUsersModal] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [authState, setAuthState] = useState("checking"); // "checking" | "bootstrap" | "login" | "ready"
  const [authUser, setAuthUser] = useState(null);

  // Extract caseId from URL: either ?caseId= or /pratiche/[id]/...
  const caseIdFromQuery = searchParams.get("caseId");
  const caseIdFromPath = pathname.match(/^\/pratiche\/([^/]+)/)?.[1] || null;
  const activeCaseId = caseIdFromQuery || caseIdFromPath || "";

  async function verifyAuthSession() {
    if (isEmbed) {
      setAuthState("ready");
      return;
    }
    try {
      const boot = await getBootstrapStatus();
      const needsBoot = Boolean(boot?.needs_bootstrap ?? boot?.bootstrap_required);
      const me = await getCurrentUser();
      if (me?.status === 401) {
        clearUserToken();
        setAuthUser(null);
        setAuthState(needsBoot ? "bootstrap" : "login");
        return;
      }
      if (!me?.authenticated && needsBoot && boot?.auth_enforced) {
        setAuthUser(null);
        setAuthState("bootstrap");
        return;
      }
      setAuthUser(me || null);
      setAuthState("ready");
    } catch {
      setAuthState("ready");
    }
  }

  useEffect(() => {
    verifyAuthSession();
    if (typeof window === "undefined" || isEmbed) return;
    const onAuthReq = async () => {
      clearUserToken();
      setAuthUser(null);
      const boot = await getBootstrapStatus().catch(() => ({}));
      const needsBoot = Boolean(boot?.needs_bootstrap ?? boot?.bootstrap_required);
      setAuthState(needsBoot ? "bootstrap" : "login");
    };
    window.addEventListener("dossierlex-auth-required", onAuthReq);
    return () => window.removeEventListener("dossierlex-auth-required", onAuthReq);
  }, [isEmbed]);

  useEffect(() => {
    if (isEmbed) return;
    async function loadCases() {
      if (!activeCaseId) return;
      try {
        const list = await listCases();
        if (Array.isArray(list)) setCases(list);
      } catch {
        // silent fallback if backend is offline
      }
    }
    async function pingBackend() {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      const ok = await checkHealth();
      setIsBackendOnline(ok);
    }

    loadCases();
    pingBackend();
    const interval = setInterval(pingBackend, 15000);
    function handleVisibility() {
      if (typeof document !== "undefined" && document.visibilityState === "visible") {
        pingBackend();
      }
    }
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", handleVisibility);
    }
    return () => {
      clearInterval(interval);
      if (typeof document !== "undefined") {
        document.removeEventListener("visibilitychange", handleVisibility);
      }
    };
  }, [isEmbed, activeCaseId]);

  if (isEmbed) {
    return (
      <div
        className="pd-embed-shell"
        style={{
          minHeight: "100vh",
          padding: "16px 20px",
          background: "var(--pd-bg, #f7f5f0)",
        }}
      >
        {children}
      </div>
    );
  }

  if (authState === "checking") {
    return (
      <div className="pd-app" style={{ minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center" }}>
        Verifica sessione in corso...
      </div>
    );
  }

  if (authState === "bootstrap" || authState === "login") {
    return (
      <AuthScreen
        mode={authState}
        onSuccess={async () => {
          await verifyAuthSession();
        }}
      />
    );
  }

  const activeCase = cases.find(c => c.id === activeCaseId);

  // Build nav href: if a case is selected, direct to the appropriate section of the practice
  function getNavHref(item) {
    if (item.id === "pratiche") return "/";
    if (activeCaseId) {
      if (item.id === "flusso") return `/pratiche/${activeCaseId}`;
      if (item.id === "dati") return `/pratiche/${activeCaseId}/scheda`;
      if (item.id === "valutazione") return `/pratiche/${activeCaseId}/scheda/econometria`;
      if (item.id === "report") return `/pratiche/${activeCaseId}/scheda/report`;
    }
    return null;
  }

  // Determine active route
  function isNavActive(item) {
    if (item.id === "pratiche") {
      return pathname === "/" || (pathname.startsWith("/pratiche") && !activeCaseId);
    }
    if (item.id === "flusso") {
      return Boolean(activeCaseId && pathname === `/pratiche/${activeCaseId}`);
    }
    if (item.id === "report") {
      return pathname.includes("/report");
    }
    if (item.id === "valutazione") {
      return pathname.includes("/econometria") || pathname.includes("/valutazione");
    }
    if (item.id === "dati") {
      return (
        pathname.startsWith("/dati-economici") ||
        (pathname.startsWith("/pratiche") &&
          pathname.includes("/scheda") &&
          !pathname.includes("/report") &&
          !pathname.includes("/econometria") &&
          !pathname.includes("/valutazione"))
      );
    }
    return false;
  }

  function handleSearchKeyDown(e) {
    if (e.key === "Enter") {
      const q = searchQuery.trim();
      if (typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("dossierlex-search", { detail: q }));
      }
      router.push(q ? `/?search=${encodeURIComponent(q)}` : "/");
    }
  }

  return (
    <div className="app-shell">
      {/* SIDEBAR */}
      <aside className="app-sidebar">
        <div className="app-brand">
          <p className="app-brand__title">DossierLex</p>
          <p className="app-brand__sub">Institutional Portal</p>
        </div>

        <nav className="app-nav" aria-label="Navigazione principale">
          {NAV.map((item) => {
            const active = isNavActive(item);
            const href = getNavHref(item);
            const isDisabled = !href;

            if (isDisabled) {
              return (
                <div
                  key={item.id}
                  className="app-nav__item app-nav__item--disabled"
                  style={{ opacity: 0.38, cursor: "not-allowed" }}
                  title="Seleziona prima una pratica per accedere a questa sezione"
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    {item.icon}
                  </span>
                  <span className="app-nav__label">{item.label}</span>
                </div>
              );
            }

            return (
              <Link
                key={item.id}
                href={href}
                className={`app-nav__item ${active ? "app-nav__item--active" : ""}`}
                aria-current={active ? "page" : undefined}
                title={item.label}
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  {item.icon}
                </span>
                <span className="app-nav__label">{item.label}</span>
              </Link>
            );
          })}

          {/* Practice context indicator */}
          {activeCase && (
            <div className="app-nav__context">
              <span className="app-nav__context-label">Pratica attiva</span>
              <span className="app-nav__context-value">
                #{activeCase.code || activeCase.id?.slice(0, 8)}
              </span>
              <span className="app-nav__context-name">
                {activeCase.client_name || "Cliente"}
              </span>
            </div>
          )}

          <div className="app-nav__bottom">
            <button
              type="button"
              className="app-nav__item"
              onClick={() => setShowSettingsModal(true)}
              style={{ background: "none", border: 0, width: "100%", cursor: "pointer", textAlign: "left" }}
              title="Impostazioni"
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                settings
              </span>
              <span className="app-nav__label">Impostazioni</span>
            </button>
            <button
              type="button"
              className="app-nav__item"
              onClick={() => setShowSupportModal(true)}
              style={{ background: "none", border: 0, width: "100%", cursor: "pointer", textAlign: "left" }}
              title="Supporto"
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                help
              </span>
              <span className="app-nav__label">Supporto</span>
            </button>
          </div>
        </nav>
      </aside>

      {/* MAIN CONTENT AREA */}
      <main className="app-main">
        <header className="app-topbar">
          <div className="app-topbar__title">
            <strong style={{ fontSize: 15, color: "var(--pd-primary)" }}>
              Pre-analisi documentale, legale ed econometrica
            </strong>
          </div>

          <div style={{ flex: 1, maxWidth: 360, margin: "0 16px" }}>
            <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
              <input
                type="text"
                className="pd-input"
                placeholder="Cerca codice, cliente o CF..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onKeyDown={handleSearchKeyDown}
                style={{ paddingLeft: 36, height: 38, fontSize: 13 }}
              />
              <span
                className="material-symbols-outlined"
                style={{ position: "absolute", left: 10, color: "var(--pd-outline)", fontSize: 18, pointerEvents: "none" }}
              >
                search
              </span>
            </div>
          </div>

          <div className="app-topbar__actions" style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            {authUser?.authenticated ? (
              <>
                <span className="pd-badge pd-badge--info" title={`Utente autenticato: ${authUser.username}`}>
                  {authUser.full_name || authUser.username} · {authUser.role}
                </span>
                {authUser.role === "Amministratore" && (
                  <button
                    type="button"
                    className="pd-btn pd-btn--secondary"
                    style={{ fontSize: 12, padding: "4px 10px" }}
                    onClick={() => setShowUsersModal(true)}
                  >
                    <span className="material-symbols-outlined" style={{ fontSize: 16 }}>group</span>
                    Utenti
                  </button>
                )}
                <button
                  type="button"
                  className="pd-btn pd-btn--ghost"
                  style={{ fontSize: 12, padding: "4px 8px" }}
                  onClick={() => setShowPasswordModal(true)}
                  title="Cambia password"
                >
                  <span className="material-symbols-outlined" style={{ fontSize: 16 }}>key</span>
                </button>
                <button
                  type="button"
                  className="pd-btn pd-btn--ghost"
                  style={{ fontSize: 12, padding: "4px 8px" }}
                  onClick={async () => {
                    await logoutUser();
                    setAuthUser(null);
                    setAuthState("login");
                  }}
                  title="Esci dalla sessione"
                >
                  <span className="material-symbols-outlined" style={{ fontSize: 16 }}>logout</span>
                  Esci
                </button>
              </>
            ) : (
              <button
                type="button"
                className="pd-btn pd-btn--secondary"
                style={{ fontSize: 12, padding: "4px 10px" }}
                onClick={async () => {
                  const boot = await getBootstrapStatus().catch(() => ({}));
                  const needsBoot = Boolean(boot?.needs_bootstrap ?? boot?.bootstrap_required);
                  setAuthState(needsBoot ? "bootstrap" : "login");
                }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 16 }}>login</span>
                Accedi
              </button>
            )}
            <span className={`pd-badge pd-badge--${isBackendOnline ? "ok" : "danger"}`}>
              {isBackendOnline ? "Sistema Operativo" : "Backend Disconnesso"}
            </span>
          </div>
        </header>

        <div className="app-content">{children}</div>
      </main>

      {/* SETTINGS MODAL */}
      {showSettingsModal && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 100,
            background: "rgba(0,0,0,0.5)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
          onClick={() => setShowSettingsModal(false)}
        >
          <div
            className="pd-card"
            style={{ width: 480, maxWidth: "90vw" }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="pd-card__head">
              <h3 className="pd-card__title">
                <span className="material-symbols-outlined">settings</span>
                Impostazioni di Sistema
              </h3>
              <button
                className="pd-btn pd-btn--ghost"
                onClick={() => setShowSettingsModal(false)}
              >
                <span className="material-symbols-outlined">close</span>
              </button>
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 16, marginTop: 12 }}>
              <div className="pd-field">
                <label className="pd-field__label">Motore Elaborazione Locale (Local-First)</label>
                <input className="pd-input" value="FastAPI + OCR Tesseract + LM Studio locale" readOnly />
              </div>
              <div className="pd-field">
                <label className="pd-field__label">Ambito Normativo di Preanalisi</label>
                <input className="pd-input" value="Preanalisi deterministica locale (D.Lgs. 14/2019 CCII)" readOnly />
              </div>
              <div className="pd-field">
                <label className="pd-field__label">Versione Frontend</label>
                <p style={{ margin: 0, fontSize: 13, color: "var(--pd-text-muted)" }}>
                  Institutional Heritage v2.4 — Stitch Approved Reference
                </p>
              </div>
            </div>
            <div style={{ marginTop: 24, display: "flex", justifyContent: "flex-end" }}>
              <button className="pd-btn pd-btn--primary" onClick={() => setShowSettingsModal(false)}>
                Chiudi
              </button>
            </div>
          </div>
        </div>
      )}

      {/* SUPPORT MODAL */}
      {showSupportModal && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 100,
            background: "rgba(0,0,0,0.5)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
          onClick={() => setShowSupportModal(false)}
        >
          <div
            className="pd-card"
            style={{ width: 500, maxWidth: "90vw" }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="pd-card__head">
              <h3 className="pd-card__title">
                <span className="material-symbols-outlined">help</span>
                Supporto Istituzionale & Guida
              </h3>
              <button
                className="pd-btn pd-btn--ghost"
                onClick={() => setShowSupportModal(false)}
              >
                <span className="material-symbols-outlined">close</span>
              </button>
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 12 }}>
              <p style={{ fontSize: 14, color: "var(--pd-text-muted)", margin: 0 }}>
                La piattaforma <strong>DossierLex</strong> consente la gestione completa del ciclo di pre-analisi debitoria ed econometrica:
              </p>
              <ul style={{ margin: 0, paddingLeft: 20, fontSize: 13, color: "var(--pd-text-muted)", display: "flex", flexDirection: "column", gap: 6 }}>
                <li><strong>Pratiche:</strong> Registrazione anagrafica persona/azienda e caricamento documenti con deduplicazione.</li>
                <li><strong>Dati Economici:</strong> Raccolta analitica guidata (Redditi, Spese, Stato Passivo, Patrimonio).</li>
                <li><strong>Valutazione Econometrica:</strong> Cruscotto indicatori di rischio, DTI Ratio, proiezioni e usura.</li>
                <li><strong>Report Finale:</strong> Dossier professionale auditabile ed esportabile in PDF.</li>
              </ul>
            </div>
            <div style={{ marginTop: 24, display: "flex", justifyContent: "flex-end" }}>
              <button className="pd-btn pd-btn--primary" onClick={() => setShowSupportModal(false)}>
                Capito
              </button>
            </div>
          </div>
        </div>
      )}
      {showPasswordModal && <ChangePasswordModal onClose={() => setShowPasswordModal(false)} />}
      {showUsersModal && <UserManagementModal onClose={() => setShowUsersModal(false)} />}
    </div>
  );
}

export default function AppShell({ children }) {
  return (
    <Suspense fallback={<div className="pd-app" style={{ minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center" }}>Caricamento...</div>}>
      <AppShellInner>{children}</AppShellInner>
    </Suspense>
  );
}
