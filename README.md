# Nagare 流れ

[![Test](https://github.com/ilkebabbaro/nagare/actions/workflows/ci.yml/badge.svg)](https://github.com/ilkebabbaro/nagare/actions/workflows/ci.yml)

**Scarica video e audio da YouTube e Instagram con un clic, direttamente dal browser, e converti i
tuoi file nei formati audio e video più comuni. Tutto in locale, senza server esterni.**

Nagare (流れ, «flusso» in giapponese) è un'estensione per **Opera**, **Chrome**, **Edge**, **Brave**
e **Firefox** su **Linux**. Apri un video, fai clic sull'icona, scegli risoluzione e formato: il file
finisce nella tua cartella Download. Funziona anche con i browser installati come **Flatpak**, senza
allentare la sandbox.

## Indice

- [Cosa fa](#cosa-fa)
- [Come funziona](#come-funziona)
- [Stato del progetto](#stato-del-progetto)
- [Avvio rapido](#avvio-rapido)
- [Requisiti](#requisiti)
- [Installazione](#installazione)
- [Caricare l'estensione](#caricare-lestensione)
- [Uso](#uso)
- [Invio a PoundSad](#invio-a-poundsad)
- [Dove finiscono i file](#dove-finiscono-i-file)
- [Aggiornare](#aggiornare)
- [Disinstallazione](#disinstallazione)
- [Pacchetti per la distribuzione](#pacchetti-per-la-distribuzione)
- [Sicurezza e privacy](#sicurezza-e-privacy)
- [Risoluzione dei problemi](#risoluzione-dei-problemi)
- [Sviluppo](#sviluppo)
- [Diritto d'autore e termini d'uso](#diritto-dautore-e-termini-duso)
- [Licenza](#licenza)

## Cosa fa

- **Video da YouTube e Instagram** in tutte le risoluzioni che il video offre davvero, dalla più alta
  (fino all'8K, con gli fps reali). Due formati: **MP4** per la massima compatibilità (H.264 + AAC
  quando esistono) o **MKV** per la massima qualità.
- **Solo audio** in MP3, M4A, Opus, FLAC o WAV, sempre alla qualità migliore disponibile.
- **Spezzoni**: invece del video intero puoi scaricare solo i tratti che ti servono, fino a 10 per
  video, ognuno in un file a sé, in video o in audio. Inizio e fine si scrivono a mano oppure si
  prendono dal punto in cui si trova il video con il pulsante «Ora».
- **Instagram**: post, reel e storie. Dei post con più foto o video scarica tutto il contenuto.
- **Convertitore di file locali**: trascini un file dal computer (fino a 8 GiB) e lo converti in MP4,
  MKV, WebM, MOV, AVI, MP3, M4A, OGG, Opus, FLAC o WAV, con qualità alta, media o bassa.
- **Invio a [PoundSad](https://github.com/LeoOme/PoundSad)**: se usi questa soundboard per Linux,
  Nagare può aggiungerle da solo i file appena scaricati o convertiti.
- **Fino a tre download insieme**. L'avanzamento resta visibile anche se chiudi e riapri il popup.
- Interfaccia minimale in italiano, con tema chiaro e scuro.

Playlist e canali interi non sono supportati: si scarica un contenuto alla volta.

## Come funziona

Un'estensione del browser, da sola, non può avviare programmi sul computer, e non può scaricare e
unire i flussi audio e video che YouTube serve separati. Per questo Nagare è fatta di due parti:

1. **L'estensione** è solo l'interfaccia: il popup, la pagina del convertitore e un service worker
   che fa da tramite.
2. **Il componente locale** è un piccolo programma Python, senza dipendenze esterne, che gira sul tuo
   computer e fa il lavoro vero con due strumenti open source affermati:
   [yt-dlp](https://github.com/yt-dlp/yt-dlp) per analizzare e scaricare i video, e
   [ffmpeg](https://ffmpeg.org) per unire e convertire i file.

Le due parti si parlano con il **native messaging**, il meccanismo standard dei browser per
collegare un'estensione a un programma locale autorizzato. Il browser avvia il componente solo quando
serve e lo collega solo a Nagare.

```
popup · convertitore ──▶ service worker ──native messaging──▶ componente locale (Python)
                                                                ├─ yt-dlp  analisi e download
                                                                └─ ffmpeg  unione e conversione
```

**Con i browser Flatpak** c'è un passaggio in più. La sandbox non contiene yt-dlp e ffmpeg, quindi
il componente locale non può girare lì dentro. Nella sandbox gira solo `relay.py`, poche righe che
inoltrano i messaggi a un socket UNIX. Fuori dalla sandbox, systemd avvia il componente locale a ogni
connessione: stdin/stdout ⇄ socket UNIX ⇄ systemd. La sandbox resta intatta e non serve
`flatpak-spawn --host`.

I dettagli sono in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (componenti, trasporto, sicurezza,
moduli) e in [docs/PROTOCOL.md](docs/PROTOCOL.md) (messaggi, errori e limiti).

## Stato del progetto

Versione **1.2.0**. Il componente locale ha una suite di test automatici
(`python3 -m unittest discover -s host/tests -t host`).

| Browser | Nativo | Flatpak | Provato su un sistema reale |
|---|---|---|---|
| Opera | ✓ | `com.opera.Opera` | sì: Opera Flatpak 140 su Bazzite (Fedora Atomic, KDE Plasma) |
| Brave | ✓ | `com.brave.Browser` | sì: Brave Flatpak e prova completa in Brave headless |
| Chrome | ✓ | `com.google.Chrome` | non ancora |
| Edge | ✓ | `com.microsoft.Edge` | non ancora |
| Firefox | ✓ | `org.mozilla.firefox` | non ancora; il supporto Flatpak è sperimentale |

Chrome ed Edge usano la stessa estensione e lo stesso meccanismo di Opera e Brave, quindi dovrebbero
funzionare, ma nessuno li ha ancora provati. Segnalazioni e correzioni sono benvenute.

I quattro browser Chromium condividono lo stesso ID di estensione
(`hlbbcidimcckbmfhipljpeilkpibgaoc`, fissato dalla chiave pubblica in `extension/manifest.json`).
Firefox ha un proprio ID (`{3da2637c-4642-4243-9707-7aa5f11a6a36}`). `python3 tools/extension-id.py`
stampa il primo, con `--gecko` il secondo.

## Avvio rapido

```sh
git clone https://github.com/ilkebabbaro/nagare.git
cd nagare
bash install/install.sh
```

Poi apri la pagina delle estensioni del browser, attiva la **modalità sviluppatore** e carica la
cartella `~/.local/share/nagare/extension` come estensione decompressa (vedi
[Caricare l'estensione](#caricare-lestensione)). Apri un video di YouTube e fai clic sull'icona di
Nagare.

L'installer copia l'estensione in quella cartella e il browser la carica da lì: la cartella clonata
serve solo per aggiornare e la puoi spostare quando vuoi.

## Requisiti

- Linux con almeno uno dei browser supportati, nativo o Flatpak.
- Python 3.11 o più recente.
- ffmpeg e ffprobe:

  | Sistema | Comando |
  |---|---|
  | Bazzite / Fedora Atomic | `brew install ffmpeg` |
  | Fedora | `sudo dnf install ffmpeg-free` |
  | Debian / Ubuntu | `sudo apt install ffmpeg` |

- yt-dlp e [deno](https://deno.com) (YouTube richiede un runtime JavaScript). Se mancano, l'installer
  propone di scaricare le release ufficiali e ne verifica lo SHA-256.
- Solo per i browser Flatpak: systemd con il gestore utente attivo (`systemctl --user`).

## Installazione

Dalla cartella del progetto (o da un [pacchetto](#pacchetti-per-la-distribuzione) estratto):

```sh
bash install/install.sh
```

Lo script controlla i requisiti, installa il componente locale, copia l'estensione nella cartella da
cui la carica il browser e collega il tutto ai browser che trova. Scrive tutto nella tua home, non
usa mai `sudo` e mostra ogni comando che modifica il sistema. Rieseguirlo aggiorna insieme
componente locale ed estensione e mantiene i browser configurati in precedenza. Alla fine dice da
dove caricare l'estensione.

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
| Estensione, caricata da lì dal browser | `~/.local/share/nagare/extension` |
| yt-dlp e deno scaricati dall'installer | `~/.local/share/nagare/bin` |
| Configurazione | `~/.config/nagare/host.json` |
| Manifest `com.nagare.host.json` | nella cartella `NativeMessagingHosts` (Firefox: `native-messaging-hosts`) di ogni browser scelto; l'elenco completo è in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#browser-supportati-e-distribuzione) |
| Relay e socket per un browser Flatpak | `~/.var/app/<app>/data/nagare/` |
| Unità systemd utente (solo Flatpak) | `~/.config/systemd/user/nagare-host.socket`, `nagare-host@.service` |

Per Opera il manifest va anche nella cartella di Chrome, che alcune versioni di Opera leggono. Il
manifest autorizza solo l'ID di Nagare, quindi non apre nulla ad altre estensioni.

## Caricare l'estensione

Il browser carica l'estensione da `~/.local/share/nagare/extension` (con `XDG_DATA_HOME`
impostata, da `$XDG_DATA_HOME/nagare/extension`), la copia fatta dall'installer: si carica una volta
sola e ogni aggiornamento la sostituisce. È una cartella nascosta: nella finestra di scelta premi
Ctrl+H oppure scrivi il percorso.

**Opera, Chrome, Edge, Brave.** Apri la pagina delle estensioni (`opera://extensions`,
`chrome://extensions`, `edge://extensions` o `brave://extensions`), attiva la **modalità
sviluppatore** e carica `~/.local/share/nagare/extension` come estensione decompressa (in Chrome e
Brave il pulsante si chiama «Carica estensione non pacchettizzata»). Fuori dagli store, Chrome, Edge
e Brave bloccano i `.crx` non firmati da Google: la cartella decompressa è il modo previsto, e l'ID
resta quello fisso.

**Firefox.** Serve la variante per Firefox, che si trova nel pacchetto di Firefox (vedi
[Pacchetti per la distribuzione](#pacchetti-per-la-distribuzione)): esegui l'installer di quel
pacchetto.

- **Prova temporanea**: apri `about:debugging#/runtime/this-firefox`, scegli **Carica componente
  aggiuntivo temporaneo…** e seleziona `~/.local/share/nagare/extension/manifest.json`. Firefox la
  rimuove alla chiusura.
- **Installazione permanente**: Firefox stabile accetta solo componenti aggiuntivi firmati. Firma
  l'`.xpi` del pacchetto su [addons.mozilla.org](https://addons.mozilla.org/developers/) scegliendo
  la distribuzione «non in elenco» (la firma è automatica), poi apri il file firmato con Firefox.

**Browser Flatpak.** La sandbox di solito non vede la cartella dell'estensione. Per ogni browser
Flatpak l'installer chiede di consentirne la sola lettura, con

```sh
flatpak override --user --filesystem=$HOME/.local/share/nagare/extension:ro <app>
```

Il permesso vale dal successivo avvio del browser. Le versioni precedenti alla 1.2.0 davano invece
il permesso su `<progetto>/extension`: l'installer lo toglie, e tocca solo quello concesso da
Nagare. Non servono altri permessi: nella sandbox gira solo `relay.py`, con il Python del runtime
Flatpak (vedi [Come funziona](#come-funziona)). Opera Flatpak è un pacchetto della comunità su
Flathub, non ufficiale.

## Uso

- **Video**: apri un video di YouTube o un post di Instagram e fai clic sull'icona di Nagare (oppure
  incolla un indirizzo e scegli **Analizza**). Scegli **Video**, la risoluzione e il formato, poi
  **Scarica**. L'avanzamento compare in **Attività**.
- **Audio**: scegli **Audio** e il formato.
- **Spezzoni**: in **Intervallo** scegli **Spezzoni** e indica inizio e fine di ogni tratto
  (`1:23`, `83` o `1:23,5`). Con **Ora** il campo prende il punto in cui si trova il video nella
  scheda: metti in pausa dove vuoi iniziare, apri il popup e premi **Ora** accanto a «Inizio»,
  poi torna al video, cerca la fine e ripeti con «Fine». Il popup si chiude quando torni alla
  pagina, ma gli spezzoni già scritti restano. La barra sopra i campi mostra i tratti scelti
  sulla durata del video. Gli spezzoni vengono tagliati con precisione e quindi ricodificati: per
  un video lungo serve più tempo che per il video intero. Non sono disponibili per i post
  Instagram con più contenuti.
- **Instagram**: la prima volta scegli **Consenti accesso**. Il browser chiede due permessi
  facoltativi (cookie e `instagram.com`), e Nagare usa la sessione con cui hai fatto l'accesso a
  Instagram in quel browser.
- **Convertitore**: dal popup apri **Convertitore**, trascina i file o scegli **Scegli dal computer**,
  imposta formato e qualità e premi **Converti**.

## Invio a PoundSad

[PoundSad](https://github.com/LeoOme/PoundSad) è una soundboard per Linux. Quando è installata,
Nagare mostra due comandi in più (chi non la usa non li vede):

- l'opzione **Invia a PoundSad** sopra il pulsante **Scarica** e nel convertitore: a lavoro
  finito, i file vengono aggiunti a PoundSad;
- il pulsante con l'altoparlante accanto a ogni lavoro completato, per inviarlo a mano.

PoundSad deve essere aperta: Nagare non la avvia. Se è chiusa il file resta comunque in
`~/Scaricati/Nagare` e Nagare te lo segnala; apri PoundSad e usa il pulsante. PoundSad riceve una
**copia** del file, che mette nella propria cartella dei suoni, e il suono prende il titolo del
video (con l'intervallo, per uno spezzone). La comunicazione avviene solo sul tuo computer,
attraverso un socket locale accessibile solo al tuo utente.

## Dove finiscono i file

In `~/Scaricati/Nagare`, cioè la sottocartella `Nagare` della cartella Download del tuo sistema.
Nagare non sovrascrive mai un file esistente. **Mostra nella cartella** e **Apri** aprono il gestore
file.

Per usare un'altra cartella, aggiungi `outputDir` (percorso assoluto) a `~/.config/nagare/host.json`:

```json
{ "outputDir": "/home/utente/Video/Nagare", "tools": { "…": "…" } }
```

L'installer aggiorna solo la parte `tools` e lascia il resto com'è.

## Aggiornare

**yt-dlp.** YouTube cambia spesso: quando i download iniziano a fallire, aggiorna yt-dlp.

- Copia scaricata dall'installer: pulsante **Aggiorna** accanto a yt-dlp nel popup, oppure
  `~/.local/share/nagare/bin/yt-dlp -U`.
- yt-dlp di sistema: con il suo gestore di pacchetti (ad esempio `brew upgrade yt-dlp`).

**deno** scaricato dall'installer: `~/.local/share/nagare/bin/deno upgrade`.

**Nagare.** Aggiorna la cartella del progetto con `git pull` (oppure estrai il nuovo pacchetto),
riesegui `bash install/install.sh` e premi **Ricarica** nel popup di Nagare: l'installer ha già
sostituito i file in `~/.local/share/nagare/extension`, e il pulsante fa ripartire l'estensione da lì.
Il popup lo propone da solo quando il componente locale è più nuovo dell'estensione, e lo tiene
disattivato finché ci sono download o conversioni in corso.

- **Dalla 1.1 alla 1.2**, una volta sola: prima l'estensione si caricava dalla cartella del
  progetto o del pacchetto. Rimuovi Nagare dalla pagina delle estensioni e carica
  `~/.local/share/nagare/extension` (l'installer lo ricorda alla fine). Con un browser Flatpak
  chiudilo e riaprilo prima, perché il nuovo permesso di lettura vale dal successivo avvio.
- **Firefox con l'`.xpi` firmato**: «Ricarica» non basta, perché Firefox non lo legge dalla
  cartella. Firma e installa l'`.xpi` del nuovo pacchetto; il popup lo ricorda.

## Disinstallazione

```sh
bash install/uninstall.sh
```

Rimuove Nagare da **tutti** i browser: componente locale, estensione copiata in
`~/.local/share/nagare/extension`, manifest, relay, unità systemd, strumenti privati,
configurazione, cache e i permessi Flatpak concessi dall'installer, compreso quello sulla cartella
del progetto delle versioni precedenti alla 1.2.0. I file scaricati e convertiti restano dove sono.
Va bene lo script di qualunque copia di Nagare, anche di un pacchetto nuovo. Poi rimuovi
l'estensione dalla pagina delle estensioni di ogni browser.

## Pacchetti per la distribuzione

Per dare Nagare a qualcuno senza il repository:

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

1. lo estrae dove vuole, per esempio nella home;
2. dalla cartella estratta esegue `bash install/install.sh`, che configura il browser del pacchetto
   e copia l'estensione in `~/.local/share/nagare/extension`;
3. carica quella cartella come descritto in [Caricare l'estensione](#caricare-lestensione);
4. può cancellare la cartella estratta: non serve più (con Firefox, dopo aver installato l'`.xpi`
   firmato). Per aggiornare estrae il nuovo pacchetto, ne esegue l'installer e preme **Ricarica**
   nel popup.

## Sicurezza e privacy

- **Tutto in locale**: nessun server di Nagare, nessuna telemetria. In rete vanno solo yt-dlp
  (verso YouTube e Instagram), le miniature mostrate nel popup e, durante installazione e
  aggiornamenti, i download di yt-dlp e deno da GitHub.
- **Permessi minimi**: `nativeMessaging`, `storage`, `activeTab` e `scripting`. `scripting`
  serve solo al pulsante **Ora** degli spezzoni, per leggere il punto di riproduzione del video
  nella scheda su cui hai aperto il popup; Nagare non legge altro delle pagine. Cookie e
  `instagram.com` sono facoltativi e vengono chiesti solo per Instagram.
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
  Carica `~/.local/share/nagare/extension` senza modificarne il manifest e riesegui l'installer.
- **«Componente locale da aggiornare»**: estensione e componente locale non sono allineati, di
  solito perché il progetto è stato aggiornato senza rieseguire l'installer. Esegui di nuovo
  `bash install/install.sh`.
- **«Componente locale non raggiungibile»** con un browser Flatpak: controlla il socket con
  `systemctl --user status nagare-host.socket` e, se non è attivo, riesegui l'installer.
- **«Instagram richiede l'accesso: accedi a Instagram nel browser e scegli «Consenti accesso» in
  Nagare.»**: accedi a instagram.com nel browser, poi nel popup scegli **Consenti accesso** e
  conferma i due permessi.
- **YouTube chiede l'accesso** (video con limite d'età o verifica anti-bot): Nagare non usa mai i
  cookie per YouTube, quindi i video con limite d'età non si scaricano. Dopo una verifica anti-bot
  riprova più tardi.
- **Errori o formati mancanti su YouTube**: aggiorna yt-dlp (vedi [Aggiornare](#aggiornare)) e
  verifica che il popup non segnali l'assenza di un runtime JavaScript.
- **Log**:
  - Browser Flatpak: `journalctl --user -u 'nagare-host@*'`.
  - Browser nativo: avvialo da un terminale (ad esempio `opera`, `google-chrome` o `firefox`) e
    leggi l'output. Un browser Flatpak si avvia con `flatpak run <app>`: lì compaiono anche i
    messaggi di `relay.py`.

## Sviluppo

```
extension/   estensione: ES modules, nessuna build e nessuna dipendenza
host/        componente locale: Python 3.11+, solo libreria standard, con i test
install/     installer, disinstallazione, matrice dei browser, relay Flatpak e unità systemd
packaging/   differenze del manifest per Firefox
tools/       extension-id.py, build-dist.py e script di supporto
docs/        architettura, protocollo e design: il contratto tra i moduli
```

- Test, dalla radice del repository:
  - componente locale: `python3 -m unittest discover -s host/tests -t host`;
  - estensione: `deno test --no-check --allow-read tests/extension/` (i test usano `node:test`,
    quindi va bene anche `node --test tests/extension/`);
  - installer, in case finte e senza toccare la tua: `bash tests/install/test-installer.sh`
    (serve `flatpak` per leggere i permessi finti).

  A ogni push su `main` e a ogni pull request GitHub li esegue tutti
  ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)), insieme a shellcheck sugli script e al
  test d'integrazione di PoundSad, che fa girare il vero server d'importazione di PoundSad contro
  questo codice. `host/tests/test_poundsad_client.py` controlla che `poundsad_client.py` sia
  identico a una versione pubblicata di PoundSad.
- Dopo una modifica a `extension/` o a `host/` riesegui `bash install/install.sh`, che ne installa
  una copia, poi ricarica l'estensione dalla pagina delle estensioni. Per provare l'estensione senza
  reinstallare puoi anche caricare direttamente `extension/` del progetto (con un browser Flatpak
  serve il permesso di lettura su quella cartella).
- Per provare l'installer senza toccare la tua home: imposta `HOME` e le variabili `XDG_*` su una
  cartella temporanea e aggiungi `NAGARE_SKIP_SYSTEM=1`, che mostra i comandi `systemctl` e
  `flatpak` senza eseguirli.
- La chiave privata in `keys/` (esclusa da git) serve solo a impacchettare un `.crx`. L'ID dei
  browser Chromium dipende dalla chiave pubblica in `manifest.json`.
- Convenzioni di codice e commit: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#convenzioni-di-codice).

Documentazione:

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): componenti, trasporto, browser, sicurezza, moduli.
- [docs/PROTOCOL.md](docs/PROTOCOL.md): messaggi, errori e limiti.
- [docs/DESIGN.md](docs/DESIGN.md): linguaggio visivo.
- [docs/RETROSPETTIVA.md](docs/RETROSPETTIVA.md): come è stato costruito, i bug trovati e le
  protezioni contro le regressioni.

## Diritto d'autore e termini d'uso

Usa Nagare solo per contenuti che hai il diritto di scaricare: i tuoi, quelli con una licenza che lo
permette o quelli che la legge del tuo paese ti consente di copiare. Rispetta il diritto d'autore e
i termini di servizio di YouTube e Instagram. Nagare non aggira protezioni DRM.

## Licenza

Distribuito con licenza [MIT](LICENSE).
