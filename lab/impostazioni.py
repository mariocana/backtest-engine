"""Le impostazioni versionate: perimetro, pipeline prop e live, regole delle prop.

Una versione non si modifica mai: per cambiare una soglia si salva la versione successiva, con una
nota che dice perché. Chi giudica salva il numero di versione che ha usato, così un'idea vecchia resta
giudicata con le regole del suo giorno (come diceva il vecchio perimetro.yaml: "un perimetro cambiato vale per le idee nuove").

Ogni tipo è una catena di hash come `evento`. `salva` richiede `base_versione`, cioè la versione che
chi scrive aveva davanti: se nel frattempo ne è arrivata un'altra, rifiuta invece di sovrascriverla.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import psycopg
from pydantic import ValidationError

from lab.catena import GENESIS, entry_hash
from lab.schemi import SUPERATI, TIPI

_LOCK_BASE = 7_361_200


class ErroreImpostazioni(Exception):
    pass


class Invalida(ErroreImpostazioni):
    def __init__(self, errori: list[dict]):
        self.errori = errori
        super().__init__("; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in errori))


class Conflitto(ErroreImpostazioni):
    pass


class NessunCambiamento(ErroreImpostazioni):
    pass


class RiferimentoMancante(ErroreImpostazioni):
    pass


class SenzaProva(RiferimentoMancante):
    """Il blocco morbido: una versione entra nel portafoglio live senza prova d'ingresso passata e senza deroga.
    (Per il book delle prop non c'è più dal 17/12/2026.)"""


class CatenaRotta(ErroreImpostazioni):
    pass


def _tipo(tipo: str) -> None:
    if tipo not in TIPI:
        raise ValueError(f"il tipo è uno di {sorted(TIPI)}, non {tipo!r}")


def normalizza(tipo: str, corpo: dict) -> dict:
    """Il corpo validato dal suo schema, in JSON puro (date come stringhe, default espliciti)."""
    _tipo(tipo)
    try:
        m = TIPI[tipo].model_validate(corpo)
    except ValidationError as e:
        raise Invalida(json.loads(e.json(include_url=False))) from None
    return json.loads(json.dumps(m.model_dump(mode="json")))


def _sha(testo: str | None) -> str | None:
    return hashlib.sha256(testo.encode()).hexdigest() if testo is not None else None


_COLONNE = "tipo, versione, corpo, nota, autore, creata_il, origine, origine_testo, prev, hash, raw"


def _record(r: tuple, con_testo: bool = False) -> dict:
    tipo, versione, corpo, nota, autore, creata_il, origine, origine_testo, prev, h, _raw = r
    out = {"tipo": tipo, "versione": versione, "corpo": corpo, "nota": nota, "autore": autore,
           "creata_il": creata_il.isoformat(), "origine": origine, "hash": h,
           "ha_origine_testo": origine_testo is not None}
    if con_testo:
        out["origine_testo"] = origine_testo
    return out


def _chiave(tipo: str, chiave: str | None) -> str:
    """La catena dentro il tipo: per `book` è la prop (una catena per prop, ognuna da v1), per gli altri tipi ''."""
    if tipo in CON_CHIAVE:
        if not chiave:
            raise ErroreImpostazioni(f"{tipo}: serve la prop (la chiave della catena)")
        return chiave
    if chiave:
        raise ErroreImpostazioni(f"{tipo} non ha una chiave per prop")
    return ""


def _righe(conn: psycopg.Connection, tipo: str, chiave: str = "") -> list[tuple]:
    return conn.execute(f"SELECT {_COLONNE} FROM impostazione WHERE tipo = %s AND chiave = %s ORDER BY versione",
                        (tipo, chiave)).fetchall()


def chiavi(conn: psycopg.Connection, tipo: str) -> list[str]:
    """Le catene che esistono di un tipo con chiave: le prop che hanno un book."""
    _tipo(tipo)
    return [r[0] for r in conn.execute("SELECT DISTINCT chiave FROM impostazione WHERE tipo = %s ORDER BY chiave",
                                       (tipo,))]


def ultima(conn: psycopg.Connection, tipo: str, chiave: str | None = None) -> dict | None:
    _tipo(tipo)
    r = conn.execute(f"SELECT {_COLONNE} FROM impostazione WHERE tipo = %s AND chiave = %s "
                     "ORDER BY versione DESC LIMIT 1", (tipo, _chiave(tipo, chiave))).fetchone()
    return _record(r) if r else None


def versione(conn: psycopg.Connection, tipo: str, n: int, con_testo: bool = False,
             chiave: str | None = None) -> dict | None:
    _tipo(tipo)
    r = conn.execute(f"SELECT {_COLONNE} FROM impostazione WHERE tipo = %s AND chiave = %s AND versione = %s",
                     (tipo, _chiave(tipo, chiave), n)).fetchone()
    return _record(r, con_testo) if r else None


def storia(conn: psycopg.Connection, tipo: str, chiave: str | None = None) -> list[dict]:
    _tipo(tipo)
    return [{k: v for k, v in _record(r).items() if k != "corpo"} for r in _righe(conn, tipo, _chiave(tipo, chiave))]


def libri(conn: psycopg.Connection) -> dict[str, dict]:
    """{prop: l'ultima versione del suo book}, per le prop che ne hanno uno."""
    return {k: ultima(conn, "book", k) for k in chiavi(conn, "book")}


def modello(conn: psycopg.Connection, tipo: str, n: int | None = None, chiave: str | None = None):
    """L'impostazione come oggetto dello schema (es. Perimetro.check_idea): per i giudici."""
    rec = versione(conn, tipo, n, chiave=chiave) if n is not None else ultima(conn, tipo, chiave)
    if rec is None:
        raise ErroreImpostazioni(f"nessuna versione di {tipo}" + (f" numero {n}" if n is not None else ""))
    return TIPI[tipo].model_validate(rec["corpo"])


def verifica(conn: psycopg.Connection, tipo: str, chiave: str | None = None) -> dict:
    """Rifà i conti dal `raw` e controlla che colonne e testo d'origine coincidano. Per un tipo con chiave, senza
    chiave, controlla la catena di ogni prop."""
    _tipo(tipo)
    if tipo in CON_CHIAVE and not chiave:
        ks = chiavi(conn, tipo)
        tutte = [verifica(conn, tipo, k) for k in ks]
        errori = [f"{k}: {x['errore']}" for k, x in zip(ks, tutte) if not x["ok"]]
        return {"tipo": tipo, "versioni": sum(x["versioni"] for x in tutte), "ok": not errori,
                "errore": "; ".join(errori) or None}
    rr = _righe(conn, tipo, _chiave(tipo, chiave))
    prev = GENESIS
    try:
        for i, (t, n, corpo, nota, autore, creata_il, origine, testo, p, h, raw) in enumerate(rr, 1):
            v = json.loads(raw)
            corpo_raw = {k: x for k, x in v.items() if k != "hash"}
            if n != i:
                raise CatenaRotta(f"manca una versione prima della {n}")
            if p != prev or v.get("prev") != prev:
                raise CatenaRotta(f"la versione {n} non segue la {n - 1}")
            if entry_hash(corpo_raw) != h or v.get("hash") != h:
                raise CatenaRotta(f"la versione {n} è stata modificata dopo essere stata scritta")
            attese = {"tipo": t, "versione": n, "corpo": corpo, "nota": nota, "autore": autore,
                      "origine": origine, "origine_testo_sha256": _sha(testo)}
            if any(v.get(k) != x for k, x in attese.items()) or datetime.fromisoformat(v["creata_il"]) != creata_il:
                raise CatenaRotta(f"la versione {n}: le colonne non coincidono con la versione scritta")
            prev = h
    except CatenaRotta as e:
        return {"tipo": tipo, "versioni": len(rr), "ok": False, "errore": str(e)}
    return {"tipo": tipo, "versioni": len(rr), "ok": True, "errore": None}


CON_GATE_MARGINALE = ("pipeline_prop", "verifica_prop")      # puntano a una prop di prop_eval
CON_CHIAVE = ("book",)                                         # una catena per prop: la chiave è corpo.prop


def _riferimenti(conn: psycopg.Connection, tipo: str, corpo: dict) -> None:
    """pipeline_prop, verifica_prop e book puntano a una prop di prop_eval: quella prop deve esistere, prima e dopo;
    il book anche a versioni del Lab che esistono."""
    if tipo in CON_GATE_MARGINALE:
        pe = ultima(conn, "prop_eval")
        prop = corpo["gate_marginale"]["prop"]
        if pe is None:
            raise RiferimentoMancante(f"prima di {tipo} serve prop_eval: il gate marginale ne usa una prop")
        if prop not in pe["corpo"]["programmi"]:
            raise RiferimentoMancante(f"gate_marginale.prop {prop!r} non è in prop_eval v{pe['versione']}")
    elif tipo == "book":
        pe = ultima(conn, "prop_eval")
        if pe is None or corpo["prop"] not in pe["corpo"]["programmi"]:
            raise RiferimentoMancante(f"book.prop {corpo['prop']!r} non è una prop di prop_eval")
        for v in corpo["strategie"]:
            if not conn.execute("SELECT 1 FROM strategia WHERE slug = %s", (v["slug"],)).fetchone():
                raise RiferimentoMancante(f"book: {v['slug']!r} non è una versione del Lab")
    elif tipo == "portafoglio_live":
        for v in corpo["strategie"]:
            if not conn.execute("SELECT 1 FROM strategia WHERE slug = %s", (v["slug"],)).fetchone():
                raise RiferimentoMancante(f"portafoglio_live: {v['slug']!r} non è una versione del Lab")
        vl = ultima(conn, "verifica_live")
        if vl is not None and not vl["corpo"].get("bozza"):
            n = len(vl["corpo"]["scalini"]["frazioni"])
            for v in corpo["strategie"]:
                if v.get("scalino", 1) > n:
                    raise RiferimentoMancante(f"portafoglio_live: {v['slug']} allo scalino {v['scalino']}, "
                                              f"verifica_live v{vl['versione']} ne ha {n}")
        # il blocco morbido, come il book, ma anche per il primo portafoglio (sono soldi propri): una versione nuova
        # vuole una prova d'ingresso live passata contro il portafoglio di partenza (0 se non c'è), o una deroga
        prima = ultima(conn, "portafoglio_live")
        dentro = {v["slug"] for v in prima["corpo"]["strategie"]} if prima else set()
        pv = prima["versione"] if prima else 0
        for v in corpo["strategie"]:
            if v["slug"] in dentro or v.get("deroga"):
                continue
            if not conn.execute("SELECT 1 FROM ingresso WHERE destinazione = 'live' AND slug = %s AND "
                                "book_versione = %s AND esito = 'passa' AND NOT storico", (v["slug"], pv)).fetchone():
                raise SenzaProva(f"portafoglio_live: {v['slug']} entra senza una prova d'ingresso live passata contro "
                                 f"il portafoglio v{pv}. Falla dal tab Live, oppure scrivi una deroga sulla voce")
    elif tipo == "prop_eval":
        for t in CON_GATE_MARGINALE:
            pp = ultima(conn, t)
            if pp is not None and t not in SUPERATI and pp["corpo"]["gate_marginale"]["prop"] not in corpo["programmi"]:
                raise RiferimentoMancante(f"{t} v{pp['versione']} usa la prop "
                                          f"{pp['corpo']['gate_marginale']['prop']!r} nel gate marginale: "
                                          f"cambia prima {t}")
        for prop, bk in libri(conn).items():
            if prop not in corpo["programmi"]:
                raise RiferimentoMancante(f"il book v{bk['versione']} gira sulla prop {prop!r}: cambia prima il book")


def salva(conn: psycopg.Connection, tipo: str, corpo: dict, nota: str, autore: str, base_versione: int,
          origine: str | None = None, origine_testo: str | None = None) -> dict:
    """Aggiunge la versione base_versione + 1. Rifiuta se il corpo non rispetta lo schema, se nel
    frattempo è arrivata un'altra versione, se non cambia niente o se rompe un riferimento.
    Per il book la catena è quella della prop del corpo: base_versione è l'ultima versione di quella prop
    (0 per il primo book della prop)."""
    _tipo(tipo)
    if tipo in SUPERATI and base_versione > 0:
        raise RiferimentoMancante(f"{tipo} è superata dalla pipeline generale: le soglie nuove vanno in "
                                  f"{SUPERATI[tipo]}")
    if not nota or not nota.strip():
        raise Invalida([{"loc": ["nota"], "msg": "serve una nota: perché cambia"}])
    norm = normalizza(tipo, corpo)
    chiave = norm["prop"] if tipo in CON_CHIAVE else None
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_BASE + sorted(TIPI).index(tipo),))
        stato = verifica(conn, tipo, chiave)
        if not stato["ok"]:
            raise CatenaRotta(f"{tipo}: catena rotta, non si allunga: {stato['errore']}")
        cur = ultima(conn, tipo, chiave)
        n_cur = cur["versione"] if cur else 0
        if base_versione != n_cur:
            raise Conflitto(f"{tipo}: hai modificato la v{base_versione}, ma l'ultima è la v{n_cur}: rileggila")
        if cur and cur["corpo"] == norm:
            raise NessunCambiamento(f"{tipo}: uguale alla v{n_cur}")
        _riferimenti(conn, tipo, norm)
        rec = {"tipo": tipo, "versione": n_cur + 1, "corpo": norm, "nota": nota.strip(), "autore": autore,
               "creata_il": datetime.now(timezone.utc).isoformat(), "origine": origine,
               "origine_testo_sha256": _sha(origine_testo), "prev": cur["hash"] if cur else GENESIS}
        rec["hash"] = entry_hash(rec)
        conn.execute(
            f"INSERT INTO impostazione ({_COLONNE}) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (tipo, rec["versione"], json.dumps(norm), rec["nota"], autore,
             datetime.fromisoformat(rec["creata_il"]), origine, origine_testo, rec["prev"], rec["hash"],
             json.dumps(rec, sort_keys=True)))
    return versione(conn, tipo, rec["versione"], chiave=chiave)


def _piatto(x, prefisso: str = "") -> dict:
    if isinstance(x, dict):
        out = {}
        for k, v in x.items():
            out |= _piatto(v, f"{prefisso}.{k}" if prefisso else str(k))
        return out or {prefisso: {}}
    if isinstance(x, list):
        out = {}
        for i, v in enumerate(x):
            out |= _piatto(v, f"{prefisso}[{i}]")
        return out or {prefisso: []}
    return {prefisso: x}


ASSENTE = "(assente)"


def diff(prima: dict, dopo: dict) -> list[dict]:
    """Cosa cambia fra due corpi, valore per valore."""
    a, b = _piatto(prima), _piatto(dopo)
    return [{"percorso": k, "prima": a.get(k, ASSENTE), "dopo": b.get(k, ASSENTE)}
            for k in sorted(a.keys() | b.keys()) if a.get(k, ASSENTE) != b.get(k, ASSENTE)]
