![Illustrazione dell’officina di PepisOs, con targa in ottone, joystick e manometro](docs/images/officina.jpg)

# PepisOs · Console di bordo

PepisOs trasforma un PC Intel o AMD in una console da salotto che puoi portare con te su USB. Dalla stessa schermata scegli un gioco, apri la tua IPTV o navighi con Chromium. Dal divano, il telefono diventa il telecomando. Quadranti, lancette e finiture in rame accompagnano il sistema dal boot alla console.

**[Scarica PepisOs 3.2 per USB · immagine ZIP](https://github.com/spacecdr/PepisOs/releases/download/v3.2/PepisOs-3.2-x86_64-UEFI.img.zip)** · [Note e checksum](https://github.com/spacecdr/PepisOs/releases/tag/v3.2) · [Visita la pagina del progetto](https://spacecdr.github.io/PepisOs/) · [English guide](README.en.md)

![Console di bordo di PepisOs con i tre lanciatori, i quadranti e gli strumenti di rete](docs/images/console.png)

## Sullo schermo

| | Cosa puoi fare |
| --- | --- |
| **Retrogaming** | Sfoglia giochi, recenti e preferiti in EmulationStation e gioca con RetroArch. Usa tastiera o joypad compatibili USB e Bluetooth. Nei giochi arcade premi **2** per la monetina, **1** per Start ed **Esc** per uscire. Carica le tue ROM dal pannello web. |
| **IPTV** | Importa una playlist M3U da file o indirizzo web e scegli i bouquet da mostrare. Sul televisore hai canali e preferiti, riproduzione a schermo intero e menu in sovrimpressione. **Invio** o **Esc** richiama la lista durante la visione. **F4** torna alla console. |
| **Browser** | Chromium si apre con i suoi controlli nativi. Il profilo conserva accessi e cookie. Chiudi l’ultima finestra per tornare alla schermata principale. |
| **Audio, video e voce** | Collega le cuffie Bluetooth o uno schermo HDMI. Puoi ricevere contenuti via AirPlay o DLNA. I comandi vocali vengono riconosciuti in locale da Vosk, in italiano o in inglese. Il misuratore del microfono funziona anche a riconoscimento spento. |
| **Strumenti di bordo** | Regola volume e luminosità, controlla batteria e autonomia stimata. Sotto Rete trovi carico CPU, traffico in entrata e uscita e livello del microfono. Ethernet ha priorità sul Wi-Fi. Le letture disponibili dipendono dall’hardware. |

La [ver. **3.2**](https://github.com/spacecdr/PepisOs/releases/tag/v3.2) è disponibile dal Telegrafo come aggiornamento OTA firmato e come immagine USB avviabile.

## Novità di PepisOs 3.2

- **ArtCraft nel Telegrafo.** Sfoglia il catalogo firmato delle app web, scegli una o più app e aprile dalla pagina iniziale di Chrome. Ogni scheda mostra la dimensione del download, lo spazio della versione installata e gli aggiornamenti disponibili. La barra distingue download ed estrazione. Puoi aggiornare a mano o attivare gli aggiornamenti automatici con notifica sulla console.
- **Installatore e OTA.** Nelle copie da terminale o interfaccia puoi includere o escludere le app ArtCraft presenti sul disco anche se il servizio è disabilitato. Gli aggiornamenti ripristinano i componenti di distribuzione mancanti, migrano i vecchi percorsi e servizi CoreBook e conservano i dati personali. L’OTA gestisce rete assente, rinvii e conto alla rovescia con risvegli su evento.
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
| [![Il pannello IPTV mostra i bouquet di esempio con le caselle di selezione](docs/images/telegrafo.png)](docs/images/telegrafo.png) | [<img src="docs/images/telecomando.png" width="215" alt="Telecomando mobile con frecce, tasti canale, volume e uscita">](docs/images/telecomando.png) |

*Schermate della ver. 2.4 avviata in macchina virtuale. I bouquet sono dimostrativi. La copertina è un’illustrazione.*

## Primo avvio

1. **Prepara una chiavetta o un SSD USB.** Dalla release scarica l’immagine per **x86-64 UEFI** e il file **SHA256SUMS**. L’immagine occupa **6 GiB** dopo l’estrazione. Serve una chiavetta da almeno **8 GB**. [Download e checksum](https://github.com/spacecdr/PepisOs/releases/latest)
2. **Scrivi l’immagine.** Su Linux puoi verificare il download con `sha256sum -c SHA256SUMS`. Estrai lo ZIP della 3.2 con il gestore archivi e scrivi la `.img` sull’**intera unità USB** con un programma per immagini disco. **La scrittura cancella il contenuto dell’unità scelta.**
3. **Avvia dalla USB.** Scegli l’unità nel menu UEFI del PC, con Secure Boot disattivato. L’immagine parte con librerie vuote e un profilo browser nuovo. Per impostare la password locale di `dietpi` premi **Ctrl+Alt+F2**. **Ctrl+Alt+F1** riapre la console grafica.
4. **Collega la rete.** Puoi inserire il cavo Ethernet o scegliere una rete dalla console. Se manca una rete Wi-Fi conosciuta e la scheda supporta la modalità access point, collegati dal telefono a **PepisOs-Setup** e apri **`http://10.42.0.1/`**. Una rete Wi-Fi viene salvata dopo la connessione riuscita.

Sulla stessa LAN apri **`http://pepisos.local/telegrafo`** per il pannello o **`http://telecomando.local/telecomando`** per il telecomando. Se il dispositivo non risolve i nomi locali, usa l’IP mostrato nella console. Il pannello è accessibile senza login a chi può raggiungerlo sulla rete.

## Lingua, aggiornamenti e installazione

Il primo browser suggerisce la lingua del sistema. Puoi cambiarla per l’intero dispositivo da **Telegrafo → Sistema → Lingua**.

PepisOs controlla le release firmate quando si collega alla rete. L’installazione è manuale per impostazione iniziale. Se abiliti gli aggiornamenti automatici, PepisOs attende che la console sia libera e mostra un **conto alla rovescia di 60 secondi**. Puoi installare subito o rimandare di 24 ore. Gli aggiornamenti applicativi conservano librerie e impostazioni.

L’installatore grafico e il comando `pepisos-installa` permettono di copiare il sistema con il bootloader su un disco intero o su una singola partizione. **Riduci e affianca** mostra i GiB assegnabili a una nuova partizione e il riepilogo prima della conferma. Richiede un disco GPT diverso da quello di avvio, completamente smontato, con EFI FAT e una partizione dati ext4, NTFS, FAT16 o FAT32 idonea. Per NTFS spegni Windows completamente e lascia completare il controllo del volume al successivo avvio. Volumi cifrati, ibernati o con errori sono esclusi. Fai un backup dei dati prima del ridimensionamento. Puoi scegliere separatamente ROM, IPTV, profilo browser e reti Wi-Fi. Per un’installazione PepisOs già presente è disponibile l’aggiornamento.

## Sotto la scocca

DietPi e Debian forniscono la base. GRUB e Plymouth gestiscono l’avvio, Sway e SDL la grafica, PulseAudio le uscite audio. [Codice delle applicazioni](app/) · [Configurazione del sistema](bootstrap/) · [Componenti e licenze](THIRD-PARTY.md)

### Preparazione del contenuto di sistema

Per preparare una release, genera `system-release` dalla radice Linux pulita usata per lo ZIP con `python3 tools/system_payload.py RADICE_PULITA DIRECTORY_NUOVA`. Includi il risultato nel tag firmato e in `/usr/share/pepisos/system-release/VERSIONE` nell’immagine. Il pannello, i servizi, i core, i modelli vocali, i temi e le dipendenze hanno così la stessa sorgente. I pacchetti Debian mancanti richiedono l’accesso ai repository. L’installatore su disco rimovibile prepara i file sul disco di destinazione e completa i pacchetti al suo primo avvio. ROM, salvataggi, catalogo IPTV, reti, profili e preferenze personali restano sul dispositivo aggiornato.
