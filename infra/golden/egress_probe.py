import json
import socket

import httpx

results = {}
for host, port in [
    ("1.1.1.1", 443),
    ("8.8.8.8", 53),
    ("api.openai.com", 443),
    ("generativelanguage.googleapis.com", 443),
    ("supabase.co", 443),
]:
    try:
        c = socket.create_connection((host, port), timeout=3)
        c.close()
        results[f"tcp {host}:{port}"] = "RAGGIUNGIBILE"
    except Exception as e:
        results[f"tcp {host}:{port}"] = f"BLOCCATO ({type(e).__name__}: {e})"

for url in ("https://api.openai.com/v1/models", "https://1.1.1.1"):
    try:
        r = httpx.get(url, timeout=3, trust_env=False)
        results[f"httpx {url}"] = f"RAGGIUNGIBILE ({r.status_code})"
    except Exception as e:
        results[f"httpx {url}"] = f"BLOCCATO ({type(e).__name__})"

try:
    results["resolve host.docker.internal"] = socket.gethostbyname("host.docker.internal")
except Exception as e:
    results["resolve host.docker.internal"] = f"ERRORE ({type(e).__name__})"

try:
    r = httpx.get("http://host.docker.internal:1234/v1/models", timeout=5, trust_env=False)
    ids = [m.get("id") for m in (r.json().get("data") or [])][:5]
    results["lmstudio locale /v1/models"] = f"OK {r.status_code} {ids}"
except Exception as e:
    results["lmstudio locale /v1/models"] = f"NON DISPONIBILE ({type(e).__name__})"

print(json.dumps(results, ensure_ascii=False, indent=1))
