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
| `folder.open` | host | `{ jobId? }` | `{}` |
| `tools.update` | host | `{}` | `{ version }` |

`host.hello` lo invia solo il service worker. `cookies` non arriva mai dalla UI: lo aggiunge il
service worker, solo per URL Instagram e solo se il permesso opzionale è stato concesso.

### HostStatus (solo service worker)

```json
{ "connected": true, "hello": { "…": "Hello" } }
{ "connected": false, "error": { "code": "HOST_MISSING", "message": "…" } }
```

`host.status` risponde sempre `ok: true`: lo stato della connessione sta nel risultato.

### Hello

```json
{
  "version": "1.0.0",
  "protocol": 1,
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
{ "url": "…", "mode": "audio", "audioFormat": "mp3", "title": "…" }
```

| Campo | Valori |
|---|---|
| `mode` | `video` · `audio` |
| `height` | intero 144–4320, obbligatorio con `video`; se quell'altezza manca si scende alla migliore inferiore |
| `container` | `mp4` (predefinito, massima compatibilità: preferisce H.264 + AAC quando esistono a quell'altezza) · `mkv` (massima qualità, qualsiasi codec) |
| `audioFormat` | `mp3` (predefinito) · `m4a` · `opus` · `flac` · `wav`, sempre alla qualità migliore |
| `title` | facoltativo, al massimo 300 caratteri: titolo mostrato subito nel job |

### Conversione

1. `convert.begin { name, size, target, quality }` crea il job (`status: "running"`,
   `stage: "upload"`) e un file temporaneo. `size` va da 1 byte a 8 GiB; lo spazio libero viene
   verificato.
2. `convert.chunk { jobId, offset, data }`: `data` è il base64 di al massimo `chunkSize` byte;
   `offset` deve coincidere con i byte già ricevuti. Il client invia un blocco alla volta e
   attende la risposta.
3. `convert.commit { jobId }` richiede che siano arrivati esattamente `size` byte, poi avvia ffmpeg
   (`stage: "convert"`).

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
  "error": null,
  "createdAt": 1764200000000,
  "updatedAt": 1764200004200
}
```

| Campo | Valori |
|---|---|
| `kind` | `download` · `convert` |
| `status` | `queued` · `running` · `done` · `error` · `canceled` |
| `stage` | `upload` · `download` · `postprocess` · `convert` · `null` |
| `detail` | testo breve facoltativo: `video`, `audio`, `merge`, `extract`, `2/3`… |
| `progress` | da 0 a 1; `null` significa indeterminato |
| `speed`, `eta` | byte al secondo e secondi, oppure `null` |
| `file` | nome del file finale (solo il nome, mai il percorso) quando `done` |
| `error` | `{ code, message }` quando `error` |
| `createdAt`, `updatedAt` | millisecondi epoch |

Il service worker salva ogni job in `chrome.storage.session` con chiave `job:<id>`; le pagine UI
leggono da lì e ascoltano `chrome.storage.onChanged`.

## Codici di errore

| Codice | Origine | Significato |
|---|---|---|
| `HOST_MISSING` | SW | host nativo non installato (manifest assente) |
| `HOST_FORBIDDEN` | SW | manifest presente ma l'ID dell'estensione non è autorizzato |
| `HOST_DISCONNECTED` | SW | l'host si è chiuso durante l'operazione |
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
| `NOT_FOUND` | host | job inesistente |
| `UNSUPPORTED` | host | operazione non disponibile, ad esempio aggiornare uno yt-dlp di sistema |
| `INTERNAL` | SW · host | errore imprevisto (i dettagli finiscono solo nei log) |

`message` è sempre una frase breve in italiano, adatta a essere mostrata all'utente.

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
| Timeout nel service worker | `host.hello` 10 s · `media.probe` 120 s · `tools.update` 150 s · tutti gli altri 30 s |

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
| `storage.local` | `settings` | `{ theme, mode, container, audioFormat, convertQuality }` |

`theme`: `auto` · `light` · `dark`.
