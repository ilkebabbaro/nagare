# Protocollo

Due livelli, stesso vocabolario. Le costanti JavaScript stanno in `extension/shared/protocol.js`;
l'host le replica in Python.

1. **UI → service worker**: `chrome.runtime.sendMessage({ type, payload })`.
   Risposta: `{ ok: true, result }` oppure `{ ok: false, error: { code, message } }`.
2. **Service worker → host**: native messaging (JSON UTF-8 preceduto da una lunghezza uint32 in
   ordine di byte nativo). Richiesta `{ id, type, payload }`; risposta
   `{ id, ok: true, result }` oppure `{ id, ok: false, error: { code, message } }`.
   Eventi spontanei dell'host: `{ event: "job", job }`.

`id` è una stringa scelta dal service worker (al massimo 64 caratteri). Ogni richiesta riceve
esattamente una risposta.

## Messaggi

| type | Risponde | payload | result |
|---|---|---|---|
| `host.status` | service worker | `{}` | `HostStatus` |
| `host.hello` | host | `{}` | `Hello` |
| `media.probe` | host (con cache nel SW) | `{ url, cookies? }` | `MediaInfo` |
| `media.download` | host | `DownloadRequest` | `{ jobId }` |
| `convert.begin` | host | `{ name, size, target, quality }` | `{ jobId, chunkSize }` |
| `convert.chunk` | host | `{ jobId, offset, data }` | `{ received }` |
| `convert.commit` | host | `{ jobId }` | `{}` |
| `job.cancel` | host | `{ jobId }` | `{}` |
| `jobs.clear` | service worker | `{}` | `{}` |
| `extension.reload` | service worker | `{}` | `{}` (poi l'estensione si ricarica) |
| `folder.open` | host | `{ file? }` | `{}` |
| `tools.update` | host | `{}` | `{ version }` |
| `poundsad.status` | host | `{}` | `PoundSadStatus` |
| `poundsad.send` | host | `{ file, title? }` | `{ sound: { name } }` |
| `poundsad.sendJob` | service worker | `{ jobId }` | `{ sent }` |

`host.hello` lo invia solo il service worker. `cookies` non arriva mai dalla UI: lo aggiunge il
service worker, solo per URL Instagram e solo se il permesso opzionale è stato concesso.

`folder.open`: `file` è il nome di un file (solo il nome, come `Job.file`). Se esiste nella
cartella di destinazione il gestore file lo mostra selezionato; altrimenti, o senza `file`, si apre
la cartella. Il nome basta perché ogni risultato finisce in quella cartella, e continua a funzionare
anche dopo che il service worker ha riavviato l'host.

### HostStatus (solo service worker)

```json
{ "connected": true, "hello": { "…": "Hello" } }
{ "connected": true, "hello": { "…": "Hello" }, "update": { "version": "1.2.0", "reloadable": true } }
{ "connected": false, "error": { "code": "HOST_MISSING", "message": "…" } }
{ "connected": false, "error": { "code": "EXTENSION_OUTDATED", "message": "…" },
  "update": { "version": "1.3.0", "reloadable": true } }
```

`host.status` risponde sempre `ok: true`: lo stato della connessione sta nel risultato. Il service
worker confronta `hello` con l'estensione che sta girando:

- `hello.protocol` minore di `PROTOCOL_VERSION`: `connected: false` con `HOST_OUTDATED`, il
  componente locale va aggiornato rieseguendo l'installer.
- `hello.protocol` maggiore di `PROTOCOL_VERSION`: `connected: false` con `EXTENSION_OUTDATED` e
  `update`. L'installer ha già aggiornato i file dell'estensione, ma il browser esegue ancora
  quelli vecchi.
- Stesso protocollo ma `hello.version` più recente di `chrome.runtime.getManifest().version`
  (confronto numerico per componenti, `1.10.0` > `1.9.0`): `connected: true` con `update`. Tutto
  funziona, ma c'è una versione più nuova da caricare.

`update.version` è `hello.version`. `update.reloadable` è vero quando l'estensione è caricata come
«decompressa» (`chrome.management.getSelf()` → `installType: "development"`, che non richiede
permessi): in quel caso `extension.reload` la ricarica dalla cartella da cui il browser la legge.
Altrimenti (per esempio un `.xpi` installato in Firefox) la UI spiega di installare il nuovo
pacchetto.

### Aggiornamento dell'estensione

L'installer copia l'estensione in una cartella fissa, `$XDG_DATA_HOME/nagare/extension`
(predefinito `~/.local/share/nagare/extension`), accanto al componente locale: l'utente la carica
da lì una sola volta. Ogni installazione successiva sostituisce insieme componente locale ed
estensione, quindi la versione dei file dell'estensione su disco è quella di `hello`. Unica
eccezione: un pacchetto Firefox installato sopra una copia Chromium lascia la copia Chromium com'è
(Firefox usa il proprio `.xpi`).

`extension.reload` (solo service worker) chiama `chrome.runtime.reload()` dopo aver risposto. Lo
rifiuta con `BAD_REQUEST` se `update.reloadable` non è vero, e con `BUSY` se ci sono job
`queued` o `running` o un invio manuale a PoundSad in corso (`poundsad.ok === null`; `isBusy()` in
`protocol.js`): ricaricare chiude la connessione con il componente locale e interromperebbe
download, conversioni e invii. La UI mostra il pulsante «Ricarica» solo quando
`update.reloadable` è vero, e lo disattiva con una spiegazione finché ci sono job attivi.

Se dopo una ricarica la versione resta indietro, il browser legge l'estensione da un'altra
cartella (per esempio da un'installazione precedente alla 1.2.0, caricata dalla cartella del
progetto): la UI lo riconosce perché ricorda in `storage.local` (`reloadedFor: "<version>"`) di aver
già ricaricato per quella versione, e al posto del pulsante spiega di caricare l'estensione da
`~/.local/share/nagare/extension`.

### Hello

```json
{
  "version": "1.2.0",
  "protocol": 2,
  "outputDir": "/var/home/utente/Scaricati/Nagare",
  "tools": {
    "ytdlp":     { "available": true, "version": "2026.11.23", "updatable": true },
    "ffmpeg":    { "available": true, "version": "9.0.2" },
    "ffprobe":   { "available": true },
    "jsRuntime": { "available": true, "name": "deno" }
  }
}
```

`updatable` è vero solo se yt-dlp è la copia privata installata dall'installer, quindi
aggiornabile con `tools.update`.

### MediaInfo

```json
{
  "url": "https://www.youtube.com/watch?v=jNQXAC9IVRw",
  "site": "youtube",
  "id": "jNQXAC9IVRw",
  "title": "Me at the zoo",
  "uploader": "jawed",
  "duration": 19,
  "thumbnail": "https://i.ytimg.com/vi/jNQXAC9IVRw/hqdefault.jpg",
  "items": 1,
  "video": [
    { "height": 2160, "fps": 60, "label": "2160p60", "size": 812345678 },
    { "height": 1080, "fps": 30, "label": "1080p", "size": null }
  ],
  "audio": true
}
```

- `video`: le risoluzioni realmente disponibili, una voce per altezza, dalla più alta. `height` è
  l'altezza reale del flusso (è il valore da rimandare in `media.download`); `fps` è il massimo per
  quell'altezza (intero) oppure `null` se yt-dlp non lo conosce; `label` usa il lato corto, come
  YouTube (un video verticale 1080×1920 è "1080p"), e mostra gli fps solo se superiori a 30; `size`
  è una stima in byte (video più miglior audio) oppure `null`. La UI mostra `label`.
- `items` è maggiore di 1 per i post Instagram con più contenuti: si scaricano tutti.
- `uploader`, `duration` e `thumbnail` possono essere `null`. `thumbnail` è un URL `https` di
  `i.ytimg.com`, `*.cdninstagram.com` o `*.fbcdn.net` (gli unici ammessi dalla CSP), altrimenti `null`.
- Il messaggio resta piccolo: niente URL dei flussi, niente elenco completo dei formati.

### DownloadRequest

```json
{ "url": "…", "mode": "video", "height": 1080, "container": "mp4", "title": "…" }
{ "url": "…", "mode": "audio", "audioFormat": "mp3", "title": "…",
  "sections": [{ "start": 83.4, "end": 130.9 }, { "start": 300, "end": 312.25 }], "poundsad": true }
```

| Campo | Valori |
|---|---|
| `mode` | `video` · `audio` |
| `height` | intero 144–7680 (per i video verticali è il lato lungo), obbligatorio con `video`; se quell'altezza manca si scende alla migliore inferiore |
| `container` | `mp4` (predefinito, massima compatibilità: preferisce H.264 + AAC quando esistono a quell'altezza) · `mkv` (massima qualità, qualsiasi codec) |
| `audioFormat` | `mp3` (predefinito) · `m4a` · `opus` · `flac` · `wav`, sempre alla qualità migliore |
| `title` | facoltativo, al massimo 300 caratteri: titolo mostrato subito nel job |
| `sections` | facoltativo: gli spezzoni da scaricare al posto del contenuto intero, vedi [Spezzoni](#spezzoni) |
| `poundsad` | facoltativo, booleano (predefinito `false`): a download finito invia i file a PoundSad, vedi [PoundSad](#poundsad) |

### Spezzoni

`sections` è un elenco da 1 a 10 oggetti `{ start, end }`, in secondi dall'inizio del video.
Un elenco vuoto o assente significa «tutto il video».

- `start` ed `end` sono numeri finiti (interi o decimali, mai booleani), arrotondati dall'host al
  millesimo: `0 ≤ start < end ≤ 86400` ed `end - start ≥ 0.5`, controllati dopo l'arrotondamento
  (un `start` di `-0.0004` diventa `0` ed è valido).
- Gli spezzoni non si sovrappongono (possono toccarsi: `end` di uno uguale a `start` del
  successivo). L'host li ordina per `start`; l'ordine della richiesta non conta.
- L'host non conosce la durata: è la UI a impedire uno spezzone oltre `MediaInfo.duration` quando
  la durata è nota.
- Ogni spezzone diventa **un file a sé**. I tagli sono precisi (yt-dlp `--force-keyframes-at-cuts`)
  e per questo ricodificati, anche in modalità `audio`: l'audio webm/opus di YouTube copiato senza
  ricodifica partirebbe dal blocco precedente, fino a qualche secondo prima del punto chiesto.
  L'audio di uno spezzone passa quindi da una codifica intermedia a 256 kbit/s. Un video taglia al
  fotogramma più vicino (con 15 fps lo scarto è al massimo un fotogramma, circa 0,07 s). Uno
  spezzone `mkv` usa i codec predefiniti di ffmpeg per Matroska (H.264 + Vorbis), non quelli
  originali.
- Nome del file: quello del contenuto intero con l'intervallo prima dell'estensione,
  ` [clip <inizio>-<fine>]`. Ogni estremo è scritto `MMmSSs` (`01m23s`), oppure `HhMMmSSs`
  (`1h02m03s`) da un'ora in su, con i secondi troncati. Esempio:
  `Me at the zoo [jNQXAC9IVRw] 640x360 [clip 00m01s-00m05s].mp4`. Se due spezzoni danno lo stesso
  nome vale la regola di sempre: `… (1).mp4`.
- Con un post Instagram a più contenuti (`items > 1`) la UI non offre gli spezzoni. L'host non
  conosce il numero dei contenuti prima di scaricare e non li rifiuta: se arrivano, ogni video del
  post viene tagliato e l'avanzamento è solo indicativo.

La UI tiene la bozza degli spezzoni di ogni pagina in `storage.session` (vedi
[Storage](#storage-dellestensione)): il popup si chiude quando l'utente torna sul video per
cercare il punto successivo, e la bozza deve sopravvivere.

### Conversione

1. `convert.begin { name, size, target, quality, poundsad? }` crea il job (`status: "running"`,
   `stage: "upload"`) e un file temporaneo. `size` va da 1 byte a 8 GiB; lo spazio libero viene
   verificato.
2. `convert.chunk { jobId, offset, data }`: `data` è il base64 di al massimo `chunkSize` byte;
   `offset` deve coincidere con i byte già ricevuti. Il client invia un blocco alla volta e
   attende la risposta.
3. `convert.commit { jobId }` richiede che siano arrivati esattamente `size` byte. Il job torna
   `queued` con `stage: "convert"` finché l'unico posto di conversione non si libera, poi diventa
   `running` e ffmpeg parte.

Un caricamento fermo per più di 120 secondi fallisce con `UPLOAD_INVALID`.

| Tipo | `target` | Codifica |
|---|---|---|
| video | `mp4` | H.264 + AAC |
| video | `mkv` | H.264 + AAC |
| video | `webm` | VP9 + Opus |
| video | `mov` | H.264 + AAC |
| video | `avi` | MPEG-4 Part 2 + MP3 |
| audio | `mp3` | MP3 (LAME, VBR) |
| audio | `m4a` | AAC |
| audio | `ogg` | Vorbis |
| audio | `opus` | Opus |
| audio | `flac` | FLAC (senza perdita) |
| audio | `wav` | PCM 16 bit |

`poundsad` ha lo stesso significato che in `DownloadRequest`.

`quality`: `high` · `medium` · `low` (ignorata per `flac` e `wav`). Un target video richiede che il
file contenga video; un target audio richiede almeno una traccia audio (da un video si estrae
l'audio).

### Job

```json
{
  "id": "j3f9a0c1b2d4e",
  "kind": "download",
  "title": "Me at the zoo",
  "status": "running",
  "stage": "download",
  "detail": "video",
  "progress": 0.42,
  "speed": 3145728,
  "eta": 37,
  "file": null,
  "files": [],
  "poundsad": null,
  "error": null,
  "createdAt": 1764200000000,
  "updatedAt": 1764200004200
}
```

| Campo | Valori |
|---|---|
| `kind` | `download` · `convert` |
| `status` | `queued` · `running` · `done` · `error` · `canceled` |
| `stage` | `upload` · `download` · `postprocess` · `convert` · `send` · `null` |
| `detail` | testo breve facoltativo: `video`, `audio`, `merge`, `extract`, `2/3`, `poundsad`… |
| `progress` | da 0 a 1; `null` significa indeterminato |
| `speed`, `eta` | byte al secondo e secondi, oppure `null` |
| `file` | nome del file finale (solo il nome, mai il percorso) quando `done`; con più file è il primo |
| `files` | tutti i file finali, solo i nomi, nell'ordine in cui sono usciti (post a più contenuti, spezzoni); `[]` finché i file non sono pubblicati. Arrivano con l'evento che porta `progress: 1`, prima di `done` o della fase `send` |
| `poundsad` | `null` se l'invio non è stato chiesto; altrimenti `PoundSadOutcome` |

### PoundSadOutcome

`count` è sempre il numero di file del job già arrivati a PoundSad, nell'ordine di `files`.

| Forma | Significato |
|---|---|
| `{ "ok": null, "count": 1 }` | invio in corso |
| `{ "ok": true, "count": 2 }` | tutti i file inviati |
| `{ "ok": false, "count": 1, "error": { code, message } }` | invio fermato al primo errore |
| `{ "ok": false, "count": 1, "canceled": true }` | invio annullato dall'utente |

Lo scrivono l'host (invio automatico) e il service worker (invio manuale con `poundsad.sendJob`, e
quando l'host si chiude a metà invio). Un nuovo tentativo dopo `ok: false` riparte da
`files[count]`, così i file già arrivati non vengono duplicati; dopo `ok: true`, o con un `count`
non valido o non minore del numero dei file, reinvia tutto. All'avvio e a ogni disconnessione il
service worker chiude come `{ ok: false, count, error }` gli esiti rimasti `ok: null` (un invio
interrotto da un service worker precedente), così nessun pulsante resta occupato per sempre.
| `error` | `{ code, message }` quando `error` |
| `createdAt`, `updatedAt` | millisecondi epoch |

Con `poundsad: true` il job, dopo aver pubblicato i file, resta `running` con `stage: "send"` e
`detail: "poundsad"` mentre li invia, e solo dopo diventa `done`. Un invio fallito non fa fallire
il job: i file sono comunque nella cartella di destinazione e l'esito sta in `poundsad`.

Una volta pubblicati i file, il job non può più diventare `canceled`: i file esistono. `job.cancel`
durante la fase `send` interrompe subito l'attesa del file in corso (PoundSad può comunque
completare quella copia), non invia i successivi e il job diventa `done` con
`poundsad: { ok: false, count, canceled: true }`. Tra la pubblicazione e la fase `send`, o senza
invio, un annullamento arrivato tardi lascia il job `done`.

Il service worker salva ogni job in `chrome.storage.session` con chiave `job:<id>`; le pagine UI
leggono da lì e ascoltano `chrome.storage.onChanged`.

## PoundSad

[PoundSad](https://github.com/LeoOme/PoundSad) è una soundboard per Linux. Quando è aperta ascolta
su un socket UNIX locale (`$XDG_RUNTIME_DIR/poundsad/import.sock`) con un protocollo JSON a righe,
descritto in
[IMPORT_PROTOCOL.md](https://github.com/LeoOme/PoundSad/blob/main/docs/IMPORT_PROTOCOL.md). Parla
con PoundSad **solo il componente locale**, attraverso `host/nagare_host/poundsad_client.py`
(il client di riferimento di PoundSad, copiato così com'è, licenza MIT). L'estensione non vede mai
il socket.

- **Modalità**: sempre `copy`. Il file resta anche in Nagare e PoundSad ne tiene una copia nella
  propria cartella dei suoni.
- **Nome del suono**: il titolo del job, al massimo 120 caratteri. Per uno spezzone il titolo è
  seguito da ` · <inizio>–<fine>`, con i due estremi presi dal nome del file (`01m23s–02m10s`);
  il titolo viene accorciato in modo che il totale resti entro 120 caratteri. Senza titolo si usa
  il nome del file senza estensione. `source` è sempre `"Nagare"`; `show` è `false`.
- **PoundSad chiuso**: Nagare non lo avvia. Il file resta dov'è e l'errore è `POUNDSAD_CLOSED`.
- **Messaggi di PoundSad**: un rifiuto di PoundSad diventa `POUNDSAD_REFUSED` con il `message` di
  PoundSad (è già in italiano), in cui ogni percorso assoluto è ridotto al solo nome del file. Un
  errore di comunicazione o una risposta malformata diventa `POUNDSAD_REFUSED` con una frase di
  Nagare; l'attesa oltre i 300 secondi del client diventa `TIMEOUT`. Nessun errore dell'invio fa
  fallire un job.
- **Un invio alla volta**: l'host manda a PoundSad un file alla volta, anche fra job diversi, così
  i 300 secondi misurano la copia e non la coda.
- **Percorso consegnato**: la cartella di destinazione non è fidata, quindi a PoundSad non va il
  percorso in quella cartella. L'host crea un collegamento fisso (hard link, senza seguire link
  simbolici) al file in una cartella privata `0700` della propria area di lavoro, verifica che sia
  un file regolare e consegna quel percorso, con lo stesso nome; il collegamento viene tolto dopo
  la risposta. Se il collegamento non è possibile (filesystem diversi) l'host ricontrolla con
  `lstat` che il file sia regolare subito prima dell'invio e consegna il percorso originale.

### PoundSadStatus

```json
{ "installed": true, "running": true, "version": "0.1.0" }
```

- `running`: PoundSad ha risposto a `hello` sul socket (attesa di connessione al massimo 2 s).
- `installed`: esiste `soundboard.desktop` in `$XDG_DATA_HOME/applications` (predefinito
  `~/.local/share/applications`) o in una delle cartelle `applications` di `$XDG_DATA_DIRS`,
  oppure `running` è vero.
- `version`: `app_version` della risposta a `hello`, oppure `null`.

La UI mostra i comandi di PoundSad (l'opzione d'invio automatico e il pulsante «Invia a
PoundSad» sui job finiti) solo se `installed` è vero: chi non ha PoundSad non li vede.

### poundsad.send

`{ file, title? }`: `file` è un nome di file come `Job.file` (solo il nome) e deve esistere nella
cartella di destinazione, con le stesse regole di `folder.open`; altrimenti `NOT_FOUND`. `title`
(facoltativo, al massimo 300 caratteri) serve a comporre il nome del suono come sopra. Un file per
richiesta. Risposta: `{ "sound": { "name": "Me at the zoo" } }`.

### poundsad.sendJob (solo service worker)

`{ jobId }`: l'invio manuale di un job finito. Lo esegue il service worker, non la pagina, così
continua anche se il popup si chiude. Legge il job da `storage.session`, invia con
`poundsad.send` un file alla volta da `files[count]` (vedi `PoundSadOutcome`) e aggiorna
`poundsad` del job in `storage.session` a ogni passo, quindi la UI mostra l'esito anche se è stata
chiusa e riaperta. `title` è il titolo del job; per una conversione (`kind: "convert"`) senza
l'estensione del file d'origine. Risposta `{ sent }` (file inviati in questa richiesta), oppure
l'errore del primo file non inviato. Se un invio dello stesso job è già in corso risponde
`BAD_REQUEST`.

## Codici di errore

| Codice | Origine | Significato |
|---|---|---|
| `HOST_MISSING` | SW | host nativo non installato (manifest assente) |
| `HOST_FORBIDDEN` | SW | manifest presente ma l'ID dell'estensione non è autorizzato |
| `HOST_DISCONNECTED` | SW | l'host si è chiuso durante l'operazione |
| `HOST_OUTDATED` | SW | l'host parla un'altra versione del protocollo: va rieseguito l'installer |
| `TIMEOUT` | SW · host | nessuna risposta entro il tempo previsto |
| `BAD_REQUEST` | SW · host | messaggio o campo non valido |
| `UNSUPPORTED_URL` | host | URL non `https` o non di YouTube/Instagram, oppure playlist e canali |
| `TOOL_MISSING` | host | yt-dlp, ffmpeg o ffprobe assenti |
| `LOGIN_REQUIRED` | host | serve l'accesso (Instagram, limite d'età, verifica anti-bot) |
| `UNAVAILABLE` | host | contenuto privato, rimosso o non disponibile |
| `PROBE_FAILED` | host | analisi non riuscita |
| `DOWNLOAD_FAILED` | host | download non riuscito |
| `CONVERT_FAILED` | host | conversione non riuscita, anche quando il formato non è adatto al file |
| `UPLOAD_INVALID` | host | blocco fuori sequenza, dimensione errata o caricamento interrotto |
| `TOO_LARGE` | host | file oltre il limite |
| `NO_SPACE` | host | spazio su disco insufficiente |
| `NOT_FOUND` | SW · host | job inesistente, oppure file di `poundsad.send` non più nella cartella di destinazione |
| `UNSUPPORTED` | host | operazione non disponibile, ad esempio aggiornare uno yt-dlp di sistema |
| `EXTENSION_OUTDATED` | SW | il componente locale è più nuovo dell'estensione in esecuzione: va ricaricata |
| `BUSY` | SW | operazione rifiutata finché ci sono download o conversioni in corso |
| `POUNDSAD_CLOSED` | host | PoundSad non è aperto (o non ha il socket d'importazione) |
| `POUNDSAD_REFUSED` | host | PoundSad ha rifiutato il file, oppure la comunicazione con PoundSad non è riuscita |
| `INTERNAL` | SW · host | errore imprevisto (i dettagli finiscono solo nei log) |

`message` è sempre una frase breve in italiano, adatta a essere mostrata all'utente. Le frasi dei
codici generati dal service worker e quelle di ripiego per ogni codice stanno in un solo posto:
`STR.errors` in `extension/shared/strings.js`.

## Limiti

| Limite | Valore |
|---|---|
| Frame host → browser | meno di 1 MiB (limite di Chromium) |
| Frame browser → host | al massimo 64 MiB |
| Blocco di upload | 1 MiB grezzo (circa 1,4 MiB in base64) |
| File da convertire | al massimo 8 GiB |
| URL | al massimo 2048 caratteri, solo `https`, solo gli host consentiti |
| Lavori simultanei | 3 download (gli altri in coda), 1 conversione |
| Eventi di progresso | al massimo 4 al secondo per job |
| Timeout nel service worker | `host.hello` 10 s · `media.probe` 120 s · `tools.update` 150 s · `poundsad.status` 10 s · `poundsad.send` 320 s · tutti gli altri 30 s |
| Spezzoni per download | da 1 a 10, ciascuno di almeno 0,5 s, entro 24 ore dall'inizio |
| Invio a PoundSad | file fino a 4 GiB (limite di PoundSad), 300 s di attesa per file |

Host consentiti: `youtube.com`, `www.youtube.com`, `m.youtube.com`, `music.youtube.com`,
`youtu.be`, `youtube-nocookie.com`, `www.youtube-nocookie.com`, `instagram.com`,
`www.instagram.com`.

## Cookie (solo Instagram)

Il service worker aggiunge `cookies` a `media.probe` e `media.download`:

```json
[{ "name": "sessionid", "value": "…", "domain": ".instagram.com", "path": "/",
   "secure": true, "httpOnly": true, "expires": 1795736000 }]
```

Al massimo 200 cookie. Regole per ciascuno (un cookie non valido fa rifiutare la richiesta con
`BAD_REQUEST`, quindi il service worker scarta in anticipo quelli che non le rispettano):

- `name` non vuoto, fino a 256 caratteri; `value` fino a 4096; nessun carattere di controllo,
  tabulazione o a capo.
- `domain`, in minuscolo, corrisponde a `^\.?(?:[a-z0-9-]+\.)*instagram\.com$`.
- `path` inizia con `/`, fino a 1024 caratteri, senza caratteri di controllo.
- `expires` in secondi epoch, oppure `null` per i cookie di sessione.

## Storage dell'estensione

| Area | Chiave | Contenuto |
|---|---|---|
| `storage.session` | `job:<id>` | Job |
| `storage.session` | `probe:<url>` | `{ at, info }`: cache di `media.probe` per 10 minuti |
| `storage.session` | `clips:<url>` | `{ at, enabled, sections: [{ start, end }] }`: bozza degli spezzoni della pagina, con lo stesso `url` della chiave `probe:` |
| `storage.local` | `reloadedFor` | versione per cui `extension.reload` è già stato usato (vedi «Aggiornamento dell'estensione») |
| `storage.local` | `settings` | `{ theme, mode, container, audioFormat, convertQuality, poundsadAuto }` |
| `localStorage` | `nagare.theme` | copia sincrona del tema, letta prima del primo disegno per evitare lampi; la fonte resta `settings` |

`theme`: `auto` · `light` · `dark`. `poundsadAuto` (predefinito `false`) è l'opzione «Invia a
PoundSad» del popup e del convertitore: diventa `poundsad` nelle richieste.

## Versioni del protocollo

| `protocol` | Versione | Novità |
|---|---|---|
| 1 | 1.0.0 | prima versione |
| 2 | 1.2.0 | `host.status.update`, `extension.reload`, `EXTENSION_OUTDATED`, `BUSY`; nessun cambiamento nei messaggi dell'host |
| 2 | 1.1.0 | `sections`, `poundsad`, `Job.files`, `Job.poundsad`, `poundsad.status`, `poundsad.send`, `poundsad.sendJob` |

Un host 1.0.0 ignorerebbe `sections` e scaricherebbe il video intero: per questo il numero è
cambiato, e un'estensione 1.1.0 con un host 1.0.0 mostra `HOST_OUTDATED`.
