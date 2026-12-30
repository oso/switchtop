# SPDX-License-Identifier: GPL-2.0-or-later
import json
import random
import sys
import threading
import urllib.request

import mibs
import pytest
from observer import Load, inferred, link
from simnet import JetStreamSwitch, RouterOsSwitch, Switch, UnmanagedSwitch

NO_LLDP = {"lldp": False}


def links(*expected):
    return sorted(expected, key=str)


def test_single_switch(net, observe):
    net.switch("core")
    topology = observe().topology
    assert topology.labels == ["core"]
    assert topology.links == []


def test_lldp_star(net, observe):
    core = net.switch("core")
    for n in range(1, 4):
        net.connect(core[n], net.switch(f"access{n}")[8])
    topology = observe().topology
    assert topology.links == links(
        link("core", "gi1", "gi8", "access1"),
        link("core", "gi2", "gi8", "access2"),
        link("core", "gi3", "gi8", "access3"))
    assert topology.roots == ["core"]


def test_most_central_switch_is_the_root(net, observe):
    chain = [net.switch(f"sw{n}") for n in range(1, 6)]
    for left, right in zip(chain, chain[1:]):
        net.connect(left[2], right[1])
    assert observe().topology.roots == ["sw3"]


def test_separate_networks(net, observe):
    switches = [net.switch(f"sw{n}") for n in range(1, 5)]
    net.connect(switches[0][1], switches[1][1])
    net.connect(switches[2][1], switches[3][1])
    topology = observe().topology
    assert topology.links == links(link("sw1", "gi1", "gi1", "sw2"),
                                   link("sw3", "gi1", "gi1", "sw4"))
    assert topology.roots == ["sw1", "sw3"]


def test_loop(net, observe):
    a, b, c = (net.switch(name) for name in "abc")
    net.connect(a[1], b[1])
    net.connect(b[2], c[2])
    net.connect(c[1], a[2])
    observer = observe()
    assert observer.topology.links == links(link("a", "gi1", "gi1", "b"),
                                            link("b", "gi2", "gi2", "c"),
                                            link("a", "gi2", "gi1", "c"))
    assert observer.topology.closing_loops == [{"b", "c"}]
    assert sum("↺" in line for line in observer.screen) == 1


@pytest.mark.parametrize("options", [
    {},
    {"lldp_port_id": "mac", "lldp_port_descr": False},
    {"lldp_port_id": "local", "lldp_port_descr": False},
    {"lldp_port_id": "local", "lldp_port_descr": False, "first_ifindex": 49},
], ids=str)
def test_parallel_links(net, observe, options):
    a, b = net.switch("a", **options), net.switch("b", **options)
    net.connect(a[1], b[4])
    net.connect(a[2], b[3])
    observer = observe()
    assert observer.topology.links == links(link("a", "gi1", "gi4", "b"),
                                            link("a", "gi2", "gi3", "b"))
    assert len(observer.screen) == 3


@pytest.mark.parametrize("options, inferred_link", [({}, False),
                                                    (NO_LLDP, True)])
def test_lag(net, observe, options, inferred_link):
    a, b = net.switch("a", **options), net.switch("b", **options)
    a.aggregate(1, 2)
    b.aggregate(3, 4)
    net.connect(a[1], b[3])
    net.connect(a[2], b[4])
    net.host("pc", b[1])
    topology = observe().topology
    uplinks = ([inferred("a", "Po1", "Po1", "b")] if inferred_link else
               [link("a", "gi1", "gi3", "b"), link("a", "gi2", "gi4", "b")])
    assert topology.links == links(
        *uplinks, link("b", "gi1", "", "02:00:00:01:00:01"))


@pytest.mark.parametrize("options", [
    {"lldp_port_id": "mac"},
    {"lldp_port_id": "local"},
    {"first_ifindex": 49},
    {"first_ifindex": 49, "lldp_by_ifindex": True, "lldp_port_id": "mac"},
    {"first_ifindex": 49, "lldp_port_id": "mac", "lldp_port_descr": False},
    {"lldp_port_id": "local", "lldp_port_descr": False},
], ids=str)
def test_lldp_variants(net, observe, options):
    a, b = net.switch("a", **options), net.switch("b", **options)
    net.connect(a[2], b[7])
    assert observe().topology.links == [link("a", "gi2", "gi7", "b")]


@pytest.mark.parametrize("address_length", [True, False])
def test_neighbors_found_by_address(net, observe, address_length):
    """Switches may have the same name, and lack the LLDP MIB."""
    core = net.switch("core", lldp_address_length=address_length)
    for n in (1, 2):
        switch = net.switch("switch",
                            lldp_chassis_mac=bytes([2, 0, 0, 9, 9, n]),
                            mibs=[m for m in Switch.mibs if m != mibs.lldp])
        net.connect(core[n], switch[n + 6])
    assert observe().topology.links == links(
        link("core", "gi1", "gi7", "switch"),
        link("core", "gi2", "gi8", "switch"))


