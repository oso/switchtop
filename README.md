# switchtop

A `top`-like per-port bandwidth monitor for SNMP-enabled switches.

![switchtop showing its views in turn](docs/screencast.gif)

`switchtop` polls one or more switches over SNMP and shows, for every port,
its link state, speed and live RX/TX rates. It also has views for graphs of
the traffic over time, for packet
counter rates (unicast, multicast, broadcast, errors, discards), for
the total packets, bytes, errors and discards (since switchtop started,
since they were zeroed or since the switch reset its counters), and for
PoE (status, class, power, voltage,
current). Each port is labelled with its
alias and with what is connected to it: the LLDP neighbor, or the host
name / IP / MAC address learned from the forwarding and ARP tables.

When no switch is given on the command line, switches are discovered
automatically: Cisco switches announced over mDNS, Ubiquiti devices
answering the UniFi discovery protocol (UDP port 10001) and MikroTik
devices answering the MikroTik neighbor discovery protocol (MNDP, UDP
port 5678) that have SNMP enabled. mDNS discovery uses `avahi-browse` on
Linux and `dns-sd` on macOS. Ubiquiti and MikroTik devices answer with a
broadcast, so they are only discovered on the local network.

Ubiquiti gateways run a Linux SNMP agent that reports every interface
(bridges, VLANs, Wi-Fi radios, ...) as an Ethernet port. When such a
device lists its front ports in its discovery reply, as the UniFi Dream
Router does, only those ports are shown, along with its active Wi-Fi
interfaces (`raN` and `raiN`, one per SSID and radio), described by band:
the agent does not report their SSID. UniFi access points list their
Ethernet ports and Wi-Fi SSIDs (`wifi*` interfaces, one per SSID and
radio) in their private MIB: only those are shown, described by SSID and
band. Use `-a` to see all interfaces.

The traffic and packet views rely on standard MIBs and should work with
any SNMP-enabled switch. CPU usage comes from the Cisco small business
MIB, else from HOST-RESOURCES-MIB. Per-port PoE power, voltage and
current use the Cisco small business MIB, or the MikroTik one on RouterOS
switches, which do not report the PoE class and budget.

## Tested devices

| Device                          | Firmware             | Notes |
|---------------------------------|----------------------|-------|
| Cisco CBS350-8FP-E-2G           | 3.2.1.1              | Everything works: traffic, packets, PoE, CPU, LLDP neighbors, hosts, mDNS discovery. |
| TP-Link TL-SG3424 (JetStream)   | 1.0.3 Build 20150714 | Traffic, packets, aliases and hosts. No CPU usage or LLDP neighbors over SNMP, no PoE on this model. Not discovered automatically: give its address. |
| FS S3150-8T2FP                  | Version 92876        | Traffic, packets, aliases, hosts, PoE status, class and budget. No CPU usage, LLDP neighbors or per-port PoE power over SNMP. Not discovered automatically: give its address. |
| MikroTik CRS328-24P-4S+         | RouterOS 7.21.4      | Traffic, packets, aliases, LLDP neighbors, hosts, CPU, PoE status, consumption, power, voltage and current. No PoE class or budget over SNMP. RouterOS reports ports linked to a device that is not powered over Ethernet as short-circuited (`short`). Discovered with MNDP on the networks where neighbor discovery is enabled. |
| Ubiquiti UniFi Dream Router     | 6.0.17               | Traffic and packets on the front ports (`eth0`-`eth4`) and on each SSID (by band only), discovered automatically. No LLDP neighbors, hosts, PoE or CPU usage over SNMP. The uptime shown is the SNMP agent's. |
| Ubiquiti U6-Mesh                | 8.8.14               | Traffic and packets on `eth0` and on each SSID, discovered automatically. No LLDP neighbors, hosts or CPU usage over SNMP. Counters are only updated every 3 seconds, so rates change at that pace. |

## Requirements

