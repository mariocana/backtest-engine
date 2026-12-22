"""Lo schema di ogni tipo di impostazione. Una versione che non lo rispetta non entra.

- `Perimetro` è nato da research-engine/src/ricerca/perimetro.py, controlli compresi; dal 07/12/2026 ha in più
  i costi (slippage) e la soglia sull'OOS per destinazione (`check_oos`), che research-engine non ha.
- `PropEval` e `PropFunded` hanno i campi che leggono prop_sim.leggi_prop() e funded_sim.regole():
  null dove il file dice "none" ("un valore che non si conosce si lascia none, non si stima").
- `PipelineProp` ha le soglie che i giudici applicano oggi nel codice (check_report.FASI,
  lab.VIA_B_*, gate_marginale.SOGLIA_IID), più la descrizione degli stage di pipeline_status.json.
- `PipelineLive` è la bozza di pipeline_live.md; `da_confermare` elenca i valori segnati `?`.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer, model_validator


class Rigido(BaseModel):
    model_config = ConfigDict(extra="forbid")


CHIAVE = re.compile(r"^[a-z0-9_]+$")


def _chiavi(d: dict) -> dict:
    cattive = [k for k in d if not CHIAVE.match(k)]
    if cattive:
        raise ValueError(f"chiavi non valide (solo a-z, 0-9, _): {cattive}")
    return d


# ---------------------------------------------------------------- perimetro

MICRO = 10          # motore.misura riporta media_per_trade per contratto intero
DEFAULT_DESTINATION = "prop"


class Horizon(Rigido):
    attivo: bool
    cosa: str
    flat_a_fine_giornata: bool
    misura: str | None = None


class Market(Rigido):
    dati: bool
    # lo slippage di questo mercato (07/12/2026); null = quello di costi, 0 = spento per questo mercato
    slippage_tick_per_lato: float | None = Field(default=None, ge=0, le=10)


class StatiDalVivo(Rigido):
    """Gli stati del dal vivo contro il backtest (fase 3 del piano del live, decisione f del 09/12/2026). Si scrivono
    prima di partire e non si cambiano guardando una strategia in difficoltà: per questo nessun valore ha un default.
    - rodaggio: fino a `rodaggio_trade` trade dal vivo la versione non ha stato;
    - avviso: gli ultimi `finestra_trade` trade sotto il `avviso_percentile` delle stesse finestre del backtest (OOS),
      oppure il drawdown attuale dall'ultimo massimo oltre il `drawdown_avviso_percentile` del drawdown massimo dei
      percorsi del backtest lunghi quanto il dal vivo;
    - critica: lo stesso con `critico_percentile` e `drawdown_critico_percentile`.
    I percorsi si rifanno a blocchi di trade consecutivi (`blocco_trade`) e, per il ventaglio giorno per giorno, di
    sessioni (`blocco_sessioni`), su tutti i giorni feriali."""
    rodaggio_trade: int = Field(ge=1)
    finestra_trade: int = Field(ge=5)
    avviso_percentile: float = Field(gt=0, lt=50)
    critico_percentile: float = Field(gt=0, lt=50)
    drawdown_avviso_percentile: float = Field(gt=50, lt=100)
    drawdown_critico_percentile: float = Field(gt=50, lt=100)
    blocco_trade: int = Field(ge=1)
    blocco_sessioni: int = Field(ge=1)

    @model_validator(mode="after")
    def _ordine(self):
        if self.critico_percentile >= self.avviso_percentile:
            raise ValueError("critico_percentile va sotto avviso_percentile")
        if self.drawdown_critico_percentile <= self.drawdown_avviso_percentile:
            raise ValueError("drawdown_critico_percentile va sopra drawdown_avviso_percentile")
        return self


class Destination(Rigido):
    cosa: str
    # la statistica che decide (08/12/2026): errori standard dell'eccesso (fino al perimetro v5) o il t della media per
    # trade. Gli errori standard tengono fissi vinto e perso medi e escono più alti del t (in mediana +17% sui report
    # del Lab): dal v6 decide il t. Almeno una delle due; ci sono tutte e due, devono passare tutte e due
    errori_standard_min: float | None = Field(default=None, gt=0)
    t_min: float | None = Field(default=None, gt=0)
    trade_min: int | None = Field(default=None, ge=2)            # i trade minimi dell'IS (e di una misura)
    # le code: il t senza il miglior 1% dei trade deve stare SOPRA questo valore, nell'IS e nell'OOS
    t_senza_migliori_min: float | None = None
    dollari_al_giorno_per_micro_min: float | None = Field(default=None, ge=0)
    media_per_trade_per_micro_da_guardare: float | None = Field(default=None, ge=0)
    dollari_al_giorno_per_micro_da_guardare: float | None = Field(default=None, ge=0)
    # la soglia sull'OOS (07/12/2026), per la prova d'ingresso: errori standard dell'OOS e il suo eccesso rispetto a
    # quello dell'IS (0,5 = almeno la metà, nello stesso verso). Senza (null) l'OOS non ha soglie, come prima
    oos_errori_standard_min: float | None = Field(default=None, gt=0)
    oos_quota_eccesso_is_min: float | None = Field(default=None, ge=0, le=1)
    # con il t (08/12/2026): il t dell'OOS, il suo guadagno medio per trade rispetto a quello dell'IS, i trade minimi
    oos_t_min: float | None = Field(default=None, gt=0)
    oos_quota_media_is_min: float | None = Field(default=None, ge=0, le=1)
    oos_trade_min: int | None = Field(default=None, ge=2)
    # gli stati del dal vivo (fase 3, 09/12/2026). Senza (null) il Lab calcola i numeri ma non dà uno stato
    stati: StatiDalVivo | None = None

    @model_validator(mode="after")
    def _una_statistica(self):
        if self.errori_standard_min is None and self.t_min is None:
            raise ValueError("serve una soglia della misura: errori_standard_min o t_min")
        return self

    def soglie_ingresso(self) -> bool:
        """La prova d'ingresso ha qualcosa da controllare su IS e OOS."""
        return any(x is not None for x in (self.oos_errori_standard_min, self.oos_quota_eccesso_is_min, self.oos_t_min,
                                           self.oos_quota_media_is_min, self.oos_trade_min, self.t_min, self.trade_min,
                                           self.t_senza_migliori_min))


