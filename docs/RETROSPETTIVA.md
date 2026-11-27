# Nagare: come l'ho costruito

> Prima il contratto, poi gli agenti. Ogni modulo provato da chi l'ha scritto, riletto da chi non
> l'aveva scritto, e alla fine messo davanti alla prova più dura: tu, con un browser vero.

## 1. L'approccio

### Guardare la macchina prima di progettare

Prima di scrivere codice ho fatto l'inventario del sistema: Bazzite su KDE Wayland, tutti i browser
in Flatpak, ffmpeg presente, yt-dlp e deno assenti, Python 3.15. Quel giro di comandi ha cambiato il
progetto. Se Opera gira in Flatpak, un host nativo "classico" non può funzionare, perché nella sandbox
yt-dlp e ffmpeg non ci sono. Da lì è nata la soluzione più particolare del progetto: un relay di
poche righe dentro la sandbox, un socket UNIX e un'unità systemd fuori. La sandbox resta intatta.
L'alternativa più comoda, `flatpak-spawn --host`, l'avrebbe aperta.

### Il lavoro pesante fuori dal browser

Oggi YouTube impone sfide JavaScript, che yt-dlp risolve con deno. Farlo dentro un'estensione
Manifest V3 significherebbe eseguire codice remoto, cioè proprio quello che uno standard di sicurezza
moderno vieta. Per questo l'estensione è sottile e fa solo da interfaccia. Il lavoro lo fa un host
Python locale, con yt-dlp e ffmpeg come motori. È lo stesso schema dei downloader seri.

### Il contratto prima del codice

Prima di lanciare gli agenti ho scritto quattro file:

| File | Contenuto |
|---|---|
| `ARCHITECTURE.md` | componenti, trasporto, sicurezza, proprietario di ogni file, firme esatte delle funzioni interne all'host |
| `PROTOCOL.md` | ogni messaggio, campo, codice d'errore, limite |
| `DESIGN.md` | palette, tipografia, spazio, componenti |
| `protocol.js` | lo stesso contratto in forma di codice |

Sei agenti in parallelo senza contratto scrivono sei programmi che non si parlano. Con il contratto,
host-core e host-media hanno scritto le due metà dello stesso host senza vedersi, e hanno combaciato.
Il contratto non è rimasto fermo: ogni volta che un agente trovava un buco, il documento si
aggiornava *prima* del codice, in un commit a sé.

### Un proprietario per file, un solo committer

Ogni file aveva un unico proprietario e nessun agente usava git: committavo io, un modulo alla volta.
Così niente conflitti, niente lock sull'indice e una storia leggibile: un commit è un modulo o una
correzione. Era anche la tua regola («ogni modifica ai moduli va committata»), e ha pagato.

### Agenti che si parlano

- **Roster:** ogni agente sapeva chi possedeva cosa e poteva scrivere direttamente al vicino
  (host-core con host-media, ext-core con ui, installer con host-core e packager).
- **Chiarimenti diretti, contratto centralizzato:** i dubbi passavano tra agenti; le modifiche al
  contratto passavano da me, che aggiornavo i documenti.
- **Esempi reali:**
  - ext-core ha chiesto che ogni job fosse annunciato alla creazione, e host-core l'ha aggiunto;
  - host-media ha segnalato che l'aggiornamento di yt-dlp superava il timeout, e il protocollo ha
    avuto un timeout dedicato;
  - l'installer ha notato messaggi che citavano ancora "Opera" quando i browser erano diventati
    cinque.

### Usare quello che c'è

Quando scaricare yt-dlp e deno nella sessione è stato bloccato, ho trovato uno yt-dlp recentissimo
dentro il Flatpak di Haruna. È diventato il riferimento reale: l'help completo per verificare ogni
opzione, JSON veri per i test, l'errore vero di Instagram senza login. Brave Flatpak, già installato,
ha fatto da controfigura di Opera Flatpak in tutti i test end-to-end.

## 2. Come ho scovato i bug

### A strati, dal più economico al più costoso

| Strato | Strumento | Cosa trova |
|---|---|---|
| Test unitari | `unittest`, 207 test dell'host | logica pura, casi limite |
| Harness nel motore vero | Brave headless con un finto `chrome.*` | errori JS, CSP, messaggistica |
| Screenshot | Brave headless, tema chiaro e scuro | contrasto, impaginazione |
| End-to-end reale | Brave → relay → socket → host → yt-dlp/ffmpeg | integrazione tra moduli |
| Revisioni indipendenti | due agenti che non avevano scritto il codice | incoerenze, sicurezza |
| Una persona vera | tu, con Opera Flatpak su KDE | quello che gli altri strati non vedono |

### Sei metodi

