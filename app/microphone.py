"""Discover capture inputs and measure local PCM; no audio is stored."""
import array
import math
import os
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import select
import subprocess
import threading
import time

from av_manager import SERVER, pulse, pulse_json
from voice import SpeechResampler

SIGNAL_DB = -65
_probe = threading.Event()
_changed = threading.Event()


def request_probe():
    _probe.set()


def watch_cards():
    # Ignore stream and volume events produced by the meter itself.
    while True:
        try:
            with subprocess.Popen(['pactl', '--server='+SERVER, 'subscribe'],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True, env={**os.environ, 'LC_ALL':'C'}) as events:
                _changed.set()
                for line in events.stdout:
                    if (' on card #' in line or "Event 'new' on source #" in line
                            or "Event 'remove' on source #" in line):
                        _changed.set()
        except OSError:
            pass
        time.sleep(3)


@dataclass(frozen=True)
class Input:
    name: str
    port: str
    label: str
    alsa: bool = False


def inventory():
    inputs = []
    managed = set()
    for source in pulse_json('sources'):
        props = source.get('properties') or {}
        driver = (source.get('driver') or '').removesuffix('.c')
        if (source['name'].endswith('.monitor')
                or props.get('device.class') in ('monitor', 'abstract', 'filter')
                or driver in ('module-null-source', 'module-remap-source', 'module-virtual-source')):
            continue
        managed.add(str(props.get('alsa.card', '')))
        if source.get('mute'):
            continue
        name = source['name']
        ports = source.get('ports') or []
        if not ports:
            inputs.append(Input(name, '', source.get('description') or name))
        for port in ports:
            if port.get('availability') in ('no', 'not available'):
                continue
            inputs.append(Input(name, port['name'], port.get('description') or port['name']))
    # Cards without a PA capture source (including the PepisOs UCM profile).
    for info in sorted(Path('/proc/asound').glob('card[0-9]*/pcm*c/info')):
        card = info.parent.parent
        if card.name[4:] in managed:
            continue
        try:
            values = dict(line.split(': ', 1) for line in info.read_text().splitlines() if ': ' in line)
            name = 'plughw:CARD='+ (card/'id').read_text().strip() + ',DEV='+values['device']
            inputs.append(Input(name, '', values['name'], True))
        except (OSError, KeyError):
            continue
    return tuple(inputs)


def source_info(candidate):
    return next((s for s in pulse_json('sources') if s['name'] == candidate.name), {})


@contextmanager
def route(candidate, trial):
    previous = None
    try:
        if not candidate.alsa:
            info = source_info(candidate)
            if not info or info.get('mute'):
                raise OSError('Ingresso non disponibile')
            previous = info.get('active_port')
            if candidate.port and candidate.port != previous:
                if pulse('set-source-port', candidate.name, candidate.port)[0]:
                    raise OSError('Porta non disponibile')
            # Pulse's percentage is logarithmic. On HDA inputs a low percentage
            # can already mean positive hardware gain. Preserve the mixer setting.
        yield
    finally:
        if trial and not candidate.alsa:
            if previous and candidate.port and previous != candidate.port:
                pulse('set-source-port', candidate.name, previous)


@contextmanager
def capture(candidate):
    if candidate.alsa:
        args = ['arecord','-q','-D',candidate.name,'-t','raw','-f','S16_LE','-r','48000','-c','1']
    else:
        args = ['parec','--server='+SERVER,'--device='+candidate.name,'--latency-msec=60',
                '--raw','--format=s16le','--rate=16000','--channels=1']
    process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        yield process.stdout
    finally:
        if process.poll() is None:
            process.terminate()
        try:process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        process.stdout.close()


