# Nagare 流れ

Estensione per **Opera**, **Chrome**, **Edge**, **Brave** e **Firefox** su Linux che scarica video e
audio da **YouTube** e **Instagram**, nelle risoluzioni che ogni video offre davvero, e converte i
tuoi file nei formati audio e video classici. L'estensione è solo l'interfaccia: il lavoro lo fa un
piccolo **componente locale** in Python che usa [yt-dlp](https://github.com/yt-dlp/yt-dlp) e
[ffmpeg](https://ffmpeg.org). Tutto resta sul tuo computer.

## Funzioni

- **Video**: tutte le risoluzioni disponibili, dalla più alta (fino all'8K, con gli fps reali).
  MP4 per la massima compatibilità (H.264 + AAC quando esistono) o MKV per la massima qualità.
- **Audio**: MP3, M4A, Opus, FLAC o WAV, sempre alla qualità migliore.
- **Instagram**: post, reel e storie; i post con più contenuti vengono scaricati tutti.
- **Convertitore**: file dal computer (fino a 8 GiB) in MP4, MKV, WebM, MOV, AVI, MP3, M4A, OGG,
  Opus, FLAC o WAV, con qualità alta, media o bassa.
- Fino a tre download insieme, avanzamento visibile anche chiudendo e riaprendo il popup.
- Interfaccia minimale, tema chiaro e scuro.

## Browser supportati

| Browser | Nativo | Flatpak | Note |
|---|---|---|---|
| Opera | ✓ | `com.opera.Opera` | provato con Opera Flatpak 140 su Bazzite (Fedora Atomic 45, KDE Plasma) |
| Chrome | ✓ | `com.google.Chrome` | |
| Edge | ✓ | `com.microsoft.Edge` | |
| Brave | ✓ | `com.brave.Browser` | |
| Firefox | ✓ | `org.mozilla.firefox` | variante dell'estensione da creare (vedi [Pacchetti](#pacchetti)); Flatpak sperimentale |

I quattro browser Chromium usano la stessa estensione con lo stesso ID
(`hlbbcidimcckbmfhipljpeilkpibgaoc`, fissato dalla chiave pubblica in `extension/manifest.json`);
Firefox ha un proprio ID (`{3da2637c-4642-4243-9707-7aa5f11a6a36}`). `python3 tools/extension-id.py`
stampa il primo, con `--gecko` il secondo.

## Requisiti

- Linux con almeno uno dei browser qui sopra, nativo o Flatpak.
- Python 3.11 o più recente.
- ffmpeg e ffprobe:

  | Sistema | Comando |
  |---|---|
  | Bazzite / Fedora Atomic | `brew install ffmpeg` |
  | Fedora | `sudo dnf install ffmpeg-free` |
  | Debian / Ubuntu | `sudo apt install ffmpeg` |

- yt-dlp e [deno](https://deno.com) (YouTube richiede un runtime JavaScript): se mancano,
  l'installer propone di scaricare le release ufficiali e ne verifica lo SHA-256.
- Solo per i browser Flatpak: systemd con il gestore utente attivo (`systemctl --user`).

## Installazione

Dalla cartella del progetto (o di un [pacchetto](#pacchetti) estratto):

```sh
bash install/install.sh
```

Lo script controlla i requisiti, installa il componente locale e lo collega ai browser trovati. Scrive
tutto nella tua home, non usa mai `sudo` e mostra ogni comando che modifica il sistema. Rieseguirlo
aggiorna l'installazione e mantiene i browser configurati in precedenza.

| Opzione | Effetto |
|---|---|
| `--browser auto` | predefinito nel repository: tutti i browser supportati installati |
| `--browser chrome`, `--browser opera,firefox`, `--browser all` | sceglie a mano (`opera`, `chrome`, `edge`, `brave`, `firefox`, `all`); l'opzione si può ripetere |
| `--target auto` | predefinito: per ogni browser, la versione nativa e/o Flatpak trovata; se non ne trova, prepara entrambe |
| `--target native`, `flatpak`, `all` | per ogni browser: solo nativo, solo Flatpak o entrambi |
| `--yes` | risponde sì a ogni domanda |
| `--no-deps` | non scarica yt-dlp né deno |

Cosa installa:

| Cosa | Dove |
|---|---|
| Componente locale | `~/.local/share/nagare/host` |
| yt-dlp e deno scaricati dall'installer | `~/.local/share/nagare/bin` |
| Configurazione | `~/.config/nagare/host.json` |
| Manifest `com.nagare.host.json` | nella cartella `NativeMessagingHosts` (Firefox: `native-messaging-hosts`) di ogni browser scelto; l'elenco completo è in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#browser-supportati-e-distribuzione) |
| Relay e socket per un browser Flatpak | `~/.var/app/<app>/data/nagare/` |
| Unità systemd utente (solo Flatpak) | `~/.config/systemd/user/nagare-host.socket`, `nagare-host@.service` |

Per Opera il manifest va anche nella cartella di Chrome, che alcune versioni di Opera leggono. Il
manifest autorizza solo l'ID di Nagare, quindi non apre nulla ad altre estensioni.

## Caricare l'estensione

**Opera, Chrome, Edge, Brave.** Apri la pagina delle estensioni (`opera://extensions`,
`chrome://extensions`, `edge://extensions` o `brave://extensions`), attiva la **modalità
sviluppatore** e carica la cartella `extension` come estensione decompressa (in Chrome e Brave il
pulsante si chiama «Carica estensione non pacchettizzata»). Fuori dagli store, Chrome, Edge e Brave
bloccano i `.crx` non firmati da Google: la cartella decompressa è il modo previsto, e l'ID resta
quello fisso.

**Firefox.** Serve la variante per Firefox, che si trova nel pacchetto di Firefox (vedi
[Pacchetti](#pacchetti)).

- **Prova temporanea**: apri `about:debugging#/runtime/this-firefox`, scegli **Carica componente
  aggiuntivo temporaneo…** e seleziona `extension/manifest.json` del pacchetto. Firefox la rimuove
  alla chiusura.
- **Installazione permanente**: Firefox stabile accetta solo componenti aggiuntivi firmati. Firma
  l'`.xpi` del pacchetto su [addons.mozilla.org](https://addons.mozilla.org/developers/) scegliendo
  la distribuzione «non in elenco» (la firma è automatica), poi apri il file firmato con Firefox.

**Browser Flatpak.** La sandbox di solito non vede la cartella del progetto: per ogni browser
Flatpak l'installer chiede di consentire la sola lettura dell'estensione, con

```sh
flatpak override --user --filesystem=<progetto>/extension:ro <app>
```

Il permesso vale dal successivo avvio del browser. Per il resto non servono permessi aggiuntivi:
nella sandbox gira solo `relay.py`, con il Python del runtime Flatpak, che inoltra i messaggi a un
socket nella cartella dati del browser. Fuori dalla sandbox systemd avvia il componente locale a ogni
connessione. Opera Flatpak è un pacchetto della comunità su Flathub, non ufficiale; il supporto di
Firefox Flatpak è sperimentale e non ancora provato.

## Uso

- **Video**: apri un video di YouTube o un post di Instagram e fai clic sull'icona di Nagare (oppure
  incolla un indirizzo e scegli **Analizza**). Scegli **Video**, la risoluzione e il formato, poi
  **Scarica**. L'avanzamento compare in **Attività**.
- **Audio**: scegli **Audio** e il formato.
- **Instagram**: la prima volta scegli **Consenti accesso**. Il browser chiede due permessi
  facoltativi (cookie e `instagram.com`) e Nagare usa la sessione con cui hai fatto l'accesso a
  Instagram in quel browser.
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

Per aggiornare Nagare stesso: aggiorna la cartella del progetto (o estrai il nuovo pacchetto),
riesegui `bash install/install.sh` e ricarica l'estensione dalla pagina delle estensioni del browser.

## Disinstallazione

```sh
bash install/uninstall.sh
```

Rimuove Nagare da **tutti** i browser: componente locale, manifest, relay, unità systemd, strumenti
privati, configurazione, cache e i permessi Flatpak concessi dall'installer. I file scaricati e
convertiti restano dove sono. Poi rimuovi l'estensione dalla pagina delle estensioni di ogni browser.

## Pacchetti

Per distribuire Nagare senza il repository:

```sh
python3 tools/build-dist.py
```

crea in `dist/` (escluso da git) un archivio per browser, `nagare-<versione>-<browser>.tar.gz`, con
l'estensione pronta per quel browser, il componente locale, l'installer e un `LEGGIMI.md` con le
istruzioni brevi. Il pacchetto di Firefox contiene anche `nagare-<versione>-firefox.xpi`, da firmare
su AMO come descritto sopra. Con `--browser chrome --browser brave` si costruiscono solo alcuni
pacchetti, con `--out <cartella>` si sceglie dove scriverli. Gli archivi sono riproducibili: la
stessa versione dà gli stessi byte (`SOURCE_DATE_EPOCH` imposta la data dei file, altrimenti
1° gennaio 1980).

Chi riceve un archivio:

1. lo estrae dove vuole tenerlo (il browser carica l'estensione da lì: non va spostato dopo);
2. dalla cartella estratta esegue `bash install/install.sh`, che configura il browser del pacchetto;
3. carica l'estensione come descritto in [Caricare l'estensione](#caricare-lestensione).

## Architettura in breve

```
popup · convertitore ──▶ service worker ──native messaging──▶ componente locale (Python)
                                                                ├─ yt-dlp  analisi e download
                                                                └─ ffmpeg  unione e conversione
```

Le pagine dell'estensione parlano solo con il service worker, che è l'unico a comunicare con il
componente locale. Con un browser Flatpak in mezzo c'è il relay: stdin/stdout ⇄ socket UNIX ⇄
systemd.

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): componenti, trasporto, browser, sicurezza, moduli.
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
- **Installazione**: niente `sudo`. Il manifest autorizza solo Nagare (l'ID Chromium o, per
  Firefox, l'ID di Firefox). I socket per i browser Flatpak sono accessibili solo al tuo utente
  (`0600` in una cartella `0700`) e il servizio systemd gira con `NoNewPrivileges` e altre
  restrizioni.

## Risoluzione dei problemi

- **«Componente locale non installato»**: esegui `bash install/install.sh` (con `--browser` se il
  browser non è stato rilevato) e riapri il popup.
- **«Componente locale non autorizzato»**: l'ID dell'estensione caricata non è quello nel manifest.
  Carica la cartella `extension` del progetto o del pacchetto senza modificarne il manifest e
  riesegui l'installer.
- **«Componente locale da aggiornare»**: estensione e componente locale non sono allineati, di
  solito perché il progetto è stato aggiornato senza rieseguire l'installer. Esegui di nuovo
  `bash install/install.sh`.
- **«Componente locale non raggiungibile»** con un browser Flatpak: controlla il socket con
  `systemctl --user status nagare-host.socket` e, se non è attivo, riesegui l'installer.
- **«Instagram richiede l'accesso: accedi a Instagram nel browser e scegli «Consenti accesso» in
  Nagare.»**: accedi a instagram.com nel browser, poi nel popup scegli **Consenti accesso** e
  conferma i due permessi.
- **YouTube chiede l'accesso** (video con limite d'età o verifica anti-bot): Nagare non usa mai i
  cookie per YouTube, quindi i video con limite d'età non si scaricano; dopo una verifica anti-bot
  riprova più tardi.
- **Errori o formati mancanti su YouTube**: aggiorna yt-dlp (vedi sopra) e verifica che il popup non
  segnali l'assenza di un runtime JavaScript.
- **Log**:
  - Browser Flatpak: `journalctl --user -u 'nagare-host@*'`.
  - Browser nativo: avvialo da un terminale (ad esempio `opera`, `google-chrome` o `firefox`) e
    leggi l'output. Un browser Flatpak si avvia con `flatpak run <app>`: lì compaiono anche i
    messaggi di `relay.py`.

## Diritto d'autore e termini d'uso

Usa Nagare solo per contenuti che hai il diritto di scaricare: i tuoi, quelli con licenza che lo
permette o quelli che la legge del tuo paese ti consente di copiare. Rispetta il diritto d'autore e
i termini di servizio di YouTube e Instagram. Nagare non aggira protezioni DRM.

## Sviluppo

```
extension/   estensione: ES modules, nessuna build e nessuna dipendenza
host/        componente locale: Python 3.11+, solo libreria standard, con i test
install/     installer, disinstallazione, matrice dei browser, relay Flatpak e unità systemd
packaging/   differenze del manifest per Firefox
tools/       extension-id.py, build-dist.py e script di supporto
docs/        architettura, protocollo e design: il contratto tra i moduli
```

- Test del componente locale: `python3 -m unittest discover -s host/tests -t host` dalla radice.
- Dopo una modifica all'estensione basta ricaricarla dalla pagina delle estensioni; dopo una
  modifica a `host/` riesegui `bash install/install.sh`, che ne installa una copia.
- Per provare l'installer senza toccare la tua home: imposta `HOME` e le variabili `XDG_*` su una
  cartella temporanea e aggiungi `NAGARE_SKIP_SYSTEM=1`, che mostra i comandi `systemctl` e
  `flatpak` senza eseguirli.
- La chiave privata in `keys/` (esclusa da git) serve solo a impacchettare un `.crx`; l'ID dei
  browser Chromium dipende dalla chiave pubblica in `manifest.json`.
- Convenzioni di codice e commit: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#convenzioni-di-codice).
