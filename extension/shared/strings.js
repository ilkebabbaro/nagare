/**
 * Every Italian string of the interface. Static markup points at plain strings with
 * data-text="group.key" (see fillTexts in dom.js); functions compose strings with values.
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
    unreachableTitle: 'Componente locale non raggiungibile',
    unreachableText: 'Se il problema resta, dalla cartella del progetto esegui di nuovo:',
    installCommand: './install/install.sh',
    copy: 'Copia il comando',
    copied: 'Comando copiato',
  },

  // Keys match the tools of the host's Hello message.
  missingTool: {
    ytdlp: "yt-dlp non trovato: esegui di nuovo l'installer.",
    ffmpeg: 'ffmpeg non trovato: niente unione dei flussi né conversioni.',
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
    showInFolder: 'Mostra nella cartella',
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
  },

  // Known values of Job.detail; other values (such as "2/3") are shown as they are.
  detail: {
    video: 'video',
    audio: 'audio',
    merge: 'unione',
    extract: 'estrazione',
  },

  footer: {
    converter: 'Convertitore',
    folder: 'Cartella',
    open: 'Apri',
    ytdlp: 'yt-dlp',
    update: 'Aggiorna',
    updating: 'Aggiornamento…',
    updated: (version) => `yt-dlp aggiornato alla versione ${version}.`,
  },

  converter: {
    pageTitle: 'Convertitore · Nagare',
    title: 'Convertitore',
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
    tooLarge: (name, limit) => `«${name}» supera il limite di ${limit}.`,
  },

  quality: {
    high: 'Alta',
    medium: 'Media',
    low: 'Bassa',
  },

  // Fallbacks for errors that arrive without a message of their own (docs/PROTOCOL.md).
  errors: {
    [ERROR.HOST_MISSING]: 'Componente locale non installato.',
    [ERROR.HOST_FORBIDDEN]: 'Il componente locale non riconosce questa estensione.',
    [ERROR.HOST_DISCONNECTED]: "Il componente locale si è chiuso durante l'operazione.",
    [ERROR.TIMEOUT]: 'Nessuna risposta entro il tempo previsto.',
    [ERROR.BAD_REQUEST]: 'Richiesta non valida.',
    [ERROR.UNSUPPORTED_URL]: 'Indirizzo non supportato: serve un video di YouTube o un post di Instagram.',
    [ERROR.TOOL_MISSING]: "Manca uno strumento necessario: esegui di nuovo l'installer.",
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
    [ERROR.INTERNAL]: 'Errore imprevisto.',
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
