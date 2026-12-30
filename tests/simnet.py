# SPDX-License-Identifier: GPL-2.0-or-later
"""Simulated Ethernet network, whose switches are monitored over SNMP.

    with Network() as net:
        core, access = net.switch("core"), net.switch("access")
        net.connect(core[1], access[8])
        net.host("pc", access[1])

The switches forward frames along a spanning tree, learn the MAC addresses of
the devices, exchange LLDP frames and count the traffic. What they know is
served by one SNMP agent per switch, each on its own loopback address.
"""

import errno
import os
import threading
from contextlib import contextmanager

import mibs
from snmpagent import Agent, Mib

IF_TYPE_ETHERNET = 6
IF_TYPE_LAG = 161
FIRST_LAG_NUMBER = 1000
BIND_ATTEMPTS = 20


class Clock:
    """Clock that only moves when told to, for exact rates."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class Port:
    if_type = IF_TYPE_ETHERNET
    # Speed of the link, set when it is connected
    speed_mbps = 0

    def __init__(self, device, number, name="", descr=""):
        self.device = device
        self.number = number
        self.name = name
        self.descr = descr
        self.alias = ""
        self.peer = None
        self.lag = None
        self.rx_octets = 0
        self.tx_octets = 0

    def __repr__(self):
        return f"{self.device.name}[{self.number}]"

    @property
    def ifindex(self):
        return self.device.first_ifindex + self.number - 1

    @property
    def mac(self):
        return self.device.mac[:-1] + bytes([self.number % 256])

    @property
    def up(self):
        return (self.device.powered and self.peer is not None
                and self.peer.device.powered)

    @property
    def bridge_port(self):
        """The port the MAC addresses are learned on."""
        return self.lag or self


class Lag(Port):
    if_type = IF_TYPE_LAG

    def __init__(self, device, number, members):
        super().__init__(device, FIRST_LAG_NUMBER + number, f"Po{number}",
                         f"Port-channel{number}")
        self.members = members
        for port in members:
            port.lag = self

    @property
    def up(self):
        return any(port.up for port in self.members)

    @property
    def speed_mbps(self):
        return sum(port.speed_mbps for port in self.members if port.up)


class Device:
    """Anything connected to the network.

    The class attributes are the options of a device: a subclass changes
    their defaults, and they can be set when adding a device to the network.
    """
    ip = ""
    # Whether it sends and receives LLDP frames
    lldp = False
    # A silent device never sends the frames its MAC address is learned from
    silent = False
    first_ifindex = 1
    # Power it draws from the port it is connected to
    poe_w = 0

    def __init__(self, network, name, mac, **options):
        self.network = network
        self.name = name
        self.mac = mac
        self.powered = True
        self.ports = []
        for option, value in options.items():
            if not hasattr(type(self), option):
                raise TypeError(f"{type(self).__name__} has no option "
                                f"'{option}'")
            setattr(self, option, value)

    def __repr__(self):
        return f"<{type(self).__name__} {self.name}>"


class Host(Device):
    port_name = "eth0"

    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        self.ports = [Port(self, 1, self.port_name, self.port_name)]


class Switch(Device):
    lldp = True
    port_count = 10
    port_name = "gi{}"
    port_descr = "GigabitEthernet{}"
    cpu_percent = 5
    # 0 without PoE
    poe_budget_w = 0
    # Whether an SNMP agent runs on it, for switchtop to monitor it
    monitored = True
    # Whether it forwards LLDP frames instead of keeping them, as many
    # unmanaged switches do
    floods_lldp = False
    # Whether its ARP table knows the devices of the network
    routes = False
    # Port ID in its LLDP frames: "name", "mac" or "local", the ifIndex
    lldp_port_id = "name"
    # Whether its LLDP frames and tables have port descriptions
    lldp_port_descr = True
    # Chassis ID in its LLDP frames, its MAC address by default
    lldp_chassis_mac = None
    # Whether its LLDP tables are indexed by ifIndex or by bridge port
    lldp_by_ifindex = False
    # Whether its LLDP management addresses are indexed with their length
    lldp_address_length = True
    # Functions returning the objects of its agent, see mibs.py
    mibs = (mibs.system, mibs.interfaces, mibs.poe, mibs.lags,
            mibs.bridge, mibs.forwarding, mibs.arp, mibs.lldp,
            mibs.engine)

    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        self.ports = [Port(self, n, self.port_name.format(n),
                           self.port_descr.format(n))
                      for n in range(1, self.port_count + 1)]
        self.lags = []

    def __getitem__(self, number):
        """Return a port by its number, from 1 as on the front panel."""
        if not 1 <= number <= len(self.ports):
            raise IndexError(f"{self.name} has no port {number}")
        return self.ports[number - 1]

    @property
    def interfaces(self):
        return self.ports + self.lags

    def aggregate(self, *numbers):
        with self.network.change():
            lag = Lag(self, len(self.lags) + 1, [self[n] for n in numbers])
            self.lags.append(lag)
        return lag

    @property
    def forwarding_table(self):
        """The bridge port where each MAC address was learned."""
        return {device.mac: ways[self].bridge_port
                for device, ways in self.network.state.ways.items()
                if device is not self and not device.silent and self in ways}

    @property
    def lldp_neighbors(self):
        """The (local port, remote port) pairs of the frames received."""
        return [(port, remote) for port in self.ports if port.up
                for remote in lldp_senders(port, {self})]


class JetStreamSwitch(Switch):
    """Switch without LLDP, describing its ports in their names."""
    lldp = False
    port_name = "port {}: Gigabit Copper"
    port_descr = "port {}: Gigabit Copper"


class RouterOsSwitch(Switch):
    port_name = "ether{}"
    port_descr = "ether{}"


class UnmanagedSwitch(Switch):
    monitored = False
    lldp = False
    floods_lldp = True
    silent = True


def lldp_senders(port, visited):
    """Return the ports whose LLDP frames are received on a port."""
    peer = port.peer
    device = peer.device
    if device.lldp:
        return [peer]
    if device in visited or not getattr(device, "floods_lldp", False):
        return []
    return [sender for other in device.ports
            if other is not peer and other.up
            for sender in lldp_senders(other, visited | {device})
            if sender.device not in visited]


class ForwardingState:
    """Paths of the frames, until something changes in the network."""

    def __init__(self, network):
        self.active = self._spanning_tree(network.switches)
        # For each device, the port of the others leading to it
        self.ways = {device: self._ways_to(device)
                     for device in network.devices if device.powered}
        self.rx_bps = {}
        self.tx_bps = {}
        for (source, target), bps in network.flows.items():
            for port in self.path(source, target):
                self.tx_bps[port] = self.tx_bps.get(port, 0) + bps
                self.rx_bps[port.peer] = self.rx_bps.get(port.peer, 0) + bps

    @staticmethod
    def _spanning_tree(switches):
        """Return the ports that are not blocked.

        The switch with the lowest MAC address is the root. Only the first
        port of a LAG carries traffic.
        """
        active = set()
        reached = set()
        for root in sorted(switches, key=lambda switch: switch.mac):
            if root in reached:
                continue
            reached.add(root)
            pending = [root]
            for switch in pending:
                for port in switch.ports:
                    if not port.up or port.peer.device in reached:
                        continue
                    active |= {port, port.peer}
                    if isinstance(port.peer.device, Switch):
                        reached.add(port.peer.device)
                        pending.append(port.peer.device)
        return active

    def _ways_to(self, target):
        ways = {}
        pending = [target]
        for device in pending:
            for port in device.ports:
                if port not in self.active:
                    continue
                other = port.peer.device
                if other is not target and other not in ways:
                    ways[other] = port.peer
                    pending.append(other)
        return ways

    def path(self, source, target):
        """Return the ports a frame is sent through."""
        ways = self.ways.get(target, {})
        ports = []
        device = source
        while device is not target:
            if device not in ways:
                return []
            ports.append(ways[device])
            device = ways[device].peer.device
        return ports


class Network:
    def __init__(self, clock=None):
        self.clock = clock or Clock()
        self.lock = threading.RLock()
        self.devices = []
        self.flows = {}
        self.agents = []
        self.agent_port = 0
        self.settled_at = self.clock()
        self._state = None
        self._mibs = {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        for agent in self.agents:
            agent.stop()

    @property
    def switches(self):
        return [d for d in self.devices if isinstance(d, Switch)]

    @property
    def monitored(self):
        return [s for s in self.switches if s.monitored]

    @property
    def state(self):
        if self._state is None:
            self._state = ForwardingState(self)
        return self._state

    @contextmanager
    def change(self):
        """Count the past traffic, then apply a change of the network."""
        with self.lock:
            for port, octets in self._pending_octets(self.state.rx_bps):
                port.rx_octets += octets
            for port, octets in self._pending_octets(self.state.tx_bps):
                port.tx_octets += octets
            self.settled_at = self.clock()
            yield
            self._state = None
            self._mibs = {}

    def _pending_octets(self, rates):
        elapsed = self.clock() - self.settled_at
        return [(port, int(bps * elapsed / 8)) for port, bps in rates.items()]

    def octets(self, port):
        """Return the octets received and sent by a port or a LAG."""
        rx, tx = 0, 0
        with self.lock:
            elapsed = self.clock() - self.settled_at
            for member in getattr(port, "members", [port]):
                rx += member.rx_octets + int(
                    self.state.rx_bps.get(member, 0) * elapsed / 8)
                tx += member.tx_octets + int(
                    self.state.tx_bps.get(member, 0) * elapsed / 8)
        return rx, tx

    def switch(self, name, kind=Switch, **options):
        number = len(self.switches) + 1
        options.setdefault("ip", f"127.83.0.{number}")
        switch = kind(self, name, bytes([2, 0, 0, 0, number, 0]), **options)
        with self.change():
            self.devices.append(switch)
        if switch.monitored:
            self._start_agent(switch)
        return switch

    def host(self, name, port, kind=Host, speed_mbps=1000, **options):
        number = len(self.devices) - len(self.switches) + 1
        options.setdefault("ip", f"10.0.0.{number}")
        host = kind(self, name, bytes([2, 0, 0, 1, 0, number]), **options)
        with self.change():
            self.devices.append(host)
        self.connect(port, host.ports[0], speed_mbps)
        return host

    def connect(self, a, b, speed_mbps=1000):
        for port in (a, b):
            if port.peer:
                raise ValueError(f"{port} is already connected")
        with self.change():
            a.peer, b.peer = b, a
            a.speed_mbps = b.speed_mbps = speed_mbps

    def disconnect(self, port):
        with self.change():
            port.peer.peer = None
            port.peer = None

    def power(self, device, on):
        with self.change():
            device.powered = on

    def traffic(self, source, target, mbps):
        """Set the traffic sent by a device to another one."""
        self.set_flows({(source, target): mbps * 1_000_000})

    def set_flows(self, flows):
        """Set the traffic, in b/s, of (source, target) pairs."""
        with self.change():
            self.flows.update(flows)

    def configure_snmp(self, directory):
        """Return the environment making net-snmp use the agents' port."""
        with open(os.path.join(directory, "snmp.conf"), "w",
                  encoding="utf-8") as f:
            f.write(f"defaultPort {self.agent_port}\n")
        return {"SNMPCONFPATH": str(directory),
                "SNMP_PERSISTENT_DIR": str(directory)}

    def _start_agent(self, switch):
        """Start an agent, all of them listening on the same UDP port."""
        for _ in range(BIND_ATTEMPTS):
            try:
                agent = Agent((switch.ip, self.agent_port),
                              lambda: self._mib(switch))
                break
            except OSError as e:
                if e.errno != errno.EADDRINUSE or self.agents:
                    raise
        self.agent_port = agent.server_address[1]
        self.agents.append(agent)
        agent.start()

    def _mib(self, switch):
        with self.lock:
            if not switch.powered:
                return None
            if switch not in self._mibs:
                objects = {}
                for build in switch.mibs:
                    objects.update(build(switch))
                self._mibs[switch] = Mib(objects)
            return self._mibs[switch]
