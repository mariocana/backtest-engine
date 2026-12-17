-- Un book per ogni prop (17/12/2026, decisione di Mario). Prima c'era un book solo, e la sua prop era un campo del corpo.
--
-- impostazione: la chiave della catena. Per `book` è la prop (corpo.prop), per gli altri tipi è ''. È una colonna
-- generata dal corpo, quindi niente UPDATE sulle versioni già scritte (la tabella è append-only) e il `raw` firmato
-- non cambia: l'hash delle versioni 1 e 2 del book (lucidflex_50k) resta quello di prima, verifica() continua a
-- passare. Le versioni si contano per catena: il book di ogni prop parte da v1.
ALTER TABLE impostazione ADD COLUMN chiave text GENERATED ALWAYS AS
    (CASE WHEN tipo = 'book' THEN corpo->>'prop' ELSE '' END) STORED;
ALTER TABLE impostazione ADD CONSTRAINT impostazione_chiave_check CHECK (chiave IS NOT NULL AND (tipo = 'book') = (chiave <> ''));
-- run punta a una versione di impostazione (perimetro, pipeline_prop): la chiave entra nel riferimento
ALTER TABLE run DROP CONSTRAINT run_impostazione_tipo_impostazione_versione_fkey;
ALTER TABLE run ADD COLUMN impostazione_chiave text NOT NULL DEFAULT '' CHECK (impostazione_chiave = '');
ALTER TABLE impostazione DROP CONSTRAINT impostazione_pkey;
ALTER TABLE impostazione ADD PRIMARY KEY (tipo, chiave, versione);
ALTER TABLE impostazione DROP CONSTRAINT impostazione_tipo_hash_key;
ALTER TABLE impostazione ADD CONSTRAINT impostazione_tipo_chiave_hash_key UNIQUE (tipo, chiave, hash);
ALTER TABLE impostazione DROP CONSTRAINT impostazione_tipo_prev_key;
ALTER TABLE impostazione ADD CONSTRAINT impostazione_tipo_chiave_prev_key UNIQUE (tipo, chiave, prev);
ALTER TABLE run ADD FOREIGN KEY (impostazione_tipo, impostazione_chiave, impostazione_versione)
    REFERENCES impostazione (tipo, chiave, versione);

-- le commissioni di base: i costi del micro per chi non è dentro un book (seed del Paperlab, panchina, in avanti
-- fuori dal book, live)
ALTER TABLE impostazione DROP CONSTRAINT impostazione_tipo_check;
ALTER TABLE impostazione ADD CONSTRAINT impostazione_tipo_check CHECK (tipo IN (
    'perimetro', 'pipeline_prop', 'pipeline_live', 'prop_eval', 'prop_funded',
    'pipeline', 'verifica_prop', 'verifica_live', 'book', 'portafoglio_live', 'commissioni_base'));

-- stato_dal_vivo: di quale prop è lo stato. '' = fuori da un book (costi di commissioni_base: in book_versione sta
-- allora la versione di commissioni_base). Le righe di prima: quelle dei modelli del book erano della sola prop
-- del book, lucidflex_50k. È un'aggiunta di colonna: il trigger append-only si spegne solo per il riempimento.
ALTER TABLE stato_dal_vivo ADD COLUMN prop text NOT NULL DEFAULT '';
ALTER TABLE stato_dal_vivo DISABLE TRIGGER stato_dal_vivo_append_only;
UPDATE stato_dal_vivo s SET prop = 'lucidflex_50k' FROM modello m WHERE m.id = s.modello_id AND m.tipo = 'book';
ALTER TABLE stato_dal_vivo ENABLE TRIGGER stato_dal_vivo_append_only;
ALTER TABLE stato_dal_vivo DROP CONSTRAINT stato_dal_vivo_destinazione_giro_id_perimetro_versione_book_key;
ALTER TABLE stato_dal_vivo ADD CONSTRAINT stato_dal_vivo_chiave_key
    UNIQUE (destinazione, giro_id, perimetro_versione, prop, book_versione);
