# SPDX-License-Identifier: GPL-2.0-or-later
import mibs
import pytest
from demo import DEMOS, FLOW_LOAD, NETWORK_LOAD
from observer import Observer
from simnet import Switch


@pytest.mark.parametrize("name", DEMOS)
def test_demo(net, switchtop, snmp_port, name):
    DEMOS[name](net)
    snmp_port()
    observer = Observer(switchtop, net)
    observer.poll()
    observer.poll()
    assert ({m.host for m in observer.monitors if m.error}
            == {s.ip for s in net.monitored if not s.powered})
    assert {s.name for s in net.monitored if s.powered} <= set(
        observer.topology.labels)


@pytest.mark.parametrize("name", ["office", "ring", "campus"])
def test_demo_peak_load(net, name):
    """Many links get busy, but none beyond its speed."""
    DEMOS[name](net)
    peak = max(NETWORK_LOAD) * max(FLOW_LOAD)
    loads = {}
    for rates in (net.state.rx_bps, net.state.tx_bps):
        for port, bps in rates.items():
            load = peak * bps / (port.speed_mbps * 1_000_000)
            loads[port] = max(load, loads.get(port, 0))
    assert max(loads.values()) <= 1
    assert sum(load > 0.8 for load in loads.values()) >= len(loads) / 6


def test_other_views(net, switchtop, observe):
    switch = net.switch("switch", poe_budget_w=60, cpu_percent=7)
    phone = net.host("phone", switch[1], poe_w=5.4)
    net.traffic(phone, switch, 64)
    observer = observe()
    monitor, = observer.monitors
    assert (monitor.cpu_percent, monitor.poe_budget_w,
            monitor.poe_used_w) == (7, 60, 5)
    observer.view.mode = "poe"
    observer.poll()
    assert "on" in observer.screen[1] and "5.4 W" in observer.screen[1]
    observer.view.mode = "packets"
    observer.poll()
    observer.poll()
    assert monitor.ports[1].rate_sum("rx_ucast") == 10000


@pytest.mark.xfail(strict=True, reason="the end of the MIB replaces the last "
                                       "value of the column")
def test_column_at_the_end_of_the_mib(net, observe):
    net.switch("switch", port_count=2,
               mibs=[m for m in Switch.mibs if m != mibs.engine])
    monitor, = observe().monitors
    assert monitor.ports[2].alias == ""
