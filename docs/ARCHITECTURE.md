# Architettura

**Nagare** (流れ, "flusso") è un'estensione per Opera (Chromium, Manifest V3) che scarica video e
audio da YouTube e Instagram, nelle risoluzioni realmente offerte da ogni video, e converte file
locali nei formati classici. L'estensione è solo interfaccia: il lavoro pesante lo fa un **host
nativo** Python sul sistema Linux, che usa **yt-dlp** e **ffmpeg**.

## Componenti

```
┌──────────────────── Opera ────────────────────┐            ┌──────────── Linux ────────────┐
│  popup (scarica)        ┌──────────────────┐  │  native    │  nagare_host (Python, stdlib)  │
│  convertitore (scheda) ─▶ service worker   │──┼─messaging─▶│    ├─ yt-dlp  (analisi, download)│
│        ▲                │ bridge · job     │  │            │    └─ ffmpeg  (conversione)    │
│        └─ storage.session ◀────────────────┘  │            │  → ~/Scaricati/Nagare          │
└───────────────────────────────────────────────┘            │  ─▶ PoundSad (socket, se c'è)  │
                                                             └────────────────────────────────┘
```

| Componente | Ruolo |
|---|---|
| popup | Scarica il video della scheda attiva (o un URL incollato): analisi, scelta di risoluzione o formato audio, intero o spezzoni, avvio, avanzamento. |
| convertitore | Pagina dell'estensione aperta in una scheda: sceglie file dal PC, formato e qualità, li invia all'host. |
| service worker | Unico punto di contatto con l'host: connessione nativa, richieste/risposte, stato dei job in `chrome.storage.session`, cookie Instagram. |
| host nativo | Valida ogni messaggio, esegue yt-dlp e ffmpeg come processi figli, scrive i file nella cartella di destinazione e, se richiesto, li consegna a PoundSad. |

Le pagine UI non parlano mai direttamente con l'host: inviano richieste al service worker
(`chrome.runtime.sendMessage`) e osservano i job leggendo `chrome.storage.session`
(`storage.onChanged`). Popup e convertitore mostrano così lo stesso stato, anche quando il popup
viene chiuso e riaperto.

## Trasporto verso l'host

L'installer configura il caso presente sul sistema (anche entrambi). Qui l'esempio è Opera; gli altri
browser seguono lo stesso schema (vedi «Browser supportati e distribuzione»).

- **Opera nativo** (RPM/DEB): il manifest dell'host, in `~/.config/opera/NativeMessagingHosts/`,
  punta al launcher `~/.local/share/nagare/host/nagare-host`, che parla su stdin/stdout.
- **Opera Flatpak** (`com.opera.Opera`): nella sandbox non ci sono yt-dlp né ffmpeg, e non si
  aprono buchi nella sandbox (niente `flatpak-spawn --host`). Il manifest punta a `relay.py`, un
  ponte di poche righe eseguito nella sandbox con il Python del runtime, che inoltra i byte da
  stdin/stdout a un socket UNIX in `~/.var/app/com.opera.Opera/data/nagare/nagare.sock`.
  Il socket appartiene a un'unità **systemd utente** (`nagare-host.socket`, `Accept=yes`) che, per
  ogni connessione, avvia l'host con stdin/stdout collegati al socket.

L'host è identico nei due casi: legge e scrive frame native messaging su stdin/stdout.

## Browser supportati e distribuzione

Lo stesso schema vale per cinque browser su Linux. Quattro sono Chromium e usano la stessa
estensione con lo stesso ID (`hlbbcidimcckbmfhipljpeilkpibgaoc`, fissato dalla `key` del manifest);
Firefox usa una variante del manifest generata in fase di build e un proprio ID.

