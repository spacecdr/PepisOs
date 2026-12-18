"""Display each local UxPlay mirror stream until its connection closes."""
import socket
import subprocess
import sys


def main():
    with socket.socket(fileno=int(sys.argv[1])) as listener:
        while True:
            connection, _ = listener.accept()
            with connection:
                subprocess.run([
                    'mpv', '--no-config', '--fullscreen', '--cursor-autohide=10000', '--title=PepisOs AirPlay',
                    '--profile=low-latency', '--vo=gpu', '--gpu-context=wayland',
                    '--hwdec=vaapi', '--no-audio', '--untimed', '--cache=no',
                    '--demuxer-lavf-format=h264', '--demuxer-lavf-probesize=4096',
                    '--input-terminal=no', '--terminal=no',
                    '--input-ipc-server=/run/pepisos-cast/airplay-mpv.sock', '-',
                ], stdin=connection)


if __name__ == '__main__':
    main()