class Costs(Rigido):
    """I costi che il Lab aggiunge quando valuta (lab/slippage.py). 0: niente, come prima del 07/12/2026. È il
    valore per i mercati che non ne hanno uno loro (anche i simboli fuori dal perimetro, come YM o EC dello storico)."""
    slippage_tick_per_lato: float = Field(default=0, ge=0, le=10)


class MeasureRules(Rigido):
    periodo: tuple[date, date]
    idee_al_mese_max: int = Field(ge=1)


class SoglieRobustezza(Rigido):
    """Le soglie dei controlli di robustezza (fase 6, 09/12/2026). Nessun default: le scrive Mario. Senza questo
    blocco il Lab mostra i numeri e nessun esito; il gate è informativo e non ferma la prova d'ingresso."""
    pf_senza_migliori_min: float = Field(gt=0)              # profit factor senza i 5 trade migliori
    permutazione_p_max: float = Field(gt=0, lt=1)           # permutazione del segno dei trade
    anni_in_guadagno_quota_min: float = Field(gt=0, le=1)   # quota degli anni dell'IS in guadagno
    dsr_min: float = Field(gt=0, lt=1)                      # Deflated Sharpe Ratio
    vicini_in_guadagno_quota_min: float = Field(gt=0, le=1)  # 7: i punti vicini a quelli della SPEC
    griglia_in_guadagno_quota_min: float = Field(gt=0, le=1)  # 8: tutta la griglia
    wf_anni_in_guadagno_quota_min: float = Field(gt=0, le=1)  # 9: gli anni del walk-forward
    pbo_max: float = Field(gt=0, lt=1)                      # 11: probabilità di overfitting del backtest