def test_vendors(net, observe):
    core = net.switch("core", first_ifindex=49)
    routeros = net.switch("routeros", RouterOsSwitch)
    jetstream = net.switch("jetstream", JetStreamSwitch)
    net.connect(core[1], routeros[2])
    net.connect(core[2], jetstream[8])
    assert observe().topology.links == links(
        link("core", "gi1", "ether2", "routeros"),
        inferred("core", "gi2", "port 8", "jetstream"))


def test_no_lldp_chain(net, observe):
    chain = [net.switch(f"sw{n}", **NO_LLDP) for n in range(1, 5)]
    for left, right in zip(chain, chain[1:]):
        net.connect(left[2], right[1])
    assert observe().topology.links == links(
        inferred("sw1", "gi2", "gi1", "sw2"),
        inferred("sw2", "gi2", "gi1", "sw3"),
        inferred("sw3", "gi2", "gi1", "sw4"))


def test_no_lldp_silent_switch(net, observe):
    """A switch whose MAC address is not learned is placed by its hosts."""
    core = net.switch("core", **NO_LLDP)
    quiet = net.switch("quiet", silent=True, **NO_LLDP)
    net.connect(core[1], quiet[8])
    net.host("pc", quiet[1])
    assert observe().topology.links == links(
        inferred("core", "gi1", "gi8", "quiet"),
        link("quiet", "gi1", "", "02:00:00:01:00:01"))


def test_switch_behind_unmonitored_lldp_neighbor(net, observe):
    core = net.switch("core")
    middle = net.switch("middle", monitored=False)
    far = net.switch("far", **NO_LLDP)
    net.connect(core[1], middle[1])
    net.connect(middle[2], far[8])
    topology = observe().topology
    assert topology.links == links(
        link("core", "gi1", "GigabitEthernet1", "middle"),
        inferred("middle", "", "gi8", "far"))
    assert topology.node("middle")["kind"] == "neighbor"


def test_lag_to_unmonitored_lldp_neighbor(net, observe):
    core = net.switch("core")
    other = net.switch("other", monitored=False)
    core.aggregate(1, 2)
    other.aggregate(1, 2)
    net.connect(core[1], other[1])
    net.connect(core[2], other[2])
    net.host("pc", other[3])
    assert observe().topology.links == links(
        link("core", "gi1", "GigabitEthernet1", "other"),
        link("core", "gi2", "GigabitEthernet2", "other"))


def test_unmanaged_switch_forwarding_lldp(net, observe):
    a, b = net.switch("a"), net.switch("b")
    middle = net.switch("middle", UnmanagedSwitch)
    net.connect(a[1], middle[1])
    net.connect(b[2], middle[2])
    assert observe().topology.links == [link("a", "gi1", "gi2", "b")]


def test_hosts(net, observe):
    core = net.switch("core", routes=True)
    access = net.switch("access")
    unmanaged = net.switch("desk", UnmanagedSwitch)
    net.connect(core[1], access[8])
    net.connect(access[2], unmanaged[1])
    net.host("server", core[2])
    net.host("printer", access[1])
    net.host("silent", access[3], silent=True)
    for n in range(2, 5):
        net.host(f"pc{n}", unmanaged[n])
    observer = observe()
    topology = observer.topology
    assert topology.links == links(
        link("core", "gi1", "gi8", "access"),
        link("core", "gi2", "", "server"),
        link("access", "gi1", "", "printer"),
        link("access", "gi2", "", "3 devices"))
    assert topology.node("printer")["details"] == ["10.0.0.2",
                                                   "02:00:00:01:00:02"]
    assert topology.node("3 devices")["details"] == [
        f"pc{n} - 10.0.0.{n + 2} - 02:00:00:01:00:{n + 2:02x}"
        for n in range(2, 5)]
    observer.view.show_hosts = False
    assert len(observer.screen) == 2


def test_lldp_host(net, observe):
    net.host("phone", net.switch("core")[4], lldp=True)
    topology = observe().topology
    assert topology.links == [link("core", "gi4", "eth0", "phone")]
    assert topology.node("phone")["kind"] == "neighbor"


@pytest.mark.parametrize("options", [{}, NO_LLDP], ids=["lldp", "no lldp"])
def test_loads(net, observe, options):
    core = net.switch("core", routes=True, **options)
    access = net.switch("access", **options)
    net.connect(core[1], access[8])
    server = net.host("server", core[2])
    pc = net.host("pc", access[1])
    net.traffic(server, pc, 600)
    net.traffic(pc, server, 25)
    topology = observe().topology
    down = Load("1G", "600.0 Mb/s", "25.0 Mb/s")
    up = Load("1G", "25.0 Mb/s", "600.0 Mb/s")
    assert topology.loads("core", "access") == [down]
    assert topology.loads("access", "pc") == [down]
    assert topology.loads("core", "server") == [up]