| `--browser` | Manifest dell'host, nativo | App Flatpak | Manifest dell'host, Flatpak |
|---|---|---|---|
| `opera` | `~/.config/{opera,opera-beta,opera-developer,google-chrome}/NativeMessagingHosts` | `com.opera.Opera` | `~/.var/app/com.opera.Opera/config/{opera,google-chrome}/NativeMessagingHosts` |
| `chrome` | `~/.config/{google-chrome,google-chrome-beta,google-chrome-unstable}/NativeMessagingHosts` | `com.google.Chrome` | `~/.var/app/com.google.Chrome/config/google-chrome/NativeMessagingHosts` |
| `edge` | `~/.config/{microsoft-edge,microsoft-edge-beta,microsoft-edge-dev}/NativeMessagingHosts` | `com.microsoft.Edge` | `~/.var/app/com.microsoft.Edge/config/microsoft-edge/NativeMessagingHosts` |
| `brave` | `~/.config/BraveSoftware/Brave-Browser/NativeMessagingHosts` | `com.brave.Browser` | `~/.var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser/NativeMessagingHosts` |
| `firefox` | `~/.mozilla/native-messaging-hosts` | `org.mozilla.firefox` | `~/.var/app/org.mozilla.firefox/.mozilla/native-messaging-hosts` (sperimentale) |

- **Manifest dell'host**: per i Chromium `allowed_origins: ["chrome-extension://<ID>/"]`; per Firefox
  `allowed_extensions: ["{3da2637c-4642-4243-9707-7aa5f11a6a36}"]`. Nome sempre `com.nagare.host`.
- **Flatpak**: ogni browser Flatpak ha il proprio `relay.py` e il proprio `nagare.sock` in
  `~/.var/app/<app>/data/nagare/`. Una sola unità `nagare-host.socket` ascolta su tutti i socket
  configurati (una riga `ListenStream=` per browser) e avvia lo stesso `nagare-host@.service`.
- **Firefox**: manifest con `background.scripts` (non `service_worker`),
  `browser_specific_settings.gecko.id` = `{3da2637c-4642-4243-9707-7aa5f11a6a36}`, senza `key` né
  `minimum_chrome_version`. Le differenze stanno in `packaging/firefox/manifest.overlay.json`, una
  JSON Merge Patch (RFC 7386: gli oggetti si fondono, `null` cancella, array e valori sostituiscono)
  applicata al manifest Chromium in fase di build. Versione minima Firefox 140, la prima che
  accetta `data_collection_permissions`, dichiarato `none`: l'estensione non invia dati a nessuno,
  i cookie di Instagram vanno solo al componente locale. Il codice dell'estensione resta unico per
  tutti i browser (Firefox legge l'errore di disconnessione da `port.error` e, con l'isolamento
  first-party attivo, chiede i cookie con `firstPartyDomain`). Firefox
  stabile accetta solo componenti aggiuntivi firmati: per distribuirlo fuori dallo store va firmato
  su AMO come «non in elenco» (firma automatica); senza firma si carica solo in via temporanea da
  `about:debugging`.

**Pacchetti** (`tools/build-dist.py` → `dist/`, escluso da git): un archivio per browser,
`nagare-<versione>-<browser>.tar.gz`, con dentro la cartella `nagare-<versione>-<browser>/`:

```
extension/            estensione pronta per quel browser (manifest Firefox per firefox)
host/                 nagare-host e nagare_host/ (senza test)
install/              install.sh, uninstall.sh, relay.py, systemd/, browser (preimpostazione)
tools/extension-id.py
LEGGIMI.md            istruzioni brevi per quel browser
```

`install/browser` contiene una riga con il valore predefinito di `--browser`: chi scarica il
pacchetto di Chrome esegue `bash install/install.sh` e configura Chrome. Nel repository il file non
esiste e il predefinito è il rilevamento automatico. Per Firefox il pacchetto contiene anche
`nagare-<versione>-firefox.xpi`, da firmare. Per i Chromium l'estensione si carica come «decompressa»
dalla cartella `extension/` (fuori dagli store Chrome, Edge e Brave bloccano i `.crx` non firmati da
Google), e l'ID resta quello fisso.