class Perimetro(Rigido):
    orizzonti: dict[str, Horizon]
    mercati: dict[str, Market]
    destinazioni: dict[str, Destination]
    misura: MeasureRules
    costi: Costs = Field(default_factory=Costs)
    robustezza: SoglieRobustezza | None = None

    @model_validator(mode="after")
    def _default_esiste(self):
        if DEFAULT_DESTINATION not in self.destinazioni:
            raise ValueError(f"manca la destinazione {DEFAULT_DESTINATION!r}: è quella delle idee nate prima delle destinazioni")
        return self

    def check_idea(self, horizon: str, market: str, destination: str | None = None) -> list[str]:
        out = []
        if destination is not None and destination not in self.destinazioni:
            out.append(f"destinazione {destination!r} sconosciuta: {sorted(self.destinazioni)}")
        h = self.orizzonti.get(horizon)
        if h is None:
            out.append(f"orizzonte {horizon!r} sconosciuto: {sorted(self.orizzonti)}")
        elif not h.attivo:
            out.append(f"orizzonte {horizon!r} spento nel perimetro")
        elif h.misura is None:
            out.append(f"orizzonte {horizon!r} acceso ma senza una misura: non si puo giudicare")
        m = self.mercati.get(market)
        if m is None:
            out.append(f"mercato {market!r} non nel perimetro: {sorted(self.mercati)}")
        elif not m.dati:
            out.append(f"mercato {market!r}: mancano i dati nel lake")
        return out

    @staticmethod
    def _statistica(m: dict, es_min, t_min, trade_min, senza_min, chi: str = "") -> list[str]:
        """Le soglie di una serie di trade (una misura, un IS, un OOS): errori standard, t, trade, code."""
        out, f = [], (lambda x: "n/d" if x is None else f"{x:.2f}")
        if es_min is not None and (m.get("errori_standard") is None or m["errori_standard"] < es_min):
            out.append(f"{chi}errori standard {f(m.get('errori_standard'))} < {es_min}")
        if t_min is not None and (m.get("t") is None or m["t"] != m["t"] or m["t"] < t_min):
            out.append(f"{chi}t {f(m.get('t'))} < {t_min}")
        if trade_min is not None and (m.get("trade") or 0) < trade_min:
            out.append(f"{chi}{m.get('trade') or 0} trade < {trade_min}")
        if senza_min is not None and (m.get("t_senza_migliori") is None or m["t_senza_migliori"] <= senza_min):
            out.append(f"{chi}t senza i {m.get('migliori_tolti', '?')} trade migliori {f(m.get('t_senza_migliori'))}, "
                       f"non sopra {senza_min:g}")
        return out

    def check_measure(self, metrics: dict, destination: str = DEFAULT_DESTINATION) -> list[str]:
        r = self.destinazioni[destination]
        out = self._statistica(metrics, r.errori_standard_min, r.t_min, r.trade_min, r.t_senza_migliori_min)
        if r.dollari_al_giorno_per_micro_min is not None:
            d = metrics.get("dollari_al_giorno_per_micro")
            if d is None or d < r.dollari_al_giorno_per_micro_min:
                out.append(f"$ al giorno per micro {d if d is None else round(d, 2)} < {r.dollari_al_giorno_per_micro_min}")
        return out

    def to_watch(self, metrics: dict, destination: str = DEFAULT_DESTINATION) -> list[str]:
        r, out = self.destinazioni[destination], []
        m = metrics.get("media_per_trade")
        if r.media_per_trade_per_micro_da_guardare is not None and m is not None:
            out.append(f"media per trade ${m / MICRO:.2f} per micro, da confrontare con ${r.media_per_trade_per_micro_da_guardare:.2f}")
        d = metrics.get("dollari_al_giorno_per_micro")
        if r.dollari_al_giorno_per_micro_da_guardare is not None and d is not None:
            out.append(f"$ al giorno per micro {d:.2f}, da confrontare con {r.dollari_al_giorno_per_micro_da_guardare:.2f}")
        return out

    def slippage(self, simbolo: str) -> float:
        """I tick per lato di slippage del simbolo: quelli del suo mercato, se no quelli di costi."""
        m = self.mercati.get(simbolo.lstrip("@").upper())
        if m is not None and m.slippage_tick_per_lato is not None:
            return m.slippage_tick_per_lato
        return self.costi.slippage_tick_per_lato

    def check_oos(self, oos: dict, is_: dict, destination: str) -> list[str]:
        """Cosa manca a IS e OOS per la destinazione (vuoto: passa). oos e is_: le metriche di misura.misura.
        Dell'IS le soglie della misura (t, trade, code: lo storico non è passato dalla misura del Lab), tranne
        errori_standard_min, che fino al v5 non si chiedeva qui; dell'OOS le sue."""
        r = self.destinazioni[destination]
        out = self._statistica(is_, None, r.t_min, r.trade_min, r.t_senza_migliori_min, "IS: ")
        out += self._statistica(oos, None, r.oos_t_min, r.oos_trade_min, r.t_senza_migliori_min, "OOS: ")
        if r.oos_quota_media_is_min is not None:
            if is_["media_per_trade"] <= 0:
                out.append(f"l'IS non guadagna (media {is_['media_per_trade']:.2f} $ a trade): non c'è niente da confermare")
            elif oos["media_per_trade"] < r.oos_quota_media_is_min * is_["media_per_trade"]:
                out.append(f"media dell'OOS {oos['media_per_trade']:.2f} $ a trade < {r.oos_quota_media_is_min:g} x "
                           f"quella dell'IS ({is_['media_per_trade']:.2f} $)")
        if r.oos_errori_standard_min is not None and oos["errori_standard"] < r.oos_errori_standard_min:
            out.append(f"errori standard dell'OOS {oos['errori_standard']:.2f} < {r.oos_errori_standard_min}")
        if r.oos_quota_eccesso_is_min is not None:
            if is_["eccesso_pp"] <= 0:
                out.append(f"l'IS non ha eccesso ({is_['eccesso_pp']:.2f} pp): non c'è niente da confermare")
            elif oos["eccesso_pp"] < r.oos_quota_eccesso_is_min * is_["eccesso_pp"]:
                out.append(f"eccesso dell'OOS {oos['eccesso_pp']:.2f} pp < {r.oos_quota_eccesso_is_min:g} x quello "
                           f"dell'IS ({is_['eccesso_pp']:.2f} pp)")
        return out