def test_link_speeds(net, observe):
    a, b = net.switch("a", **NO_LLDP), net.switch("b", **NO_LLDP)
    a.aggregate(1, 2)
    b.aggregate(1, 2)
    net.connect(a[1], b[1], speed_mbps=10000)
    net.connect(a[2], b[2], speed_mbps=10000)
    net.host("camera", b[3], speed_mbps=100)
    topology = observe().topology
    assert topology.loads("a", "b") == [Load("20G", "0 b/s", "0 b/s")]
    assert topology.loads("b", "02:00:00:01:00:01") == [
        Load("100M", "0 b/s", "0 b/s")]


def test_moved_cable(net, observe):
    a, b, c = (net.switch(name) for name in "abc")
    net.connect(a[1], b[1])
    net.connect(b[2], c[1])
    observer = observe()
    assert observer.topology.links == links(link("a", "gi1", "gi1", "b"),
                                            link("b", "gi2", "gi1", "c"))
    net.disconnect(c[1])
    net.connect(a[5], c[1])
    observer.refresh()
    assert observer.topology.links == links(link("a", "gi1", "gi1", "b"),
                                            link("a", "gi5", "gi1", "c"))


def test_switch_powered_off(net, observe):
    a, b = net.switch("a"), net.switch("b")
    net.connect(a[1], b[1])
    observer = observe()
    net.power(b, False)
    observer.refresh()
    topology = observer.topology
    assert topology.node("b")["error"]
    assert not topology.node("a")["error"]


@pytest.mark.parametrize("lldp_ratio", [1, 0.5, 0])
@pytest.mark.parametrize("seed", range(5))
def test_random_tree(net, observe, seed, lldp_ratio):
    """Any tree is found, exactly, from LLDP or the forwarding tables."""
    rng = random.Random(seed)
    switches = []
    expected = []
    for n in range(1, 9):
        switch = net.switch(f"sw{n}", lldp=rng.random() < lldp_ratio)
        if switches:
            port = rng.choice([p for s in switches for p in s.ports
                               if not p.peer])
            uplink = rng.choice(switch.ports)
            net.connect(port, uplink)
            expected.append(link(
                port.device.name, port.name, uplink.name, switch.name,
                inferred=not (switch.lldp and port.device.lldp)))
        switches.append(switch)
    assert observe().topology.links == links(*expected)


def test_new_mib(net, observe):
    """An option or a MIB can be overridden by a kind of switch."""
    def misnamed(switch):
        return {(1, 3, 6, 1, 2, 1, 1, 5, 0): "renamed"}

    class RenamedSwitch(Switch):
        mibs = (*Switch.mibs, misnamed)

    net.switch("original", RenamedSwitch)
    assert observe().topology.labels == ["renamed"]


def test_batch_output(net, switchtop, snmp_port, monkeypatch, capsys):
    core, access = net.switch("core"), net.switch("access")
    net.connect(core[1], access[8])
    pc = net.host("pc", access[1])
    net.traffic(core, pc, 100)
    snmp_port()
    monkeypatch.setattr(sys, "argv", ["switchtop", "-b", "-N", "-V",
                                      "topology", core.ip, access.ip])
    switchtop.main()
    lines = [line.split() for line in capsys.readouterr().out.splitlines()]
    assert lines[1:] == [
        ["NODE", "PORTS", "SPEED", "TO", "FROM", "ADDRESS"],
        ["access", access.ip],
        ["├─", "02:00:00:01:00:01", "gi1", "1G", "100.0", "Mb/s", "0",
         "b/s"],
        ["└─", "core", "gi8", "-", "gi1", "1G", "0", "b/s", "100.0",
         "Mb/s", core.ip]]


def test_web_api(net, observe, switchtop):
    a, b = net.switch("a"), net.switch("b")
    net.connect(a[1], b[2])
    observer = observe()
    switches = switchtop.SwitchSet(None, [], None)
    switches.given = observer.monitors
    with switchtop.WebServer(("127.0.0.1", 0), switches, observer.view,
                             switchtop.web_directory()) as server:
        threading.Thread(target=server.serve_forever, args=(0.01,),
                         daemon=True).start()
        url = f"{server.url}api/status?view=topology"
        with urllib.request.urlopen(url, timeout=5) as response:
            status = json.load(response)
        server.shutdown()
    assert {k: status[k] for k in ("nodes", "edges")} == (
        observer.topology.graph)
