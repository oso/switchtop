# SPDX-License-Identifier: GPL-2.0-or-later
"""What switchtop shows of a simulated network."""

import importlib.util
import sys
from dataclasses import dataclass
from importlib.machinery import SourceFileLoader
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "switchtop"


def load_switchtop():
    """Import the switchtop script, without leaving bytecode next to it."""
    loader = SourceFileLoader("switchtop", str(SCRIPT))
    spec = importlib.util.spec_from_loader("switchtop", loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules["switchtop"] = module
    sys.dont_write_bytecode, saved = True, sys.dont_write_bytecode
    loader.exec_module(module)
    sys.dont_write_bytecode = saved
    return module


@dataclass(frozen=True)
class Link:
    """A link of the topology, equal to the same one seen from its other end.

    The ends are (node label, port name) pairs.
    """
    ends: tuple
    inferred: bool = False


def link(node, port, other_port, other, inferred=False):
    """Describe a link, as in link("core", "gi1", "gi8", "access")."""
    return Link(tuple(sorted([(node, port), (other, other_port)])), inferred)


def inferred(node, port, other_port, other):
    return link(node, port, other_port, other, inferred=True)


@dataclass(frozen=True)
class Load:
    speed: str
    sent: str
    received: str


class ObservedTopology:
    def __init__(self, graph):
        self.graph = graph
        self.nodes = {node["id"]: node for node in graph["nodes"]}

    def _links(self):
        for edge in self.graph["edges"]:
            source = self.nodes[edge["source"]]["label"]
            target = self.nodes[edge["target"]]["label"]
            for item in edge["links"]:
                yield source, target, item

    @property
    def links(self):
        """The links, sorted: a link shown twice is there twice."""
        return sorted((link(source, item["source_port"], item["target_port"],
                            target, item["inferred"])
                       for source, target, item in self._links()), key=str)

    @property
    def labels(self):
        return sorted(node["label"] for node in self.nodes.values())

    @property
    def roots(self):
        return [node["label"] for node in self.nodes.values()
                if node["depth"] == 0]

    @property
    def closing_loops(self):
        """The pairs of nodes whose links are left out of the trees."""
        return [{self.nodes[edge["source"]]["label"],
                 self.nodes[edge["target"]]["label"]}
                for edge in self.graph["edges"] if not edge["in_tree"]]

    def node(self, label):
        found, = [n for n in self.nodes.values() if n["label"] == label]
        return found

    def loads(self, node, other):
        """Return the load of the links from a node to another one."""
        loads = []
        for source, target, item in self._links():
            if (source, target) == (node, other):
                loads.append(Load(item["speed"], item["forward"],
                                  item["backward"]))
            elif (source, target) == (other, node):
                loads.append(Load(item["speed"], item["backward"],
                                  item["forward"]))
        return loads


class HostNames:
    """Resolver of the names of the simulated hosts."""

    def __init__(self, network):
        self.network = network

    def lookup(self, ip):
        return next((d.name for d in self.network.devices
                     if ip and d.ip == ip), "")


class Observer:
    """switchtop, monitoring the switches of a simulated network."""

    def __init__(self, switchtop, network):
        self.switchtop = switchtop
        self.network = network
        self.view = switchtop.View(interval=2, show_all=False,
                                   mode="topology")
        self.monitors = [
            switchtop.Monitor(
                switchtop.Snmp(switch.ip, switchtop.Credentials(), 1, 0),
                HostNames(network), switch.ip, physical_ports=())
            for switch in network.monitored]

    def poll(self, elapsed=2):
        self.network.clock.advance(elapsed)
        self.switchtop.poll_all(self.monitors, self.view)

    def refresh(self):
        """Poll late enough for the changes of the network to be seen."""
        self.poll(self.switchtop.STATIC_REFRESH_SECONDS + 1)

    @property
    def topology(self):
        return ObservedTopology(
            self.switchtop.Topology(self.monitors, self.view).build())

    @property
    def screen(self):
        return [self._line(row) for row in
                self.switchtop.screen_rows(self.monitors, self.view)]

    def _line(self, row):
        if row is None:
            return ""
        if isinstance(row, self.switchtop.SwitchRow):
            return row.text
        return self.switchtop.port_line(row, self.view).rstrip()
