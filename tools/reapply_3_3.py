"""Reapply the signed 3.3 application update on a system already running 3.3."""
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, '/opt/pepisos')
import ota_worker as ota


def main():
    release = '3.3'
    if (ota.APP / 'RELEASE').read_text().strip() != release:
        raise SystemExit('Questa procedura richiede PepisOs 3.3.')
    with ota.locked(ota.DATA / 'worker.lock'):
        if not ota.idle():
            raise SystemExit('Torna alla console principale e riprova.')
        ota.check()
        state = ota.snapshot()
        oid = state['oid']
        if ota.git('-C', ota.CACHE, 'show', oid + ':app/RELEASE').decode().strip() != release:
            raise SystemExit('È disponibile una versione più recente. Usa il Telegrafo.')
        with tempfile.TemporaryDirectory(dir=ota.DATA) as tmp:
            folder = Path(tmp)
            ota.materialize(oid, folder)
            if all((folder / name).read_bytes() == (ota.APP / name).read_bytes() for name in ota.FILES):
                print('La 3.3 è già aggiornata.')
                return
            with ota.state() as current:
                current.update(available=release, manual=True, deadline=0, phase='waiting')
            try:
                if not ota.install(ota.snapshot(), folder):
                    raise RuntimeError('Console occupata. Riprova dalla home.')
            except BaseException:
                with ota.state() as current:
                    current.update(available='', manual=False, phase='error', error='Riapplicazione interrotta.')
                raise
            with ota.state() as current:
                current.update(available='', manual=False, deadline=0, phase='installed', error='')
            print('Aggiornamento 3.3 completato.')


if __name__ == '__main__':
    main()