1. **Confrontare con la realtà, non con la memoria.**
   - Ogni opzione di yt-dlp è stata verificata sull'help della versione reale.
   - Gli errori sono presi da output veri; dove serviva, il comportamento di yt-dlp è stato letto nel
     suo sorgente.
   - Esempio: la regola per i video rimossi cercava «video unavailable», ma yt-dlp scrive «This
     video is unavailable». È emerso solo provando un ID inesistente nel test end-to-end.
2. **Riprodurre prima di correggere.**
   - La vulnerabilità dei link simbolici è stata dimostrata con due casi: un file sovrascritto con
     un MP4 e un video privato copiato nella cartella condivisa.
   - Il «WAV da 9 KB che diventa 23 MB» è stato misurato.
   - Il rifiuto delle dirette è stato provato su una diretta vera.
3. **Occhi freschi.** I revisori ricevevano il codice, non le mie conclusioni. Così hanno visto
   quello che chi aveva scritto non vedeva:
   - «Mostra nella cartella» smetteva di funzionare dopo un minuto, perché il service worker chiude
     l'host inattivo e quello nuovo non conosce più il file;
   - riscaricare un video a un'altra risoluzione restituiva quello vecchio;
   - il limite di 4320 pixel bloccava i video 8K verticali;
   - un'analisi vecchia poteva comparire sotto un indirizzo nuovo.
4. **Pensare come un attaccante.**
   - Un file `ffconcat` manipolato faceva leggere a ffmpeg un file vicino: da qui la whitelist dei
     formati in ingresso.
   - Una cartella di download scrivibile da altre app: da qui la cartella privata per ogni lavoro e
     `publish.py`.
   - I cookie di Instagram stanno in un file `0600` che viene cancellato su ogni percorso, anche in
     caso di errore e di annullamento.
5. **I log come prova.** Il caso del «convertitore che apre solo la cartella»:
   - `journalctl` mostrava una nuova connessione all'host e, mezzo secondo dopo, l'avvio di Dolphin;
   - le preferenze di Opera non contenevano nessun file mai scelto con il selettore;
   - i fatti dicevano «è stato premuto Apri», la descrizione diceva «Scegli dal computer».

   Il tuo screenshot ha chiuso il caso: eri nel popup, non nel convertitore.
6. **Mutazioni.** Gli agenti rompevano apposta il codice per vedere se i test se ne accorgevano: per
   esempio toglievano il controllo di versione, facevano fallire `getHostStatus` o rimettevano
   yt-dlp nella cartella condivisa. Un test che non fallisce quando il codice è rotto non protegge
   niente.

### Cosa è emerso, e da dove

| Problema | Trovato da | Correzione |
|---|---|---|
| yt-dlp scriveva nella cartella condivisa: link simbolici per sovrascrivere o copiare file | revisione di sicurezza, riprodotto | yt-dlp lavora nella cartella privata, `publish.py` pubblica senza seguire link |
| Output di conversione senza limite | revisione di sicurezza, misurato | `ffmpeg -fs` uguale allo spazio libero, superato = `NO_SPACE` |
| bun e quickjs eseguono JavaScript senza sandbox | revisione di sicurezza, letto nel sorgente di yt-dlp | solo deno e node |
| I checksum dell'installer provano l'integrità, non l'origine | revisione di sicurezza | modello di fiducia dichiarato nel README |
| «Mostra nella cartella» si rompeva dopo il riavvio dell'host | revisione di coerenza | `folder.open` per nome del file |
| Riscaricare a un'altra risoluzione dava il file vecchio | revisione di coerenza | risoluzione nel nome del file |
| Un'analisi vecchia restava sotto un indirizzo nuovo | revisione di coerenza | l'analisi si azzera a ogni modifica dell'indirizzo |
| Video verticali 8K rifiutati | revisione di coerenza, riprodotto | altezza fino a 7680 |
| File vuoti mandati al convertitore | revisione di coerenza, riprodotto | rifiutati subito con un messaggio |
| Quattro testi diversi per lo stesso errore, «host nativo» qua e là | revisione di coerenza | un'unica fonte, `STR.errors` |
| `XDG_DATA_HOME` personalizzato rompeva l'unità systemd | installer | percorso scritto in fase d'installazione |
| `sha256sum` sbagliava sui nomi con la barra rovesciata | installer, test con percorsi ostili | il file passa da stdin |
| Un secondo `convert.commit` cancellava il file in conversione | host-media | rifiutato, con un test di regressione |
| Le dirette si scaricavano all'infinito | host-media | rifiutate, provato su una diretta vera |
| File temporanei orfani dopo un crash | host-media | pulizia all'avvio di ciò che ha più di 24 ore |
| La versione di yt-dlp restava vecchia dopo l'aggiornamento | host-core | il service worker usa quella restituita |
| «This video is unavailable» non riconosciuto | end-to-end reale | regola corretta, con test |
| Barra di scorrimento orizzontale nel popup | end-to-end reale, misurata | `max-width: 100%` |
| `ffmpeg --version` esce con codice 8 | end-to-end reale, dai log | `-version` per ffmpeg, stub più severi |
| Il selettore file KDE non mostrava nessun file | **tu**, con Opera Flatpak | niente filtro MIME (bug KDE 450612) |
| Il pulsante del convertitore sembrava un titolo | **tu**, con uno screenshot | pulsante vero; «Apri» diventa «Apri cartella» |

