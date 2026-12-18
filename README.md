# Osservatorio Bitcoin

Osservatorio indipendente su Bitcoin, in italiano. Raccoglie notizie da sviluppo del protocollo, media,
analisi on-chain, regolatori e community, le classifica, scarta il rumore (altcoin, previsioni di
prezzo, contenuti promozionali) e traduce in italiano le notizie in inglese. I link restano quelli
originali.

Ispirato all'[Osservatorio AI di Enkk](https://enkk.me/aio/) e alla sua rilettura
[osservatorio-security](https://github.com/sverz1/osservatorio-security): stessa architettura (sito
statico + script che genera `data.js` + GitHub Action), codice riscritto da zero.

## Come funziona

```
config/sources.json   sorgenti (URL, genere, lingua, filtro Bitcoin, quota giornaliera)
config/rules.json     regole di classificazione (categorie, scartate, punteggio, vicende)
scripts/build_data.py feed -> filtro -> classificazione -> vicende -> punteggio -> traduzione -> data.js
scripts/translate.py  traduzione EN->IT offline e gratuita (modello Argos/OPUS-MT con ctranslate2)
data/items.json       archivio delle notizie degli ultimi 30 giorni
data/translations.json cache delle traduzioni
data/status.json      stato di ogni sorgente all'ultimo aggiornamento
index.html, app.js, styles.css   interfaccia (nessuna dipendenza)
.github/workflows/update-data.yml  aggiornamento automatico ogni ora
```

### Classificazione

- **Priorità**: gli spazi degli sviluppatori (mailing list bitcoindev, Delving Bitcoin, Optech, Bitcoin Core,
  PR Review Club) hanno un `boost` in `sources.json`; sicurezza, minacce AI/quantum e risposta di community e
  governance hanno bonus in `rules.json` (`category_bonus` e `hot.terms`).
- **Genere** (chi parla): Media, Sviluppo, Analisi & Ricerca, Istituzioni & Regolatori, Aziende & Annunci, Community.
  Deriva dalla fonte, con piccole correzioni sul titolo.
- **Categoria** (di cosa parla): Sicurezza & Custodia, Governance & Community, Protocollo & Sviluppo, Lightning & Layer 2,
  Regolamentazione & Policy, ETF & Istituzionali, Mining & Energia, Macro, Mercato & Prezzo, Adozione, Altro.
  Ogni categoria ha un'espressione a parole chiave; vince quella con più corrispondenze (il titolo pesa 3 volte la sintesi).
- **Scartate**: altcoin, previsioni di prezzo, classifiche, promozioni, podcast, raccolte fondi e le voci oltre
  la quota giornaliera della fonte. Restano visibili con «Mostra scartate».
- **Vicende**: notizie di fonti diverse con titoli simili (Jaccard o almeno 2 parole rare in comune, entro 4 giorni).
- **Da non perdere**: punteggio = termini ad alto impatto + fonte primaria + copertura da più fonti. Soglia 5.
- **Breaking**: massimo 3 notizie con punteggio ≥ 8 nelle ultime 24 ore.

Tutte le soglie e le parole chiave sono in `config/rules.json`.

### Dati di rete

Il pannello in alto (prezzo, blocco, fee, hashrate, difficoltà, halving) legge le API pubbliche di
[mempool.space](https://mempool.space) dal browser ogni minuto. Lo script salva anche uno snapshot di riserva.

## Modificare le fonti

Solo chi ha accesso in scrittura al repository può farlo (i visitatori del sito no).

1. Apri [config/sources.json](https://github.com/trama81/osservatorio-bitcoin/edit/main/config/sources.json)
   direttamente nell'editor di GitHub (anche da telefono).
2. Ogni riga è una fonte. Per aggiungerne una, copia una riga simile e cambia `id`, `name`, `badge`,
   `site` e `url`; per toglierne una, cancella la riga. Il significato di ogni campo è in cima al file.
3. Premi **Commit changes**. Il workflow parte da solo: controlla il file (se c'è un errore, ad esempio
   una virgola, lo segnala nella scheda Actions e il sito resta com'era) e rigenera le notizie in
   pochi minuti.

Allo stesso modo `config/rules.json` contiene parole chiave, categorie e pesi dell'importanza.

## Avvio locale

```bash
python3 scripts/serve.py            # http://localhost:4173
pip install -r requirements.txt     # facoltativo, per la traduzione
python3 scripts/build_data.py       # rigenera data.js
python3 scripts/build_data.py --no-translate
```

## Pubblicazione

Il workflow `update-data.yml` gira ogni ora e committa `data.js` solo se cambia.
Per pubblicare con GitHub Pages (gratuito solo per repo pubblici): Settings → Pages → Deploy from a
branch → `main` / root. Con il repo pubblico si può portare il cron a ogni 15 minuti.

Non è consulenza finanziaria. Titoli e contenuti appartengono alle rispettive fonti.