- Python 3.10 or later (standard library only)
- net-snmp command line tools (`snmpget`, `snmpwalk`, `snmpbulkwalk`)
- `ping` (used to explain SNMP timeouts)
- `avahi-browse`, optional, for mDNS discovery of Cisco switches on
  Linux (`dns-sd`, used on macOS, comes with the system)

| Distribution    | Packages                                      |
|-----------------|-----------------------------------------------|
| Arch Linux      | `python net-snmp iputils avahi`               |
| Debian / Ubuntu | `python3 snmp iputils-ping avahi-utils`       |
| macOS (Homebrew)| `python net-snmp`                             |

SNMP (v1, v2c or v3) must be enabled on the switch, with a read community
or user.

If the macOS firewall is enabled, it blocks the replies of the Ubiquiti
and MikroTik devices to the discovery probes, unless Python is allowed
to accept incoming connections: accept the dialog asking for it,
or see `brew info switchtop`.

## Installation

On macOS, install it with [Homebrew](https://brew.sh):

    brew install oso/tap/switchtop

Or install directly:

    sudo make install                 # installs to /usr/bin/switchtop
                                      # (/usr/local/bin on macOS)
    make install PREFIX=$HOME/.local  # per-user install

Or build a package:

    make arch      # dist/switchtop-<version>-1-any.pkg.tar.zst
    make deb       # dist/switchtop_<version>-1_all.deb
    make packages  # both

Then install it with `sudo pacman -U dist/*.pkg.tar.zst` or
`sudo apt install ./dist/*.deb`.

The package version, release and maintainer can be overridden, e.g.
`make packages VERSION=1.0.0 RELEASE=2`.

## Usage

    switchtop [options] [host ...]

Examples:

    switchtop                            # discover switches automatically
    switchtop 192.168.1.2 sw-core        # monitor these two switches
    switchtop -D 192.168.1.2             # given switch plus discovered ones
    switchtop -c private -V poe sw-core  # other community, start in PoE view
    switchtop -b -n 3 sw-core            # print three samples to stdout
    switchtop -F sw-core                 # list what switchtop can show for it
    switchtop lan0                       # switches of a group of the config
    switchtop -w                         # serve web pages on port 8080

Options:

| Option                 | Description                                            |
|------------------------|--------------------------------------------------------|
| `-C`, `--config`       | configuration file (default: `~/.config/switchtop/switchtop.conf`) |
| `-D`, `--discover`     | also monitor discovered Cisco, Ubiquiti and MikroTik switches (default when no host is given) |
| `-v`, `--snmp-version` | SNMP version, `1`, `2c` or `3` (default: `2c`)         |
| `-c`, `--community`    | SNMP community, for SNMPv1 and v2c (default: `public`) |
| `-u`, `--user`         | SNMPv3 user                                            |
| `--auth-protocol`      | SNMPv3 authentication protocol: `MD5`, `SHA`, `SHA-224`, `SHA-256`, `SHA-384` or `SHA-512` (default: `SHA`) |
| `--priv-protocol`      | SNMPv3 privacy protocol: `DES`, `AES`, `AES-192` or `AES-256` (default: `AES`) |
| `-i`, `--interval`     | refresh interval in seconds (default: 2)               |
| `-t`, `--timeout`      | SNMP timeout in seconds (default: 2)                   |
| `-a`, `--all`          | show all interfaces, not only physical ports and LAGs  |
| `-d`, `--hide-down`    | hide the ports that are down (default; `--no-hide-down` shows them) |
| `-B`, `--bytes`        | show rates in bytes/s instead of bits/s                |
| `-V`, `--view`         | initial view: `traffic`, `graph`, `packets`, `totals`, `poe` or `topology` |
| `-N`, `--no-dns`       | do not resolve IP addresses to host names              |
| `-b`, `--batch`        | print to stdout instead of an interactive screen       |
| `-n`, `--count`        | number of iterations in batch mode (default: 1)        |
| `-w`, `--web`          | serve web pages instead of an interactive screen       |
| `-l`, `--listen`       | `[ADDRESS:]PORT` of the web pages (default: `127.0.0.1:8080`) |
| `-F`, `--features`     | list the features available on the given switches and exit |

The boolean options `--discover`, `--all`, `--hide-down`, `--bytes` and
`--dns` also
have a `--no-` form, to override the configuration file.

### Configuration file

Default option values can be set in `~/.config/switchtop/switchtop.conf`
(`$XDG_CONFIG_HOME/switchtop/switchtop.conf`), or in the file given with `-C`.
The keys are the long option names, in a `[defaults]` section; options
given on the command line take precedence:

    [defaults]
    # monitored when no host is given on the command line
    hosts = 192.168.1.2 sw-core
    # also monitor discovered switches
    discover = yes
    community = private
    snmp-version = 2c
    interval = 5
    timeout = 3
    all = no
    hide-down = no
    bytes = yes
    view = traffic
    dns = no
    count = 1
    listen = 127.0.0.1:8080

Booleans accept `yes`/`no`, `true`/`false`, `on`/`off` and `1`/`0`.

The SNMP settings of a switch (`snmp-version`, `community`, `user`,
`auth-protocol`, `auth-password`, `priv-protocol`, `priv-password`) can
be set in a section named after it: its host name, its IP address, or
the name it is discovered with. The settings given on the command line,
or in `[defaults]`, are used for the other switches:

    [sw-core]
    community = s3cret

    [192.168.1.20]
    community = other

A section with a `hosts` key defines a group of switches. Giving its name
as host monitors all of them, e.g. `switchtop lan0`; groups can be mixed
with other hosts and groups, also in `[defaults]`. A group can contain
other groups, and a group of a single switch is an alias of that switch.
A group hides a switch with the same host name: give that switch by its
IP address or by its fully qualified domain name instead. The SNMP
settings of a group are used for its switches that do not set them in
their own section, the innermost group first:

    [lan0]
    hosts =
        sw-floor1
        sw-floor2
        # the switch of the server room
        192.168.0.10
    snmp-version = 3
    user = monitor
    auth-protocol = SHA-256
    auth-password = my auth password
    priv-password = my priv password

    [lan1]
    hosts = sw-lab 192.168.1.10 lab-router
    community = lan1-secret
    # used when lan1 is given as host
    hide-down = no
    view = poe

    # an alias, also in lan1, with its own community
    [lab-router]
    hosts = router.lab.example.com
    community = router-secret

A group can also set the other options of `[defaults]`, except `hosts`.
They are used when the group is given as host, e.g. `switchtop lan1`,
instead of those of `[defaults]`; the command line still takes
precedence. The options of a group come first, then those of the groups
it contains, and when several groups are given, the first one setting an
option wins.

SNMPv3 passwords can only be set in the configuration file, which must
then not be accessible by other users (`chmod 600`). They are given to the
net-snmp tools in a temporary configuration file, only readable by the
user and removed on exit, so that they never show in the process list.

### Interactive keys

| Key                   | Action                                        |
|-----------------------|-----------------------------------------------|
| `v`                   | cycle views: traffic, graph, packets, totals, PoE, topology |
| `s`                   | cycle sort order: port, RX, TX, total         |
| `d`                   | show/hide ports that are down                 |
| `b`                   | toggle bits/s and bytes/s                     |
| `w`                   | in the graph view: cycle the time window: 1 minute, 5 minutes, 15 minutes, 1 hour |
| `c`                   | in the packets view: show rates or counts     |
| `t`                   | with totals or counts: since switchtop started or zeroed, or since the switch reset its counters |
| `h`                   | in the topology view: show/hide the hosts     |
| `z`                   | with totals or counts: zero them              |
| `+` / `-`             | increase/decrease the refresh interval        |
| Up / Down             | scroll one line                               |
| Page Up / Page Down   | scroll one page                               |
| `q`                   | quit                                          |

### Graphs

The graph view shows the RX and TX rates of each port over the last minute, 5
minutes, 15 minutes or hour, the latest on the right. The two graphs of a port have the same scale,
from 0 to the highest rate shown, so ports cannot be compared by the height
of their graphs: `max` is the highest point of each. A point is the average
rate over the time it covers, so short peaks get lower in the longer windows.

The traffic is recorded whatever the view, from the start of switchtop, and is
lost when it exits.

### Topology

The topology view shows the switches and what is connected to their ports,
with the ports, speed and rates of each link:

    NODE                PORTS          SPEED         TO       FROM ADDRESS
    core                                                           10.0.0.2
    ├┄ tplink           gi2 - port 8      1G  99.7 Mb/s 897.5 Mb/s 10.0.0.4
    │  ├─ 10.0.0.51     port 1            1G  62.2 Mb/s 560.4 Mb/s 02:00:00:00:02:59
    │  └─ 3 devices     port 2            1G  99.6 Mb/s 896.6 Mb/s
    └─ acc              gi9 - gi9         1G   2.7 Mb/s  24.0 Mb/s 10.0.0.3
                        gi10 - gi10       1G   2.7 Mb/s  24.0 Mb/s

`TO` and `FROM` are the rates to and from the node of the row. A link that
closes a loop is shown as a branch to `↺` and the name of the other node.
The addresses are only shown when the terminal is wide enough.

The links between switches come from their LLDP neighbors. Switches without
LLDP are placed using the forwarding tables; these links are dashed, as
they may skip a switch that is not monitored. Hosts are named after the
ARP tables of all the monitored switches and routers: monitor the router of
the network too, to see names and IP addresses rather than MAC addresses.
Several devices behind a port with no LLDP neighbor (an unmanaged switch,
an access point, ...) are shown as a single node.

### Web pages

With `-w`, switchtop serves web pages on <http://127.0.0.1:8080/> showing
the same views as the interactive screen, the topology being drawn as a
graph. In the graph view, hover a graph to read its values and click it to
enlarge it; `Save` downloads it as a PNG image.

The pages cannot change anything, but they have no password nor encryption.
They are only served to the local machine by default: use
`--listen 0.0.0.0:8080` to serve them to the network, or a reverse proxy to
add authentication.

## Tests

`make test` runs the tests, which need [pytest](https://pytest.org) and the
net-snmp tools, but neither a switch nor root. They run on Linux, where all
the `127.0.0.0/8` addresses are usable.

The topology is tested on simulated networks: the switches learn MAC
addresses, block loops, exchange LLDP frames and count the traffic, and each
of them answers SNMP on its own loopback address. A test builds a network and
checks what switchtop shows of it:

    def test_example(net, observe):
        core = net.switch("core")
        access = net.switch("access", lldp=False)
        net.connect(core[1], access[8])
        pc = net.host("pc", access[1])
        net.traffic(core, pc, 100)
        topology = observe().topology
        assert inferred("core", "gi1", "gi8", "access") in topology.links
        assert topology.loads("core", "access")[0].sent == "100.0 Mb/s"

`make demo` runs switchtop itself on a simulated network, with traffic that
varies, to see and try it without any switch:

    make demo                       # interactive screen
    make demo ARGS=-w               # web pages
    make demo NETWORK=ring          # another network
    tests/demo.py --list            # list the networks
    tests/demo.py office -V poe     # any option of switchtop can be given

To extend the simulation:

- the networks of the demo are the functions of `tests/demo.py` marked with
  `@demo`: add one to see switchtop on another network;

- the options of the switches are the class attributes of `Switch` in
  `tests/simnet.py`: set them for one switch with `net.switch(name, ...)`, or
  in a subclass to simulate a model, as `JetStreamSwitch`;
- the MIBs are functions of `tests/mibs.py`, listed in the `mibs` attribute of
  a switch: add one to simulate another MIB, or replace one to reproduce a
  quirk of an agent.

## License

GPL-2.0-or-later. See [COPYING](COPYING).