Una ventina di problemi sono emersi prima che li incontrassi tu. Gli ultimi due potevi trovarli solo
tu.

## 3. Contro le regressioni

1. **Ogni bug corretto ha il suo test, scritto per fallire sul comportamento vecchio.** Esempi:
   - il test dei link simbolici diventa rosso se yt-dlp torna nella cartella condivisa;
   - il test del limite `-fs` fallisce se manca l'opzione o il controllo sulla dimensione;
   - la riga d'errore vera di yt-dlp è nei test.
2. **Stub severi quanto i programmi veri.** Il bug di `ffmpeg --version` era sfuggito perché i
   finti programmi dei test accettavano qualsiasi argomento. Ora accettano solo l'opzione che accetta
   il programma reale.
3. **Una sola fonte per ogni cosa.**

   | Cosa | Dove sta |
   |---|---|
   | vocabolario del protocollo | `protocol.js` |
   | testi d'errore | `STR.errors` |
   | browser supportati | `install/common.sh` |
   | differenze di Firefox | un overlay JSON applicato in fase di build |

   Quando una cosa esiste in un solo posto, non può divergere da sé stessa.
4. **Una stretta di mano di versione.** L'host dichiara la versione del protocollo. Se estensione e
   host non sono allineati, il popup dice «Componente locale da aggiornare» invece di fallire in modi
   strani.
5. **Ricollaudo dopo i cambi grossi.** Dopo le correzioni di sicurezza, che hanno cambiato tutto il
   percorso dei download, il test end-to-end reale è stato rifatto sul codice finale: 14 su 14.
6. **Aggiornamenti verificabili.** Il nuovo installer multi-browser, eseguito sopra la vecchia
   configurazione di Opera, produce file identici byte per byte. Anche i pacchetti sono
   riproducibili: la stessa versione dà gli stessi byte.
7. **Commit piccoli e separati.** Ogni correzione ha il suo commit, e il contratto viene aggiornato
   prima del codice. Se un giorno qualcosa si rompe, `git log` e `git bisect` trovano il punto
   esatto.

## 4. Cosa non ha funzionato, e cosa mi porto via

- **Il pulsante «Convertitore».** Troppo *ma*: lo spazio vuoto va bene per l'estetica, non per le
  azioni. I test controllavano l'aspetto, non l'intenzione, e nessuno screenshot dice «qui la gente
  cliccherà Apri». La lezione: per ogni vista chiedersi «cosa clicca per primo chi non l'ha mai
  vista?», e mettere davanti a una persona l'interfaccia il prima possibile.
- **Il selettore file di KDE.** I test headless consegnano i file con `DOM.setFileInputFiles` e
  saltano la finestra nativa: è un punto cieco strutturale. Le finestre di sistema si provano solo
  sul desktop vero.
- **Stub troppo gentili.** Un finto programma che accetta tutto dimostra solo che il finto programma
  accetta tutto.
- **Gli harness nella cartella temporanea.** La notte li ha cancellati e gli agenti li hanno
  ricostruiti due volte. I test che valgono vanno nel repository: quelli dell'interfaccia ci sono,
  quelli del service worker non ancora.
- **Chrome, Edge e Firefox non li ho visti girare.** Il codice è lo stesso, la prova no. Firefox ha
  una lista di dieci controlli che aspetta un Firefox vero.

## 5. I numeri

| Voce | Valore |
|---|---|
| Agenti | 10: sei costruttori (host-core, host-media, ext-core, ui, installer, icons), due revisori (sicurezza, coerenza), un packager, uno per la ricerca sul grigio Campovolo |
| Commit | 35 |
| Test dell'host | 207, più 6 opzionali con yt-dlp vero |
| Controlli del service worker e del client | 56 |
| Controlli dell'interfaccia | 48, più 17 test unitari |
| Scenari end-to-end reali | 14 su 14 |
| Pacchetti | 5 browser, circa 82 KB ciascuno |

Il voto me lo hai già dato tu. La cosa di cui vado più fiero non è un modulo: è che tre agenti diversi
hanno trovato, ognuno dal proprio angolo, problemi che l'autore del codice non poteva vedere, e che
tutti sono stati chiusi con un test che li tiene chiusi.
