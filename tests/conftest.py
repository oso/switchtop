# SPDX-License-Identifier: GPL-2.0-or-later
import shutil
import time

import pytest
from observer import Observer, load_switchtop
from simnet import Network


class SimulatedTime:
    """Replacement of the time module, following the clock of a network."""

    def __init__(self, clock):
        self.monotonic = clock
        self.sleep = clock.advance

    def __getattr__(self, name):
        return getattr(time, name)


@pytest.fixture(scope="session")
def switchtop():
    missing = [tool for tool in ("snmpget", "snmpbulkwalk")
               if not shutil.which(tool)]
    if missing:
        pytest.exit(f"{', '.join(missing)} not found, install net-snmp",
                    returncode=1)
    return load_switchtop()


@pytest.fixture
def net(switchtop, monkeypatch):
    with Network() as network:
        monkeypatch.setattr(switchtop, "time", SimulatedTime(network.clock))
        # Do not send discovery probes on the real network
        monkeypatch.setattr(switchtop, "ubiquiti_ports", lambda host: ())
        yield network


@pytest.fixture
def snmp_port(net, tmp_path, monkeypatch):
    """Return a function making net-snmp use the UDP port of the agents."""
    def configure():
        for name, value in net.configure_snmp(tmp_path).items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    return configure


@pytest.fixture
def observe(switchtop, net, snmp_port):
    """Return a function polling the network once built.

    It polls twice, as the rates are known from the second time only.
    """
    def start():
        snmp_port()
        observer = Observer(switchtop, net)
        observer.poll()
        observer.poll()
        errors = {m.host: m.error for m in observer.monitors if m.error}
        assert not errors
        return observer
    return start