**Cartella dell'estensione**: l'installer copia `extension/` in `$XDG_DATA_HOME/nagare/extension`
e il browser la carica da lì, non dalla cartella del progetto o del pacchetto. Così aggiornare
vuol dire estrarre il nuovo pacchetto, eseguire l'installer e premere «Ricarica» nel popup (vedi
«Aggiornamento dell'estensione» in PROTOCOL.md); per i browser Flatpak il permesso di sola lettura
riguarda quella cartella.

- **Aggiornata sul posto**: un browser Flatpak monta la cartella all'avvio e resta legato a
  quella, non al percorso. Se l'installer la sostituisse con un rinomino, il browser aperto
  vedrebbe una cartella cancellata e «Ricarica» non caricherebbe nulla. Per questo la cartella
  resta la stessa: la nuova versione viene preparata accanto (`.install.XXXXXX`, stesso
  filesystem), poi ogni file sostituisce il vecchio con un rinomino atomico e alla fine si tolgono
  i file che la nuova versione non ha più. Un `flock` su `.lock` tiene separati due installer; un
  lavoro interrotto lo completa l'esecuzione successiva.
- **Permessi Flatpak della 1.1**: il vecchio permesso su `<progetto>/extension` viene tolto solo
  se è sicuramente di Nagare (la cartella di questa copia, oppure un `manifest.json` con l'ID di
  Nagare) e solo dopo che quello nuovo esiste; per una cartella che non esiste più l'installer
  stampa il comando da eseguire. Gli altri permessi non vengono mai toccati.
- **Firefox**: un pacchetto Firefox non sostituisce una copia Chromium già presente nella
  cartella (riconosciuta dalla `key`), perché romperebbe Opera, Chrome, Edge o Brave che la
  caricano da lì. Firefox usa comunque il proprio `.xpi`.

## Modello di sicurezza

- **Permessi minimi**: `nativeMessaging`, `storage`, `activeTab`, `scripting`. `scripting` serve
  solo ai pulsanti «Ora» degli spezzoni: legge il tempo di riproduzione del video nella scheda
  attiva, e grazie ad `activeTab` funziona solo nella scheda su cui l'utente ha aperto il popup,
  senza permessi sugli host. `cookies` e `https://*.instagram.com/*` sono *opzionali* e vengono
  chiesti solo quando serve Instagram.
- **CSP rigida** per le pagine dell'estensione; nessun codice remoto, nessun `eval`, nessun
  `innerHTML`: il DOM si costruisce solo con API sicure (`textContent`, `createElement`).
- **Origine fissata**: il manifest dell'host autorizza solo l'ID dell'estensione, stabile grazie
  alla chiave pubblica in `manifest.json`.
