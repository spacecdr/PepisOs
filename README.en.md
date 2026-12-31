# PepisOs

[Italiano](README.md) · [Release history in Italian](CHANGELOG.md) · [Project gallery](https://spacecdr.github.io/PepisOs/)

PepisOs runs on x86-64 UEFI PCs and is available for testing on Raspberry Pi 2 through 5. It is built on DietPi and Debian. Its local console brings together retro games, IPTV, a browser and network setup. The console works with a mouse and keyboard. Recognised USB and paired Bluetooth gamepads can control EmulationStation and RetroArch.

![PepisOs 3.6 console with remote desktop, CPU and RAM meters, and power profile](docs/images/console-3.6.png)

The web panel shows the computer’s specifications and network connection. These screenshots use demonstration data. [Status panel](docs/images/telegrafo-3.6.png) · [Remote desktop settings](docs/images/desktop-3.6.png) · [Phone remote](docs/images/telecomando-3.6.png)

## Raspberry Pi preview

Choose one ZIP for your board. Check the printed board revision if you have a Pi 2.

- [Pi 2 Model B v1.1 · 32-bit · 463 MiB](https://github.com/spacecdr/PepisOs/releases/download/v3.6/PepisOs-3.6-Pi2-armhf-auto.zip)
- [Pi 2 v1.2, Pi 3 and Pi 4 · 64-bit · 488 MiB](https://github.com/spacecdr/PepisOs/releases/download/v3.6/PepisOs-3.6-Pi234-arm64-auto.zip)
- [Pi 5 · 64-bit · 488 MiB](https://github.com/spacecdr/PepisOs/releases/download/v3.6/PepisOs-3.6-Pi5-arm64-auto.zip)

Write the image to a microSD card with balenaEtcher. **This erases the card.** Connect the Pi to the internet, preferably over Ethernet. **On first boot, DietPi automatically expands the system partition to use the available space on the microSD card.** Leave power connected while it downloads packages and sets up the system. Wait for the final restart.

RSS headlines are off by default on both the console and the Drift screensaver. You can enable each independently in the web panel under System.

Use [the signed Raspberry Pi checksums](ports/rpi2/README.md#come-verifico-il-download) to verify your download.

The installed application was tested on a Pi 2 v1.1. Fresh boots of these final images, 64-bit boards and Android phone mirroring still need testing. PC updates and the UEFI installer are excluded. [Raspberry Pi guide in Italian](https://github.com/spacecdr/PepisOs/tree/main/ports/rpi2)

## Download and start on PC

**[Download PepisOs 3.6 for USB · ZIP](https://github.com/spacecdr/PepisOs/releases/download/v3.6/PepisOs-3.6-x86_64-UEFI.img.zip)** · [Release notes and signed checksums](https://github.com/spacecdr/PepisOs/releases/tag/v3.6)

You need a USB drive of at least **8 GB**. One option is [balenaEtcher](https://etcher.io/) for Windows, macOS or Linux. Choose **Flash from file** and open `PepisOs-3.6-x86_64-UEFI.img.zip` directly. Choose **Select target** and check the drive name and capacity. **Flash!** erases the selected drive and writes PepisOs. Wait for verification to finish before unplugging it.

<a href="docs/images/balena-etcher-pepisos.png"><img src="docs/images/balena-etcher-pepisos.png" width="400" alt="balenaEtcher with the PepisOs ZIP selected, ready to choose a USB drive"></a>

Select the USB drive from the computer’s UEFI boot menu with Secure Boot disabled.

Connect to the same LAN and open [the control panel](http://pepisos.local/) or [the remote control](http://telecomando.local/). When no saved Wi-Fi network is available, join **PepisOs-Setup** and open [the setup page](http://10.42.0.1/). Use the control panel on a trusted network. The public image starts with empty personal libraries and a fresh browser profile. At the physical console, Ctrl+Alt+F2 allows the owner to set the local dietpi account password. Ctrl+Alt+F1 returns to the graphical console.

## Language, microphone and updates

The first browser to open a PepisOs page supplies its preferred language. The system currently supports Italian and English. Choose **Sistema → Lingua** or **System → Language** to override it for the appliance. The microphone meter works independently of voice recognition. Spoken commands are processed locally.

The system checks the public release repository when the network connects. Manual installation is the default. **System → PepisOs updates** also allows an immediate check, enabling automatic installation, updating now, or postponing an automatic installation by 24 hours. An automatic update waits for the console to be idle and displays a 60-second countdown. Application updates verify an SSH-signed Git tag and preserve user content. Use the local installer to update an older installation on a separate drive. For a fresh install choose a whole disk, one partition, or **Shrink and install alongside**. Choose the space in GiB and review the plan. Back up your files before resizing.

## What’s new in PepisOs 3.6

- **IPTV and remote control.** The phone remote also navigates the home screen. Press **OK** or **Enter** for channel details, then again for the channel list. **Esc** toggles the list, **F4** exits IPTV, and **1**, **2**, **3** control volume up, volume down and mute.
- **Display.** Choose a supported mode and confirm it on the console within ten seconds. An unconfirmed change automatically reverts. The pointer hides after ten idle seconds.
- **Control panel.** Connections groups Wi-Fi, audio, Bluetooth and receiving. Status shows live CPU, RAM and available graphics readings. Set the time zone in System. The home screen also starts offline.
- **Sleep and games.** A one-minute warning precedes automatic sleep. Move the pointer or press a key to cancel. In EmulationStation use **1** for Start and **2** for Select.
- **Updates.** Follow progress on screen or in the web panel. PepisOs checks the installed components and repairs missing files.

To update an existing device, open **System → Updates**, check for updates and select **Install**.

“Pepis brightness up” and “Pepis brightness down” adjust a supported display by ten percentage points. From the console, “Pepis AirPlay” or “Pepis cast screen” opens the receiver. Say “Pepis exit” or “Pepis stop” to close the receiver and return to the console.

## More console features

- **ArtCraft in the web panel.** Browse the signed web app catalogue, select one or more apps and launch them from the Chrome start page. Each card shows download size, installed size and available updates. A progress bar tracks download and extraction separately. Update manually or enable automatic updates with console notifications.
- **Installer and OTA.** Both installers let you include or exclude installed ArtCraft apps even when ArtCraft is disabled. Updates restore missing system components and keep your data and preferences.
- **Console performance.** The home screen updates the pointer, microphone and instruments independently and scrolls the news ticker on the GPU. Wi-Fi, volume and hardware inventory respond to device events. Steampunk notifications fade in and out with seven positions, three sizes and a preview in the web panel.
- **Voice and Chrome.** Microphone selection uses the input signal. “Pepis Chrome” opens the browser and the voice exit command closes its session cleanly. The exit and stop commands can also dismiss Drift.
- **Drift, boot and device status.** Choose automatic detail or four manual levels with a performance-based recommendation. The clock returns within a second of fading out. Plymouth covers the handover to the console. The web panel identifies the computer, CPU, RAM, GPU, sound devices, disks, boot disk, active network interface and panel addresses.

## News and idle settings

The control panel applies preferences as you change them. Connections groups Wi-Fi, Bluetooth, audio and reception. Separate System tabs group screensaver, news, inactivity and web access settings. An optional panel password is off by default.

- **News on the home screen and in Drift.** Add RSS or Atom feeds. ANSA is preconfigured. Items from all feeds are sorted by publication time. Choose each display and its scrolling speed independently. On the home screen, headlines replace the footer after ten idle seconds. Mouse or keyboard input restores the shortcuts. In Drift, the ticker spans the bottom edge.
- **Clock and hot corners.** Hide the clock or choose among five sizes. Rest the pointer in either lower corner of the home screen for one second to start Drift.
- **Inactivity.** After 30 idle minutes the default action asks what to do. Choose a different delay, automatic suspend, automatic power-off or disable the action. A countdown appears one minute before automatic sleep. Move the mouse or press a key to cancel. A soft tone plays each second for the last ten seconds, even when muted. The previous audio state is restored after each tone. With Drift enabled, the power timeout must be longer. An IPTV channel, including reconnection, and any receiver session, including audio-only, hold both timers. Returning home starts a fresh interval.

## Voice, IPTV and event logs

On laptops with a lid switch, closing the lid suspends the system. Waking on lid open depends on the firmware.

Start every voice command with **Pepis**, including channel shortcuts. Say “Pepis Chrome”, “Pepis play games”, “Pepis exit” or “Pepis next channel”. Under **IPTV → Channel words**, save just the phrase, such as “cinema”, then say “Pepis cinema”.

If a channel disconnects or its video stops advancing, the player makes three quick reconnection attempts, waits 30 seconds and tries again. Changing channels cancels the previous retry cycle.

The **System → Log** tab shows recent system and application events, plus recognized phrases with the command, outcome, context and confidence. Filter by source, boot or outcome, or search for a word. The log starts with 10 events per page. Choose 10, 25, 50 or 100 events and the browser remembers your preference. Search includes earlier pages. Hover over the remote in the compact header or focus it with Tab to see a larger preview. Click or tap to open the IPTV remote.

## Drift screensaver

After five minutes on the idle home console, copper, brass and patinated-green streaks drift across the screen while the clock fades in and out. Under **System → Drift screensaver**, enable or disable it and choose a delay from 1 to 240 minutes. Games, IPTV and the browser keep control of the display.

## FAQ

### How do I update an older installation?

PepisOs 3.6 is the only version available for download and updates. Open **System → Updates** in the control panel, check for updates and select **Install**. You can go straight to 3.6 without installing intermediate versions. If the panel cannot finish the download, follow the [terminal recovery instructions](README.md#il-pannello-non-trova-la-versione-o-il-download-si-interrompe-come-riprovo). If the device predates the updater or lacks its verification key, boot the 3.6 USB drive, choose **Installer → Update**, and select the existing installation. This keeps your games, playlists and personal settings.

### What do playback and display options do?

Under IPTV playback settings, buffering and automatic deinterlacing start off. Buffering builds up to 12 seconds while playback is running. Try deinterlacing for comb-like lines during motion. Reduce the rendering scale to lighten the console, IPTV menus and Drift while keeping the display mode unchanged.

### What happens after an interrupted update?

Use **System → Updates** to clear an interrupted operation and check again. Confirmed updates stay installed. Downgrades are unavailable. The system checks managed files at boot and periodically. Updating preserves existing credentials. A fresh installation created with the installer gets its own machine ID and SSH host keys.

### Can I try PepisOs in a virtual machine?

In QEMU, choose UEFI boot and VirtIO graphics. In our offline test the console started and **Ctrl+Shift+T** opened the terminal. With standard VGA, the arrow keys worked but the graphical terminal did not open.

### How do I verify my ZIP?

For the microSD images, use [the Raspberry Pi checksum file](https://github.com/spacecdr/PepisOs/releases/download/v3.6/SHA256SUMS-RaspberryPi) and compare the line for your model.

For the PC image, download `SHA256SUMS` from the same release into the folder containing the ZIP. From that folder run `sha256sum -c SHA256SUMS` on Linux or `shasum -a 256 -c SHA256SUMS` on macOS. Look for the ZIP filename followed by `OK`.

### Why is my partition missing from “Shrink and install alongside”?

Shrinking requires an unmounted GPT disk other than the boot disk, an EFI system partition and a suitable clean ext4, NTFS, FAT16 or FAT32 data partition. For NTFS, fully shut down Windows first and allow its disk check on the next boot.

### How is the system payload prepared for a release?

Build `system-release` from the clean Linux root used for the USB image with `python3 tools/system_payload.py CLEAN_ROOT NEW_DIRECTORY`. The numeric tag contains the applications and a small first-stage inventory. The signed `system-v3.6` tag carries the complete inventory, also included in the USB image. The first stage pins its digest. Updates restore the distribution’s services, assets and missing Debian dependencies. Installing missing packages requires repository access. A removable target completes package provisioning on first boot. ROMs, saves, IPTV data, networks, browser profiles and personal preferences stay on the updated device.

### Which components does PepisOs use?

The image includes DietPi on Debian, GRUB, Plymouth, Sway, PulseAudio, Chromium, RetroArch, EmulationStation and Vosk. Debian package metadata and copyright notices are installed under `/usr/share/doc`. Other component sources and notices are listed in [Third-party components](THIRD-PARTY.md).
