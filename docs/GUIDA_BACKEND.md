# Guida al funzionamento del backend

Questa guida spiega come l'Osservatorio raccoglie, filtra, classifica, traduce e pubblica le notizie.
Il "backend" non è un server: è un insieme di script Python eseguiti da GitHub Actions, che producono
file statici (`data/…`) letti dal sito su GitHub Pages.

## 1. Architettura in breve

```
            ┌──────────────────────── GitHub Actions ─────────────────────────┐
 feed RSS → │ check_config.py → build_data.py ─┬─ ai_classify.py (Gemini)      │ → commit di data/ → GitHub Pages → app.js
            │                                  └─ translate.py (Argos, offline)│
            │ weekly_report.py → report_files.py   (ogni lunedì)               │
            └─────────────────────────────────────────────────────────────────┘
```

- **Nessun database e nessun server**: lo stato è nei file JSON/JS dentro `data/`, versionati su Git.
- **Nessun costo**: Actions e Pages gratuiti (repo pubblico), traduzione offline, Gemini sul piano gratuito
  (facoltativo).
- **Multi-argomento**: ogni argomento (oggi `bitcoin` e `ai`) ha configurazione, dati e archivio propri.
- **Tutto opzionale degrada con grazia**: senza traduttore i testi restano in inglese, senza Gemini
  restano le parole chiave, una fonte che non risponde non blocca le altre.

## 2. File principali

| Percorso | Ruolo |
|---|---|
| `config/topics.json` | Elenco argomenti: id, nome, colori, icona, ordine dei riquadri, `off` per spegnerli |
| `config/topics/<id>/sources.json` | Fonti dell'argomento (una per riga) |
| `config/topics/<id>/rules.json` | Regole: filtri, categorie, scarti, punteggi, vicende, viste, termini da non tradurre |
| `scripts/check_config.py` | Valida la configurazione prima di ogni giro |
| `scripts/build_data.py` | Pipeline principale: scarica, filtra, classifica, raggruppa, punteggia, traduce, scrive |
| `scripts/ai_classify.py` | Categoria con Gemini Flash-Lite, sopra le parole chiave |
| `scripts/ai_translate.py` | Traduzione EN→IT con Gemini Flash-Lite delle notizie tenute |
| `scripts/translate.py` | Traduzione EN→IT offline di riserva, con cache |
| `scripts/weekly_report.py` | Report settimanale scritto da Gemini |
| `scripts/report_files.py` | Versioni Markdown e PDF dei report |
| `scripts/report_due.py` | Dice se il report della settimana manca (ripiego al cron) |
| `scripts/serve.py` | Server locale per provare il sito |
| `data/<id>/data.js` | Dati mostrati dal sito per l'argomento |
| `data/<id>/items.json` | Archivio delle notizie (finestra di 30 giorni) |
| `data/<id>/status.json` | Esito di ogni fonte all'ultimo giro |
| `data/<id>/reports.js`, `data/<id>/reports/` | Report settimanali (dati, .md, .pdf) |
| `data/topics.js` | Riepilogo argomenti per i riquadri in alto |
| `data/translations_ai.json` | Cache delle traduzioni di Gemini (comune a tutti) |
| `data/translations.json` | Cache delle traduzioni offline (comune a tutti) |
| `data/gemini_usage.json` | Contatore giornaliero delle chiamate a Gemini |

## 3. Ciclo di aggiornamento (workflow "Aggiorna notizie")

File: `.github/workflows/update-data.yml`.

**Quando parte**
- su `push` a `main` che tocca `config/**` o `scripts/**` (modifica delle fonti = rigenerazione immediata);
- da se stesso, ogni 30 minuti: a fine giro aspetta la prossima mezz'ora (:00 o :30) + 2 minuti e rilancia
  `workflow_dispatch` (catena). Serve perché il cron di GitHub qui non è mai partito;
- dal cron `2,32 * * * *`, tenuto come riserva per far ripartire la catena;
- a mano da Actions → Aggiorna notizie → Run workflow (se la catena si interrompe).

`concurrency: update-data` impedisce giri paralleli: al massimo uno in corso e uno in attesa.