- **Host difensivo**: valida tipo, dimensione e contenuto di ogni campo; accetta solo URL `https`
  di YouTube e Instagram; non usa mai la shell (argomenti come lista, `--` prima dell'URL); file
  temporanei in directory private `0700`; non sovrascrive mai file esistenti; su annullamento
  termina l'intero gruppo di processi; i messaggi in uscita restano sotto 1 MiB.
- **Cartella di destinazione non fidata**: `~/Scaricati/Nagare` può essere scritta anche da altre
  app (per esempio i browser Flatpak con `xdg-download`), quindi yt-dlp e ffmpeg lavorano solo
  nella cartella privata del job. Il risultato finito viene pubblicato con un nome riservato in
  modo esclusivo e mai seguendo link simbolici; l'output di ffmpeg ha un limite di dimensione pari
  allo spazio libero.
- **Runtime JavaScript solo con sandbox**: a yt-dlp si passa `deno` o `node`, che yt-dlp esegue
  con i permessi ristretti; `bun` e `quickjs` non sono usati perché girerebbero senza sandbox.
- **Cookie Instagram**: letti solo con permesso esplicito, inviati solo all'host locale, scritti in
  un file temporaneo `0600` cancellato a fine operazione, mai registrati nei log. Mai usati per
  YouTube.
- **PoundSad**: l'host gli consegna solo file già pubblicati nella cartella di destinazione
  (`poundsad.send` accetta un nome, con le regole di `folder.open`), sempre in modalità `copy`,
  attraverso un socket dello stesso utente; non lo avvia mai.
- **ffmpeg** legge solo il file caricato (`-protocol_whitelist file`): un file manipolato non può
  fargli leggere altri file o aprire connessioni.

## Struttura e proprietà dei moduli

```
extension/                     Estensione Opera: ES modules, nessuna build, nessuna dipendenza
  manifest.json                [ext-core]
  background/                  [ext-core]   service worker e suoi moduli
  shared/protocol.js           [contratto]  costanti condivise UI ↔ service worker
  shared/client.js             [ext-core]   API usata dalle pagine UI
  shared/ (altri file)         [ui]         design system e helper di interfaccia
  popup/  converter/           [ui]
  icons/                       [icons]
host/                          Host nativo: Python 3.11+, solo libreria standard
  nagare-host                  [host-core]  launcher eseguibile
  nagare_host/                 vedi tabella
  tests/                       unittest (ognuno scrive i test dei propri moduli)
install/                       [installer]  install.sh, uninstall.sh, relay.py, unità systemd
tools/                         [installer] extension-id.py · [icons] build-icons
tests/extension/               test facoltativi della logica JS pura
docs/                          [contratto]  ARCHITECTURE.md, PROTOCOL.md, DESIGN.md
```

| Modulo `host/nagare_host/` | Proprietario | Contenuto |
|---|---|---|
| `__init__.py`, `__main__.py`, `main.py` | host-core | versione, avvio, logging su stderr |
| `framing.py` | host-core | lettura e scrittura dei frame native messaging |
| `server.py` | host-core | ciclo di lettura, dispatch, risposte, eventi thread-safe |
| `handlers.py` | host-core | tabella `type → handler` |
| `context.py` | host-core | `Context` passato agli handler |
| `errors.py` | host-core | `HostError`, `Cancelled`, codici |
| `validation.py` | host-core | helper di validazione, allowlist URL, nomi file sicuri |
| `config.py` | host-core | percorsi XDG, limiti, `host.json` |
| `tools.py` | host-core | ricerca di yt-dlp, ffmpeg, ffprobe e runtime JS |
| `proc.py` | host-core | avvio e terminazione dei processi figli |
| `jobs.py` | host-core | `Job`, `JobManager` |
| `core_handlers.py`, `desktop.py` | host-core | `host.hello`, `job.cancel`, `folder.open` |
| `formats.py` | host-media | funzioni pure: riepilogo formati (MediaInfo), argomenti yt-dlp, regola sulle dirette |
| `progress.py` | host-media | funzioni pure: lettura delle righe di progresso di yt-dlp e di ffmpeg |
| `ytdlp_errors.py` | host-media | tabella `ERROR:` di yt-dlp → `HostError` |
| `cookies.py` | host-media | validazione cookie, file Netscape temporaneo |
| `downloader.py` | host-media | `media.probe`, `media.download` (anche a spezzoni), `tools.update` |
| `poundsad.py` | host-media | `poundsad.status`, `poundsad.send`, `deliver()` dopo download e conversioni, nome del suono |
| `poundsad_client.py` | terze parti | client di riferimento di PoundSad (LeoOme/PoundSad, MIT), copiato così com'è: aggiornarlo solo ricopiandolo |
| `presets.py` | host-media | funzione pura: target di conversione → argomenti ffmpeg |
| `uploads.py` | host-media | ricezione a blocchi del file da convertire |
| `publish.py` | host-media | spostamento dei risultati nella cartella di destinazione: nome riservato in modo esclusivo, mai seguire link, mai sovrascrivere |
| `converter.py` | host-media | `convert.begin`, `convert.chunk`, `convert.commit`, esecuzione di ffmpeg |

## API interna dell'host

Contratto tra *host-core* e *host-media*: le firme sono vincolanti, l'implementazione è libera.

```python
# errors.py
class HostError(Exception):
    def __init__(self, code: str, message: str): ...   # code: vedi PROTOCOL.md; message: frase breve in italiano
    code: str
    message: str

class Cancelled(Exception): ...

# context.py
@dataclass(frozen=True)
class Context:
    config: Config
    tools: Tools
    jobs: JobManager

# Ogni handler:  def handle_x(ctx: Context, payload: dict) -> dict
# Ritorna il campo `result` della risposta; per errori attesi solleva HostError.

# validation.py
def get_str(payload: dict, key: str, *, max_len: int, required: bool = True, default: str | None = None) -> str | None
def get_int(payload: dict, key: str, *, min_value: int, max_value: int, required: bool = True, default: int | None = None) -> int | None
def get_bool(payload: dict, key: str, *, default: bool = False) -> bool
def get_enum(payload: dict, key: str, choices: Collection[str], *, required: bool = True, default: str | None = None) -> str | None
def get_list(payload: dict, key: str, *, max_items: int, required: bool = False) -> list

@dataclass(frozen=True)
class MediaUrl:
    url: str
    site: str                                            # "youtube" | "instagram"

def validate_media_url(raw: object) -> MediaUrl          # HostError("UNSUPPORTED_URL", ...)
def safe_filename(name: str, *, max_bytes: int = 180) -> str   # niente separatori, caratteri di controllo, punti iniziali; mai vuoto

# config.py
@dataclass(frozen=True)
class Limits:
    max_upload_bytes: int = 8 * 1024**3
    chunk_bytes: int = 1024 * 1024                       # byte grezzi per blocco, prima del base64
    max_incoming_frame: int = 64 * 1024**2
    max_outgoing_frame: int = 1024**2 - 4096
    download_workers: int = 3
    convert_workers: int = 1
    upload_idle_seconds: int = 120
    probe_timeout_seconds: int = 120

@dataclass(frozen=True)
class Config:
    output_dir: Path                                     # predefinito: $XDG_DOWNLOAD_DIR/Nagare
    work_dir: Path                                       # predefinito: $XDG_CACHE_HOME/nagare/work (0700)
    data_dir: Path                                       # predefinito: $XDG_DATA_HOME/nagare (binari privati in data_dir/bin)
    tool_paths: Mapping[str, str]
    limits: Limits
    def ensure_dirs(self) -> None

# tools.py
@dataclass(frozen=True)
class Tool:
    path: str
    version: str | None

@dataclass(frozen=True)
class JsRuntime:
    name: str                                            # "deno" | "node" (gli unici con sandbox in yt-dlp)
    path: str

@dataclass(frozen=True)
class Tools:
    ytdlp: Tool | None
    ffmpeg: Tool | None
    ffprobe: Tool | None
    js_runtime: JsRuntime | None
    def require(self, name: str) -> Tool                 # HostError("TOOL_MISSING", ...) con indicazioni chiare

def is_private(tool: Tool, config: Config) -> bool       # copia privata in data_dir/bin, aggiornabile
def read_version(path: str) -> str | None                # versione dichiarata dal programma, con timeout breve

# proc.py
def spawn(args: Sequence[str], *, cwd: Path | None = None) -> subprocess.Popen[bytes]
    # stdin=DEVNULL, stdout/stderr=PIPE, start_new_session=True, close_fds=True, mai shell
def terminate(proc: subprocess.Popen, *, grace: float = 3.0) -> None   # SIGTERM al gruppo, poi SIGKILL

@dataclass(frozen=True)
class Captured:
    returncode: int
    stdout: bytes
    stderr: str

def run_capture(args: Sequence[str], *, timeout: float, max_stdout: int = 64 * 1024**2) -> Captured  # HostError("TIMEOUT", ...)

@dataclass(frozen=True)
class Streamed:
    returncode: int
    stderr_tail: str                                     # ultime ~50 righe di stderr

def run_streaming(job: Job, args: Sequence[str], on_line: Callable[[str], None], *, cwd: Path | None = None) -> Streamed
    # collega il processo al job (annullare il job lo termina) e chiama on_line per ogni riga di stdout

# jobs.py
class Job:
    id: str                                              # "j" + 12 cifre esadecimali
    kind: str                                            # "download" | "convert"
    data: dict                                           # spazio privato del modulo, non serializzato; data["path"] = percorso finale
    def update(self, **changes) -> None                  # chiavi: title, stage, detail, progress, speed, eta, file (None è un valore valido)
    def snapshot(self) -> dict                           # oggetto Job di PROTOCOL.md
    @property
    def cancelled(self) -> bool
    def raise_if_cancelled(self) -> None                 # solleva Cancelled
    def attach(self, proc: subprocess.Popen) -> None     # processo da terminare in caso di annullamento
    def detach(self, proc: subprocess.Popen) -> None
    def add_cleanup(self, fn: Callable[[], None]) -> None  # eseguite una sola volta allo stato finale, in ordine inverso

class JobManager:
    def __init__(self, emit: Callable[[dict], None], limits: Limits): ...
    def create(self, kind: str, title: str, *, status: str = "queued") -> Job
    def submit(self, job: Job, work: Callable[[Job], None], *, pool: str) -> None
        # pool: "download" | "convert". Il job resta "queued" finché un worker è libero, poi "running";
        # finisce "done" se work ritorna, "error" se solleva HostError, "canceled" se annullato.
    def fail(self, job: Job, error: HostError) -> None   # stato finale "error" fuori dai pool (es. upload interrotto)
    def get(self, job_id: str) -> Job                    # HostError("NOT_FOUND", ...)
    def cancel(self, job_id: str) -> None                # idempotente
    def shutdown(self) -> None                           # annulla tutto, termina i processi, esegue le cleanup
```

Regole:

- `JobManager.create` emette subito lo snapshot iniziale, così un job in coda è visibile prima di
  partire.
- `Job.update` emette subito l'evento se cambiano `stage`, `detail`, `file` o `title`; altrimenti al
  massimo ogni 250 ms. Lo `status` lo cambia solo il `JobManager`, che emette sempre: anche lo stato
  finale arriva di sicuro.
- Un lavoro finisce con successo semplicemente ritornando; prima imposta `job.data["path"]` e
  `job.update(file=<solo il nome>)`.
- `convert.chunk` viene eseguito in ordine sul thread di lettura (è veloce e non può riordinarsi);
  tutti gli altri handler girano in un piccolo pool, così un'analisi lenta non blocca un annullamento.
- `handlers.py` risolve gli handler in modo pigro (`importlib` al primo uso): se un modulo media non
  si carica, l'host parte comunque e risponde `INTERNAL` solo per quei tipi.
- Niente scrive su stdout tranne `framing.py`: stdout è il canale del protocollo. I log vanno su
  stderr; i processi figli non ereditano mai stdin/stdout dell'host.

## Convenzioni di codice

**JavaScript**
- ES modules senza build né dipendenze. File `kebab-case.js`, identificatori `camelCase`, costanti
  `UPPER_CASE`.
- Funzioni piccole, preferibilmente pure; JSDoc breve sulle funzioni esportate.
- Vietati `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `new Function`,
  handler inline, `<script>` e `<style>` inline.
- Le stringhe dell'interfaccia sono in italiano e stanno tutte in `shared/strings.js`.

**Python**
- 3.11+, solo libreria standard, type hints, `dataclass`. `logging` su stderr, mai `print`.
- `subprocess` sempre con lista di argomenti, mai `shell=True`.
- Test: `python3 -m unittest discover -s host/tests -t host` dalla radice del repository.

**Generali**
- Commenti in inglese, per spiegare il *perché*. Documentazione in italiano.
- Moduli brevi con una sola responsabilità (indicativamente sotto le 250 righe).
- Ogni modifica a un modulo è un commit (Conventional Commits: `feat(host): …`, `fix(ui): …`).
