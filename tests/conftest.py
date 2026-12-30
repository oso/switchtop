# SPDX-License-Identifier: GPL-2.0-or-later
import importlib.util
import shutil
import sys
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest
from observer import Observer
from simnet import Network

SCRIPT = Path(__file__).resolve().parent.parent / "switchtop"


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
    loader = SourceFileLoader("switchtop", str(SCRIPT))
    spec = importlib.util.spec_from_loader("switchtop", loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules["switchtop"] = module
    sys.dont_write_bytecode, saved = True, sys.dont_write_bytecode
    loader.exec_module(module)
    sys.dont_write_bytecode = saved
    return module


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
        (tmp_path / "snmp.conf").write_text(
            f"defaultPort {net.agent_port}\n", encoding="utf-8")
        monkeypatch.setenv("SNMPCONFPATH", str(tmp_path))
        monkeypatch.setenv("SNMP_PERSISTENT_DIR", str(tmp_path))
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
