# PepisOs

[Italiano](README.md) · [Project gallery](https://spacecdr.github.io/PepisOs/)

PepisOs is a portable x86-64 UEFI system built on DietPi and Debian. Its local console brings together retro games, IPTV, a browser and network setup. The console works with a mouse and keyboard. Recognised USB and paired Bluetooth gamepads can control EmulationStation and RetroArch.

## Download and start

**[Download PepisOs 2.7 Cumulativa for USB · 1.468 GB ZIP](https://github.com/spacecdr/PepisOs/releases/download/v2.7-cumulativa/PepisOs-2.7-Cumulativa-x86_64-UEFI.img.zip)** · [Release notes and signed checksums](https://github.com/spacecdr/PepisOs/releases/tag/v2.7-cumulativa)

Save the ZIP and `SHA256SUMS` in the same folder. Verify with `sha256sum -c SHA256SUMS`, then extract the 2.7 Cumulativa ZIP with an archive manager. Write the resulting **whole-disk image** to a USB drive of at least 8 GB (6 GiB raw image) using a disk imaging tool. Writing the image erases the selected drive. Select the USB drive from the computer's UEFI boot menu. The fallback EFI loader supports booting from removable media with Secure Boot disabled.

Connect to the same LAN and open [the control panel](http://pepisos.local/telegrafo) or [the remote control](http://telecomando.local/telecomando). When no saved Wi-Fi network is available, join **PepisOs-Setup** and open [the setup page](http://10.42.0.1/). Use the control panel on a trusted network. The public image starts with empty personal libraries and a fresh browser profile. At the physical console, Ctrl+Alt+F2 allows the owner to set the local dietpi account password. Ctrl+Alt+F1 returns to the graphical console.

## Language, microphone and updates

The first browser to open a PepisOs page supplies its preferred language. The system currently supports Italian and English. Choose **Sistema → Lingua** or **System → Language** to override it for the appliance. The microphone meter works independently of voice recognition. Spoken commands are processed locally.

The system checks the public release repository when the network connects. Manual installation is the default. **System → PepisOs updates** also allows an immediate check, enabling automatic installation, updating now, or postponing an automatic installation by 24 hours. An automatic update waits for the console to be idle and displays a 60-second countdown. Application updates verify an SSH-signed Git tag and preserve user content. Use the local installer to update an older installation on a separate drive. For a fresh install choose a whole disk, one partition, or **Shrink and install alongside**. Choose the space in GiB and review the plan. Shrinking requires an unmounted GPT disk other than the boot disk, an EFI system partition and a suitable clean ext4, NTFS, FAT16 or FAT32 data partition. For NTFS, fully shut down Windows first and allow its disk check on the next boot. Back up your files before resizing.

The [**2.7 Cumulativa** release](https://github.com/spacecdr/PepisOs/releases/tag/v2.7-cumulativa) is available from the web panel. Laptops show graphical battery states. Desktops show CPU, RAM and system volume capacity in the same tile. Open the tile on either device to view specifications and choose a supported power profile. The USB image includes the complete cumulative release.

## Drift screensaver

After five minutes on the idle home console, copper, brass and patinated-green streaks drift across the screen while the clock fades in and out. Under **System → Drift screensaver**, enable or disable it and choose a delay from 1 to 240 minutes. Games, IPTV and the browser keep control of the display.

## Components and source

The image includes DietPi on Debian, GRUB, Plymouth, Sway, PulseAudio, Chromium, RetroArch, EmulationStation and Vosk. Debian package metadata and copyright notices are installed under `/usr/share/doc`. Other component sources and notices are listed in [Third-party components](THIRD-PARTY.md).
