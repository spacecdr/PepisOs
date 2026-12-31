# PepisOs 3.6 per Raspberry Pi

Scegli una sola immagine in base alla scheda. I tre ZIP usano la stessa applicazione e seguono le [famiglie hardware di DietPi](https://dietpi.com/docs/hardware/). Ogni archivio contiene una IMG per microSD.

| Scheda | Archivio | Rendering automatico massimo |
| --- | --- | --- |
| Pi 2 Model B v1.1 | [PepisOs-3.6-Pi2-armhf-auto.zip](https://github.com/spacecdr/PepisOs/releases/download/v3.6/PepisOs-3.6-Pi2-armhf-auto.zip) | 1280 × 720 |
| Pi 2 Model B v1.2 e Pi 3 | [PepisOs-3.6-Pi234-arm64-auto.zip](https://github.com/spacecdr/PepisOs/releases/download/v3.6/PepisOs-3.6-Pi234-arm64-auto.zip) | 1280 × 720 |
| Pi 4 Model B | [PepisOs-3.6-Pi234-arm64-auto.zip](https://github.com/spacecdr/PepisOs/releases/download/v3.6/PepisOs-3.6-Pi234-arm64-auto.zip) | 1920 × 1080 |
| Pi 5 | [PepisOs-3.6-Pi5-arm64-auto.zip](https://github.com/spacecdr/PepisOs/releases/download/v3.6/PepisOs-3.6-Pi5-arm64-auto.zip) | 1920 × 1080 |

Queste immagini di prova usano DietPi Trixie. Sul Pi 2 v1.1 è stata provata l'applicazione installata. Resta da verificare il primo avvio da microSD vuota per tutti e tre gli archivi e il funzionamento su schede ARM64 reali.

## Primo avvio

**DietPi espande automaticamente la partizione di sistema al primo avvio per usare lo spazio disponibile sulla microSD.** Lascia la scheda inserita e il Raspberry alimentato fino al riavvio finale.

Le notizie RSS sono disattivate per impostazione predefinita sia sulla console sia nel salvaschermo Deriva. Il feed ANSA è già configurato. Puoi scegliere separatamente dove visualizzarlo in **Telegrafo → Sistema → Notizie RSS**.

1. Scegli lo ZIP dalla tabella. Scrivi la IMG contenuta nello ZIP sulla microSD. Tutti i dati della scheda saranno sostituiti.
2. A Raspberry spento, inserisci la microSD e collega HDMI, tastiera e adattatore Wi-Fi USB compatibile con Linux, oppure il cavo Ethernet. Infine collega l'alimentazione.
3. Con Ethernet collegata, la preparazione è automatica. Se usi solo Wi-Fi, inserisci la rete WPA2 da tastiera o predisponi prima la scheda con il profilo della rete.
4. Lascia connesso il Raspberry durante la configurazione DietPi. Il sistema scarica i pacchetti ARM, installa EmulationStation e compila scrcpy. Sul dispositivo di prova la sola fase APT ha richiesto circa 22 minuti. Attendi il riavvio finale. Con il cavo Ethernet collegato il router potrebbe assegnare un nuovo indirizzo dopo il riavvio.
5. Con la console attiva apri http://pepisos.local/ o usa l'indirizzo IP assegnato dal router. Cambia la password di sistema dal pannello prima di attivare SSH. Il pannello è inizialmente aperto sulla rete locale. Usalo solo su una rete fidata e imposta una password web.

Per la console di emergenza gli utenti iniziali sono `root` e `dietpi`, entrambi con password iniziale `pepisos` salvo personalizzazione. Il messaggio di primo accesso indica solo la password predefinita.

Durante la configurazione automatica il servizio scrive lo stato su schermo ogni 12 secondi. Il conteggio dei pacchetti riguarda solo la fase APT.

## Prove su Raspberry Pi 2

EmulationStation usa il font Pirata One incluso. Senza ROM mostra gli strumenti. Per IPTV il decoder H.264 V4L2 invia i fotogrammi direttamente a Wayland. Nei test a schermo intero due canali H.264, uno 1080 e uno 720, hanno riprodotto circa 25 fotogrammi al secondo. Quando compaiono le informazioni o il menu, il Raspberry deve comporre anche il livello grafico e può perdere fotogrammi. La velocità dipende dal formato. Per i codec senza accelerazione hardware la CPU del Pi 2 può essere insufficiente.

AirPlay è stato provato con una sorgente Apple e il decoder V4L2 attivo. Il ricevitore DLNA ha riprodotto un video di prova. Per Android sono stati controllati ADB, scrcpy e il lettore con un flusso H.264 e AAC simulato. Rimane da provare un telefono reale con abbinamento wireless. Desktop remoto ha ricevuto immagini da server VNC e RDP locali. Chromium ha aperto la pagina iniziale con un profilo temporaneo.

## FAQ

### Cosa faccio se il primo avvio si interrompe?

Se manca la connessione, collega il cavo Ethernet. Il servizio riprova dopo un errore e riprende le fasi completate. Per la diagnostica premi Ctrl+Alt+F2 e consulta `sudo journalctl -fu pepisos-firstboot`. I log persistenti sono in `/var/lib/pepisos/firstboot.log` e `/var/lib/pepisos/arm-install.log`. Dopo aver risolto un problema, se il servizio è fermo puoi usare `sudo systemctl start pepisos-firstboot`. Quando la configurazione è conclusa il file `/var/lib/pepisos/arm-ready` impedisce un altro ciclo.

Se un adattatore scompare da `lsusb` e il kernel registra cali di tensione, controlla alimentatore e cavo. Prova un hub USB alimentato. Evita di interrompere l'alimentazione durante la scrittura.

### Compatibilità e limiti

- Il Pi 2 v1.1 usa ARM a 32 bit. Sono esclusi installatore UEFI, aggiornamenti PC, emulatori N64 e PSP. Chromium sostituisce Google Chrome.
- La risoluzione HDMI e la scala di rendering sono distinte. La modalità automatica riduce il carico della console rispettando le proporzioni dello schermo. Per usare tutti i pixel seleziona il 100% in Scala di rendering. Sono disponibili anche 75% e 50%.
- Il lettore IPTV cerca i dispositivi video disponibili. Sui Pi 2, 3 e 4 usa H.264 V4L2 quando presente. Sui Pi 4 e 5 tenta HEVC tramite DRM se il sistema espone il decoder. Sul [Pi 5 H.264 è decodificato dalla CPU](https://forums.raspberrypi.com/viewtopic.php?t=387547). Il risultato dipende anche dai codec supportati da driver e lettore.
- Il portale di configurazione di PepisOs è disponibile dopo l'installazione. La modalità access point richiede un adattatore con supporto AP. L'audio in ingresso e il Bluetooth richiedono periferiche compatibili.
- Nessuna ROM, lista IPTV o rete Wi-Fi personale nello ZIP. Consulta i [componenti di terze parti](https://github.com/spacecdr/PepisOs/blob/main/THIRD-PARTY.md) per i collegamenti ai progetti originali.

### Come verifico il download?

Scarica [SHA256SUMS-RaspberryPi](https://github.com/spacecdr/PepisOs/releases/download/v3.6/SHA256SUMS-RaspberryPi) e la [firma](https://github.com/spacecdr/PepisOs/releases/download/v3.6/SHA256SUMS-RaspberryPi.sig). Su macOS esegui `shasum -a 256 nome-del-file.zip` e su Linux `sha256sum nome-del-file.zip`. Confronta il risultato con la riga del tuo archivio. Per verificare la firma dalla radice del progetto con OpenSSH usa `ssh-keygen -Y verify -f bootstrap/ota/allowed_signers -I pepisos-release -n pepisos-image -s SHA256SUMS-RaspberryPi.sig < SHA256SUMS-RaspberryPi`.

### Come ricreo le immagini sul Mac?

Utilizza Python 3.11 o successivo, mtools, e2fsprogs e fsck_msdos nel PATH. Avvia `python3 ports/rpi2/build.py CARTELLA_TEMPORANEA FILE.zip` dalla radice del progetto, con una cartella dedicata e un file di destinazione nuovo. Aggiungi `--target pi2` per ARMv7, `--target pi234` per il gruppo ARM64 fino al Pi 4 oppure `--target pi5` per Pi 5. Ogni build richiede una cartella separata. Il builder verifica gli hash degli artefatti scaricati e del manifest. Gli URL DietPi e dei core possono cambiare contenuto. In quel caso serve recuperare la copia corrispondente o validare una nuova revisione.

Per personalizzare esclusivamente la singola scheda, `python3 ports/rpi2/personalize.py CARTELLA_TEMPORANEA NOME_RETE` richiede la password senza mostrarla e crea boot-private. L'immagine privata è la concatenazione di header, boot-private e root, in questo ordine. La chiave derivata consente di accedere alla rete. Elimina i file temporanei dopo la scrittura e la verifica. Non archiviare l'immagine privata.


Senza `--es-binary` la compilazione di EmulationStation avviene sulla scheda e richiede più tempo. Per riusare il binario ARMv7 dello ZIP automatico, estrai `var/lib/pepisos/build/emulationstation.armhf` dal tar `/boot/pepisos-arm.tgz` contenuto nella partizione ext4 della IMG verificata. Il suo SHA-256 è `9bcabcd489237de98fd6736e641d424529851f1d43f77b9b0012f40bc9472c4c`. Esegui `python3 -B -m unittest` da `ports/rpi2` per i test locali.
