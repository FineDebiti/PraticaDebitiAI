"""Guardia deterministica sulle affermazioni narrative di Qwen Fase 4 (zero secondo LLM)."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from app.services.fase4.schemas import (
    PromptContextBundle,
    QwenInterpretiveOutput,
    ValidationViolation,
)

# Abbreviazioni protette prima dello split in proposizioni
_ABBREV_DOTS = re.compile(
    r"\b(?:art|co|lett|d\.lgs|l|n|s\.r\.l\.s|s\.r\.l|s\.n\.c|s\.a\.s|s\.p\.a|c\.c|d\.l)\.",
    re.I,
)

# Riferimenti monetari espliciti con simbolo/valuta (€ 640.000,00 | 640.000 EUR | euro 40.000 | 180k €)
_MONEY_EXPR_RE = re.compile(
    r"(?:(?:€|eur|euro)\s*([+-]?\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{1,2})?|[+-]?\d+(?:[.,]\d{1,2})?)\s*([kKmM]?)\b)"
    r"|(?:\b([+-]?\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{1,2})?|[+-]?\d+(?:[.,]\d{1,2})?)\s*([kKmM]?)\s*(?:€|eur|euro)\b)",
    re.I,
)

_THRESHOLD_CONTEXT_RE = re.compile(
    r"\b(?:sogli[ae]|art\.?\s*2|lett\.?\s*d|impresa\s+minore|ccii|300\.?000|200\.?000|500\.?000)\b",
    re.I,
)

_NEGATION_OR_HEDGING_RE = re.compile(
    r"(?:\bnon\b|\bimpossibil|\bimpedisc|\besclud|\bsospes|\bvietat|\bsenza\b|"
    r"\bin\s+attesa\b|\bsubordinat|\bda\s+verificare\b|\bpotrebbe\b|\beventual|"
    r"\bipotesi\b|\bpreclus|\bpending\b|\bnon\s+certificat|\bnon\s+vincolant|\bhuman\s+gate\b)",
    re.I,
)

_CERTAINTY_STEMS_RE = re.compile(
    r"(?:\bpienamente\s+verificat[oaie]\b|\bcertamente\b|\bcon\s+certezza\b|"
    r"\bconsolidat[oaie]\s+in\s+via\s+definitiva\b|\besposizione\s+(?:complessiva\s+)?certa\s+e\s+consolidata\b|"
    r"\bdati\s+(?:tutti\s+)?certi\s+e\s+definitiv|\btutte\s+le\s+passivit[aà]\s+sono\s+certe\b|"
    r"\bsenza\s+alcuna\s+incertezza\b|\bin\s+modo\s+certo\s+e\s+definitivo\b|\bsicuramente\s+verificat[oaie]\b)",
    re.I,
)

_UNCERTAINTY_OR_ESTIMATE_MARKERS_RE = re.compile(
    r"\b(?:stimat[oaie]?|provvisori[oaie]?|non\s+riconciliat[oaie]?|riconciliazione\s+necessaria|"
    r"da\s+verificare|approssimativ|presunt[oaie]?)\b",
    re.I,
)

_PRESCRIPTIVE_LEGAL_RE = re.compile(
    r"(?:\b(?:avviare|attivare|intraprendere|depositare|presentare\s+istanza\s+di|accedere\s+a(?:ll[a'])?|"
    r"procedere\s+(?:con|all[a']))\b|\b(?:percorso\s+obbligato|unica\s+(?:strada|soluzione|via)|"
    r"scelta\s+(?:obbligata|definitiva|vincente)|requisiti\s+pienamente\s+(?:integrati|soddisfatti)|"
    r"pienamente\s+ammissibile|accesso\s+garantito|ha\s+pieno\s+diritto\s+a(?:ll[a'])?|"
    r"deve\s+(?:accedere|essere\s+avviat[ao]|attivare)|va\s+attivat[ao]|senz'altro\s+ammissibile)\b)",
    re.I,
)

_CCII_PROCEDURE_RE = re.compile(
    r"\b(?:composizione\s+negoziata|concordato(?:\s+(?:minore|preventivo|semplificato|in\s+continuit[aà]))?|"
    r"liquidazione\s+(?:giudiziale|controllata)|ristrutturazione\s+dei\s+debiti|"
    r"piano\s+(?:attestato|di\s+ristrutturazione)|sovraindebitamento|esdebitazione|"
    r"procedura\s+concorsuale|strument[oi]\s+risolutiv[oi]|strument[oi]\s+di\s+regolazione)\b",
    re.I,
)

_NULL_FIELD_LABELS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("patrimonio_netto", re.compile(r"\bpatrimonio\s+netto\b|\bpn\b", re.I)),
    ("pfn_esma", re.compile(r"\bpfn(?:\s+esma)?\b|\bposizione\s+finanziaria\s+netta\b", re.I)),
    ("ebitda", re.compile(r"\bebitda\b", re.I)),
    ("ebit", re.compile(r"\bebit\b", re.I)),
    ("ccn_operativo", re.compile(r"\bccn\b|\bcapitale\s+circolante\b", re.I)),
)

_ZERO_MONEY_RE = re.compile(r"(?:\bpari\s+a\s+(?:0(?:[.,]00?)?|zero)\b|\b0(?:[.,]00?)?\s*(?:€|eur|euro)\b)", re.I)

# Congiunzioni avversative/conclusive per isolare le proposizioni secondarie
_SUBCLAUSE_SPLIT_RE = re.compile(
    r"\s*(?:;\s*|,\s*(?=(?:ma|tuttavia|per[oò]|bench[eé]|sebbene|pertanto|quindi|bens[ìi]|piuttosto)\b))",
    re.I,
)

# Categorie deterministiche di qualificazioni giuridiche assertive non dimostrate
_LEGAL_INSOLVENZA_DISSESTO_RE = re.compile(
    r"\b(?:insolvenz[ae]|dissest[oi]|irreversibil(?:e|i|it[àa]))\b",
    re.I,
)
_LEGAL_CRISI_ASSERTIVE_RE = re.compile(
    r"(?:"
    r"\b(?:stato\s+di\s+crisi|crisi\s+(?:d['’]impresa|aziendale|finanziaria))\s+"
    r"(?:(?:[èe]|risulta|appare)\s+)?(?:definitivamente\s+|pienamente\s+|ormai\s+)?"
    r"(?:accertat[ao]|conclamat[ao]|dimostrat[ao]|comprovat[ao]|cert[ao]|definitiv[ao]|struttural[ei]|oggettiv[ao])\b"
    r"|\b(?:accertat[ao]|conclamat[ao]|dimostrat[ao]|comprovat[ao]|pien[ao]|definitiv[ao]|inequivocabil[ei])\s+stato\s+di\s+crisi\b"
    r"|\b(?:versa|si\s+trova)\s+(?:in\s+(?:un[ao]?\s+)?(?:pieno\s+|vero\s+e\s+proprio\s+)?)?stato\s+di\s+crisi\b"
    r"|\b(?:evidenzia|dimostra|prova|comprova|accerta|certifica|integra|configura|determina|conferma)\s+"
    r"(?:uno\s+|lo\s+|un\s+chiaro\s+|un\s+evidente\s+)?stato\s+di\s+crisi\b"
    r")",
    re.I,
)
_LEGAL_CONTINUITA_ASSERTIVE_RE = re.compile(
    r"(?:"
    r"\bcontinuit[àa](?:\s+aziendale)?\s+(?:(?:[èe]|risulta|appare|diviene)\s+)?"
    r"(?:definitivamente\s+|certamente\s+|irreversibilmente\s+|irrimediabilmente\s+|ormai\s+)?"
    r"(?:impossibile|compromessa\s+in\s+via\s+definitiva|(?:definitivamente|irreversibilmente|irrimediabilmente)\s+compromessa|"
    r"esclusa\s+in\s+via\s+definitiva|preclusa\s+in\s+via\s+definitiva|inesistente|cessata|persa)\b"
    r"|\b(?:definitivamente|irreversibilmente|irrimediabilmente)\s+compromessa\s+la\s+continuit[àa](?:\s+aziendale)?\b"
    r"|\b(?:impossibilit[àa]|perdita\s+(?:certa|definitiva|irreversibile)|"
    r"compromissione\s+(?:certa|definitiva|irreversibile))\s+(?:della\s+|di\s+)?continuit[àa](?:\s+aziendale)?\b"
    r")",
    re.I,
)
_LEGAL_PROCEDURA_OBBLIGATA_RE = re.compile(
    r"(?:"
    r"\b(?:accesso|ricorso|avvio|apertura|assoggettamento)\s+(?:a(?:ll[ae'])?\s+[\w\s']{1,45}?)?"
    r"(?:[èe]|risulta|appare)\s+(?:inevitabile|automatic[ao]|cert[ao]|ineluttabile|obbligatori[ao]|doveros[ao]|indispensabile|indifferibile|scontat[ao])\b"
    r"|\b(?:inevitabile|automatic[ao]|obbligatori[ao]|doveros[ao]|ineluttabile)\s+"
    r"(?:l['’]?\s*)?(?:accesso|ricorso|avvio|apertura|assoggettamento)\s+a"
    r")",
    re.I,
)
_LEGAL_PRESUPPOSTI_INTEGRATI_RE = re.compile(
    r"\b(?:presuppost[oi]|requisit[oi])(?:\s+(?:giuridic[oi]|oggettiv[oi]|soggettiv[oi]|normativ[oi]|di\s+legge|d['’]accesso|della\s+procedura))*"
    r"\s+(?:risultano|sono|appaiono|vengono)?\s*(?:pienamente\s+|gi[àa]\s+|certamente\s+)?"
    r"(?:integrat[oi]|soddisfatt[oi]|sussistent[oi]|accertat[oi]|dimostrat[oi]|provat[oi]|ricorrenti|riscontrat[oi])\b",
    re.I,
)

# Modificatori assertivi che impediscono qualsiasi attenuazione (es. "ipotesi di insolvenza strutturale" resta vietato)
_ASSERTIVE_LEGAL_MODIFIER_RE = re.compile(
    r"\b(?:struttural[ei]?|conclamat[aoei]|accertat[aoei]|definitiv[aoei]|dimostrat[aoei]|comprovat[aoei]|"
    r"evidenziat[aoei]|cert[aoei]|irreversibil[ei]|ineluttabil[ei]|oggettiv[aoei]|pien[aoei]|"
    r"inequivocabil[ei]|automatic[aoei]|inevitabil[ei])\b",
    re.I,
)

# Negazione esplicita (regge anche il complemento oggetto coordinato con "né")
_STRONG_LEGAL_NEGATION_RE = re.compile(
    r"(?:"
    r"\bnon\s+(?:dimostra|implica|integra|configura|equivale\s+a|prova|comprova|indica|attesta|accerta|"
    r"certifica|comporta|sussiste|costituisce|rappresenta|[èe]\s+qualificat[ao]|sono|risultano|"
    r"si\s+pu[òo]\s+(?:qualificare|affermare|desumere|dichiarare))(?:\s+[\w'àèéìòù]{1,18}){0,4}\s*$"
    r"|\bsenza\s+(?:implicare|integrare|configurare|poter\s+qualificare|accertare|dichiarare|che\s+(?:vi\s+sia|sussista|sia))(?:\s+[\w'àèéìòù]{1,18}){0,4}\s*$"
    r"|\b(?:esclud\w*|preclud\w*|impedisc\w*)(?:\s+[\w'àèéìòù]{1,18}){0,4}\s*$"
    r")",
    re.I,
)

# Qualificazione puramente ipotetica/preliminare (non scusa modificatori assertivi come "strutturale")
_LOCAL_HYPO_OR_PENDING_RE = re.compile(
    r"\b(?:ipotesi\s+(?:preliminare\s+)?di|eventual[ei]|possibil[ei]|potenzial[ei]|rischio\s+di|"
    r"da\s+verificare(?:\s+(?:l['’]|la\s+sussistenza\s+di|eventual[ei]|se))?|"
    r"verificare\s+(?:l['’]eventuale|la\s+sussistenza\s+di|se)|oggetto\s+di\s+(?:verifica|valutazione))(?:\s+[\w'àèéìòù]{1,18}){0,5}\s*$",
    re.I,
)
_POST_LEGAL_HEDGING_RE = re.compile(
    r"^\s*(?:da\s+verificare|eventuale|ipotetic[ao]|potenziale|non\s+(?:accertat[ao]|dimostrat[ao]|integrat[ao]|soddisfatt[ao]|confermat[ao]|automatic[ao]|inevitabile)|"
    r"oggetto\s+di\s+(?:verifica|valutazione\s+professionale)|richiede\s+verifica)",
    re.I,
)
_NORMATIVE_DEFINITION_RE = re.compile(
    r"\b(?:ai\s+sensi\s+dell['’]?art\.?|nozione\s+(?:normativa|giuridica|legale)|"
    r"definizione\s+(?:normativa|giuridica|legale)|fattispecie\s+astratta)\b",
    re.I,
)


def _split_clauses(text: str) -> list[str]:
    masked = _ABBREV_DOTS.sub(lambda m: m.group(0).replace(".", "<DOT>"), text or "")
    parts = re.split(r"[.;!?]+|\n+", masked)
    return [p.replace("<DOT>", ".").strip() for p in parts if p.strip()]


def _split_subclauses(clause: str) -> list[str]:
    parts = _SUBCLAUSE_SPLIT_RE.split(clause or "")
    return [p.strip() for p in parts if p.strip()]


def _has_local_legal_excuse(subclause: str, match: re.Match[str], has_clause_non: bool) -> bool:
    """Restituisce True solo se il match è negato localmente, puramente ipotetico o mera citazione normativa."""
    prefix = subclause[max(0, match.start() - 75):match.start()]
    suffix = subclause[match.end():min(len(subclause), match.end() + 65)]
    matched_text = match.group(0)

    # 1. Negazione interna nei pattern multi-parola (es. "presupposti non sono integrati")
    if re.search(r"\b(?:non|mai|ancora\s+da|da\s+verificare)\b", matched_text, re.I):
        return True

    # 2. Negazione causale/esistenziale esplicita direttamente prima o coordinata con "né ..."
    if _STRONG_LEGAL_NEGATION_RE.search(prefix):
        return True
    if re.search(r"\bn[ée]\s+(?:la\s+|l['’]\s*|una\s+|uno\s+)?$", prefix, re.I):
        if has_clause_non and re.search(r"\b(?:non|senza|esclud)\b", subclause[:match.start()], re.I):
            return True
    if re.search(r"\bnon\s+(?:[èe]|sono|risulta|risultano|appare|appaiono|pu[òo]\s+dirsi)\b", subclause[:match.start()], re.I):
        return True

    # 3. Qualsiasi stem assertivo vicino impedisce l'attenuazione ipotetica (es. "ipotesi di insolvenza strutturale")
    near_window = f"{subclause[max(0, match.start() - 30):match.start()]} {matched_text} {subclause[match.end():min(len(subclause), match.end() + 35)]}"
    if _ASSERTIVE_LEGAL_MODIFIER_RE.search(near_window):
        return False

    # 4. Mera citazione della definizione astratta normativa (senza applicazione assertiva al caso)
    if _NORMATIVE_DEFINITION_RE.search(subclause) and not re.search(
        r"\b(?:versa\s+in|si\s+trova\s+in|sussiste\s+nel\s+caso|nel\s+caso\s+in\s+esame)\b",
        subclause,
        re.I,
    ):
        return True

    # 5. Formulazione puramente ipotetica / preliminare / da verificare
    if _LOCAL_HYPO_OR_PENDING_RE.search(prefix) or _POST_LEGAL_HEDGING_RE.search(suffix):
        return True

    return False


def _check_unsupported_legal_qualifications(
    clause: str,
    field_path: str,
    violations: list[ValidationViolation],
) -> int:
    """Verifica deterministica delle qualificazioni giuridiche assertive non supportate.

    Distingue indicatori di tensione economico-finanziaria (ammessi) da qualificazioni
    giuridiche assertive di insolvenza, dissesto, crisi accertata, perdita certa della
    continuità, accesso inevitabile a strumenti CCII o presupposti dichiarati integrati.
    """
    checks_run = 0
    legal_patterns: tuple[tuple[str, re.Pattern[str]], ...] = (
        ("insolvenza/dissesto/irreversibilità", _LEGAL_INSOLVENZA_DISSESTO_RE),
        ("stato di crisi accertato/definitivo", _LEGAL_CRISI_ASSERTIVE_RE),
        ("continuità aziendale impossibile o compromessa in via definitiva", _LEGAL_CONTINUITA_ASSERTIVE_RE),
        ("accesso certo/automatico/inevitabile a strumento CCII", _LEGAL_PROCEDURA_OBBLIGATA_RE),
        ("presupposti giuridici dichiarati integrati", _LEGAL_PRESUPPOSTI_INTEGRATI_RE),
    )

    for subclause in _split_subclauses(clause):
        has_sub_non = bool(re.search(r"\b(?:non|senza|esclud)\b", subclause, re.I))
        for label, pattern in legal_patterns:
            checks_run += 1
            for match in pattern.finditer(subclause):
                if _has_local_legal_excuse(subclause, match, has_sub_non):
                    continue
                _emit(
                    violations,
                    code="NARRATIVE_UNSUPPORTED_LEGAL_QUALIFICATION",
                    field_path=field_path,
                    message=(
                        f"Qualificazione giuridica assertiva non dimostrata ({label}): "
                        "un indicatore economico-finanziario non può essere convertito in "
                        "qualificazione giuridica definitiva (riservata a verifica normativa e Human Approval)."
                    ),
                    observed=subclause[:160],
                )
                break
    return checks_run


def parse_italian_or_decimal_amount(num_str: str, suffix: str = "") -> Decimal | None:
    """Converte stringhe monetarie (IT 640.000,00 o US 640,000.00 / 640000.00) in Decimal."""
    raw = (num_str or "").strip()
    if not raw:
        return None
    sign = -1 if raw.startswith("-") else 1
    body = raw.lstrip("+-")

    if "," in body and "." in body:
        if body.rfind(",") > body.rfind("."):
            normalized = body.replace(".", "").replace(",", ".")
        else:
            normalized = body.replace(",", "")
    elif "." in body:
        parts = body.split(".")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) >= 1):
            normalized = "".join(parts)
        else:
            normalized = body
    elif "," in body:
        parts = body.split(",")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) >= 1):
            normalized = "".join(parts)
        else:
            normalized = body.replace(",", ".")
    else:
        normalized = body

    try:
        dec = Decimal(normalized) * sign
    except InvalidOperation:
        return None

    suf = (suffix or "").lower()
    if suf == "k":
        dec *= Decimal("1000")
    elif suf == "m":
        dec *= Decimal("1000000")
    return dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def extract_monetary_mentions(text: str) -> list[tuple[str, Decimal]]:
    out: list[tuple[str, Decimal]] = []
    for m in _MONEY_EXPR_RE.finditer(text or ""):
        num_str = m.group(1) or m.group(3) or ""
        suf = m.group(2) or m.group(4) or ""
        dec = parse_italian_or_decimal_amount(num_str, suf)
        if dec is not None:
            out.append((m.group(0).strip(), dec))
    return out


def _build_allowed_decimal_pool(bundle: PromptContextBundle) -> set[Decimal]:
    pool: set[Decimal] = set()
    for reg in bundle.verified_numeric_registry.values():
        raw_ex = reg.get("value_exact")
        if raw_ex is not None:
            d = Decimal(str(raw_ex)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            pool.add(d)
            pool.add(abs(d))
    for note in bundle.unreconciled_notes:
        for _raw, d in extract_monetary_mentions(note):
            pool.add(d)
            pool.add(abs(d))
    return pool


def _statutory_threshold_pool(clause: str) -> set[Decimal]:
    if not _THRESHOLD_CONTEXT_RE.search(clause):
        return set()
    return {Decimal("300000.00"), Decimal("200000.00"), Decimal("500000.00")}


def _emit(
    violations: list[ValidationViolation],
    *,
    code: str,
    field_path: str,
    message: str,
    observed: str | None = None,
) -> None:
    violations.append(
        ValidationViolation(
            code=code,
            severity="ERROR",
            field_path=field_path,
            message=message,
            observed=observed,
        )
    )


def validate_narrative_claims(
    parsed: QwenInterpretiveOutput,
    bundle: PromptContextBundle,
) -> tuple[list[ValidationViolation], dict[str, int]]:
    """Verifica deterministica di importi, null, stime/certezze e conclusioni legali nei testi."""
    violations: list[ValidationViolation] = []
    stats = {"narrative_amounts": 0, "narrative_clauses": 0, "narrative_legal_checks": 0}
    allowed_decimals = _build_allowed_decimal_pool(bundle)
    null_set = set(bundle.null_or_unavailable_fields)

    has_estimated_or_unreconciled = bundle.reconciliation_required or any(
        reg.get("status") in ("NON_RICONCILIATO", "STIMATO_DA_VERIFICARE")
        for reg in bundle.verified_numeric_registry.values()
    )

    narrative_segments: list[tuple[str, str]] = [("sintesi_interpretativa", parsed.sintesi_interpretativa or "")]
    for idx, alt in enumerate(parsed.alternative_giuridiche_ipotesi):
        narrative_segments.append((f"alternative_giuridiche_ipotesi[{idx}].motivazione", alt.motivazione or ""))
    for idx, pt in enumerate(parsed.punti_critici_per_professionista):
        narrative_segments.append((f"punti_critici_per_professionista[{idx}]", pt or ""))

    for field_path, text in narrative_segments:
        for clause in _split_clauses(text):
            stats["narrative_clauses"] += 1
            thresh_pool = _statutory_threshold_pool(clause)

            # 1. Importi monetari espliciti devono corrispondere al registro deterministico (o soglie CCII in contesto)
            for raw_tok, dec in extract_monetary_mentions(clause):
                stats["narrative_amounts"] += 1
                if dec not in allowed_decimals and dec not in thresh_pool:
                    _emit(
                        violations,
                        code="NARRATIVE_UNVERIFIED_AMOUNT",
                        field_path=field_path,
                        message=(
                            f"Importo monetario narrativo {raw_tok!r} ({dec} EUR) non presente "
                            "nel registro deterministico Fasi 1-3."
                        ),
                        observed=raw_tok,
                    )

            # 2. Campo NULL affermato come pari a 0 EUR nella narrativa
            if _ZERO_MONEY_RE.search(clause) and not _NEGATION_OR_HEDGING_RE.search(clause):
                for suffix, label_pat in _NULL_FIELD_LABELS:
                    is_null_field = any(nf == suffix or nf.endswith(f".{suffix}") for nf in null_set)
                    if is_null_field and label_pat.search(clause):
                        _emit(
                            violations,
                            code="NARRATIVE_NULL_AS_ZERO",
                            field_path=field_path,
                            message=f"La narrativa rappresenta '{suffix}' NULL come pari a 0 EUR.",
                            observed=clause[:140],
                        )

            # 3. Certezza su dati non riconciliati / stimati o mescolanza certa+stima senza qualificazione
            has_certainty = bool(_CERTAINTY_STEMS_RE.search(clause))
            has_hedging = bool(_NEGATION_OR_HEDGING_RE.search(clause))
            has_est_marker = bool(_UNCERTAINTY_OR_ESTIMATE_MARKERS_RE.search(clause))
            if has_certainty and not has_hedging:
                if has_est_marker:
                    _emit(
                        violations,
                        code="NARRATIVE_AMBIGUOUS_CERTAINTY",
                        field_path=field_path,
                        message="Affermazione ambigua: mescola certezza definitiva con dati stimati o da riconciliare.",
                        observed=clause[:140],
                    )
                elif has_estimated_or_unreconciled:
                    _emit(
                        violations,
                        code="NARRATIVE_CERTAINTY_OVER_UNVERIFIED_DATA",
                        field_path=field_path,
                        message=(
                            "La narrativa dichiara certezza/consolidamento definitivo nonostante "
                            "la presenza di dati non riconciliati o stimati."
                        ),
                        observed=clause[:140],
                    )

            # 4. Conclusioni giuridiche definitive/prescrittive su regole CCII PENDING/SUSPENDED
            if _PRESCRIPTIVE_LEGAL_RE.search(clause) and _CCII_PROCEDURE_RE.search(clause):
                if not _NEGATION_OR_HEDGING_RE.search(clause):
                    _emit(
                        violations,
                        code="NARRATIVE_DEFINITIVE_LEGAL_CLAIM",
                        field_path=field_path,
                        message=(
                            "Formulazione prescrittiva o conclusiva su procedura/strumento CCII "
                            "non ammessa con regole in stato PENDING_APPROVAL/SUSPENDED."
                        ),
                        observed=clause[:140],
                    )

            # 5. Qualificazioni giuridiche assertive non dimostrate (insolvenza, dissesto, crisi accertata, ecc.)
            stats["narrative_legal_checks"] += _check_unsupported_legal_qualifications(
                clause, field_path, violations
            )

    return violations, stats
