# Nagare 流れ

Estensione per **Opera** su Linux che scarica video e audio da **YouTube** e **Instagram**, nelle
risoluzioni che ogni video offre davvero, e converte i tuoi file nei formati audio e video classici.
L'estensione è solo l'interfaccia: il lavoro lo fa un piccolo **componente locale** in Python che usa
[yt-dlp](https://github.com/yt-dlp/yt-dlp) e [ffmpeg](https://ffmpeg.org). Tutto resta sul tuo computer.

## Funzioni

- **Video**: tutte le risoluzioni disponibili, dalla più alta (fino all'8K, con gli fps reali).
  MP4 per la massima compatibilità (H.264 + AAC quando esistono) o MKV per la massima qualità.
- **Audio**: MP3, M4A, Opus, FLAC o WAV, sempre alla qualità migliore.
- **Instagram**: post, reel e storie; i post con più contenuti vengono scaricati tutti.
- **Convertitore**: file dal computer (fino a 8 GiB) in MP4, MKV, WebM, MOV, AVI, MP3, M4A, OGG,
  Opus, FLAC o WAV, con qualità alta, media o bassa.
- Fino a tre download insieme, avanzamento visibile anche chiudendo e riaprendo il popup.
- Interfaccia minimale, tema chiaro e scuro.

## Requisiti

- Linux con Opera nativo (RPM/DEB) oppure Opera Flatpak (`com.opera.Opera`). Provato con Opera
  Flatpak 140 su Bazzite (Fedora Atomic 45, KDE Plasma).
- Python 3.11 o più recente.
- ffmpeg e ffprobe:

  | Sistema | Comando |
  |---|---|
  | Bazzite / Fedora Atomic | `brew install ffmpeg` |
  | Fedora | `sudo dnf install ffmpeg-free` |
  | Debian / Ubuntu | `sudo apt install ffmpeg` |

- yt-dlp e [deno](https://deno.com) (YouTube richiede un runtime JavaScript): se mancano,
  l'installer propone di scaricare le release ufficiali e ne verifica lo SHA-256.
- Solo per Opera Flatpak: systemd con il gestore utente attivo (`systemctl --user`).

## Installazione

Dalla cartella del progetto:

```sh
./install/install.sh
```

Lo script rileva Opera, controlla i requisiti, installa il componente locale e scrive tutto nella
tua home: non usa mai `sudo` e mostra ogni comando che modifica il sistema. Rieseguirlo aggiorna
l'installazione.

| Opzione | Effetto |
|---|---|
| `--target auto` | predefinito: configura gli Opera trovati; se non ne trova, prepara entrambi |
| `--target native`, `flatpak`, `all` | sceglie a mano: Opera nativo, Opera Flatpak o entrambi |
| `--yes` | risponde sì a ogni domanda |
| `--no-deps` | non scarica yt-dlp né deno |

Cosa installa:

| Cosa | Dove |
|---|---|
| Componente locale | `~/.local/share/nagare/host` |
| yt-dlp e deno scaricati dall'installer | `~/.local/share/nagare/bin` |
| Configurazione | `~/.config/nagare/host.json` |
| Manifest per Opera nativo | `~/.config/{opera,opera-beta,opera-developer,google-chrome}/NativeMessagingHosts/com.nagare.host.json` |
| Manifest per Opera Flatpak | `~/.var/app/com.opera.Opera/config/{opera,google-chrome}/NativeMessagingHosts/` |
| Relay e socket per Opera Flatpak | `~/.var/app/com.opera.Opera/data/nagare/` |
| Unità systemd utente (solo Flatpak) | `~/.config/systemd/user/nagare-host.socket`, `nagare-host@.service` |

Alcune versioni di Opera leggono la cartella di Chrome: per questo c'è anche `google-chrome`. Il
manifest autorizza solo l'ID di Nagare, quindi non apre nulla ad altre estensioni.

## Caricare l'estensione in Opera

1. Apri `opera://extensions`.
2. Attiva **Modalità sviluppatore**.
3. Scegli **Carica estensione decompressa** e seleziona la cartella `extension` del progetto.

L'ID dell'estensione è fisso (`hlbbcidimcckbmfhipljpeilkpibgaoc`) perché deriva dalla chiave
pubblica in `extension/manifest.json`; `python3 tools/extension-id.py` lo ricalcola.

**Opera Flatpak.** È un pacchetto della comunità su Flathub, non ufficiale. La sandbox vede
`~/Scaricati` e i propri dati, non la cartella del progetto: l'installer chiede quindi di consentire
la sola lettura dell'estensione con

```sh
flatpak override --user --filesystem=<progetto>/extension:ro com.opera.Opera
```

Il permesso vale dal successivo avvio di Opera. Per il resto non servono permessi aggiuntivi: nella
sandbox gira solo `relay.py`, con il Python del runtime Flatpak, che inoltra i messaggi a un socket
nella cartella dati di Opera. Fuori dalla sandbox systemd avvia il componente locale a ogni
connessione.

## Uso

- **Video**: apri un video di YouTube o un post di Instagram e fai clic sull'icona di Nagare (oppure
  incolla un indirizzo e scegli **Analizza**). Scegli **Video**, la risoluzione e il formato, poi
  **Scarica**. L'avanzamento compare in **Attività**.
- **Audio**: scegli **Audio** e il formato.
- **Instagram**: la prima volta scegli **Consenti accesso**. Opera chiede due permessi facoltativi
  (cookie e `instagram.com`) e Nagare usa la sessione con cui hai fatto l'accesso a Instagram in Opera.
- **Convertitore**: dal popup apri **Convertitore**, trascina i file o scegli **Scegli dal computer**,
  imposta formato e qualità e premi **Converti**.

Playlist e canali non sono supportati: si scarica un contenuto alla volta.

## Dove finiscono i file

In `~/Scaricati/Nagare` (la cartella Download del tuo sistema, sottocartella `Nagare`). Nagare non
sovrascrive mai un file esistente. **Mostra nella cartella** e **Apri** aprono il gestore file.

Per usare un'altra cartella aggiungi `outputDir` (percorso assoluto) a `~/.config/nagare/host.json`:

```json
{ "outputDir": "/home/utente/Video/Nagare", "tools": { "…": "…" } }
```

L'installer aggiorna solo la parte `tools` e lascia il resto com'è.

## Aggiornare yt-dlp

YouTube cambia spesso: quando i download iniziano a fallire, aggiorna yt-dlp.

- Copia scaricata dall'installer: pulsante **Aggiorna** accanto a yt-dlp nel popup, oppure
  `~/.local/share/nagare/bin/yt-dlp -U`.
- yt-dlp di sistema: con il suo gestore di pacchetti (ad esempio `brew upgrade yt-dlp`).

deno scaricato dall'installer si aggiorna con `~/.local/share/nagare/bin/deno upgrade`.

Per aggiornare Nagare stesso: aggiorna la cartella del progetto, riesegui `./install/install.sh` e
ricarica l'estensione da `opera://extensions`.

## Disinstallazione

```sh
./install/uninstall.sh
```

Rimuove componente locale, manifest, relay, unità systemd, strumenti privati, configurazione, cache
e il permesso Flatpak concesso dall'installer. I file scaricati e convertiti restano dove sono.
Poi rimuovi l'estensione da `opera://extensions`.

## Architettura in breve

```
popup · convertitore ──▶ service worker ──native messaging──▶ componente locale (Python)
                                                                ├─ yt-dlp  analisi e download
                                                                └─ ffmpeg  unione e conversione
```

Le pagine dell'estensione parlano solo con il service worker, che è l'unico a comunicare con il
componente locale. Con Opera Flatpak in mezzo c'è il relay: stdin/stdout ⇄ socket UNIX ⇄ systemd.

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): componenti, trasporto, sicurezza, moduli.
- [docs/PROTOCOL.md](docs/PROTOCOL.md): messaggi, errori e limiti.
- [docs/DESIGN.md](docs/DESIGN.md): linguaggio visivo.

## Sicurezza e privacy

- **Tutto in locale**: nessun server di Nagare, nessuna telemetria. In rete vanno solo yt-dlp
  (verso YouTube e Instagram), le miniature mostrate nel popup e, durante installazione e
  aggiornamenti, i download di yt-dlp e deno da GitHub.
- **Permessi minimi**: `nativeMessaging`, `storage` e `activeTab`. Cookie e `instagram.com` sono
  facoltativi e vengono chiesti solo per Instagram.
- **Cookie**: solo di Instagram, solo con il tuo consenso, inviati solo al componente locale,
  scritti in un file temporaneo privato cancellato a fine operazione, mai nei log, mai usati per
  YouTube.
- **Niente codice remoto**: CSP rigida e nessun `eval` nelle pagine dell'estensione.
- **Componente locale difensivo**: valida ogni messaggio, accetta solo URL `https` di YouTube e
  Instagram, non usa mai la shell e non sovrascrive file.
- **yt-dlp e deno**: l'installer li scarica dalle release ufficiali su GitHub, solo in HTTPS. Lo
  SHA-256 protegge da un trasferimento corrotto o manomesso, non da una release ufficiale
  compromessa: è la stessa fiducia di qualunque installazione di yt-dlp, anche aggiornandolo con
  `yt-dlp -U`.
- **JavaScript di YouTube**: yt-dlp lo esegue solo in un runtime isolato, deno oppure node con
  `--permission`; bun e quickjs non vengono usati.
- **Installazione**: niente `sudo`. Il manifest autorizza solo l'ID di Nagare. Il socket per Flatpak
  è accessibile solo al tuo utente (`0600` in una cartella `0700`) e il servizio systemd gira con
  `NoNewPrivileges` e altre restrizioni.

## Risoluzione dei problemi

- **«Componente locale non installato»**: esegui `./install/install.sh` e riapri il popup.
- **«Componente locale non autorizzato»**: l'ID in `opera://extensions` non è quello nel manifest.
  Carica la cartella `extension` del progetto, senza modificarne la chiave, e riesegui l'installer.
- **«Componente locale da aggiornare»**: estensione e componente locale non sono allineati, di
  solito perché il progetto è stato aggiornato senza rieseguire l'installer. Esegui di nuovo
  `./install/install.sh`.
- **«Componente locale non raggiungibile»** con Opera Flatpak: controlla il socket con
  `systemctl --user status nagare-host.socket` e, se non è attivo, riesegui l'installer.
- **«Instagram richiede l'accesso: accedi a Instagram in Opera e scegli «Consenti accesso» in
  Nagare.»**: accedi a instagram.com in Opera, poi nel popup scegli **Consenti accesso** e conferma
  i due permessi.
- **YouTube chiede l'accesso** (video con limite d'età o verifica anti-bot): Nagare non usa mai i
  cookie per YouTube, quindi i video con limite d'età non si scaricano; dopo una verifica anti-bot
  riprova più tardi.
