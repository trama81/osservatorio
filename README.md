# Osservatorio

Osservatorio indipendente in italiano su più argomenti: oggi **Bitcoin** e **AI**. Per ogni argomento
raccoglie notizie da fonti primarie, media, analisi, istituzioni e community, le classifica, scarta il
rumore e traduce in italiano le notizie in inglese (dalle Impostazioni si può tornare all'originale
inglese al volo). I link restano quelli originali.

I riquadri in alto scelgono l'argomento; titolo, fonti, categorie, filtri, viste salvate e preferiti
cambiano con lui e restano indipendenti. L'indirizzo segue l'argomento (`…/#bitcoin`, `…/#ai`).

Ispirato all'[Osservatorio AI di Enkk](https://enkk.me/aio/) e alla sua rilettura
[osservatorio-security](https://github.com/sverz1/osservatorio-security): stessa architettura (sito
statico + script che genera `data.js` + GitHub Action), codice riscritto da zero.

## Come funziona

Per i dettagli sulle logiche del backend vedi la [guida al backend](docs/GUIDA_BACKEND.md).

```
config/topics.json                  elenco degli argomenti (ordine dei riquadri, nome, colori, icona)
config/topics/<id>/sources.json     fonti dell'argomento (URL, genere, lingua, filtro, quota giornaliera)
config/topics/<id>/rules.json       regole dell'argomento (categorie, scartate, punteggio, vicende, viste)
scripts/build_data.py               per ogni argomento: feed -> filtro -> classificazione -> vicende -> punteggio -> traduzione
scripts/ai_translate.py             traduzione EN->IT con Gemini Flash-Lite delle notizie tenute (serve GEMINI_API_KEY)
scripts/translate.py                traduzione EN->IT offline di riserva (modello Argos/OPUS-MT con ctranslate2)
data/<id>/data.js                   dati mostrati dal sito (ultimi 7 giorni)
data/<id>/data-old.js               giorni precedenti, scaricati solo quando servono
data/<id>/items.json                archivio delle notizie degli ultimi 30 giorni
data/<id>/status.json               stato di ogni sorgente all'ultimo aggiornamento
data/topics.js                      riepilogo per i riquadri in alto
data/translations_ai.json           cache delle traduzioni di Gemini (comune a tutti gli argomenti)
data/translations.json              cache delle traduzioni offline (comune a tutti gli argomenti)
index.html, app.js, styles.css      interfaccia (nessuna dipendenza)
.github/workflows/update-data.yml   aggiornamento automatico ogni 30 minuti
```

## Aggiungere un argomento

1. Copia la cartella di un argomento esistente, es. `config/topics/ai/` in `config/topics/spazio/`.
2. In `sources.json` metti le fonti; in `rules.json` adatta `topic_rx` (parole che dicono se una notizia
   è in tema), le categorie con le loro parole chiave e colori, `genres`, `presets` (viste) e `keep_terms`
   (nomi da non tradurre).
3. Aggiungi una riga in `config/topics.json` con `id` uguale al nome della cartella, `name`, `tagline`,
   `about`, `icon` e colori. Il sito mostrerà «Osservatorio <name>» e un nuovo riquadro.
4. Salva (Commit changes): il controllo automatico verifica i file e il workflow genera i dati.

Per spegnere un argomento senza cancellarlo: `"off": true` nella sua riga di `topics.json`.

### Classificazione (esempio: Bitcoin)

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

Tutte le soglie e le parole chiave sono nel `rules.json` dell'argomento. L'argomento AI parte dalle categorie
dell'Osservatorio di Enkk e ne aggiunge alcune: Sicurezza, Policy, Evaluation, Matematica, Modelli, Robotica,
Bio & Medicina, Immagini audio & video, Scienza, Ricerca, Strumenti per sviluppatori, Prodotti & App,
Business & Economia, Società. Una regola di scarto può valere solo per alcune fonti con `"src": ["id", ...]`
(es. le pagine di assistenza di Anthropic e Mistral).