# ---------------------------------------------------------------- prop

Num = float | None


class ProgrammaEval(Rigido):
    nome: str
    conto: float = Field(gt=0)
    target: float = Field(gt=0)
    mll: float = Field(gt=0)
    trailing: Literal["eod", "intraday", "static"]
    lock_sopra_conto: Num = None
    consistency: Num = Field(default=None, ge=0, le=1)
    dll: Num = Field(default=None, ge=0)
    dll_tipo: Literal["soft", "hard"] = "soft"
    giorni_max: int = Field(default=0, ge=0)
    min_giorni: int = Field(default=0, ge=0)
    target_fase2: float = Field(default=0, ge=0)
    costo_tentativo: Num = Field(default=None, ge=0)
    attivazione: Num = Field(default=None, ge=0)
    comm_micro_rt: Num = Field(default=None, ge=0)
    comm_rt: dict[str, Num] = Field(default_factory=dict, description="altri micro, per simbolo: MGC, ...")
    slippage_incluso: bool = Field(default=True, description="i costi dei micro hanno dentro 1 tick (versioni di "
                                   "prima del 22/12/2026); false: sono la commissione vera")
    automazione: Literal["si", "no", "none", "mt5"] = "none"
    max_micro: int | None = Field(default=None, ge=1)
    fonte: str = ""
    verificato: date | None = None

    @field_validator("comm_rt")
    @classmethod
    def _simboli(cls, v):
        cattivi = [k for k in v if not re.fullmatch(r"[A-Z0-9]+", k)]
        if cattivi:
            raise ValueError(f"simboli non validi (maiuscole e cifre): {cattivi}")
        return v


class ProgrammaFunded(Rigido):
    nome: str
    conto: float = Field(gt=0)
    mll: float = Field(gt=0)
    lock_sopra_conto: float = Field(ge=0)
    lock_oltre: float = Field(ge=0)
    dll: float = Field(ge=0)
    giorni_qual: int = Field(ge=0)
    giorno_min: float = Field(ge=0)
    payout_min: float = Field(ge=0)
    payout_max: float = Field(ge=0)
    payout_quota: float = Field(ge=0, le=1)
    split: float = Field(ge=0, le=1)
    payout_n: int = Field(ge=0)
    consistency: float = Field(default=0, ge=0, le=1)
    scaling: str | None = None
    fonte: str = ""
    verificato: date | None = None


class PropEval(Rigido):
    programmi: dict[str, ProgrammaEval] = Field(min_length=1)

    @field_validator("programmi")
    @classmethod
    def _chiavi_valide(cls, v):
        return _chiavi(v)


class PropFunded(Rigido):
    programmi: dict[str, ProgrammaFunded] = Field(min_length=1)

    @field_validator("programmi")
    @classmethod
    def _chiavi_valide(cls, v):
        return _chiavi(v)


# ---------------------------------------------------------------- pipeline prop

class GateIS(Rigido):
    t_min: float
    wr_min: float = Field(ge=0, le=100, description="percento")
    rr_min: float = Field(ge=0)
    rr_max: float = Field(gt=0)

    @model_validator(mode="after")
    def _rr(self):
        if self.rr_min > self.rr_max:
            raise ValueError("rr_min > rr_max")
        return self


