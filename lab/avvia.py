"""Avvia l'API del Lab: `python -m lab.avvia`. Come datalake.servizio.

HOST sceglie l'indirizzo: su Railway (RAILWAY_SERVICE_ID) "::", in Docker Compose 0.0.0.0 (HOST=0.0.0.0),
altrimenti 127.0.0.1. uvicorn da solo su "::" ascolterebbe solo IPv6: il socket doppio (IPv6 + IPv4)
lo apriamo qui, così anche il controllo di salute che arriva in IPv4 lo raggiunge.
"""
from __future__ import annotations

import os
import socket


def host() -> str:
    return os.getenv("HOST") or ("::" if os.getenv("RAILWAY_SERVICE_ID") else "127.0.0.1")


def main() -> None:
    import uvicorn
    porta, h = int(os.getenv("PORT", "8080")), host()
    print(f"lab su [{h}]:{porta}", flush=True)
    if h != "::":
        uvicorn.run("lab.api:app", host=h, port=porta)
        return
    sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
    sock.bind(("::", porta))
    uvicorn.Server(uvicorn.Config("lab.api:app")).run(sockets=[sock])


if __name__ == "__main__":
    main()