def read_pcm(stream):
    if not select.select([stream], [], [], .12)[0]:
        return b''
    raw = os.read(stream.fileno(), 4800)
    if not raw:
        raise OSError('Ingresso scollegato')
    return raw[:len(raw)//2*2]


def sample_level(samples):
    # Subtract DC; a constant offset is not an acoustic signal.
    mean = sum(samples)/len(samples)
    rms = math.sqrt(max(0, sum(x*x for x in samples)/len(samples) - mean*mean))
    return 20*math.log10(max(1, rms)/32768), max(abs(x) for x in samples)


def level(raw):
    return sample_level(array.array('h', raw))


def probe_reading(raw):
    samples = array.array('h', raw)
    db, peak = sample_level(samples)
    clipped = peak >= 32000 and sum(abs(x) >= 32000 for x in samples) > len(samples) * .2
    return db, clipped, peak


def signal_score(readings):
    clean = sorted(db for db, clipped, _ in readings if not clipped)
    if len(clean) < 3 or len(clean) * 2 <= len(readings):
        return None
    low = clean[(len(clean)-1)//4]
    high = clean[3*(len(clean)-1)//4]
    if high < -82:
        return None
    # A quiet, modulated signal can beat a louder steady noise floor.
    return min(high, -40) + min(high-low, 18)


def choose(inputs, enabled, current):
    scores = {}
    quiet = []
    received = False
    for item in inputs:
        if not enabled():break
        try:
            with route(item, True), capture(item) as stream:
                # Device wake-up can take longer than the sound measurement.
                deadline = time.monotonic() + 4
                first_frame = None
                readings = []
                while enabled() and time.monotonic() < deadline:
                    pcm = read_pcm(stream)
                    if not pcm:
                        continue
                    now = time.monotonic()
                    if first_frame is None:
                        first_frame = now
                        deadline = now + 1
                    if now - first_frame >= .2:
                        readings.append(probe_reading(pcm))
                if len(readings) >= 3:
                    received = True
                    score = signal_score(readings)
                    if score is not None:
                        scores[item] = score
                    elif all(db < -82 and peak < 16 for db, _, peak in readings):
                        quiet.append(item)
        except OSError:
            continue
    if inputs and not received and enabled():
        raise OSError('Ingresso rilevato ma acquisizione non ancora pronta')
    if not scores:
        # A single physical port can be digitally silent until someone speaks.
        return quiet[0] if len(inputs) == len(quiet) == 1 else None
    best = max(scores, key=scores.get)
    if current in scores and scores[current] >= scores[best]-4:return current
    return best


def monitor(allowed, voice, publish):
    threading.Thread(target=watch_cards, daemon=True).start()
    current = None
    inputs = None
    tested = False
    # A card can be enumerated before its capture PCM is ready at boot.
    # Retry only failed acquisitions, with a finite budget per hardware change.
    retry_delays = (2, 5, 10)
    attempts = 0
    retry_at = 0
    def needs_probe():
        nonlocal inputs
        forced = _probe.is_set()
        if not forced and not _changed.is_set() and inputs is not None:
            return False
        _probe.clear()
        _changed.clear()
        found = inventory()
        changed = found != inputs
        inputs = found
        return forced or changed

    while True:
        if not allowed():
            publish(mic_available=False, mic_signal=False, mic_enabled=False,
                    mic_state='disabled', mic_status='Microfono disattivato',
                    mic_level=0, mic_peak=0)
            time.sleep(.25)
            continue
        if needs_probe():
            attempts = 0
            retry_at = 0
            tested = False
        if not tested or (retry_at and time.monotonic() >= retry_at):
            retry_at = 0
            publish(mic_available=False, mic_signal=False, mic_level=0, mic_peak=0,
                    mic_state='probing', mic_enabled=True, mic_status='Verifica degli ingressi')
            try:
                current = choose(inputs, allowed, current)
                if not inputs:raise OSError('Scheda non ancora disponibile')
            except OSError:
                current = None
                if attempts < len(retry_delays):
                    retry_at = time.monotonic() + retry_delays[attempts]
                    attempts += 1
                    _changed.set()
            tested = allowed()
            print('Microfono: verifica ingressi conclusa, '+
                  (current.label if current else 'nessun ingresso selezionato'), flush=True)
        if not current:
            publish(mic_available=False, mic_signal=False, mic_source='', mic_level=0, mic_peak=0,
                    mic_enabled=True, mic_state='no_signal' if inputs else 'missing',
                    mic_status='Nessun segnale rilevato' if inputs else 'Nessun ingresso microfono disponibile')
            time.sleep(.4)
            continue
        resampler = None
        try:
            with route(current, False), capture(current) as stream:
                now = time.monotonic()
                last_data = now
                while allowed():
                    raw = read_pcm(stream)
                    now = time.monotonic()
                    if raw:
                        db, peak = level(raw)
                        last_data = now
                        if voice.enabled:
                            if current.alsa and resampler is None:resampler=SpeechResampler()
                            voice.offer(resampler.convert(raw) if current.alsa else raw)
                        publish(mic_available=True,mic_enabled=True,mic_state='listening',mic_signal=db>=SIGNAL_DB,mic_source=current.label,
                                mic_status=current.label+(' · segnale presente' if db>=SIGNAL_DB else ' · in attesa di suono'),
                                mic_db=round(db,1),mic_level=max(0,min(100,(db+80)/80*100)),mic_peak=round(peak/32768*100))
                    if needs_probe():
                        attempts = 0
                        tested = False
                        break
                    if now-last_data > 3:
                        raise OSError('Ingresso senza campioni')
        except OSError:
            current = None
            if attempts < len(retry_delays):
                retry_at = time.monotonic() + retry_delays[attempts]
                attempts += 1
        finally:
            if resampler:resampler.close()
