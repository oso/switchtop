# SPDX-License-Identifier: GPL-2.0-or-later
"""Minimal SNMPv2c agent serving a dictionary of OIDs over UDP."""

import socketserver
import threading
from bisect import bisect_right

INTEGER = 0x02
OCTET_STRING = 0x04
NULL = 0x05
OBJECT_ID = 0x06
SEQUENCE = 0x30
COUNTER32 = 0x41
GAUGE32 = 0x42
TIME_TICKS = 0x43
COUNTER64 = 0x46
NO_SUCH_OBJECT = 0x80
END_OF_MIB_VIEW = 0x82
GET = 0xa0
GET_NEXT = 0xa1
RESPONSE = 0xa2
GET_BULK = 0xa5

VERSION_2C = 1


class Counter32(int):
    tag = COUNTER32


class Counter64(int):
    tag = COUNTER64


class Gauge32(int):
    tag = GAUGE32


class TimeTicks(int):
    tag = TIME_TICKS


def parse_oid(text):
    return tuple(int(number) for number in text.strip(".").split("."))


def encode(tag, content):
    size = len(content)
    if size < 0x80:
        return bytes([tag, size]) + content
    length = size.to_bytes((size.bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(length)]) + length + content


def encode_int(value, tag=INTEGER):
    return encode(tag, value.to_bytes(value.bit_length() // 8 + 1, "big",
                                      signed=True))


def encode_oid(oid):
    content = bytearray()
    for number in (oid[0] * 40 + oid[1], *oid[2:]):
        septets = [number & 0x7f]
        while number := number >> 7:
            septets.append(0x80 | number & 0x7f)
        content += bytes(reversed(septets))
    return encode(OBJECT_ID, bytes(content))


def encode_value(value):
    """Encode an int, a str, bytes or an OID given as a tuple."""
    if isinstance(value, int):
        return encode_int(value, getattr(value, "tag", INTEGER))
    if isinstance(value, tuple):
        return encode_oid(value)
    return encode(OCTET_STRING,
                  value.encode() if isinstance(value, str) else value)


def decode(data):
    """Return the tag and content of the first element, and what follows."""
    tag, size, start = data[0], data[1], 2
    if size & 0x80:
        start += size & 0x7f
        size = int.from_bytes(data[2:start], "big")
    return tag, data[start:start + size], data[start + size:]


def decode_all(data):
    elements = []
    while data:
        tag, content, data = decode(data)
        elements.append((tag, content))
    return elements


def decode_int(content):
    return int.from_bytes(content, "big", signed=True)


def decode_oid(content):
    numbers = []
    number = 0
    for byte in content:
        number = number << 7 | byte & 0x7f
        if not byte & 0x80:
            numbers.append(number)
            number = 0
    first = min(numbers[0] // 40, 2)
    return (first, numbers[0] - first * 40, *numbers[1:])


class Mib:
    """Objects sorted by OID, a callable value being read at each request."""

    def __init__(self, objects):
        self.objects = objects
        self.oids = sorted(objects)

    def get(self, oid):
        if oid not in self.objects:
            return oid, encode(NO_SUCH_OBJECT, b"")
        value = self.objects[oid]
        return oid, encode_value(value() if callable(value) else value)

    def get_next(self, oid):
        position = bisect_right(self.oids, oid)
        if position == len(self.oids):
            return oid, encode(END_OF_MIB_VIEW, b"")
        return self.get(self.oids[position])

    def get_bulk(self, oids, non_repeaters, repetitions):
        found = [self.get_next(oid) for oid in oids[:non_repeaters]]
        row = oids[non_repeaters:]
        for _ in range(repetitions):
            bindings = [self.get_next(oid) for oid in row]
            found += bindings
            following = [oid for oid, _ in bindings]
            if following == row:
                break
            row = following
        return found


def respond(request, community, mib):
    """Return the response to a request, or None to ignore it."""
    _, message, _ = decode(request)
    (_, version), (_, name), (kind, pdu) = decode_all(message)
    if decode_int(version) != VERSION_2C or name.decode() != community:
        return None
    (_, request_id), (_, first), (_, second), (_, bindings) = decode_all(pdu)
    oids = [decode_oid(decode(binding)[1])
            for _, binding in decode_all(bindings)]
    if kind == GET:
        found = [mib.get(oid) for oid in oids]
    elif kind == GET_NEXT:
        found = [mib.get_next(oid) for oid in oids]
    elif kind == GET_BULK:
        found = mib.get_bulk(oids, decode_int(first), decode_int(second))
    else:
        return None
    content = b"".join(encode(SEQUENCE, encode_oid(oid) + value)
                       for oid, value in found)
    response = encode(RESPONSE, encode(INTEGER, request_id) + encode_int(0)
                      + encode_int(0) + encode(SEQUENCE, content))
    return encode(SEQUENCE, encode_int(VERSION_2C)
                  + encode(OCTET_STRING, name) + response)


class Agent(socketserver.UDPServer):
    """SNMP agent asking read_mib() for its Mib at each request.

    An agent whose read_mib() returns None does not answer.
    """

    def __init__(self, address, read_mib, community="public"):
        super().__init__(address, AgentHandler)
        self.read_mib = read_mib
        self.community = community
        self.thread = threading.Thread(target=self.serve_forever,
                                       args=(0.01,), daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.shutdown()
        self.thread.join()
        self.server_close()


class AgentHandler(socketserver.BaseRequestHandler):
    def handle(self):
        request, sock = self.request
        mib = self.server.read_mib()
        if mib is None:
            return
        response = respond(request, self.server.community, mib)
        if response is not None:
            sock.sendto(response, self.client_address)
