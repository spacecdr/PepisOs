# Third-party components

- [DietPi](https://github.com/MichaIng/DietPi) and [Debian packages and source](https://sources.debian.org/). The image includes package-specific notices under `/usr/share/doc`.
- [EmulationStation](https://github.com/RetroPie/EmulationStation) and [RetroArch](https://github.com/libretro/RetroArch). Joypad profiles come from [retroarch-joypad-autoconfig](https://github.com/libretro/retroarch-joypad-autoconfig).
- Additional [Libretro cores](https://github.com/libretro) include MAME 2000, MAME 2003, FinalBurn Neo, Beetle PSX and PCE Fast, Mupen64Plus-Next, PPSSPP, Stella and DOSBox Pure. Game and BIOS content is supplied by the owner.
- [Vosk API](https://github.com/alphacep/vosk-api) and [Italian and English offline models](https://alphacephei.com/vosk/models).
- [Remmina](https://gitlab.com/Remmina/Remmina) provides the VNC and RDP client. The Debian packages include their licenses and notices.
- [Pirata One](https://fonts.google.com/specimen/Pirata+One) is distributed with the SIL Open Font License in the bootstrap font directory.

ArtCraft web apps are optional downloads from the [Craft Launcher catalogue](https://github.com/storytold/craft-launcher). Each app is distributed under its upstream terms.

The system inventory includes compressed copies of the packaged runtime files from the clean USB distribution, including the third-party components listed above. The inventory stores each file by its SHA-256 digest.

## Raspberry Pi preview

The [Raspberry Pi build](ports/rpi2/) uses [DietPi](https://dietpi.com/) and Debian Trixie. The builder pins the source archives for [EmulationStation](https://github.com/RetroPie/EmulationStation/tree/39918a6871e6d4ad7f02618e643e166a82cc70ff) and [scrcpy 3.3.4](https://github.com/Genymobile/scrcpy/tree/v3.3.4). Both archives are included in the image. [UxPlay](https://github.com/FDH2/UxPlay) and [GMediaRender](https://github.com/hzeller/gmrender-resurrect) are installed from Debian.

The Raspberry Pi builds include [Genesis Plus GX](https://github.com/libretro/Genesis-Plus-GX), [MAME 2000](https://github.com/libretro/mame2000-libretro), [MAME 2003](https://github.com/libretro/mame2003-libretro), [Snes9x 2010](https://github.com/libretro/snes9x2010), [Beetle PCE Fast](https://github.com/libretro/beetle-pce-fast-libretro), [FinalBurn Neo](https://github.com/libretro/FBNeo), [PCSX ReARMed](https://github.com/libretro/pcsx_rearmed), [Stella 2014](https://github.com/libretro/stella2014-libretro) and [DOSBox SVN](https://github.com/libretro/dosbox-svn). See the [ARMv7](ports/rpi2/cores.lock) and [ARM64](ports/rpi2/cores64.lock) lists for the exact binary checksums.
