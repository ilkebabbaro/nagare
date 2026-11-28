/**
 * Every Italian string of the interface, and the one source of the error sentences: the service
 * worker imports STR.errors too. Static markup points at plain strings with data-text="group.key"
 * (see fillTexts in dom.js); functions compose strings with values. No DOM here.
 */

import { ERROR } from './protocol.js';

export const STR = {
  theme: {
    auto: 'Tema automatico',
    light: 'Tema chiaro',
    dark: 'Tema scuro',
  },

  host: {
    missingTitle: 'Componente locale non installato',
    missingText: 'Nagare scarica e converte con un piccolo programma sul computer. '
      + 'Dalla cartella del progetto esegui:',
    forbiddenTitle: 'Componente locale non autorizzato',
    forbiddenText: 'Il componente installato non riconosce questa estensione. '
      + 'Dalla cartella del progetto esegui di nuovo:',
    outdatedTitle: 'Componente locale da aggiornare',
    outdatedText: 'Estensione e componente locale non sono allineati. '
      + 'Dalla cartella del progetto esegui di nuovo:',
    unreachableTitle: 'Componente locale non raggiungibile',
    unreachableText: 'Se il problema resta, dalla cartella del progetto esegui di nuovo:',
    installCommand: 'bash install/install.sh',
    copy: 'Copia il comando',
    copied: 'Comando copiato',
  },

  // A newer extension installed next to the local component (docs/PROTOCOL.md,
  // "Aggiornamento dell'estensione"); `version` is the one waiting to be loaded.
  update: {
    title: (version) => `Nagare è stato aggiornato alla ${version}.`,
    outdatedTitle: 'Estensione da ricaricare',
    outdatedText: (version) => `Il componente locale è già alla ${version}, `
      + 'ma il browser usa ancora la versione precedente di Nagare.',
    reloadText: 'Ricarica Nagare per usare la nuova versione.',
    reload: 'Ricarica',
    reloadLabel: (version) => `Ricarica Nagare alla ${version}`,
    reloading: 'Ricarico Nagare…',
    busy: 'Puoi ricaricare quando download, conversioni e invii a PoundSad sono finiti: '
      + 'la ricarica li interromperebbe.',
    movedText: "La ricarica non è bastata: il browser legge Nagare da un'altra cartella. "
      + "Rimuovi l'estensione dal browser, poi caricala come decompressa da questa cartella:",
    folder: '~/.local/share/nagare/extension',
    copyFolder: 'Copia il percorso',
    folderCopied: 'Percorso copiato',
    packageText: "Per usarla installa nel browser il nuovo pacchetto dell'estensione "
      + '(in Firefox il file .xpi firmato).',
  },

  // Keys match the tools of the host's Hello message.
  missingTool: {
    ytdlp: "yt-dlp non trovato: esegui di nuovo l'installer.",
    ffmpeg: 'ffmpeg non trovato: download e conversioni non sono disponibili.',
    ffprobe: 'ffprobe non trovato: le conversioni non sono disponibili.',
    jsRuntime: 'Nessun runtime JavaScript: YouTube potrebbe offrire meno formati.',
  },

  download: {
    title: 'Scarica',
    urlLabel: 'Indirizzo del video',
    urlPlaceholder: 'Link di YouTube o Instagram',
    analyse: 'Analizza',
    analysing: 'Analisi in corso…',
    mode: 'Tipo di download',
    video: 'Video',
    audio: 'Audio',
    resolution: 'Risoluzione',
    format: 'Formato',
    start: 'Scarica',
    started: 'Download avviato: lo trovi in Attività.',
    items: (count) => `${count} contenuti`,
    estimate: (size) => `≈ ${size}`,
  },

  containerHint: {
    mp4: 'Massima compatibilità.',
    mkv: 'Massima qualità, con qualsiasi codec.',
  },

  instagram: {
    note: 'Per Instagram, Nagare usa la tua sessione del browser. '
      + 'I cookie vanno solo al componente locale.',
    allow: 'Consenti accesso',
  },

  // Clips of a download (docs/PROTOCOL.md, Spezzoni); `n` is the number shown next to a row.
  clips: {
    title: 'Intervallo',
    whole: 'Intero',
    some: 'Spezzoni',
    start: 'Inizio',
    end: 'Fine',
    placeholder: '0:00',
    startOf: (n) => `Inizio dello spezzone ${n}`,
    endOf: (n) => `Fine dello spezzone ${n}`,
    now: 'Ora',
    nowStart: (n) => `Inizio dello spezzone ${n}: punto attuale del video`,
    nowEnd: (n) => `Fine dello spezzone ${n}: punto attuale del video`,
    nowUnavailable: 'Impossibile leggere il punto del video nella scheda.',
    filled: (label, time) => `${label}: ${time}`,
    add: 'Aggiungi spezzone',
    remove: (n) => `Rimuovi lo spezzone ${n}`,
    added: (n) => `Spezzone ${n} aggiunto.`,
    // Read when "Spezzoni" is chosen from the keyboard, which leaves the focus on the choice.
    shown: (count) => (count === 1
      ? 'Spezzoni: inizio e fine qui sotto.'
      : `${count} spezzoni: inizio e fine qui sotto.`),
    removed: (n) => `Spezzone ${n} rimosso.`,
    limit: (max) => `Al massimo ${max} spezzoni.`,
    incomplete: 'Indica inizio e fine di ogni spezzone.',
    summary: (count, total) => (count === 1
      ? `1 spezzone di ${total}: un file.`
      : `${count} spezzoni, ${total} in tutto: un file per spezzone.`),
    download: (count) => (count === 1 ? 'Scarica lo spezzone' : `Scarica ${count} spezzoni`),
    timeline: (total, ranges) => (ranges.length
      ? `Spezzoni sul video di ${total}: ${ranges.join(', ')}`
      : `Nessuno spezzone sul video di ${total}`),
    errors: {
      unreadable: 'Orario non valido: scrivi per esempio 1:23 o 1:02:03,5.',
      missing: { start: "Manca l'inizio.", end: 'Manca la fine.' },
      order: "La fine deve venire dopo l'inizio.",
      short: (min) => `Uno spezzone dura almeno ${min} secondi.`,
      duration: (total) => `Il video dura ${total}.`,
      max: "Al massimo 24 ore dall'inizio del video.",
      overlap: (n) => `Si sovrappone allo spezzone ${n}.`,
    },
  },

  // The popup's option of sending finished downloads to PoundSad (settings.poundsadAuto).
  poundsadAuto: {
    label: 'Invia a PoundSad',
    closed: 'PoundSad è chiuso: aprilo prima che il download finisca.',
  },

  activity: {
    title: 'Attività',
    clear: 'Pulisci',
    empty: 'Nessuna attività',
  },

  job: {
    untitled: 'Senza titolo',
    queued: 'In coda',
    running: 'In corso',
    done: 'Completato',
    canceled: 'Annullato',
    timeLeft: (time) => `ancora ${time}`,
    cancel: 'Annulla',
    // During the send stage the download is over: only the send to PoundSad stops.
    cancelSend: "Annulla l'invio a PoundSad",
    showInFolder: 'Mostra nella cartella',
    files: (count) => `${count} file`,
    // PoundSad on a finished row: the button, its busy label and the outcomes.
    sendToPoundSad: 'Invia a PoundSad',
    sendingToPoundSad: 'Invio a PoundSad…',
    // `n` is the file on its way, out of `total`.
    sendingFile: (n, total) => (total > 1 ? `Invio a PoundSad… (${n}/${total})` : 'Invio a PoundSad…'),
    sentToPoundSad: (count) => (count === 1 ? 'Inviato a PoundSad' : `${count} file inviati a PoundSad`),
    // The same outcome inside the meta line, before the file name that the ellipsis may cut.
    inPoundSad: (count) => (count === 1 ? 'inviato a PoundSad' : `${count} file inviati a PoundSad`),
    notSentToPoundSad: (message) => `Non inviato a PoundSad. ${message}`,
    partlySentToPoundSad: (sent, message) => `${sent} file ${sent === 1 ? 'inviato' : 'inviati'} `
      + `a PoundSad, gli altri no. ${message}`,
    sendCanceled: (sent) => (sent > 0
      ? `Invio a PoundSad annullato: ${sent} file ${sent === 1 ? 'inviato' : 'inviati'}.`
      : 'Invio a PoundSad annullato.'),
    // Read to screen readers when a job ends, keyed by its final status.
    ended: {
      done: (title) => `Completato: ${title}`,
      error: (title) => `Non riuscito: ${title}`,
      canceled: (title) => `Annullato: ${title}`,
    },
  },

  stage: {
    upload: 'Caricamento',
    download: 'Download',
    postprocess: 'Elaborazione',
    convert: 'Conversione',
    send: 'Invio',
  },

  // Known values of Job.detail; other values (such as "2/3") are shown as they are.
  detail: {
    video: 'video',
    audio: 'audio',
    merge: 'unione',
    extract: 'estrazione',
    poundsad: 'PoundSad',
  },

  footer: {
    folder: 'Cartella',
    openFolder: 'Apri cartella',
    ytdlp: 'yt-dlp',
    update: 'Aggiorna',
    updating: 'Aggiornamento…',
    updated: (version) => `yt-dlp aggiornato alla versione ${version}.`,
  },

  converter: {
    pageTitle: 'Convertitore · Nagare',
    title: 'Convertitore',
    summary: 'Converti file audio e video del computer.',
    open: 'Apri il convertitore',
    newTab: 'in una nuova scheda',
    intro: 'Converti file audio e video nei formati classici. I file restano sul tuo computer.',
    drop: 'Trascina qui i file audio o video',
    or: 'oppure',
    pick: 'Scegli dal computer',
    files: 'File',
    quality: 'Qualità',
    start: 'Converti',
    waiting: 'In attesa',
    starting: 'Avvio…',
    remove: 'Rimuovi',
    target: (name) => `Formato di destinazione per ${name}`,
    kind: { audio: 'Audio', video: 'Video' },
    notMedia: (name) => `«${name}» non è un file audio o video.`,
    empty: (name) => `«${name}» è vuoto.`,
    tooLarge: (name, limit) => `«${name}» supera il limite di ${limit}.`,
    unreadable: 'Impossibile leggere il file.',
    poundsad: 'Invia a PoundSad',
    poundsadClosed: 'PoundSad è chiuso: aprilo prima che la conversione finisca.',
  },

  quality: {
    high: 'Alta',
    medium: 'Media',
    low: 'Bassa',
  },

  // One sentence per code of docs/PROTOCOL.md: what the service worker sends for its own errors,
  // and the fallback for any error that arrives without a message.
  errors: {
    [ERROR.HOST_MISSING]: 'Componente locale non installato: esegui bash install/install.sh.',
    [ERROR.HOST_FORBIDDEN]: 'Componente locale non autorizzato per questa estensione: '
      + 'riesegui bash install/install.sh.',
    [ERROR.HOST_DISCONNECTED]: "Il componente locale si è chiuso durante l'operazione.",
    [ERROR.HOST_OUTDATED]: 'Componente locale da aggiornare: riesegui bash install/install.sh.',
    [ERROR.EXTENSION_OUTDATED]: 'Il componente locale è più recente di questa estensione: '
      + 'ricarica Nagare.',
    [ERROR.BUSY]: 'Aspetta che download e conversioni siano finiti.',
    [ERROR.TIMEOUT]: 'Il componente locale non ha risposto in tempo.',
    [ERROR.BAD_REQUEST]: 'Richiesta non valida.',
    [ERROR.UNSUPPORTED_URL]: 'Indirizzo non supportato: serve un video di YouTube o un post di Instagram.',
    [ERROR.TOOL_MISSING]: 'Manca uno strumento necessario: riesegui bash install/install.sh.',
    [ERROR.LOGIN_REQUIRED]: "Questo contenuto richiede l'accesso.",
    [ERROR.UNAVAILABLE]: 'Contenuto privato, rimosso o non disponibile.',
    [ERROR.PROBE_FAILED]: 'Analisi non riuscita.',
    [ERROR.DOWNLOAD_FAILED]: 'Download non riuscito.',
    [ERROR.CONVERT_FAILED]: 'Conversione non riuscita: il formato potrebbe non essere adatto al file.',
    [ERROR.UPLOAD_INVALID]: 'Caricamento interrotto o non valido.',
    [ERROR.TOO_LARGE]: 'File troppo grande.',
    [ERROR.NO_SPACE]: 'Spazio su disco insufficiente.',
    [ERROR.NOT_FOUND]: 'Attività non trovata.',
    [ERROR.UNSUPPORTED]: 'Operazione non disponibile.',
    [ERROR.POUNDSAD_CLOSED]: 'PoundSad non è aperto: aprilo e riprova.',
    [ERROR.POUNDSAD_REFUSED]: 'PoundSad non ha accettato il file.',
    [ERROR.INTERNAL]: 'Si è verificato un errore imprevisto.',
  },
};

/**
 * The sentence to show for a failure: its own message, else the one for its code.
 * Errors without a code are programming errors and are never shown as they are.
 * @param {{ code?: string, message?: string } | null | undefined} error
 * @returns {string}
 */
export function messageFor(error) {
  if (error?.code && error.message) return error.message;
  return STR.errors[error?.code] ?? STR.errors[ERROR.INTERNAL];
}
