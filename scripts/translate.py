"""Traduzione EN -> IT gratuita e offline con il modello Argos Translate (OPUS-MT).

Usa direttamente ctranslate2 + sentencepiece (niente torch). Il modello viene
scaricato una volta in .cache/argos e riusato; le traduzioni sono memorizzate in
data/translations.json, quindi ogni testo viene tradotto una sola volta.
Se le librerie o il modello non sono disponibili, il testo resta in inglese.
"""
import hashlib
import json
import os
import re
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.environ.get("ARGOS_CACHE", os.path.join(ROOT, ".cache", "argos"))
MODEL_URLS = [
    "https://argos-net.com/v1/translate-en_it-1_0.argosmodel",
]
STORE = os.path.join(ROOT, "data", "translations.json")

# Termini da non tradurre: protetti con segnaposto prima della traduzione.
KEEP = [
    "Bitcoin Core", "Bitcoin Optech", "Bitcoin Magazine", "Lightning Network", "Lightning",
    "Bitcoin", "BTC", "Taproot", "SegWit", "Delving Bitcoin", "Core Lightning", "LND", "LDK", "BDK",
    "Strategy", "MicroStrategy", "BlackRock", "Fidelity", "Grayscale", "Ark", "Liquid",
    "Cashu", "Fedimint", "Nostr", "mempool", "hashrate", "halving", "ETF", "SEC", "CFTC",
    "MiCA", "ESMA", "Stacker News", "Glassnode", "Coinbase", "Binance", "Ledger", "Trezor",
]


def _compile_keep():
    return re.compile(r"\b(" + "|".join(re.escape(k) for k in sorted(set(KEEP), key=len, reverse=True))
                      + r"|BIP-?\d+|CVE-\d{4}-\d+|v?\d+\.\d+(?:\.\d+)?)\b")


_KEEP_RX = _compile_keep()


def set_keep_terms(terms):
    """Aggiunge i termini da non tradurre degli argomenti (keep_terms in rules.json)."""
    global _KEEP_RX
    for t in terms:
        if t not in KEEP:
            KEEP.append(t)
    _KEEP_RX = _compile_keep()


PREP_VERSION = "2"  # cambia per ritradurre tutto dopo modifiche al pre-processing


def _key(text):
    return hashlib.sha1((PREP_VERSION + text).encode("utf-8")).hexdigest()[:16]