class GateOOS(GateIS):
    dd_max_x_is: float | None = Field(default=None, gt=0)


class ViaB(Rigido):
    t_min: float = Field(description="soglia t = max(t_min, t atteso del massimo di k strategie a edge zero)")
    trade_peggiore_per_micro_max: float = Field(gt=0)


class GateMarginale(Rigido):
    prop: str = Field(description="chiave in prop_eval")
    delta_iid_min_pp: float
    delta_contiguo_min_pp: float
    avg_trade_candidata_min: float = Field(description="strettamente maggiore")
    giornata_peggiore_entro_dll: bool
    n_sim: int = Field(ge=100)
    seed: int


class Finestre(Rigido):
    s1_giorni: int = Field(ge=1)
    is_dal: date
    is_al: date
    oos_dal: date

    @model_validator(mode="after")
    def _ordine(self):
        if not self.is_dal < self.is_al < self.oos_dal:
            raise ValueError("serve is_dal < is_al < oos_dal")
        return self


class Stage(Rigido):
    id: int = Field(ge=0)
    nome: str
    breve: str
    gate: str


class PipelineProp(Rigido):
    finestre: Finestre
    gate_is: GateIS
    gate_oos: GateOOS
    via_b: ViaB
    gate_marginale: GateMarginale
    stage: list[Stage]


# ---------------------------------------------------------------- pipeline generale (30/11/2026)
# La costruzione è una sola, senza destinazione e senza criterio di edge: SPEC bloccata, s1 (la meccanica),
# IS e OOS validi (i preliminari tornano; l'OOS una volta sola). Se ha un edge, e per chi, lo dicono le
# verifiche: prop qui sotto, live (la bozza di pipeline_live). Nessuna verifica manda al cimitero.

class Pipeline(Rigido):
    """La costruzione: le finestre di s1, IS e OOS, e i passi (per chi legge)."""
    finestre: Finestre
    stage: list[Stage]


class VerificaProp(Rigido):
    """Passa da sola (via A: il profilo prop del corso su IS e OOS) oppure se alza il pass rate del book
    fuori campione (gate marginale), con il trade peggiore dell'IS dentro il limite per micro."""
    via_a: GateIS
    gate_oos: GateOOS
    trade_peggiore_per_micro_max: float = Field(gt=0, description="IS, report / 10: il daily loss della prop")
    gate_marginale: GateMarginale


# ---------------------------------------------------------------- pipeline live (bozza)

class RischioLive(Rigido):
    conto_min: float = Field(gt=0)
    dd_stop_programma_pct: float = Field(gt=0, le=100)
    dd_book_p95_12m_max_pct: float = Field(gt=0, le=100)
    trade_peggiore_max_pct: float = Field(gt=0, le=100)
    giorno_peggiore_book_max_pct: float = Field(gt=0, le=100)
    costi_fissi_max_pct_anno: float = Field(ge=0, le=100)


class EdgeLive(Rigido):
    t_min: float
    edge_lordo_min_x_costo: float = Field(gt=0)
    peggiori_12m_min_frazione_anno_medio: float
    anni_negativi_max: int = Field(ge=0)
    anni_min: int = Field(ge=1)
    trade_min: int = Field(ge=1)


class FragilitaLive(Rigido):
    vicinato_pct: float = Field(gt=0)
    vicinato_t_min: float
    costi_x: float = Field(gt=1)
    due_meta_positive: bool


class FuoriCampioneLive(Rigido):
    riserva_dal: date
    t_min: float
    avg_min_frazione_is: float = Field(ge=0)
    dd_max_x_is: float = Field(gt=0)


class ForwardLive(Rigido):
    trade_min: int = Field(ge=1)
    mesi_min: int = Field(ge=0)
    replica_trade_min_pct: float = Field(gt=0, le=100)
    replica_net_tolleranza_pct: float = Field(ge=0)


class ScaliniLive(Rigido):
    frazioni: list[float] = Field(min_length=1)
    trade_per_scalino: int = Field(ge=1)


class SpegnimentoLive(Rigido):
    avg_ultimi_n_trade: int = Field(ge=1)
    avg_min: float


