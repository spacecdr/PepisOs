"""Publish pepisos.local on the appliance's multicast links through Avahi."""
import ipaddress
import json
import socket
import subprocess

import dbus
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

AVAHI = 'org.freedesktop.Avahi'
ALIAS = 'pepisos.local'
NO_REVERSE = 16


def addresses():
    links = json.loads(subprocess.check_output(['ip', '-j', 'address', 'show', 'up']))
    result = []
    for link in links:
        if 'MULTICAST' not in link['flags'] or link['ifname'] == 'cbscan':
            continue
        for item in link['addr_info']:
            if item['scope'] not in ('global', 'link') or item.get('tentative') or item.get('dadfailed'):
                continue
            address = ipaddress.ip_address(item['local'])
            if not address.is_loopback and not address.is_multicast:
                result.append((link['ifindex'], address))
    return sorted(result, key=lambda pair: (pair[0], pair[1].version, int(pair[1])))


def main():
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    server = dbus.Interface(bus.get_object(AVAHI, '/'), AVAHI+'.Server')
    group = dbus.Interface(bus.get_object(AVAHI, server.EntryGroupNew()), AVAHI+'.EntryGroup')
    loop = GLib.MainLoop()
    previous = None
    pending = None
    failed = False

    def stop(message):
        nonlocal failed
        failed = True
        print(message, flush=True)
        loop.quit()

    def refresh():
        nonlocal previous, pending
        pending = None
        try:
            if server.GetState() != 2:  # Avahi is still registering its host.
                group.Reset()
                previous = None
                return False
            current = addresses()
            if current != previous:
                group.Reset()
                for interface, address in current:
                    group.AddAddress(interface, -1, NO_REVERSE, ALIAS, str(address))
                if current:
                    group.Commit()
                previous = current
        except (dbus.DBusException, OSError, ValueError, subprocess.SubprocessError) as error:
            stop(str(error))
        return False

    def schedule(*unused):
        nonlocal pending
        if pending is None:
            pending = GLib.timeout_add(350, refresh)

    def publication_state(state, error):
        if state in (3, 4):
            stop(f'{ALIAS}: {error or "conflitto di nome"}')

    group.connect_to_signal('StateChanged', publication_state)
    server.connect_to_signal('StateChanged', schedule)
    # Netlink events wake the process only when links or addresses change.
    route = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE)
    with route:
        route.bind((0, 0x1 | 0x10 | 0x100))  # link, IPv4 address, IPv6 address
        def network_event(fd, condition):
            if condition & (GLib.IO_ERR | GLib.IO_HUP):
                stop('Netlink non disponibile')
                return False
            route.recv(65535)
            schedule()
            return True
        GLib.io_add_watch(route.fileno(), GLib.IO_IN | GLib.IO_ERR | GLib.IO_HUP, network_event)
        schedule()
        loop.run()
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