- **Errori o formati mancanti su YouTube**: aggiorna yt-dlp (vedi sopra) e verifica che il popup non
  segnali l'assenza di un runtime JavaScript.
- **Log**:
  - Opera Flatpak: `journalctl --user -u 'nagare-host@*'`.
  - Opera nativo: avvia Opera da un terminale (`opera`) e leggi l'output. Con Opera Flatpak usa
    `flatpak run com.opera.Opera`: lì compaiono anche i messaggi di `relay.py`.

## Diritto d'autore e termini d'uso

Usa Nagare solo per contenuti che hai il diritto di scaricare: i tuoi, quelli con licenza che lo
permette o quelli che la legge del tuo paese ti consente di copiare. Rispetta il diritto d'autore e
i termini di servizio di YouTube e Instagram. Nagare non aggira protezioni DRM.

## Sviluppo

```
extension/   estensione Opera: ES modules, nessuna build e nessuna dipendenza
host/        componente locale: Python 3.11+, solo libreria standard, con i test
install/     installer, disinstallazione, relay Flatpak e unità systemd
tools/       extension-id.py e script di supporto
docs/        architettura, protocollo e design: il contratto tra i moduli
```

- Test del componente locale: `python3 -m unittest discover -s host/tests -t host` dalla radice.
- Dopo una modifica all'estensione basta ricaricarla da `opera://extensions`; dopo una modifica a
  `host/` riesegui `./install/install.sh`, che ne installa una copia.
- Per provare l'installer senza toccare la tua home: imposta `HOME` e le variabili `XDG_*` su una
  cartella temporanea e aggiungi `NAGARE_SKIP_SYSTEM=1`, che mostra i comandi `systemctl` e
  `flatpak` senza eseguirli.
- La chiave privata in `keys/` (esclusa da git) serve solo a impacchettare un `.crx`; l'ID dipende
  dalla chiave pubblica in `manifest.json`.
- Convenzioni di codice e commit: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#convenzioni-di-codice).
