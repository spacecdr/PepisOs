# In a rescue console, do not start a second interactive DietPi installer.
if [ -e /boot/pepisos-firstboot.sh ] && [ ! -e /var/lib/pepisos/arm-ready ]; then
    export G_DIETPI_LOGIN=1
fi