class PipelineLive(Rigido):
    bozza: bool
    rischio: RischioLive
    edge: EdgeLive
    fragilita: FragilitaLive
    fuori_campione: FuoriCampioneLive
    forward: ForwardLive
    scalini: ScaliniLive
    spegnimento: SpegnimentoLive
    da_confermare: list[str] = Field(default_factory=list, description="percorsi dei valori segnati ? nella bozza")

    @model_validator(mode="after")
    def _percorsi(self):
        d = self.model_dump()
        for p in self.da_confermare:
            x = d
            for parte in p.split("."):
                if not isinstance(x, dict) or parte not in x:
                    raise ValueError(f"da_confermare: {p!r} non è un valore della pipeline")
                x = x[parte]
        return self


class EdgeVerificaLive(Rigido):
    """Lo spessore dell'edge per il live, sull'IS. Il t e i trade vengono dal perimetro (destinazione live, decisione
    di Mario del 09/12/2026): t_min e trade_min restano solo per leggere la bozza v1."""
    t_min: float | None = None
    trade_min: int | None = Field(default=None, ge=1)
    edge_lordo_min_x_costo: float = Field(gt=0)               # guadagno lordo medio per trade / costo per trade
    peggiori_12m_min_frazione_anno_medio: float               # i peggiori 12 mesi di fila >= questa x l'anno medio
    anni_negativi_max: int = Field(ge=0)
    anni_min: int = Field(ge=1)

    @model_serializer(mode="wrap")
    def _senza_vuoti(self, h):
        return {k: v for k, v in h(self).items() if not (k in ("t_min", "trade_min") and v is None)}


class DalVivoLive(Rigido):
    """Il fuori campione del live (09/12/2026): l'OOS 2025-2026 con le soglie live del perimetro, più il dal vivo
    della fase 3. La riserva dal 01/07/2026 per le strategie del book era già vista."""
    destinazione: str = Field(default="prop", pattern="^(prop)$")
    stati_ammessi: list[Literal["buona", "avviso"]] = Field(min_length=1)


class VerificaLive(Rigido):
    """La verifica live: le soglie della prova d'ingresso nel portafoglio live. Finché è bozza la prova non si fa.
    fragilita e spegnimento restano solo per leggere la bozza v1: la fragilità è la robustezza della fase 6, lo
    spegnimento gli stati della fase 3 (decisione b)."""
    bozza: bool
    rischio: RischioLive
    edge: EdgeVerificaLive
    fragilita: FragilitaLive | None = None
    fuori_campione: FuoriCampioneLive | None = None
    dal_vivo: DalVivoLive | None = None
    forward: ForwardLive
    scalini: ScaliniLive
    spegnimento: SpegnimentoLive | None = None
    da_confermare: list[str] = Field(default_factory=list, description="percorsi dei valori ancora da confermare")

    @model_serializer(mode="wrap")
    def _senza_vuoti(self, h):       # i campi della bozza v1 che la verifica non bozza non ha: assenti, non null
        return {k: v for k, v in h(self).items()
                if not (k in ("fragilita", "fuori_campione", "dal_vivo", "spegnimento") and v is None)}

    @model_validator(mode="after")
    def _percorsi(self):
        d = self.model_dump()
        for p in self.da_confermare:
            x = d
            for parte in p.split("."):
                if not isinstance(x, dict) or parte not in x:
                    raise ValueError(f"da_confermare: {p!r} non è un valore della verifica")
                x = x[parte]
        if not self.bozza:
            if self.da_confermare:
                raise ValueError("una verifica non bozza non ha valori da confermare")
            vecchi = [k for k in ("fragilita", "fuori_campione", "spegnimento") if getattr(self, k) is not None]
            vecchi += [f"edge.{k}" for k in ("t_min", "trade_min") if getattr(self.edge, k) is not None]
            if vecchi:
                raise ValueError(f"una verifica non bozza non ha {', '.join(vecchi)}: il t e i trade vengono dal "
                                 "perimetro, la fragilità è la robustezza (fase 6), lo spegnimento gli stati dal vivo "
                                 "(fase 3), il fuori campione è dal_vivo")
            if self.dal_vivo is None:
                raise ValueError("serve dal_vivo: il fuori campione del live è il dal vivo della fase 3")
            if not all(0 < f <= 1 for f in self.scalini.frazioni) or self.scalini.frazioni != sorted(self.scalini.frazioni):
                raise ValueError("scalini.frazioni: crescenti, fra 0 e 1")
        return self


# ---------------------------------------------------------------- il portafoglio live (fase 7, 09/12/2026)

