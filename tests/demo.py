#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Run switchtop on a simulated network.

usage: demo.py [--list | NETWORK] [switchtop options]
"""

import os
import random
import sys
import tempfile
import threading
import time

from observer import HostNames, load_switchtop
from simnet import JetStreamSwitch, Network, RouterOsSwitch, UnmanagedSwitch

REFRESH_SECONDS = 1
# Range of the load of the whole network, and of each flow on top of it
NETWORK_LOAD = (0.8, 1)
FLOW_LOAD = (0.8, 1.1)
DEMOS = {}


def demo(build):
    """Add a function building a network to the networks of the demo."""
    DEMOS[build.__name__] = build
    return build


def exchange(net, client, server, down_mbps, up_mbps):
    net.traffic(server, client, down_mbps)
    net.traffic(client, server, up_mbps)


@demo
def office(net):
    """Switches of several vendors, with a LAG, PoE and unmanaged switches."""
    core = net.switch("core", first_ifindex=49, routes=True, cpu_percent=12)
    floor1 = net.switch("floor1", poe_budget_w=120)
    floor2 = net.switch("floor2", RouterOsSwitch, poe_budget_w=60)
    lab = net.switch("lab", JetStreamSwitch)
    workshop = net.switch("workshop", monitored=False)
    desk = net.switch("desk", UnmanagedSwitch)

    core.aggregate(1, 2)
    floor1.aggregate(9, 10)
    net.connect(core[1], floor1[9])
    net.connect(core[2], floor1[10])
    net.connect(core[3], floor2[1])
    net.connect(core[4], lab[8])
    net.connect(core[5], workshop[1])
    net.connect(floor1[8], desk[1])

    core[10].alias = "Internet"
    router = net.host("router", core[10])
    nas = net.host("nas", core[9], speed_mbps=10000)
    backup = net.host("backup", core[8])
    exchange(net, nas, router, 400, 600)

    pc1, pc2, pc3 = (net.host(f"pc{n}", floor1[n]) for n in range(1, 4))
    exchange(net, pc1, nas, 150, 15)
    exchange(net, pc2, nas, 250, 15)
    exchange(net, pc3, nas, 400, 15)
    net.traffic(pc1, pc2, 600)
    net.traffic(pc2, pc3, 450)
    net.traffic(pc3, pc1, 700)
    laptops = [net.host(f"laptop{n}", desk[n]) for n in range(2, 5)]
    for n, laptop in enumerate(laptops, start=2):
        exchange(net, laptop, router, 12 * n, 2)
    net.traffic(pc1, laptops[0], 250)
    net.traffic(pc2, laptops[1], 300)
    phone = net.host("phone", floor1[5], speed_mbps=100, lldp=True,
                     poe_w=3.8)
    exchange(net, phone, router, 0.1, 0.1)

    for n in range(2, 5):
        camera = net.host(f"camera{n}", floor2[n], speed_mbps=100,
                          poe_w=2.1 * n)
        exchange(net, camera, nas, 0.2, 22 * n)
    exchange(net, net.host("screen", floor2[5]), nas, 650, 5)
    exchange(net, net.host("printer", lab[1], speed_mbps=100), nas, 60, 0.1)
    exchange(net, net.host("bench", lab[2]), backup, 500, 900)
    exchange(net, net.host("mill", workshop[2]), nas, 300, 450)


@demo
def ring(net):
    """Switches connected in a loop, with parallel links."""
    switches = [net.switch(f"ring{n}", routes=n == 1) for n in range(1, 6)]
    for left, right in zip(switches, switches[1:] + switches[:1]):
        net.connect(left[1], right[2])
    net.connect(switches[0][3], switches[1][3])
    hosts = [net.host(f"host{n}", switch[8])
             for n, switch in enumerate(switches, start=1)]
    for client in hosts[1:]:
        exchange(net, client, hosts[0], 225, 30)
    _, host2, host3, host4, host5 = hosts
    exchange(net, host2, host3, 600, 450)
    exchange(net, host5, host4, 250, 650)
    net.traffic(host2, host5, 400)


@demo
def outage(net):
    """A switch that does not answer."""
    core = net.switch("core", routes=True)
    access = [net.switch(f"access{n}") for n in range(1, 4)]
    for n, switch in enumerate(access, start=1):
        net.connect(core[n], switch[10])
    server = net.host("server", core[8])
    for n, switch in enumerate(access, start=1):
        exchange(net, net.host(f"pc{n}", switch[1]), server, 250 * n, 10)
    net.power(access[2], False)


@demo
def campus(net):
    """Two dozen switches, some of them without LLDP."""
    core = net.switch("core", routes=True, port_count=24)
    server = net.host("server", core[24], speed_mbps=10000)
    for building in range(1, 6):
        distribution = net.switch(f"building{building}", port_count=24)
        net.connect(core[building], distribution[24], speed_mbps=10000)
        for floor in range(1, 5):
            access = net.switch(f"b{building}-floor{floor}",
                                lldp=floor != 4)
            net.connect(distribution[floor], access[10])
            pcs = [net.host(f"b{building}f{floor}pc{n}", access[n])
                   for n in range(1, 4)]
            for n, pc in enumerate(pcs, start=1):
                exchange(net, pc, server, 25 * building * n, 1)
            net.traffic(pcs[0], pcs[1], 120 * building)
            net.traffic(pcs[2], pcs[0], 150 * building)


def vary_traffic(net, stopped):
    nominal = dict(net.flows)
    while not stopped.wait(REFRESH_SECONDS):
        load = random.uniform(*NETWORK_LOAD)
        net.set_flows({pair: bps * load * random.uniform(*FLOW_LOAD)
                       for pair, bps in nominal.items()})


def run(build, options):
    switchtop = load_switchtop()
    stopped = threading.Event()
    with (tempfile.TemporaryDirectory(prefix="switchtop-demo-") as directory,
          Network(time.monotonic) as net):
        build(net)
        os.environ.update(net.configure_snmp(directory),
                          XDG_CONFIG_HOME=directory)
        resolver = switchtop.Resolver
        switchtop.Resolver = lambda enabled: (HostNames(net) if enabled
                                              else resolver(False))
        # Do not send discovery probes on the real network
        switchtop.ubiquiti_ports = lambda host: ()
        sys.argv = ["switchtop", *(s.ip for s in net.monitored),
                    "--view", "topology",
                    "--interval", str(REFRESH_SECONDS), *options]
        threading.Thread(target=vary_traffic, args=(net, stopped),
                         daemon=True).start()
        try:
            switchtop.main()
        finally:
            stopped.set()


def main():
    options = sys.argv[1:]
    if options == ["--list"]:
        for name, build in DEMOS.items():
            print(f"{name:10}{build.__doc__}")
        return
    name = "office"
    if options and not options[0].startswith("-"):
        name = options.pop(0)
    if name not in DEMOS:
        sys.exit(f"demo.py: unknown network '{name}' "
                 f"(choose from {', '.join(DEMOS)})")
    run(DEMOS[name], options)


if __name__ == "__main__":
    main()
