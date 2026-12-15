![Illustrazione dell’officina di PepisOs, con targa in ottone, joystick e manometro](docs/images/officina.jpg)

# PepisOs · Console di bordo

PepisOs trasforma un PC Intel o AMD in una console da salotto che puoi portare con te su USB. Dalla stessa schermata scegli un gioco, apri la tua IPTV o navighi con Chromium. Dal divano, il telefono diventa il telecomando. Quadranti, lancette e finiture in rame accompagnano il sistema dal boot alla console.

**[Scarica PepisOs 3.5 per USB · immagine ZIP](https://github.com/spacecdr/PepisOs/releases/download/v3.5/PepisOs-3.5-x86_64-UEFI.img.zip)** · [Note e checksum](https://github.com/spacecdr/PepisOs/releases/tag/v3.5) · [Visita la pagina del progetto](https://spacecdr.github.io/PepisOs/) · [English guide](README.en.md)

![Console di PepisOs 3.4 con i cinque pulsanti in alto a destra, CPU e RAM sotto Rete e profilo energetico nel riquadro hardware](docs/images/console-3.4.png)

## Sullo schermo

| | Cosa puoi fare |
| --- | --- |
| **Retrogaming** | Sfoglia giochi, recenti e preferiti in EmulationStation e gioca con RetroArch. Usa tastiera o joypad compatibili USB e Bluetooth. Nei giochi arcade premi **2** per la monetina, **1** per Start ed **Esc** per uscire. Carica le tue ROM dal pannello web. |
| **IPTV** | Importa una playlist M3U da file o indirizzo web e scegli i bouquet da mostrare. Sul televisore hai canali e preferiti, riproduzione a schermo intero e menu in sovrimpressione. **Invio** o **Esc** richiama la lista durante la visione. **F4** torna alla console. |
| **Browser** | Chromium si apre con i suoi controlli nativi. Il profilo conserva accessi e cookie. Chiudi l’ultima finestra per tornare alla schermata principale. |
| **Audio, video e voce** | Collega le cuffie Bluetooth o uno schermo HDMI. Puoi ricevere contenuti via AirPlay o DLNA. I comandi vocali vengono riconosciuti in locale da Vosk, in italiano o in inglese. Il misuratore del microfono funziona anche a riconoscimento spento. |
| **Strumenti di bordo** | Regola volume e luminosità, controlla batteria e autonomia stimata. Sotto Rete trovi carico CPU, traffico in entrata e uscita e livello del microfono. Ethernet ha priorità sul Wi-Fi. Le letture disponibili dipendono dall’hardware. |

## Novità di PepisOs 3.5

- **Aggiornamenti dalla console.** All’avvio e dopo la sospensione PepisOs cerca una nuova versione quando Internet è disponibile. Il pulsante accanto al microfono permette di installarla. Un riquadro centrale mostra la fase in corso fino al ritorno della console.
- **Recupero dal Telegrafo.** In Sistema → Aggiornamenti puoi ripristinare un aggiornamento interrotto e ripetere la ricerca.
- **Accesso SSH.** In Sistema → Accesso puoi attivare il terminale remoto e cambiare la password di sistema. Dal browser aperto sulla console puoi impostarla direttamente. Da un altro dispositivo occorre la password attuale. Puoi cambiarla anche con SSH spento e viene conservata negli aggiornamenti.
- **Deriva e Desktop remoto.** Il salvaschermo entra ed esce in dissolvenza. Desktop remoto attende che la sessione grafica sia pronta anche al primo avvio dopo un aggiornamento.

Hai già PepisOs? Apri **Telegrafo → Sistema → Aggiornamenti**, cerca la 3.5 e scegli **Installa**. Puoi passare direttamente alla nuova versione conservando i tuoi dati. Per i sistemi senza la sezione Aggiornamenti, vedi la FAQ in fondo.

In **Telegrafo → Voce** puoi attivare «Pepis sospendi» per mettere il computer in sospensione. **Spegni / Arresta**, **Esci / Stop**, **Retrogaming / Giochiamo** e **IPTV / TV** hanno ciascuno un solo interruttore. Pronuncia «Pepis» seguito da una delle due alternative. Per TV e per la parte finale di IPTV puoi dire sia «tivù» sia «tivì».

«Pepis alza luminosità» e «Pepis abbassa luminosità» regolano lo schermo di 10 punti percentuali per volta sui dispositivi compatibili. Puoi anche dire «la luminosità». Dalla console, «Pepis AirPlay» o «Pepis trasmetti schermo» apre Ricezione. Da Ricezione, «Pepis esci» o «Pepis stop» interrompe la ricezione e torna alla console.

## Altre funzioni della console

- **ArtCraft nel Telegrafo.** Sfoglia il catalogo firmato delle app web, scegli una o più app e aprile dalla pagina iniziale di Chrome. Ogni scheda mostra la dimensione del download, lo spazio della versione installata e gli aggiornamenti disponibili. La barra distingue download ed estrazione. Puoi aggiornare a mano o attivare gli aggiornamenti automatici con notifica sulla console.
- **Installatore e OTA.** Nelle copie da terminale o interfaccia puoi includere o escludere le app ArtCraft presenti sul disco anche se il servizio è disabilitato. Quando aggiorni, PepisOs ripristina i componenti mancanti e conserva i tuoi dati e le tue preferenze.
- **Console e prestazioni.** La home aggiorna separatamente cursore, microfono e strumenti e fa scorrere le notizie sulla GPU. Wi-Fi, volume e inventario hardware reagiscono ai cambiamenti delle periferiche. Le notifiche steampunk compaiono in dissolvenza, con sette posizioni, tre dimensioni e anteprima nel Telegrafo.
- **Voce e Chrome.** Il sistema seleziona l’ingresso microfonico dal segnale reale. «Pepis Chrome» apre il browser, «Pepis giochiamo» avvia il retrogaming e «Pepis esci» chiude Chrome salvando la sessione. «Pepis esci» e «Pepis stop» riportano alla home anche da Deriva.
- **Deriva, avvio e stato della centrale.** Il salvaschermo offre dettaglio automatico o quattro livelli manuali con un consiglio basato sulle prestazioni. L’orologio riappare entro un secondo dalla dissolvenza. Plymouth accompagna il passaggio alla console. Il Telegrafo riporta modello, CPU, RAM, grafica, audio, dischi e disco di avvio, interfaccia attiva e indirizzi del pannello.

## Notizie e inattività

Il Telegrafo applica le preferenze appena le cambi. In **Sistema** trovi schede separate per configurare il salvaschermo, le notizie, l’inattività e l’accesso al pannello. Puoi attivare una password web, inizialmente disabilitata.

- **Notizie sulla console e in Deriva.** Aggiungi feed RSS o Atom, con ANSA già configurata. Le notizie di più fonti scorrono insieme in ordine di pubblicazione. Scegli dove mostrarle e regola separatamente le due velocità. Nella home il notiziario appare dopo dieci secondi e lascia spazio ai comandi al primo input. In Deriva scorre lungo il bordo inferiore.
- **Orologio e angoli attivi.** Scegli una delle cinque dimensioni dell’orologio o nascondilo. Dalla home puoi avviare Deriva lasciando il puntatore in un angolo inferiore per un secondo.
- **Inattività.** Dopo 30 minuti il sistema ti chiede come proseguire. Puoi cambiare il tempo, impostare sospensione o spegnimento automatici, oppure disattivare la funzione. Il tempo deve superare quello di Deriva quando è abilitato. Un canale IPTV, anche durante la riconnessione, e una sessione di Ricezione, anche di solo audio, tengono fermi entrambi i timer. Quando torni alla home riparte l’intero intervallo.

## Voce, IPTV e registro eventi

Pronuncia **Pepis** all’inizio di ogni comando, anche per i canali associati. Per esempio, «Pepis Chrome», «Pepis giochiamo», «Pepis esci» o «Pepis canale avanti». Nel Telegrafo, sotto **IPTV → Parole dei canali**, salva solo la frase, ad esempio «cinema». Per sintonizzarti pronuncia «Pepis cinema».

Se un canale si interrompe o il video smette di avanzare, il player riapre il flusso. Effettua tre tentativi rapidi, poi attende 30 secondi e ricomincia. Cambiare canale annulla i tentativi del precedente.

Nel Telegrafo, **Log** mostra gli eventi recenti di sistema e delle applicazioni. Per ogni riconoscimento vocale puoi leggere frase, esito, comando, contesto e confidenza. Filtra per origine, avvio o esito, oppure cerca una parola. Il registro mostra inizialmente 10 eventi per pagina. Puoi scegliere 10, 25, 50 o 100 eventi e il browser ricorda la preferenza. La ricerca comprende anche le pagine precedenti. Nella testata compatta, passa il mouse sul telecomando per ingrandirlo, oppure raggiungilo con Tab. Un clic o un tocco apre il telecomando IPTV.

Sui portatili dotati di sensore, chiudere il coperchio sospende il sistema. Il risveglio alla riapertura dipende dal firmware.

## Salvaschermo Deriva

Dopo cinque minuti di inattività sulla console, scie di ottone, rame e verde petrolio accompagnano un orologio che appare e scompare in dissolvenza. In **Telegrafo → Sistema → Salvaschermo Deriva** puoi disattivarlo o scegliere l’intervallo. Giochi, IPTV e browser mantengono lo schermo durante l’uso. L’animazione riprende il linguaggio visivo di [LinuxDrift](https://github.com/spacecdr/LinuxDrift).

## Dal telefono

**Il Telegrafo** è il pannello web per reti, Bluetooth, ROM, playlist, lingua e aggiornamenti. Il **telecomando** ha frecce, cambio canale, preferiti, volume e uscita da IPTV. Entrambi funzionano dal browser sulla stessa rete.

| Il Telegrafo su computer | Il telecomando su telefono |
| --- | --- |
| [![Scheda Stato del Telegrafo 3.4 con specifiche del computer, disco di avvio e connessione](docs/images/telegrafo-3.4.png)](docs/images/telegrafo-3.4.png) | [<img src="docs/images/telecomando-3.4.png" width="215" alt="Telecomando mobile con frecce, tasti canale, volume e uscita">](docs/images/telecomando-3.4.png) |

*Schermate di PepisOs 3.4 con dati dimostrativi.*

Nella scheda **Desktop remoto** del Telegrafo puoi gestire le connessioni VNC e RDP. [Apri la schermata](docs/images/desktop-3.4.png)

## Primo avvio

1. **Prepara una chiavetta o un SSD USB.** Dalla release scarica l’immagine per **x86-64 UEFI**. L’immagine occupa **6 GiB** dopo l’estrazione. Serve una chiavetta da almeno **8 GB**. [Download e checksum](https://github.com/spacecdr/PepisOs/releases/tag/v3.5)
2. **Scrivi l’immagine.** Puoi usare [balenaEtcher](https://etcher.io/) su Windows, macOS o Linux. Premi **Flash from file** e apri `PepisOs-3.5-x86_64-UEFI.img.zip` direttamente. Con **Select target** scegli la chiavetta e controllane nome e capacità. **Flash!** cancella il contenuto dell’unità scelta e scrive PepisOs. Attendi la fine della verifica prima di rimuoverla.
3. **Avvia dalla USB.** Scegli l’unità nel menu UEFI del PC, con Secure Boot disattivato. L’immagine parte con librerie vuote e un profilo browser nuovo. Per impostare la password locale di `dietpi` premi **Ctrl+Alt+F2**. **Ctrl+Alt+F1** riapre la console grafica.
4. **Collega la rete.** Puoi inserire il cavo Ethernet o scegliere una rete dalla console. Se manca una rete Wi-Fi conosciuta e la scheda supporta la modalità access point, collegati dal telefono a **PepisOs-Setup** e apri **`http://10.42.0.1/`**. Una rete Wi-Fi viene salvata dopo la connessione riuscita.

<a href="docs/images/balena-etcher-pepisos.png"><img src="docs/images/balena-etcher-pepisos.png" width="400" alt="balenaEtcher con lo ZIP di PepisOs selezionato, prima della scelta della chiavetta"></a>

Sulla stessa LAN apri **`http://pepisos.local/telegrafo`** per il pannello o **`http://telecomando.local/telecomando`** per il telecomando. Se il dispositivo non risolve i nomi locali, usa l’IP mostrato nella console. Il pannello è accessibile senza login a chi può raggiungerlo sulla rete.

## Lingua, aggiornamenti e installazione

Il primo browser suggerisce la lingua del sistema. Puoi cambiarla per l’intero dispositivo da **Telegrafo → Sistema → Lingua**.

PepisOs controlla le release firmate quando si collega alla rete. L’installazione è manuale per impostazione iniziale. Se abiliti gli aggiornamenti automatici, PepisOs attende che la console sia libera e mostra un **conto alla rovescia di 60 secondi**. Puoi installare subito o rimandare di 24 ore. Gli aggiornamenti applicativi conservano librerie e impostazioni.

L’installatore grafico e il comando `pepisos-installa` permettono di copiare il sistema con il bootloader su un disco intero o su una singola partizione. **Riduci e affianca** mostra i GiB assegnabili a una nuova partizione e il riepilogo prima della conferma. Fai un backup prima di ridimensionare una partizione. Puoi scegliere separatamente ROM, IPTV, profilo browser e reti Wi-Fi. Per un’installazione PepisOs già presente è disponibile l’aggiornamento.

## FAQ

### Come aggiorno una vecchia installazione?

Se hai la voce **Sistema → Aggiornamenti**, cerca la 3.5 nel Telegrafo. Il client verifica la firma con la chiave già presente sul computer. Per le installazioni antecedenti al servizio OTA, avvia la chiavetta 3.5, apri **Installatore → Aggiorna** e seleziona l’installazione esistente. Controlla il disco nel riepilogo prima di confermare. La modalità Aggiorna conserva ROM, playlist, reti e profili.

### Il pannello non trova la versione o il download si interrompe. Come riprovo?

Se il dispositivo ha già il client OTA, premi **Ctrl+Maiusc+T** dalla console ed esegui il comando seguente. Prepara lo stesso aggiornamento firmato e concede più tempo al download sulle connessioni lente.

```sh
curl -fsSL https://raw.githubusercontent.com/spacecdr/PepisOs/main/tools/aggiorna.py | sudo python3 -I -
```

Dopo il messaggio di verifica chiudi il terminale e lascia aperta la schermata principale. Segui l’installazione nel Telegrafo. Se il client o la sua chiave mancano, usa **Aggiorna** dalla chiavetta.

### Come verifico lo ZIP scaricato?

Scarica `SHA256SUMS` dalla stessa release e mettilo nella cartella dello ZIP. Su Linux apri un terminale in quella cartella ed esegui `sha256sum -c SHA256SUMS`. Su macOS usa `shasum -a 256 -c SHA256SUMS`. Il risultato atteso è il nome dello ZIP seguito da `OK`.

### Perché una partizione non compare in «Riduci e affianca»?

L’opzione richiede un disco GPT diverso da quello di avvio, completamente smontato, con EFI FAT e una partizione dati ext4, NTFS, FAT16 o FAT32 idonea. Per NTFS spegni Windows completamente e lascia completare il controllo del volume al successivo avvio. Volumi cifrati, ibernati o con errori sono esclusi.

### Come si prepara il contenuto di sistema per una release?

Per preparare una release, genera `system-release` dalla radice Linux pulita usata per lo ZIP con `python3 tools/system_payload.py RADICE_PULITA DIRECTORY_NUOVA`. Il tag numerico contiene le applicazioni e un piccolo inventario iniziale. Il tag firmato `system-v3.5` contiene quello completo, presente anche nello ZIP. Il primo inventario fissa l’impronta del secondo. Il pannello, i servizi, i core, i modelli vocali, i temi e le dipendenze hanno così la stessa sorgente. I pacchetti Debian mancanti richiedono l’accesso ai repository. L’installatore su disco rimovibile prepara i file sul disco di destinazione e completa i pacchetti al suo primo avvio. ROM, salvataggi, catalogo IPTV, reti, profili e preferenze personali restano sul dispositivo aggiornato.

### Quali componenti usa il sistema?

DietPi e Debian forniscono la base. GRUB e Plymouth gestiscono l’avvio, Sway e SDL la grafica, PulseAudio le uscite audio. [Codice delle applicazioni](app/) · [Configurazione del sistema](bootstrap/) · [Componenti e licenze](THIRD-PARTY.md)