class VocePortafoglio(Rigido):
    slug: str = Field(description="la versione della strategia (una riga del Lab)")
    micro: float = Field(gt=0, description="la size piena; quella in uso è micro x la frazione dello scalino")
    scalino: int = Field(default=1, ge=1, description="1 = la prima frazione di verifica_live.scalini")
    deroga: str | None = Field(default=None, description="entrata senza una prova d'ingresso live passata: perché")

    @model_serializer(mode="wrap")
    def _senza_deroga_vuota(self, h):
        d = h(self)
        if not (d.get("deroga") or "").strip():
            d.pop("deroga", None)
        return d


class PortafoglioLive(Rigido):
    """Il portafoglio live: il conto personale e le versioni che ci girano, con size piena e scalino. Una decisione
    di Mario, come il book; lo stesso blocco morbido (prova d'ingresso live passata o deroga scritta)."""
    conto: float = Field(gt=0)
    deciso_il: date
    attivo_dal: date | None = None
    strategie: list[VocePortafoglio] = Field(min_length=1)

    @model_validator(mode="after")
    def _una_volta(self):
        slug = [v.slug for v in self.strategie]
        if len(set(slug)) != len(slug):
            raise ValueError("una versione compare una volta sola nel portafoglio")
        if self.attivo_dal and self.attivo_dal < self.deciso_il:
            raise ValueError("attivo_dal viene dopo deciso_il")
        return self


# ---------------------------------------------------------------- il book di una prop

class VoceBook(Rigido):
    slug: str = Field(description="la versione della strategia (una riga del Lab)")
    micro: float = Field(gt=0)


class Book(Rigido):
    """Il book in vigore su una prop: le versioni che ci girano e quanti micro ciascuna. Una decisione di Mario, una
    catena di versioni per ogni prop (dal 17/12/2026); la scheda Conti lo confronta con i conti, il dal vivo
    e il modello in avanti ne leggono le voci. Nessuna prova d'ingresso, nessuna deroga."""
    prop: str = Field(description="una chiave di prop_eval: la chiave della catena di versioni")
    deciso_il: date
    attivo_dal: date | None = None
    strategie: list[VoceBook] = Field(min_length=1)

    @model_validator(mode="after")
    def _una_volta(self):
        slug = [v.slug for v in self.strategie]
        if len(set(slug)) != len(slug):
            raise ValueError("una versione compare una volta sola nel book")
        if self.attivo_dal and self.attivo_dal < self.deciso_il:
            raise ValueError("attivo_dal viene dopo deciso_il")
        return self


# ---------------------------------------------------------------- le commissioni di base

class CommissioniBase(Rigido):
    """I costi del micro (andata e ritorno) per chi non sta in un book: i seed del Paperlab, la panchina e il modello
    in avanti, il confronto in avanti contro il backtest fuori dal book, il live. Dentro un book valgono i costi della
    prop di quel book (prop_eval). Stessa forma dei costi di una prop: comm_micro_rt (MNQ e gli altri micro senza una
    voce propria) e comm_rt per simbolo (MGC, ...)."""
    comm_micro_rt: float = Field(ge=0)
    comm_rt: dict[str, float] = Field(default_factory=dict, description="altri micro, per simbolo: MGC, ...")
    slippage_incluso: bool = True      # come in ProgrammaEval
    fonte: str = ""

    @field_validator("comm_rt")
    @classmethod
    def _simboli(cls, v):
        cattivi = [k for k in v if not re.fullmatch(r"[A-Z0-9]+", k)]
        if cattivi:
            raise ValueError(f"simboli non validi (maiuscole e cifre): {cattivi}")
        return v


# ---------------------------------------------------------------- registro dei tipi

TIPI: dict[str, type[Rigido]] = {
    "perimetro": Perimetro,
    "pipeline": Pipeline,
    "verifica_prop": VerificaProp,
    "verifica_live": VerificaLive,
    "prop_eval": PropEval,
    "prop_funded": PropFunded,
    "pipeline_prop": PipelineProp,
    "pipeline_live": PipelineLive,
    "book": Book,
    "commissioni_base": CommissioniBase,
    "portafoglio_live": PortafoglioLive,
}
# superati dalla pipeline generale: restano leggibili (i report e i giudizi di prima puntano lì), niente versioni nuove
SUPERATI = {"pipeline_prop": "pipeline (la costruzione) e verifica_prop",
            "pipeline_live": "verifica_live"}
