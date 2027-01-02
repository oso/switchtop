# SPDX-License-Identifier: GPL-2.0-or-later
import json
import threading
import urllib.request

import pytest

MBPS = 1_000_000


@pytest.fixture
def traffic(net):
    """A switch receiving 80 Mb/s on its first port."""
    switch = net.switch("switch")
    pc = net.host("pc", switch[1])
    net.traffic(pc, switch, 80)
    return switch, pc


def test_rates_between_samples(switchtop):
    history = switchtop.TrafficHistory()
    for now, rx, tx in [(10, 500, 0), (12, 700, 100), (14, 700, 300)]:
        history.add(now, (rx, tx))
    assert history.rates([8, 10, 12, 14, 16]) == [
        (None, None), (800, 400), (0, 800), (None, None)]
    assert history.rates([11, 13]) == [(400, 600)]


def test_no_rate_before_the_second_sample(switchtop):
    history = switchtop.TrafficHistory()
    assert history.rates([0, 1, 2]) == [(None, None)] * 2
    history.add(1, (500, 500))
    assert history.rates([0, 1, 2]) == [(None, None)] * 2


def test_counters_reset(switchtop):
    """The octets counted since the reset are the only ones known."""
    history = switchtop.TrafficHistory()
    for now, octets in [(0, 10**12), (1, 10**12 + 50), (2, 25), (3, 75)]:
        history.add(now, (octets, 0))
    assert [rx for rx, _ in history.rates([0, 1, 2, 3])] == [400, 200, 400]


def test_old_samples_are_dropped(switchtop):
    history = switchtop.TrafficHistory()
    for now in range(0, 3 * switchtop.HISTORY_SECONDS, 10):
        history.add(now, (now * 10, now * 20))
    assert len(history.times) == switchtop.HISTORY_SECONDS / 10 + 1
    assert all(len(total) == len(history.times) for total in history.totals)
    assert history.rates([now - 3600, now]) == [(80, 160)]


def test_history_follows_the_traffic(net, traffic, observe):
    switch, pc = traffic
    observer = observe()
    port = observer.monitors[0].ports[1]
    changed_at = net.clock()
    net.traffic(pc, switch, 40)
    observer.poll(10)
    before, after = port.history.rates(
        [changed_at - 2, changed_at, changed_at + 2])
    assert before == pytest.approx((80 * MBPS, 0), rel=1e-3)
    assert after == pytest.approx((40 * MBPS, 0), rel=1e-3)


def test_screen(net, switchtop, traffic, observe):
    switch, pc = traffic
    observer = observe()
    observer.view.mode = "graph"
    for _ in range(15):
        observer.poll()
    net.traffic(pc, switch, 20)
    for _ in range(15):
        observer.poll()
    _, *rows = observer.screen
    assert len(rows) == switchtop.PortGraph.HEIGHT
    assert rows[0].startswith("gi1 ") and rows[0].endswith(" 1G")
    assert "RX 20.0 Mb/s  max 80.0 Mb/s" in rows[1]
    assert "TX 0 b/s  max 0 b/s" in rows[1]
    plot = [(row[12:58], row[72:118]) for row in rows[2:7]]
    received, sent = zip(*plot)
    assert rows[2].startswith(" 80.0 Mb/s ┤")
    assert rows[4].startswith(" 40.0 Mb/s ┤")
    assert all("⣿" * 20 in line for line in received)
    assert [set(line[-12:-2]) for line in received] == [
        {" "}, {" "}, {" "}, {"⣀"}, {"⣿"}]
    assert not "".join(sent[:-1]).strip()
    assert set(sent[-1][1:-1]) == {"⣀"}
    assert rows[7].count("-1m ─") == rows[7].count("─ now") == 2


def test_web_api(net, traffic, observe, switchtop):
    observer = observe()
    for _ in range(20):
        observer.poll()
    switches = switchtop.SwitchSet(None, [], None)
    switches.given = observer.monitors
    with switchtop.WebServer(("127.0.0.1", 0), switches, observer.view,
                             switchtop.web_directory()) as server:
        threading.Thread(target=server.serve_forever, args=(0.01,),
                         daemon=True).start()
        url = f"{server.url}api/status?view=graph&window=15m"
        with urllib.request.urlopen(url, timeout=5) as response:
            status = json.load(response)
        server.shutdown()
    assert status["settings"]["window"] == "15m"
    assert status["step"] * switchtop.WEB_GRAPH_POINTS == 900
    port, = status["switches"][0]["ports"]
    assert (port["name"], port["now"]) == ("gi1", ["80.0 Mb/s", "0 b/s"])
    assert len(port["rx"]) == len(port["tx"]) == switchtop.WEB_GRAPH_POINTS
    assert port["rx"][0] is None
    assert port["rx"][-3] == pytest.approx(80 * MBPS, rel=1e-3)