**Passi**
1. Python 3.12 e `requirements.txt` (ctranslate2 + sentencepiece); il modello di traduzione è in cache.
2. `check_config.py`: se c'è un errore il giro si ferma e il sito resta com'era.
3. `build_data.py` con il secret `GEMINI_API_KEY` (facoltativo).
4. Commit di `data/` solo se cambiato. Se nel frattempo `main` è cambiato, il push fallisce e si rinuncia:
   il giro successivo rigenera tutto.
5. Se manca il report del lunedì e non è ancora stato tentato, avvia "Report settimanale" (sezione 6).
6. Rilancia il giro successivo.

## 4. Pipeline di `build_data.py`

```
load_topics → fetch_all → merge → ai_classify → process → traduzione → write_topic → write_index
```

Uso: `python3 scripts/build_data.py [--topic ai] [--no-translate]`.

### 4.1 Caricamento (`Topic`)
Per ogni argomento non spento legge `sources.json` e `rules.json` e precompila le espressioni regolari
(`topic_rx`, `broad_rx`, `offtopic_rx`, scarti, categorie, termini "hot", override del genere).

### 4.2 Download (`fetch_all`, `fetch_source`)
- Tutte le fonti di tutti gli argomenti in parallelo (16 thread), con User-Agent da browser.
- Se la fonte ha `fallback`, prova il secondo URL quando il primo fallisce o è vuoto.
- **Google News** va in coda singola (lock) con 1 s di pausa; su HTTP 429 aspetta 6 s e riprova una volta.
  È il collo di bottiglia del giro (~1,4 s per feed).
- L'errore di una fonte finisce in `status.json` e non ferma le altre.

### 4.3 Parsing (`parse_feed`, `clean_text`)
- Legge RSS e Atom con `xml.etree`; se l'XML è troncato o sporco lo ripara chiudendo l'ultimo `item/entry`.
- Pulizia titoli: toglie `Re:`/`Fwd:` e `[bitcoindev]` (le risposte in mailing list diventerebbero duplicati),
  il nome del sito in coda ai titoli di Google News, normalizza i trattini.
- Sintesi: HTML rimosso, frasi tipo "Read more" / "appeared first on" tolte, taglio a ~340 caratteri
  su fine frase. Per Google News la sintesi si scarta (è solo il titolo).
- Fonti `release`: il titolo viene prefissato con il nome del progetto.

### 4.4 Archivio (`merge`)
- Ogni notizia ha id = primi 12 caratteri dello SHA-1 dell'URL.
- Si aggiungono solo notizie nuove: stesso id o stesso titolo della stessa fonte = duplicato.
- Date future vengono riportate ad "adesso"; date mancanti = ora del giro.
- Si tengono `window_days` giorni (30); spariscono le notizie di fonti tolte dalla configurazione.
- Campi salvati in `items.json`: `id s u d to so lang seen ac`
  (fonte, url, data, titolo e sintesi originali, lingua, primo avvistamento, categoria Gemini).

### 4.5 Scarto (`discard_reason`)
Restituisce `"drop"` (eliminata del tutto), un motivo (scartata ma visibile con «Mostra scartate») o niente.
In ordine:
1. Fonti `relevance: broad/crypto`: tenute solo se il testo corrisponde a `broad_rx`, altrimenti `drop`.
2. Fonti con `filter: true`: devono corrispondere a `topic_rx`; se parlano del tema "largo" o di temi
   fuori tema diventano scartate ("Fuori tema"), altrimenti `drop`.
3. Titolo che corrisponde a `offtopic_rx` ma non a `topic_rx` → scartata (`offtopic_label`).
4. Regole `discard` di `rules.json` sul titolo (previsioni di prezzo, classifiche, promozioni…);
   una regola con `"src": [...]` vale solo per quelle fonti.

### 4.6 Classificazione

**Categoria** (`classify`), in ordine di precedenza:
1. `category` fissa della fonte (es. feed di release);
2. categoria proposta da Gemini (`ac`), se esiste ancora tra le categorie dell'argomento;
3. parole chiave: per ogni categoria punteggio = `title_weight` (3) × corrispondenze distinte nel titolo
   + corrispondenze distinte nella sintesi. Vince il punteggio più alto; a parità decide
   `category_priority`;
4. se nessuna corrisponde: categoria di default del genere (`genre_default_category`, es. sviluppo →
   protocollo), altrimenti `altro`.

**Genere** (`genre_for`): viene dalla fonte, corretto da `genre_overrides`
(es. un titolo "Opinion: …" di un media diventa *analisi*, "announces/launches" diventa *annunci*).

