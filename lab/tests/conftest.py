"""Un Postgres vero per i test.

- TEST_DATABASE_URL: un server già acceso (l'utente deve poter creare database);
- altrimenti LAB_PG_BIN: la cartella con initdb e pg_ctl; si accende un server temporaneo;
- altrimenti initdb e pg_ctl nel PATH. Senza nessuno dei tre i test del DB si saltano.

Ogni test ha un database nuovo, cancellato alla fine.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
import uuid
from pathlib import Path

import psycopg
import pytest

RESEARCH = Path(__file__).resolve().parents[3] / "research-engine" / "registro"


def _porta_libera() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def server_url():
    if os.environ.get("TEST_DATABASE_URL"):
        yield os.environ["TEST_DATABASE_URL"]
        return
    bindir = os.environ.get("LAB_PG_BIN") or (os.path.dirname(shutil.which("pg_ctl") or "") or None)
    if not bindir or not Path(bindir, "initdb").exists():
        pytest.skip("niente Postgres: imposta TEST_DATABASE_URL o LAB_PG_BIN")
    data = Path(tempfile.mkdtemp(prefix="labpg"))
    porta = _porta_libera()
    subprocess.run([f"{bindir}/initdb", "-D", str(data), "-U", "postgres", "--auth=trust", "-E", "UTF8"],
                   check=True, capture_output=True)
    subprocess.run([f"{bindir}/pg_ctl", "-D", str(data), "-w", "-l", str(data / "log"),
                    "-o", f"-p {porta} -c listen_addresses=127.0.0.1 -c unix_socket_directories=''",
                    "start"], check=True, capture_output=True)
    try:
        yield f"postgresql://postgres@127.0.0.1:{porta}/postgres"
    finally:
        subprocess.run([f"{bindir}/pg_ctl", "-D", str(data), "-m", "immediate", "stop"], capture_output=True)
        shutil.rmtree(data, ignore_errors=True)


@pytest.fixture
def db_url(server_url):
    nome = "t_" + uuid.uuid4().hex[:12]
    with psycopg.connect(server_url, autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{nome}"')
    url = server_url.rsplit("/", 1)[0] + "/" + nome
    yield url
    with psycopg.connect(server_url, autocommit=True) as c:
        c.execute(f'DROP DATABASE "{nome}" WITH (FORCE)')


@pytest.fixture
def conn(db_url):
    from lab import db
    with db.connetti(db_url) as c:
        db.migra(c)
        yield c


@pytest.fixture
def registro_file():
    f = RESEARCH / "trials.jsonl"
    if not f.exists():
        pytest.skip("research-engine/registro/trials.jsonl non c'è")
    return f


@pytest.fixture
def prova_file():
    f = RESEARCH / "prova_impianto.jsonl"
    if not f.exists():
        pytest.skip("research-engine/registro/prova_impianto.jsonl non c'è")
    return f