class Translator:
    def __init__(self):
        self.ok = False
        self.reason = ""
        self.store = {}
        if os.path.exists(STORE):
            try:
                with open(STORE, encoding="utf-8") as f:
                    self.store = json.load(f)
            except Exception:
                self.store = {}
        self.used = set()
        self._load()

    def _load(self):
        try:
            import ctranslate2  # noqa
            import sentencepiece  # noqa
        except Exception as e:  # pragma: no cover
            self.reason = f"librerie non installate ({e.__class__.__name__})"
            return
        model_dir = self._ensure_model()
        if not model_dir:
            return
        import ctranslate2
        import sentencepiece
        try:
            self.tr = ctranslate2.Translator(os.path.join(model_dir, "model"), device="cpu",
                                             inter_threads=2, intra_threads=2)
            self.sp = sentencepiece.SentencePieceProcessor(
                model_file=os.path.join(model_dir, "sentencepiece.model"))
            self.ok = True
        except Exception as e:
            self.reason = f"modello non caricabile: {e}"

    def _ensure_model(self):
        os.makedirs(CACHE_DIR, exist_ok=True)
        for root, dirs, files in os.walk(CACHE_DIR):
            if "sentencepiece.model" in files and "model" in dirs:
                return root
        path = os.path.join(CACHE_DIR, "en_it.argosmodel")
        for url in MODEL_URLS:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "osservatorio"})
                with urllib.request.urlopen(req, timeout=120) as r, open(path, "wb") as f:
                    f.write(r.read())
                with zipfile.ZipFile(path) as z:
                    z.extractall(CACHE_DIR)
                os.remove(path)
                break
            except Exception as e:
                self.reason = f"download modello fallito: {e}"
        for root, dirs, files in os.walk(CACHE_DIR):
            if "sentencepiece.model" in files and "model" in dirs:
                return root
        return None

    @staticmethod
    def _sentences(text):
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", text.strip())
        return [p for p in parts if p]

    def _protect(self, text):
        found = []

        def sub(m):
            found.append(m.group(0))
            return f"ZQX{len(found) - 1}Q"
        return _KEEP_RX.sub(sub, text), found

    @staticmethod
    def _restore(text, found):
        def sub(m):
            i = int(m.group(1))
            return found[i] if i < len(found) else m.group(0)
        return re.sub(r"ZQX\s*(\d+)\s*Q", sub, text, flags=re.I)

    @staticmethod
    def _sentence_case(text):
        """I titoli inglesi in Title Case si traducono male: li porta in minuscolo
        tranne sigle, nomi protetti e la prima parola."""
        words = re.findall(r"[A-Za-z][\w'’-]*", text)
        if len(words) < 4:
            return text
        caps = sum(1 for w in words if w[0].isupper())
        if caps / len(words) < 0.6:
            return text
        keep = {k.lower() for k in KEEP}
        # "Nome Cognome: ..." all'inizio e' chi parla: resta com'e'
        m = re.match(r"^((?:[A-Z][\w'’.-]*\s){0,3}[A-Z][\w'’.-]*:\s)(.*)$", text)
        if m:
            return m.group(1) + Translator._sentence_case(m.group(2)[:1].upper() + m.group(2)[1:])
        out = []
        first = True
        for tok in re.split(r"(\s+)", text):
            core = re.sub(r"^[^\w]+|[^\w]+$", "", tok)
            if not core or tok.isspace():
                out.append(tok)
                continue
            if first or core.isupper() or core.lower() in keep or re.split(r"['’]", core.lower())[0] in keep or re.search(r"\d", core) or re.search(r"[a-z][A-Z]", core):
                out.append(tok)
            else:
                out.append(tok.replace(core, core[0].lower() + core[1:], 1))
            first = False if core else first
            if re.search(r"[:.!?]$", tok):
                first = True
        return "".join(out)

    def translate_many(self, texts):
        """Restituisce {testo: traduzione}. Usa la cache e traduce solo i mancanti."""
        out = {}
        todo = []
        for t in texts:
            if not t:
                continue
            k = _key(t)
            self.used.add(k)
            if k in self.store:
                out[t] = self.store[k]
            else:
                todo.append(t)
        if not todo or not self.ok:
            return out
        # spezza in frasi, traduce in batch, ricompone
        jobs = []  # (text_index, protected_sentence, found)
        for i, t in enumerate(todo):
            for s in self._sentences(self._sentence_case(t)):
                ps, found = self._protect(s)
                jobs.append((i, ps, found))
        tokens = [self.sp.encode(ps, out_type=str) for _, ps, _ in jobs]
        results = []
        B = 32
        for b in range(0, len(tokens), B):
            res = self.tr.translate_batch(tokens[b:b + B], beam_size=2, max_decoding_length=256)
            results.extend(res)
        pieces = {}
        for (i, ps, found), r in zip(jobs, results):
            txt = self.sp.decode(r.hypotheses[0])
            txt = self._restore(txt, found)
            pieces.setdefault(i, []).append(txt)
        for i, t in enumerate(todo):
            tr = " ".join(pieces.get(i, [])).strip()
            tr = re.sub(r"\s+([,.;:!?])", r"\1", tr)
            if tr:
                self.store[_key(t)] = tr
                out[t] = tr
        return out

    def save(self):
        # tiene solo le traduzioni ancora usate, cosi' il file non cresce all'infinito
        keep = {k: v for k, v in self.store.items() if k in self.used}
        with open(STORE, "w", encoding="utf-8") as f:
            json.dump(keep, f, ensure_ascii=False, indent=0, sort_keys=True)


if __name__ == "__main__":
    t = Translator()
    print("ok" if t.ok else f"non disponibile: {t.reason}")
    if t.ok:
        for s in sys.argv[1:] or ["Bitcoin Core 30.0 released with new mempool policy."]:
            print(t.translate_many([s]))