### 4.7 Classificazione con Gemini (`ai_classify.py`)
Facoltativa e sempre sopra le parole chiave, che restano motore di base e ripiego.

- **Candidate**: notizie mai viste da Gemini (`ac` assente), non scartate, di fonti senza categoria fissa.
  Le più recenti per prime.
- **Blocchi** da 40 notizie, anche di argomenti diversi; massimo 6 blocchi e 120 s per giro.
- **Prompt**: per ogni argomento l'elenco categorie con la descrizione `ai` di `rules.json`
  (o l'etichetta); poi le notizie numerate `[n] argomento | fonte | titolo | sintesi`.
- **Risposta strutturata**: JSON `[{n, c}]` con `c` vincolato a un enum delle categorie, `temperature 0`.
- **Controllo una per una**: numero esistente e categoria valida per quell'argomento.
  Chi non riceve una risposta valida ottiene `ac = ""` e resta alle parole chiave (nessun ritentativo infinito).
- **Modelli**: `gemini-3.5-flash-lite`, poi `gemini-3.1-flash-lite`. Un modello che sbaglia non si riprova
  nello stesso giro.
- **Quota** (`data/gemini_usage.json`, giorno = mezzanotte di Los Angeles):
  - oltre 350 chiamate → modalità *oraria* (solo nel giro dei primi 15 minuti dell'ora, cioè quello delle :02);
  - oltre 450 → pausa fino al giorno dopo;
  - HTTP 429 → pausa fino al giorno dopo; 400/401/403 → pausa con "controllare la chiave".
- Lo stato (attiva, oraria, in pausa, disattivata) e la quota di notizie classificate da Gemini vs parole
  chiave nelle ultime 24 ore finiscono in `data.js` (`ai`) e si vedono in "Come funziona".

### 4.8 Quote per fonte
Per ogni fonte e giorno si tengono al massimo `cap` notizie (default 4), le migliori per punteggio base;
le altre diventano scartate con motivo "Oltre la quota giornaliera della fonte".

### 4.9 Vicende (`build_stories`)
Raggruppa notizie di fonti diverse sullo stesso fatto, confrontando i titoli originali.
- Ogni parola pesa in base alla sua rarità nell'archivio. Mesi, giorni, formule da titolo (`GENERIC`) e
  `stopwords` dell'argomento non contano; singolari e plurali sono uniti in modo approssimativo.
- Due parole che compaiono quasi sempre insieme ("Hugging Face") sono un solo nome, non due indizi.
- Due notizie entro `max_gap_hours` (96 h) hanno una somiglianza da 0 a 1 (coseno), purché le parole in
  comune siano abbastanza rare (`min_shared`; più alto = più severo).
- Si uniscono i gruppi più simili finché la somiglianza **media** tra i membri resta ≥ `similarity` (0,23):
  una notizia "ponte" non incolla due fatti diversi. Alzare `similarity` dà vicende più piccole e sicure.

Una vicenda vale se ha almeno 2 notizie da 2 fonti; si tengono al massimo 10 membri.
La **principale** è quella con punteggio base più alto (a parità, fonte primaria e poi la più vecchia).

### 4.10 Punteggio, "Da non perdere", Breaking
- **Punteggio base** = somma dei pesi dei termini `hot.terms` trovati nel titolo (anche negativi, es. *release
  candidate* −3) + `primary_source_bonus` (2) se fonte primaria + `boost` della fonte + `category_bonus`
  della categoria (Bitcoin: sicurezza +2, governance +2, protocollo +1).
- **Punteggio finale** = base + copertura, solo per la principale di una vicenda:
  `per_extra_source` (2) × (fonti − 1), massimo `max_coverage_bonus` (6). Le scartate valgono 0.
- **Da non perdere**: punteggio ≥ `hot_threshold` (5).
- **Breaking**: punteggio ≥ `breaking_threshold` (8), nelle ultime `breaking_hours` (24), massimo
  `breaking_max` (3), una sola per vicenda.

I valori tra parentesi sono quelli di Bitcoin: ogni argomento li fissa nel proprio `rules.json`.

### 4.11 Traduzione (`ai_translate.py` e `translate.py`)
Prima Gemini Flash-Lite, solo per le notizie inglesi **tenute**:
- blocchi da 25 notizie, le più recenti per prime, al massimo 6 blocchi e 150 s per giro (l'arretrato si
  smaltisce nei giri seguenti);
- stesso contatore della classificazione, che ha la precedenza: oltre 350 chiamate al giorno la traduzione si ferma;
- ogni testo è controllato (non vuoto, lunghezza plausibile) e salvato in `data/translations_ai.json`.

Il traduttore offline copre tutto il resto: notizie scartate, errori di Gemini, quota finita, chiave assente.
- Modello Argos Translate en→it (OPUS-MT) eseguito con ctranslate2 + sentencepiece, senza torch.
  Scaricato una volta in `.cache/argos` (in cache su Actions).
- Una sola passata per tutti gli argomenti, solo per notizie `lang: en` (titolo e sintesi).
- **Pre-elaborazione**: i titoli in Title Case vengono portati in minuscolo (si traducono meglio),
  i termini da non tradurre (`KEEP` + `keep_terms` di ogni argomento, BIP-n, CVE, numeri di versione)
  vengono sostituiti da segnaposto e poi ripristinati; il testo è diviso in frasi e tradotto a lotti da 32.
- **Cache** `data/translations.json`: chiave = SHA-1 di versione + testo, quindi ogni testo si traduce una
  volta sola. A fine giro si tengono solo le voci ancora usate. Cambiare `PREP_VERSION` ritraduce tutto.
- Se librerie o modello mancano, lo stato diventa "non disponibile" e i titoli restano in inglese
  (marcati `nt`).
- **Originale sempre conservato**: l'archivio tiene titolo (`to`) e sintesi (`so`) originali, e `data.js`
  li pubblica accanto alla traduzione. Così l'interruttore "Traduci in italiano" delle Impostazioni
  passa da una lingua all'altra nel browser, subito, senza rigenerare nulla (vale anche per le
  notizie già in archivio).

### 4.12 Scrittura dei file (`write_topic`, `write_index`)
`data/<id>/data.js` assegna `window.OBS_DATA_BY["<id>"]` con:
`topic`, `generatedAt`, `translation`, `ai`, `categories`, `genres`, `presets`, `sources`
(con esito e numero di notizie), `stories` e `items` (solo gli ultimi 7 giorni, `RECENT_DAYS`).
`data/<id>/data-old.js` assegna `window.OBS_OLD_BY["<id>"]` con `generatedAt` e gli `items` più vecchi
di 6 giorni (un giorno di sovrapposizione con `data.js`, così nessuna notizia si perde tra due giri).

Campi compatti di ogni notizia:

| Campo | Significato |
|---|---|
| `id`, `s`, `u`, `d` | id, fonte, link originale, data (epoch) |
| `c`, `g` | categoria, genere |
| `t`, `to` | titolo tradotto (se possibile), titolo originale inglese |
| `sum` | sintesi (tradotta per le inglesi) |
| `so` | sintesi originale inglese (solo se diversa da `sum`) |
| `nt` | inglese non tradotta |
| `sc`, `why` | scartata e motivo |
| `hot`, `br` | da non perdere, breaking |
| `st`, `sp` | id della vicenda, principale della vicenda |
| `sco` | punteggio finale |

Poi aggiorna `items.json`, `status.json` e `data/topics.js` (per ogni argomento: notizie selezionate e "da
non perdere" delle ultime 24 ore, breaking, fonti attive). Con `--topic` gli argomenti non rigenerati
riprendono il riepilogo dal loro `data.js`.

## 5. Validazione della configurazione (`check_config.py`)
Controlla, con messaggi in italiano: JSON validi (indica la riga, "spesso è una virgola"), id argomento e
fonte unici e nel formato giusto, campi obbligatori delle fonti (`id name badge site url genre lang`),
`genre`/`category`/`lang` ammessi, URL validi, espressioni regolari compilabili, viste che usano
categorie esistenti, scarti per fonte che citano fonti esistenti. Un errore ferma il workflow.

## 6. Report settimanale (workflow "Report settimanale")

File: `.github/workflows/weekly-report.yml`, `scripts/weekly_report.py`, `scripts/report_files.py`.

- **Quando**: lunedì alle 6:00 UTC (cron) oppure a mano (con un elenco di argomenti facoltativo).
  Siccome il cron non è affidabile, ogni giro di "Aggiorna notizie" usa `report_due.py`: se dal lunedì
  06:00 UTC manca il report e non c'è stato nessun tentativo, lo avvia. Un solo tentativo a settimana.
- **Dati**: notizie non scartate degli ultimi 7 giorni da `data.js`, le 150 con punteggio più alto.
- **Prompt**: redattore neutro, solo fatti presenti nelle notizie, raggruppamento per tema, citazioni `[n]`,
  più spazio alle "da non perdere". Risposta JSON con `title`, `brief`, `sections` (`cat`, `h`, `p`), `watch`.
- **Modelli** in ordine (`DEFAULT_MODELS` o `GEMINI_MODELS`); su 429 riprova dopo 30/60 s, su 500/503 dopo
  20/40 s, poi passa al modello successivo. 15 s tra un argomento e l'altro (limiti del piano Flash).
- **`finalize`**: rinumera le citazioni in ordine di comparsa, toglie HTML/markdown, valida le categorie,
  costruisce l'elenco fonti citate. Un report senza titolo o con meno di 2 sezioni non si salva.
- **Salvataggio**: `data/<id>/reports.js` (ultimi 26 report) e, con `report_files.py`, i file `.md` e `.pdf`
  (reportlab) in `data/<id>/reports/`. Il push riprova fino a 5 volte con rebase, perché "Aggiorna notizie"
  committa spesso.
- Senza `GEMINI_API_KEY` il workflow non fa nulla. La chiave va creata in un progetto Google **senza
  fatturazione**, così non può esserci alcun addebito.

## 7. Come il sito usa i dati
`index.html` carica `data/topics.js`, poi `app.js` carica il `data.js` dell'argomento scelto e, quando serve,
`reports.js`. Ogni 60 secondi `app.js` riscarica `data.js` e `topics.js` senza cache: se `generatedAt` è
cambiato ridisegna la pagina e segnala le notizie nuove. `data-old.js` si scarica solo quando servono notizie
più vecchie di 7 giorni (periodo 30 giorni, "Solo preferiti", una vicenda con notizie vecchie); le due liste
si uniscono togliendo i doppioni, e se la pagina resta aperta i giorni precedenti si riscaricano ogni 6 ore. Preferiti, filtri e impostazioni stanno nel
`localStorage` del browser, separati per argomento. Dopo modifiche ad `app.js` o `styles.css` va aumentato
`?v=` in `index.html` (cache di Pages di 10 minuti).

**Anteprima del link**: i tag `og:*` e `twitter:card` in `index.html` danno titolo, descrizione e immagine
(`assets/og-image.png`, 1200×630) quando si condivide il sito. L'immagine e `og:url` usano l'indirizzo completo:
se il repository cambia nome, o si aggiunge un argomento, vanno aggiornati (e l'immagine rifatta). Le app di
messaggistica tengono l'anteprima in cache per giorni.

## 8. Operazioni comuni

| Voglio… | Cosa fare |
|---|---|
| Aggiungere/togliere una fonte | Modificare `config/topics/<id>/sources.json` su GitHub e fare commit: parte un giro subito |
| Cambiare parole chiave, scarti o pesi | `config/topics/<id>/rules.json` |
| Migliorare la descrizione di una categoria per Gemini | Campo `ai` della categoria in `rules.json` |
| Aggiungere un argomento | Nuova cartella in `config/topics/` + riga in `config/topics.json` (vedi README) |
| Spegnere un argomento | `"off": true` in `config/topics.json` |
| Rifare il report adesso | Actions → Report settimanale → Run workflow |
| Rilanciare gli aggiornamenti fermi | Actions → Aggiorna notizie → Run workflow su `main` |
| Provare in locale | `python3 scripts/build_data.py --no-translate` e `python3 scripts/serve.py` (porta 4173) |

## 9. Limiti noti
- Google News limita le richieste ravvicinate (429): l'archivio evita di perdere notizie già viste.
- Alcuni siti bloccano i bot (es. gnusha.org, usato solo come ripiego).
- La traduzione offline, usata come riserva, è discreta, non perfetta.
- I limiti gratuiti di Gemini non sono pubblicati da Google: il contatore resta prudente.
- Un giro oltre 60 s consuma 2 minuti di Actions invece di 1 (rilevante solo se il repo tornasse privato).
