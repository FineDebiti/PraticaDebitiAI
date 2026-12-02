"""Forwarder TCP a rotte fisse per l'ambiente Golden (nessuna logica applicativa, nessun dato persistito).

Le rotte sono dichiarate esclusivamente nella variabile FORWARD_ROUTES del compose, nel formato:
    "<porta_ascolto>=<host_destinazione>:<porta_destinazione>,..."
Non esiste alcuna modalità proxy generica: ogni porta in ascolto inoltra verso un'unica destinazione fissa.
"""

from __future__ import annotations

import asyncio
import os
import sys


def _parse_routes(raw: str) -> list[tuple[int, str, int]]:
    routes: list[tuple[int, str, int]] = []
    for item in (raw or "").split(","):
        item = item.strip()
        if not item:
            continue
        listen, target = item.split("=", 1)
        host, port = target.rsplit(":", 1)
        routes.append((int(listen), host.strip(), int(port)))
    if not routes:
        raise SystemExit("FORWARD_ROUTES vuoto: nessuna rotta configurata.")
    return routes


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            chunk = await reader.read(65536)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


def _make_handler(target_host: str, target_port: int):
    async def _handle(client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter) -> None:
        try:
            up_reader, up_writer = await asyncio.wait_for(
                asyncio.open_connection(target_host, target_port), timeout=10
            )
        except Exception as exc:  # destinazione non disponibile: chiusura pulita
            print(f"[forwarder] destinazione {target_host}:{target_port} non raggiungibile: {type(exc).__name__}", flush=True)
            client_writer.close()
            return
        await asyncio.gather(_pipe(client_reader, up_writer), _pipe(up_reader, client_writer))

    return _handle


async def main() -> None:
    routes = _parse_routes(os.environ.get("FORWARD_ROUTES", ""))
    servers = []
    for listen_port, host, port in routes:
        server = await asyncio.start_server(_make_handler(host, port), host="0.0.0.0", port=listen_port)
        servers.append(server)
        print(f"[forwarder] rotta fissa :{listen_port} -> {host}:{port}", flush=True)
    await asyncio.gather(*(s.serve_forever() for s in servers))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
