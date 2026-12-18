"""Richiede l'aggiornamento firmato alla versione corrente di PepisOs."""
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import time

RELEASE = '3.6'
REPO = 'https://github.com/spacecdr/PepisOs.git'
TIMER = 'pepisos-ota-process.timer'


def installation():
    roots = [p for p in (Path('/opt/pepisos'), Path('/opt/corebook'))
             if (p / 'controller.py').is_file() and (p / 'RELEASE').is_file()]
    if len(roots) != 1:
        raise RuntimeError('Impossibile identificare una sola installazione di PepisOs.')
    return roots[0]


def dependencies():
    packages = [pkg for exe, pkg in [('git', 'git'), ('ssh-keygen', 'openssh-client')]
                if not shutil.which(exe)]
    if packages:
        print('Installazione dei componenti OTA mancanti: ' + ', '.join(packages), flush=True)
        subprocess.run(['apt-get', 'update'], check=True)
        subprocess.run(['apt-get', '--no-remove', '--no-install-recommends', '-y',
                        'install', *packages], check=True,
                       env={**os.environ, 'DEBIAN_FRONTEND': 'noninteractive'})


def cache_in_use(cache, lock_info):
    """Also catch Git children that outlived their 2.7 OTA worker."""
    for process in Path('/proc').iterdir():
        if not process.name.isdecimal():
            continue
        try:
            # Git can close shallow.lock before committing its rename.
            name = (process / 'comm').read_text(errors='replace').strip()
            if name == 'git' or name.startswith('git-'):
                cwd = (process / 'cwd').resolve(strict=True)
                if cwd == cache or cache in cwd.parents:
                    return True
                env = (process / 'environ').read_bytes().split(b'\0')
                args = (process / 'cmdline').read_bytes().split(b'\0')
                for value in [*args, *env]:
                    if value.startswith((b'--git-dir=', b'GIT_DIR=')):
                        if (cwd / os.fsdecode(value.split(b'=', 1)[1])).resolve() == cache:
                            return True
                    elif value == os.fsencode(cache):
                        return True
            for fd in (process / 'fd').iterdir():
                try:
                    if os.path.samestat(fd.stat(), lock_info):
                        return True
                except FileNotFoundError:
                    continue
        except (FileNotFoundError, ProcessLookupError):
            continue
    return False


def recover_shallow_lock(cache):
    # All appliance OTA writers take worker.lock before entering this function.
    lock = cache / 'shallow.lock'
    try:
        info = lock.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISREG(info.st_mode):
        raise RuntimeError('Il lock Git non è un file regolare: ' + str(lock))
    if cache_in_use(cache.resolve(), info):
        raise RuntimeError('Git sta usando la cache OTA. Attendi che finisca e rilancia lo stesso comando.')
    try:
        current = lock.lstat()
    except FileNotFoundError:
        return
    if not os.path.samestat(current, info) or current.st_ctime_ns != info.st_ctime_ns:
        raise RuntimeError('Il lock Git è cambiato. Rilancia il comando al termine del download in corso.')
    lock.unlink()
    print('Rimosso il lock residuo del download OTA precedente.', flush=True)


def download(ota):
    signers = ota.CONFIG / 'allowed_signers'
    if not signers.is_file():
        raise RuntimeError('Manca la chiave di verifica OTA in ' + str(signers))
    args = ['git', '-c', 'gpg.format=ssh', '-c', 'gpg.ssh.allowedSignersFile=' + str(signers)]
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_CONFIG_GLOBAL='/dev/null',
               GIT_CONFIG_NOSYSTEM='1')
    if not ota.CACHE.exists():
        subprocess.run([*args, 'init', '--bare', str(ota.CACHE)], env=env, check=True)
    recover_shallow_lock(ota.CACHE)
    ref = 'refs/pepisos/download/v' + RELEASE
    local = [*args, '-C', str(ota.CACHE)]
    print(f'Scarico la {RELEASE} da GitHub e ne verifico la firma…', flush=True)
    subprocess.run([*local, 'fetch', '--depth=1', '--no-tags', REPO,
                    '+refs/tags/v' + RELEASE + ':' + ref], env=env, check=True, timeout=1800)
    oid = subprocess.check_output([*local, 'rev-parse', ref], env=env, text=True).strip()
    subprocess.run([*local, 'verify-tag', oid], env=env, check=True)
    header = ota.git('-C', ota.CACHE, 'cat-file', 'tag', oid).split(b'\n\n', 1)[0].splitlines()
    if ('tag v' + RELEASE).encode() not in header or ota.git('-C', ota.CACHE, 'show', oid + ':app/RELEASE').strip() != RELEASE.encode():
        raise RuntimeError(f'Il tag firmato o il contenuto non corrisponde alla {RELEASE}.')
    return oid


def main():
    if os.geteuid() != 0:
        raise RuntimeError('Esegui il comando con sudo.')
    root = installation()
    installed = (root / 'RELEASE').read_text().strip()
    import json
    marker=Path('/var/lib')/root.name/'ota/development.json'
    preview=installed==RELEASE and marker.is_file() and json.loads(marker.read_text())==installed
    if installed == RELEASE and not preview:
        print(f'PepisOs {RELEASE} è già installato.')
        return
    if not (root / 'ota_worker.py').is_file():
        raise RuntimeError('Avvia la USB PepisOs e scegli Installatore → Aggiorna.')
    from re import fullmatch
    if not fullmatch(r'[0-9]{1,5}\.[0-9]{1,5}', installed) or tuple(map(int, installed.split('.'))) > tuple(map(int, RELEASE.split('.'))):
        raise RuntimeError('La versione installata non consente questo aggiornamento.')
    sys.path.insert(0, str(root))
    import ota_worker as ota

    if ota.APP != root:
        raise RuntimeError('Il client OTA punta a un’altra installazione.')
    dependencies()
    ota.DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    with ota.locked(ota.DATA / 'worker.lock'):
        if ((root / 'RELEASE').read_text().strip() != installed or ota.MARKER.exists()
                or (preview and not ota.eligible(RELEASE))):
            raise RuntimeError('Installazione cambiata o ripristino OTA in sospeso. Riprova dopo il ripristino.')
        oid = download(ota)
        # The 2.7 timer retries every five seconds, including after the overlay closes.
        subprocess.run(['systemctl', 'start', TIMER], check=True)
        ota.git('-C', ota.CACHE, 'update-ref', 'refs/pepisos/verified', oid)
        with ota.state() as state:
            state.update(available=RELEASE, oid=oid, checked=int(time.time()), checking=False,
                         manual=True, deadline=0, deferred_until=0, error='', phase='waiting')
    subprocess.run(['systemctl', 'start', '--no-block', 'pepisos-ota-process.service'], check=True)
    print(f'{RELEASE} verificata. Chiudi il terminale e lascia aperta la schermata principale.\n'
          'PepisOs installerà l’aggiornamento. Puoi seguirlo nel Telegrafo, sotto Sistema → Aggiornamenti.')


if __name__ == '__main__':
    try:
        main()
    except (ImportError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit('Aggiornamento: ' + str(exc))
