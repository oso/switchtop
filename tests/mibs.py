# SPDX-License-Identifier: GPL-2.0-or-later
"""Objects served by the SNMP agent of a simulated switch.

Each function returns the values of some MIB tables, by OID. They are listed
in the mibs attribute of the switches: to simulate another MIB, write another
function and add it there.
"""

from snmpagent import Counter64, Gauge32, TimeTicks, parse_oid

SYSTEM = parse_oid("1.3.6.1.2.1.1")
IF_ENTRY = parse_oid("1.3.6.1.2.1.2.2.1")
IF_X_ENTRY = parse_oid("1.3.6.1.2.1.31.1.1.1")
IP_NET_TO_MEDIA_ENTRY = parse_oid("1.3.6.1.2.1.4.22.1")
DOT1D_BASE = parse_oid("1.3.6.1.2.1.17.1")
DOT1Q_TP_FDB_ENTRY = parse_oid("1.3.6.1.2.1.17.7.1.2.2.1")
DOT3AD_AGG_PORT_ENTRY = parse_oid("1.2.840.10006.300.43.1.2.1.1")
LLDP_LOCAL = parse_oid("1.0.8802.1.1.2.1.3")
LLDP_REMOTE = parse_oid("1.0.8802.1.1.2.1.4")
NET_SNMP_OBJECT_ID = parse_oid("1.3.6.1.4.1.8072.3.2.10")

VLAN = 1
VLAN_IFINDEX = 3000
IF_TYPE_L2_VLAN = 135
STATUS_UP = 1
STATUS_DOWN = 2
FDB_STATUS_LEARNED = 3
FDB_STATUS_SELF = 4
CHASSIS_ID_MAC = 4
PORT_ID_SUBTYPES = {"mac": 3, "name": 5, "local": 7}
ADDRESS_FAMILY_IPV4 = 1
ADDRESS_IF_SUBTYPE_IFINDEX = 2


def system(switch):
    return {
        (*SYSTEM, 1, 0): f"Simulated {type(switch).__name__}",
        (*SYSTEM, 2, 0): NET_SNMP_OBJECT_ID,
        (*SYSTEM, 3, 0): lambda: TimeTicks(switch.network.clock() * 100),
        (*SYSTEM, 5, 0): switch.name,
    }


def interfaces(switch):
    def octets(port, direction):
        return lambda: Counter64(switch.network.octets(port)[direction])

    def add(index, name, descr, if_type, mac, up):
        objects.update({
            (*IF_ENTRY, 1, index): index,
            (*IF_ENTRY, 2, index): descr,
            (*IF_ENTRY, 3, index): if_type,
            (*IF_ENTRY, 6, index): mac,
            (*IF_ENTRY, 8, index): STATUS_UP if up else STATUS_DOWN,
            (*IF_X_ENTRY, 1, index): name})

    objects = {}
    for port in switch.interfaces:
        i = port.ifindex
        add(i, port.name, port.descr, port.if_type, port.mac, port.up)
        objects.update({
            (*IF_X_ENTRY, 6, i): octets(port, 0),
            (*IF_X_ENTRY, 10, i): octets(port, 1),
            (*IF_X_ENTRY, 15, i): Gauge32(switch.speed_mbps if port.up
                                          else 0),
            (*IF_X_ENTRY, 18, i): port.alias})
    add(VLAN_IFINDEX, f"vlan{VLAN}", f"vlan{VLAN}", IF_TYPE_L2_VLAN,
        switch.mac, True)
    return objects


def lags(switch):
    return {(*DOT3AD_AGG_PORT_ENTRY, 13, port.ifindex):
            port.lag.ifindex if port.lag else 0 for port in switch.ports}


def bridge(switch):
    return {(*DOT1D_BASE, 1, 0): switch.mac,
            **{(*DOT1D_BASE, 4, 1, 2, port.number): port.ifindex
               for port in switch.interfaces}}


def forwarding(switch):
    entries = {switch.mac: (0, FDB_STATUS_SELF)}
    for mac, port in switch.forwarding_table.items():
        entries[mac] = (port.number, FDB_STATUS_LEARNED)
    return {(*DOT1Q_TP_FDB_ENTRY, column, VLAN, *mac): value
            for mac, values in entries.items()
            for column, value in enumerate(values, start=2)}


def arp(switch):
    if not switch.routes:
        return {}
    return {(*IP_NET_TO_MEDIA_ENTRY, 2, VLAN_IFINDEX, *parse_oid(device.ip)):
            device.mac
            for device in switch.network.devices
            if device is not switch and device.ip and not device.silent
            and device.powered}


def lldp_port_id(port):
    kind = getattr(port.device, "lldp_port_id", "mac")
    return (PORT_ID_SUBTYPES[kind],
            {"mac": port.mac, "name": port.name,
             "local": str(port.ifindex)}[kind])


def lldp_port_descr(port):
    return port.descr if getattr(port.device, "lldp_port_descr", True) else ""


def lldp_chassis_mac(device):
    return getattr(device, "lldp_chassis_mac", None) or device.mac


def lldp(switch):
    if not switch.lldp:
        return {}

    def number(port):
        return port.ifindex if switch.lldp_by_ifindex else port.number

    objects = {(*LLDP_LOCAL, 1, 0): CHASSIS_ID_MAC,
               (*LLDP_LOCAL, 2, 0): lldp_chassis_mac(switch),
               (*LLDP_LOCAL, 3, 0): switch.name}
    for port in switch.ports:
        subtype, port_id = lldp_port_id(port)
        objects.update({
            (*LLDP_LOCAL, 7, 1, 2, number(port)): subtype,
            (*LLDP_LOCAL, 7, 1, 3, number(port)): port_id,
            (*LLDP_LOCAL, 7, 1, 4, number(port)): lldp_port_descr(port)})
    for n, (port, remote) in enumerate(switch.lldp_neighbors, start=1):
        key = (0, number(port), n)
        subtype, port_id = lldp_port_id(remote)
        columns = (CHASSIS_ID_MAC, lldp_chassis_mac(remote.device),
                   subtype, port_id, lldp_port_descr(remote),
                   remote.device.name)
        objects.update({(*LLDP_REMOTE, 1, 1, column, *key): value
                        for column, value in enumerate(columns, start=4)})
        if remote.device.ip:
            address = parse_oid(remote.device.ip)
            if switch.lldp_address_length:
                address = (len(address), *address)
            objects[(*LLDP_REMOTE, 2, 1, 3, *key, ADDRESS_FAMILY_IPV4,
                     *address)] = ADDRESS_IF_SUBTYPE_IFINDEX
    return objects