## Modificare le fonti

Solo chi ha accesso in scrittura al repository può farlo (i visitatori del sito no).

1. Apri il `sources.json` dell'argomento, es. [Bitcoin](https://github.com/trama81/osservatorio/edit/main/config/topics/bitcoin/sources.json)
   o [AI](https://github.com/trama81/osservatorio/edit/main/config/topics/ai/sources.json), direttamente nell'editor di GitHub (anche da telefono).
2. Ogni riga è una fonte. Per aggiungerne una, copia una riga simile e cambia `id`, `name`, `badge`,
   `site` e `url`; per toglierne una, cancella la riga. Il significato di ogni campo è in cima al file.
3. Premi **Commit changes**. Il workflow parte da solo: controlla il file (se c'è un errore, ad esempio
   una virgola, lo segnala nella scheda Actions e il sito resta com'era) e rigenera le notizie in
   pochi minuti.

Allo stesso modo il `rules.json` dell'argomento contiene parole chiave, categorie e pesi dell'importanza.

## Agenda

La scheda "Agenda" elenca gli eventi futuri citati nelle notizie (rilasci, aggiornamenti di rete, lanci, conferenze, scadenze, leggi, udienze, decisioni). Li legge Gemini nella stessa chiamata della classificazione, quindi senza chiamate in più: ogni evento è salvato nell'archivio come `ev` e pubblicato in `data.js` come `events`, con il link alla notizia. Se la notizia dice solo il mese, l'evento compare senza giorno; quando la data passa sparisce da solo. Sono esclusi gli eventi di notizie scartate come fuori tema. `data/<argomento>/events_seed.json` contiene gli eventi della prova del 19 dicembre 2026 e si può cancellare dopo il 20 gennaio 2027.

## Report settimanale

Ogni lunedì alle 6:00 UTC il workflow **Report settimanale** chiede a un modello Gemini una sintesi in italiano delle notizie tenute negli ultimi 7 giorni, per ogni argomento. Il testo finisce in `data/<argomento>/reports.js` (ultime 26 settimane) e il sito lo mostra nella scheda "Report settimanale". Ogni report si può scaricare in PDF o Markdown: i file sono in `data/<argomento>/reports/`, creati da `scripts/report_files.py`.

Per attivarlo, gratis:

1. Crea una chiave su [Google AI Studio](https://aistudio.google.com/apikey) in un progetto **senza fatturazione**. Senza fatturazione Google non può addebitare nulla: a quota finita risponde con un errore e basta.
2. Salvala nel repo in Settings → Secrets and variables → Actions → New repository secret, con nome `GEMINI_API_KEY`.
3. Per provarlo subito: Actions → Report settimanale → Run workflow.

Senza la chiave il workflow non fa nulla. Se la quota gratuita è esaurita o il modello non risponde, il giro fallisce senza salvare niente. I modelli provati, in ordine, sono in `scripts/weekly_report.py` (`DEFAULT_MODELS`).

## Avvio locale

```bash
python3 scripts/serve.py            # http://localhost:4173
pip install -r requirements.txt     # facoltativo, per la traduzione
python3 scripts/build_data.py       # rigenera tutti gli argomenti
python3 scripts/build_data.py --topic ai --no-translate
```

## Pubblicazione

Dopo una modifica a `app.js` o `styles.css` aumenta il numero `?v=` in `index.html`, così i browser non usano la copia vecchia (GitHub Pages la tiene in cache 10 minuti).

Il workflow `update-data.yml` gira ogni 30 minuti e committa `data/` solo se cambia.
Per pubblicare con GitHub Pages (gratuito solo per repo pubblici): Settings → Pages → Deploy from a
branch → `main` / root.

Non è consulenza finanziaria. Titoli e contenuti appartengono alle rispettive fonti.
