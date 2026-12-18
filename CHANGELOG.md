# PepisOs · Storia delle versioni

[Scarica PepisOs 3.6](https://github.com/spacecdr/PepisOs/releases/tag/v3.6) · [Come aggiornare](README.md#come-aggiorno-una-vecchia-installazione) · [Guida alla console](README.md)

Le versioni precedenti sono qui per documentare lo sviluppo. Le loro note sono state ricostruite dai README, dalle modifiche al codice e dai resoconti di collaudo. Per passare alla 3.6 puoi saltare tutte le versioni intermedie.

## PepisOs 3.6 · Schermo, IPTV e sospensione

- **Informazioni sul canale.** Il primo Invio mostra per cinque secondi il canale, l’ora, la risoluzione e lo stato di buffer e deinterlacciamento. Un secondo Invio apre la lista. Esc apre direttamente i canali e F4 torna alla console.
- **Controlli e riproduzione.** Le frecce raggiungono anche i pulsanti del menu. I tasti 1, 2 e 3 alzano, abbassano e silenziano il volume. Buffer e deinterlacciamento si attivano separatamente e partono disattivati. Il telecomando web funziona anche sulla home.
- **Monitor e TV.** La risoluzione dello schermo e la scala di rendering sono indipendenti e inizialmente automatiche. La console propone le modalità supportate dal monitor attivo e ripristina quella precedente se manca la conferma entro dieci secondi.
- **Sospensione.** Un avviso compare un minuto prima della sospensione automatica. Negli ultimi dieci secondi si sentono lievi impulsi anche in muto. Dopo ogni impulso torna lo stato audio precedente. Un movimento del mouse o un tasto annulla il conto alla rovescia.
- **Telegrafo e avvio.** Connessioni riunisce rete, audio, Bluetooth e Ricezione. Il pannello mostra carico di CPU, GPU quando disponibile e RAM. Si possono impostare fuso orario e sincronizzazione dell’ora. La console parte anche offline e conserva l’ora del computer se è più recente di quella salvata.
- **Giochi e manutenzione.** In EmulationStation 1 e 2 corrispondono a Start e Select. Il cursore scompare dopo dieci secondi di inattività. Gli aggiornamenti verificano i componenti del sistema, riparano quelli mancanti e rimuovono i file obsoleti riconosciuti, preservando i dati personali.

## PepisOs 3.5 · Aggiornamenti dalla console e accesso remoto

- **Aggiornamenti.** All’avvio e al risveglio, con Internet disponibile, la console cerca una nuova versione. Un pulsante accanto al microfono permette di avviare l’installazione. Una finestra centrale mostra le operazioni in corso e chiede di lasciare acceso il computer.
- **Ripristino.** Dal Telegrafo si può sbloccare un aggiornamento interrotto e ripetere la ricerca. Desktop remoto attende che la sessione grafica sia pronta anche al primo avvio dopo un aggiornamento.
- **Accesso al computer.** Il pannello permette di attivare SSH e cambiare la password di sistema anche a SSH spento. Dal browser della console si può impostare direttamente la nuova password. Da un altro dispositivo serve quella attuale. L’aggiornamento conserva la password scelta.
- **Deriva.** Il passaggio dalla console al salvaschermo e il ritorno alla home avvengono in dissolvenza.

## PepisOs 3.4 · Desktop remoto e installazione guidata

- **VNC e RDP.** Connessione veloce a schermo intero tramite nome o indirizzo IP, rilevamento dei computer che si annunciano in rete, profili salvati con anteprima e gestione anche dal Telegrafo. Il menu della sessione permette di catturare lo schermo, regolare la visualizzazione e disconnettersi. Entrambi i protocolli supportano un proxy opzionale.
- **Installatore.** La mappa dei dischi mostra partizioni, spazio e destinazioni compatibili. Il riepilogo anticipa la disposizione finale prima della conferma. Si possono includere i profili remoti e le credenziali salvate. Nelle installazioni affiancate viene rilevato il gestore di avvio esistente per evitare di sostituirlo involontariamente.
- **Strumenti di bordo.** Accanto alla CPU compaiono RAM occupata e totale. La scheda hardware mostra core, thread e profilo energetico anche sui portatili.
- **Voce.** «Pepis chiudi» affianca «Pepis esci» e «Pepis stop». Arrivano i comandi per sospendere il computer, regolare la luminosità a passi del 10% e aprire Ricezione. Il riconoscimento accetta sia «tivù» sia «tivì» e scarta i comandi sotto la soglia di confidenza dell’85%.
- **App web.** Corretto l’avvio di PhotoCraft dalla pagina iniziale di Chromium dopo l’installazione dal catalogo ArtCraft.

## PepisOs 3.2 · ArtCraft, notifiche e prestazioni

- **ArtCraft.** Dal Telegrafo si possono scegliere e installare più app web, poi aprirle dalla home di Chromium. Le schede mostrano dimensioni e aggiornamenti. Una barra segue download ed estrazione. Gli aggiornamenti possono essere manuali o automatici, con avviso sulla console.
- **Copie e aggiornamenti.** L’installatore grafico e quello testuale permettono di copiare le app ArtCraft già installate anche se il catalogo è disattivato. L’aggiornamento adegua i vecchi percorsi e servizi e ripristina i componenti mancanti.
- **Console.** Le notifiche compaiono in dissolvenza, con sette posizioni, tre dimensioni e anteprima nel Telegrafo. Cursore, microfono e strumenti si aggiornano separatamente. La grafica accelera lo scorrimento delle notizie.
- **Voce e browser.** La scelta del microfono tiene conto del segnale rilevato. «Pepis Chrome» apre il browser e «Pepis esci» lo chiude conservando la sessione. «Pepis esci» e «Pepis stop» interrompono anche Deriva.
- **Deriva e stato del computer.** Il dettaglio grafico si adatta alle prestazioni oppure si sceglie fra quattro livelli. Il Telegrafo identifica modello, processore, RAM, grafica, audio, dischi, unità di avvio e connessione attiva.

## PepisOs 3.1 · Notizie, inattività e preferenze

- **Notizie.** I feed RSS e Atom vengono riuniti in ordine di pubblicazione, con ANSA preimpostata. Dopo dieci secondi sulla home le notizie sostituiscono i suggerimenti dei comandi. Durante Deriva scorrono sul bordo inferiore. Le due viste hanno velocità e attivazione indipendenti.
- **Salvaschermo.** Gli angoli inferiori della home permettono di avviare Deriva lasciando fermo il puntatore per un secondo. Si può nascondere l’orologio o scegliere fra cinque dimensioni.
- **Inattività.** Dopo 30 minuti il sistema chiede come proseguire. Si possono impostare un intervallo diverso, sospensione o spegnimento automatici. La riproduzione IPTV, la riconnessione di un canale e la Ricezione anche di solo audio tengono fermi i timer.
- **Telegrafo.** Le impostazioni di Sistema sono suddivise in schede e si applicano subito. L’accesso al pannello può essere protetto con una password facoltativa.

## PepisOs 3.0 · Comandi vocali e continuità della TV

- **Parola di attivazione.** Ogni comando comincia con «Pepis», anche per le frasi personali associate ai canali. Per esempio, «Pepis giochiamo» apre il retrogaming e «Pepis canale avanti» cambia canale.
- **IPTV.** Se il flusso si interrompe o il video si ferma, il lettore tenta tre riconnessioni rapide e poi aspetta 30 secondi prima di ricominciare. Cambiare canale interrompe i tentativi precedenti.
- **Registro eventi.** Il Telegrafo mostra gli eventi di sistema e l’esito dei comandi vocali, con ricerca, filtri e paginazione. La testata occupa meno spazio e il telecomando si ingrandisce al passaggio del mouse.
- **Portatili.** La chiusura del coperchio sospende il computer sui modelli dotati di sensore. Il risveglio alla riapertura dipende dal dispositivo.

## PepisOs 2.7 · Console di bordo e profili energetici

- **Schermata principale.** Nuovi quadranti e pulsanti, titoli e icone proporzionati ai riquadri di Retrogaming, IPTV e Chrome. Il riquadro Rete mostra gli indirizzi del pannello e del telecomando, raggiungibili anche per nome sulla rete locale.
- **Batteria e hardware.** Sui portatili il manometro distingue carica, scarica e alimentazione esterna. Sui computer senza batteria il riquadro presenta processore, memoria e capacità del disco di sistema. In entrambi i casi si apre per consultare le specifiche e scegliere il profilo energetico.
- **Telegrafo.** Le conferme e le richieste di dati usano elementi integrati nel pannello, coerenti con lo stile della console.

## PepisOs 2.6 · Installazione accanto a un altro sistema

- **Riduci e affianca.** L’installatore grafico e quello da terminale permettono di ridurre una partizione compatibile e creare lo spazio per PepisOs. Si sceglie quanto spazio assegnare e si controlla il riepilogo prima di procedere.
- **Dischi supportati.** La funzione riconosce le partizioni dati idonee in formato ext4, NTFS, FAT16 e FAT32. Restano disponibili le opzioni per usare un disco intero, una singola partizione o aggiornare un’installazione esistente.
- **Immagine USB.** Il ridimensionamento integrato sostituisce la copia separata di GParted Live. La distribuzione dell’immagine passa al formato ZIP.

## PepisOs 2.5 · Salvaschermo Deriva

- **Deriva.** Scie color ottone, rame e verde petrolio attraversano lo schermo mentre l’orologio appare e scompare in dissolvenza. L’animazione si ispira a [LinuxDrift](https://github.com/spacecdr/LinuxDrift).
- **Attivazione.** Il salvaschermo parte dopo cinque minuti di inattività sulla home. Il Telegrafo permette di modificare l’intervallo o disattivarlo. Giochi, IPTV e browser mantengono lo schermo durante l’uso.

## PepisOs 2.4 · Console portatile e aggiornamenti firmati

- **Console da USB.** Retrogaming, IPTV e browser condividono la stessa home. Il telefono può configurare il computer e fungere da telecomando. In assenza di reti conosciute è disponibile la configurazione tramite la rete PepisOs-Setup sulle schede compatibili.
- **Lingua, voce e giochi.** La prima apertura del pannello rileva la lingua preferita del browser, modificabile tra italiano e inglese. Il misuratore del microfono funziona anche a riconoscimento vocale spento. I joypad USB e Bluetooth compatibili controllano EmulationStation e RetroArch.
- **Aggiornamenti.** Il sistema verifica la disponibilità di aggiornamenti firmati quando si collega alla rete. L’installazione manuale è predefinita. Con quella automatica si può installare subito o rinviare di 24 ore durante il conto alla rovescia. Giochi, playlist e preferenze restano sul dispositivo.
