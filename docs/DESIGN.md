# Design

Minimalismo giapponese: **ma** (間, il vuoto come elemento della composizione), **kanso** (簡素,
togliere il superfluo), **shibui** (渋い, bellezza sobria). L'interfaccia ricorda carta e pietra:
superfici piatte, filetti sottili, molto spazio, un solo colore d'accento usato con parsimonia.

## Temi

Il tema segue il sistema (`prefers-color-scheme`) e si può forzare dall'intestazione
(auto → chiaro → scuro). Si applica con `data-theme="light"` o `data-theme="dark"` su `<html>`;
senza attributo valgono le media query, così non c'è alcun lampo al caricamento.

### Chiaro: bianco osso

| Token | Valore | Uso |
|---|---|---|
| `--bg` | `#F3EFE7` | fondo, bianco osso |
| `--surface` | `#FAF8F3` | superfici in rilievo: campi, card |
| `--sunken` | `#EAE5DB` | aree incassate, binari delle barre |
| `--line` | `#DCD5C8` | filetti decorativi da 1 px |
| `--line-strong` | `#8A857B` | contorni di campi, chip e bottoni (≥ 3:1) |
| `--ink` | `#2A2926` | testo principale, inchiostro sumi |
| `--ink-2` | `#57534C` | testo secondario |
| `--ink-3` | `#6F6A62` | etichette, segnaposto |
| `--accent` | `#B4432E` | shu (朱, vermiglione): azione primaria, progresso, focus |
| `--on-accent` | `#FBF8F2` | testo sull'accento |
| `--ok` | `#557253` | completato, verde muschio |
| `--danger` | `#A63D30` | errori |

### Scuro: grigio Campovolo

Il grigio Campovolo è un grigio pieno, neutro, non metallico (approssimazione digitale ≈ `#D0D0D0`).
Il tema scuro è costruito sulla sua gamma: il fondo nelle tonalità profonde del Campovolo, il
Campovolo puro come testo secondario, il bianco osso come testo principale. I due temi si specchiano.

| Token | Valore | Uso |
|---|---|---|
| `--bg` | `#444648` | fondo, Campovolo in ombra |
| `--surface` | `#4C4E51` | superfici in rilievo |
| `--sunken` | `#3B3D3F` | aree incassate |
| `--line` | `#57595C` | filetti decorativi |
| `--line-strong` | `#A3A5A8` | contorni di campi, chip e bottoni (≥ 3:1) |
| `--ink` | `#F3EFE7` | testo principale, bianco osso |
| `--ink-2` | `#D0D0D0` | testo secondario, Campovolo |
| `--ink-3` | `#BFC1C3` | etichette |
| `--accent` | `#E58A73` | shu schiarito per il fondo grigio |
| `--on-accent` | `#2A2926` | testo sull'accento |
| `--ok` | `#A0BE9B` | completato |
| `--danger` | `#F2A395` | errori |

Contrasto minimo WCAG AA, verificato: testo 4.5:1, componenti e indicatori di focus 3:1. Il fondo
scuro è un passo più profondo del primo abbozzo perché tutti e tre i livelli di inchiostro superino
la soglia. L'implementazione di riferimento è `extension/shared/tokens.css`.

## Tipografia

- Solo font di sistema, nessun font remoto:
  `system-ui, "Noto Sans", "Noto Sans CJK JP", "Noto Sans JP", sans-serif`.
  Numeri con `font-variant-numeric: tabular-nums`.
- Scala: 11 · 12 · 13 · 15 · 18 px. Pesi 400 e 500, mai grassetti pesanti.
- Etichette di sezione piccole, spaziate (`letter-spacing: 0.08em`), colore `--ink-3`.
- Accenti giapponesi decorativi, piccoli e discreti (`aria-hidden="true"`): 流 marchio,
  取 scarica, 変 converti, 録 attività.

## Spazio e forme

- Griglia da 4 px: 4 · 8 · 12 · 16 · 24 · 32 · 48.
- Raggi piccoli: 3 px per campi e bottoni, 6 px per le card. Nessuna ombra: si separa con lo spazio
  e con filetti da 1 px.
- Popup largo 380 px, margini generosi: il contenuto respira.
- Movimento: 160 ms `ease-out`, solo opacità e trasformazioni; nullo con
  `prefers-reduced-motion: reduce`.

## Componenti

- **Bottone primario**: pieno `--accent`, testo `--on-accent`. Uno solo per vista.
- **Bottone secondario**: testo `--ink`, filetto `--line-strong`, oppure senza bordo (fantasma).
- **Campo**: fondo `--surface`, filetto `--line-strong`, focus con anello `--accent` da 2 px.
- **Selettore segmentato** (Video | Audio) e **chip** per risoluzioni e formati: filetto sottile;
  la scelta attiva è inchiostro pieno.
- **Barra di progresso**: alta 2 px, binario `--sunken`, riempimento `--accent`; quando è
  indeterminata un breve segmento scorre lentamente.
- **Riga job**: titolo su una riga con ellissi; sotto fase · percentuale · velocità · tempo
  residuo; azioni a icona (annulla, mostra nella cartella, e «Invia a PoundSad» con l'altoparlante
  quando PoundSad è installata). L'esito di un invio a PoundSad sta sotto la riga, in una nota
  neutra (in corso, annullato) o nel colore d'errore; un invio riuscito finisce nella riga della
  fase. Il pulsante occupato resta focalizzabile (`aria-disabled`, `aria-busy`) e la fase
  `send` ha il pulsante «Annulla l'invio a PoundSad».
- **Stati vuoti**: una frase breve, molto spazio, un carattere decorativo.

## Icone

- **Icona dell'estensione**: quadrato arrotondato nel Campovolo scuro; un tratto verticale bianco
  osso, come una pennellata, che scende e termina in una goccia (flusso → file); un piccolo punto
  shu, come un sigillo hanko. Leggibile a 16 px: 16 e 32 px hanno un disegno proprio allineato ai
  pixel, e a 16 px il sigillo si omette. Sorgente in `extension/icons/icon.svg`, PNG rigenerati da
  `tools/build-icons.sh`.
- **Icone dell'interfaccia**: SVG costruiti via DOM (`createElementNS`), tratto 1.5 px,
  `currentColor`.
