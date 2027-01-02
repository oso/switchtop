"use strict";

const SVG = "http://www.w3.org/2000/svg";
const NODE_WIDTH = 190;
const COLUMN_WIDTH = 410;
const ROW_HEIGHT = 48;
const NODE_HEIGHT = 36;
const TRUNK_WIDTH = 20;
const MARGIN = 10;
const RETRY_SECONDS = 3;
const PLOT_HEIGHT = 100;
const IMAGE_WIDTH = 900;
const IMAGE_HEIGHT = 360;
const IMAGE_SCALE = 2;
const DIRECTIONS = [["rx", "RX"], ["tx", "TX"]];

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.hash.slice(1));

let request = null;
let timer = null;
let lastGraph = null;
let tooltips = new Map();
let tooltipKey = null;
let graphs = null;
let graphLayout = null;
let hovered = null;
const enlarged = new Set();

function element(name, attributes = {}, ...children) {
	const node = document.createElement(name);
	for (const [key, value] of Object.entries(attributes))
		node.setAttribute(key, value);
	node.append(...children);
	return node;
}

function shape(name, attributes = {}, ...children) {
	const node = document.createElementNS(SVG, name);
	for (const [key, value] of Object.entries(attributes))
		node.setAttribute(key, value);
	node.append(...children);
	return node;
}

function shorten(text, length) {
	return text.length > length ? `${text.slice(0, length - 1)}…` : text;
}

async function refresh() {
	clearTimeout(timer);
	request?.abort();
	const current = new AbortController();
	request = current;
	let delay = RETRY_SECONDS;
	try {
		const response = await fetch(`api/status?${params}`,
			{ signal: current.signal });
		if (!response.ok)
			throw new Error(`HTTP error ${response.status}`);
		const data = await response.json();
		delay = data.refresh;
		render(data);
	} catch (error) {
		if (current.signal.aborted)
			return;
		console.error(error);
		$("status").textContent = "No answer from switchtop, retrying...";
		$("status").className = "error";
		$("content").className = "stale";
	}
	if (request === current)
		timer = setTimeout(refresh, delay * 1000);
}

function render(data) {
	const topology = data.settings.view === "topology";
	$("status").className = "";
	$("content").className = "";
	$("status").textContent = topology ? "" : data.status;
	$("messages").replaceChildren(
		...data.messages.map((text) => element("li", {}, text)));
	updateControls(data.settings);
	if (topology) {
		lastGraph = data;
		renderTopology();
	} else if (data.settings.view === "graph") {
		renderGraphs(data);
	} else {
		hideTooltip();
		$("content").replaceChildren(portTable(data));
	}
}

function updateControls(settings) {
	const { view } = settings;
	const shown = [view];
	if (view === "packets" && settings.counts)
		shown.push("counts");
	for (const button of $("views").children) {
		if (button.dataset.view === view)
			button.setAttribute("aria-current", "page");
		else
			button.removeAttribute("aria-current");
	}
	for (const label of $("controls").children)
		label.hidden = !label.dataset.for.split(" ")
			.some((name) => shown.includes(name));
	const values = { ...settings, hosts: params.get("hosts") !== "0" };
	for (const input of $("controls").elements) {
		if (input.type === "checkbox")
			input.checked = values[input.name];
		else
			input.value = values[input.name];
	}
}

function setParam(name, value) {
	params.set(name, value);
	history.replaceState(null, "", `#${params}`);
}

function portTable(data) {
	const traffic = data.settings.view === "traffic";
	const titles = data.columns.map(([title, align]) =>
		element("th", { class: align === ">" ? "right" : "", scope: "col" },
			title));
	if (traffic)
		titles.push(...["RX LOAD", "TX LOAD"].map((title) =>
			element("th", { scope: "col" }, title)));
	const table = element("table", {},
		element("thead", {}, element("tr", {}, ...titles)));
	for (const item of data.switches) {
		const heading = element("th", {
			colspan: titles.length,
			class: item.error ? "error" : "",
			scope: "rowgroup",
		}, item.summary);
		const rows = item.ports.map((port) =>
			portRow(port, data.columns, traffic));
		table.append(element("tbody", {},
			element("tr", {}, heading), ...rows));
	}
	return table;
}

function portRow(port, columns, traffic) {
	const cells = port.cells.map(([text, level], i) => {
		const [title, align] = columns[i];
		const cell = element("td", {
			class: `${level} ${align === ">" ? "right" : ""}`,
		}, text);
		if (title === "PORT")
			cell.title = port.name;
		if (title === "DESCRIPTION") {
			cell.classList.add("description");
			cell.title = text;
		}
		return cell;
	});
	if (traffic)
		cells.push(...port.load.map(loadCell));
	return element("tr", {}, ...cells);
}

function loadCell([load, level]) {
	const cell = element("td");
	if (load === null)
		return cell;
	const percent = Math.min(100, load * 100);
	const bar = element("span");
	bar.style.width = `${percent}%`;
	cell.append(element("span", { class: `meter ${level}` }, bar),
		`${percent.toFixed(percent < 10 ? 1 : 0)}%`);
	return cell;
}

function formatRate(bps, bytes) {
	if (bps === null)
		return "-";
	let value = bytes ? bps / 8 : bps;
	let prefix = "";
	for (const next of ["K", "M", "G", "T"]) {
		if (value < 1000)
			break;
		value /= 1000;
		prefix = next;
	}
	return `${value.toFixed(prefix ? 1 : 0)} ${prefix}${bytes ? "B/s" : "b/s"}`;
}

function graphCard(host, port) {
	const key = `graph ${host} ${port.index}`;
	const button = element("button", {
		type: "button", class: "toggle", title: "Enlarge or reduce",
		"aria-expanded": enlarged.has(key),
	}, port.name);
	const description = element("span", { class: "description" });
	const speed = element("span", { class: "speed" });
	const save = element("button", {
		type: "button", class: "save", title: "Save the graph as an image",
		"aria-label": `Save the graph of ${port.name}`,
	}, "Save");
	const rates = DIRECTIONS.map(() => element("span"));
	const areas = DIRECTIONS.map(([name]) =>
		shape("path", { class: `area ${name}` }));
	const lines = DIRECTIONS.map(([name]) =>
		shape("path", { class: `line ${name}` }));
	const cursor = shape("path", { class: "cursor" });
	const plot = shape("svg", {
		class: "plot", preserveAspectRatio: "none", role: "img",
	}, shape("path", { class: "grid" }), ...areas, ...lines, cursor);
	const peak = element("span", { class: "peak" });
	const times = element("div", { class: "times" },
		element("span"), element("span"));
	const card = element("article", {
		class: `graph ${enlarged.has(key) ? "enlarged" : ""}`,
		"data-graph": key,
	},
	element("h3", {}, button, description, speed, save),
	element("div", { class: "rates" }, ...DIRECTIONS.map(([name, label], i) =>
		element("span", {}, element("i", { class: name }),
			`${label} `, rates[i]))),
	element("div", { class: "frame" }, plot, peak), times);
	graphs.set(key, {
		card, button, description, speed, rates, areas, lines, cursor, plot,
		peak, times,
	});
	return card;
}

/* Draw a line through the points, or the area below it, leaving out the
   times without data */
function plotPath(values, peak, closed) {
	const y = (bps) => PLOT_HEIGHT * (1 - (peak ? bps / peak : 0));
	const runs = [];
	values.forEach((bps, i) => {
		if (bps === null)
			return;
		if (i === 0 || values[i - 1] === null)
			runs.push([]);
		runs.at(-1).push([i, y(bps).toFixed(2)]);
	});
	return runs.map((run) => {
		const start = run[0][0];
		const end = run.at(-1)[0] + 1;
		const points = run.map(([i, top]) => `L${i + 0.5} ${top}`).join("");
		const line = `${start} ${run[0][1]}${points}L${end} ${run.at(-1)[1]}`;
		return closed
			? `M${start} ${PLOT_HEIGHT}L${line}V${PLOT_HEIGHT}Z` : `M${line}`;
	}).join("");
}

function updateGraph(graph, item, port, data) {
	const { bytes } = data.settings;
	const count = port.rx.length;
	const peak = Math.max(0, ...port.rx, ...port.tx);
	const peakRate = formatRate(peak, bytes);
	[graph.switchName] = item.summary.split(" - ");
	graph.port = port;
	graph.data = data;
	graph.description.textContent = port.description;
	graph.description.title = port.description;
	graph.speed.textContent = port.speed;
	graph.peak.textContent = peakRate;
	graph.plot.setAttribute("viewBox", `0 0 ${count} ${PLOT_HEIGHT}`);
	graph.plot.setAttribute("aria-label", `Traffic of ${port.name}: `
		+ `RX ${port.now[0]}, TX ${port.now[1]}, highest ${peakRate}`);
	graph.plot.firstChild.setAttribute("d",
		[0, 0.5, 1].map((n) => `M0 ${n * PLOT_HEIGHT}H${count}`).join(""));
	DIRECTIONS.forEach(([name], i) => {
		graph.rates[i].textContent = port.now[i];
		graph.areas[i].setAttribute("d", plotPath(port[name], peak, true));
		graph.lines[i].setAttribute("d", plotPath(port[name], peak, false));
	});
	const [from, to] = graph.times.children;
	from.textContent = formatTime(data.end - count * data.step);
	to.textContent = formatTime(data.end);
}

function formatTime(seconds) {
	return new Date(seconds * 1000).toLocaleTimeString();
}

/* The elements are only replaced when the ports change, to keep the focus
   and not to lose a click during an update */
function renderGraphs(data) {
	const layout = JSON.stringify(data.switches.map((item) =>
		[item.host, item.ports.map((port) => port.index)]));
	if (layout !== graphLayout || !$("content").querySelector(".graphs")) {
		const focused = document.activeElement?.closest("[data-graph]")
			?.dataset.graph;
		graphLayout = layout;
		graphs = new Map();
		$("content").replaceChildren(...data.switches.map((item) =>
			element("section", {}, element("h2"),
				element("div", { class: "graphs" }, ...item.ports.map(
					(port) => graphCard(item.host, port))))));
		graphs.get(focused)?.button.focus({ preventScroll: true });
	}
	data.switches.forEach((item, i) => {
		const heading = $("content").children[i].firstChild;
		heading.textContent = item.summary;
		heading.className = item.error ? "error" : "";
		for (const port of item.ports)
			updateGraph(graphs.get(`graph ${item.host} ${port.index}`),
				item, port, data);
	});
	if (hovered)
		hoverGraph(hovered);
	else
		hideTooltip();
}

/* Draw a graph on its own, with the colors of the page as attributes: the
   style sheet does not apply to an image */
function graphImage({ switchName, port, data }) {
	const style = getComputedStyle(document.documentElement);
	const color = (name) => style.getPropertyValue(`--${name}`).trim();
	const { bytes } = data.settings;
	const count = port.rx.length;
	const peak = Math.max(0, ...port.rx, ...port.tx);
	const left = 100;
	const top = 90;
	const width = IMAGE_WIDTH - left - 30;
	const height = IMAGE_HEIGHT - top - 50;
	const text = (x, y, content, attributes = {}) =>
		shape("text", { x, y, fill: color("muted"), ...attributes }, content);
	const line = (attributes) => shape("path", {
		fill: "none", "vector-effect": "non-scaling-stroke", ...attributes,
	});
	const title = [port.name, port.description, port.speed]
		.filter(Boolean).join("  ");
	const image = shape("svg", {
		xmlns: SVG, width: IMAGE_WIDTH * IMAGE_SCALE,
		height: IMAGE_HEIGHT * IMAGE_SCALE,
		viewBox: `0 0 ${IMAGE_WIDTH} ${IMAGE_HEIGHT}`,
		"font-family": "system-ui, sans-serif", "font-size": 13,
	},
	shape("rect", { width: "100%", height: "100%", fill: color("surface") }),
	text(20, 30, shorten(title, 90),
		{ fill: color("text"), "font-size": 16, "font-weight": 600 }),
	text(20, 50, shorten(switchName, 110)));
	DIRECTIONS.forEach(([name, label], i) => {
		const x = left + i * 300;
		const highest = formatRate(Math.max(0, ...port[name]), bytes);
		image.append(
			line({ d: `M${x} 70h16`, stroke: color(name), "stroke-width": 3 }),
			text(x + 22, 74, `${label} ${port.now[i]}, max ${highest}`));
	});
	for (const level of peak ? [0, 0.5, 1] : [0]) {
		const y = top + (1 - level) * height;
		image.append(
			line({ d: `M${left} ${y}h${width}`, stroke: color("border") }),
			text(left - 8, y + 4, formatRate(level * peak, bytes),
				{ "text-anchor": "end" }));
	}
	const plot = shape("svg", {
		x: left, y: top, width, height, overflow: "visible",
		viewBox: `0 0 ${count} ${PLOT_HEIGHT}`, preserveAspectRatio: "none",
	});
	for (const [name] of DIRECTIONS)
		plot.append(shape("path", {
			d: plotPath(port[name], peak, true), fill: color(name),
			opacity: 0.12,
		}));
	for (const [name] of DIRECTIONS)
		plot.append(line({
			d: plotPath(port[name], peak, false), stroke: color(name),
			"stroke-width": 2, "stroke-linejoin": "round",
		}));
	const date = (seconds) => new Date(seconds * 1000).toLocaleString();
	image.append(plot,
		text(left, IMAGE_HEIGHT - 25, date(data.end - count * data.step)),
		text(left + width, IMAGE_HEIGHT - 25, date(data.end),
			{ "text-anchor": "end" }));
	return image;
}

function imageName({ switchName, port, data }) {
	const date = new Date(data.end * 1000);
	const digits = (...values) => values.map((value) =>
		String(value).padStart(2, "0")).join("");
	const day = digits(date.getFullYear(), date.getMonth() + 1,
		date.getDate());
	const time = digits(date.getHours(), date.getMinutes(),
		date.getSeconds());
	const name = `switchtop ${switchName} ${port.name} ${day} ${time}`
		.replace(/[^\p{L}\p{N}._]+/gu, "-");
	return `${name}.png`;
}

async function saveGraph(graph) {
	const name = imageName(graph);
	const source = new XMLSerializer().serializeToString(graphImage(graph));
	const image = new Image();
	image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(source)}`;
	await image.decode();
	const canvas = element("canvas", {
		width: IMAGE_WIDTH * IMAGE_SCALE, height: IMAGE_HEIGHT * IMAGE_SCALE,
	});
	canvas.getContext("2d").drawImage(image, 0, 0);
	const blob = await new Promise((resolve) =>
		canvas.toBlob(resolve, "image/png"));
	const url = URL.createObjectURL(blob);
	element("a", { href: url, download: name }).click();
	setTimeout(() => URL.revokeObjectURL(url), 60000);
}

function hoverGraph({ key, position, x, y }) {
	const graph = graphs.get(key);
	if (key !== hovered?.key)
		hideTooltip();
	if (!graph)
		return;
	const { port, data } = graph;
	const { bytes } = data.settings;
	const count = port.rx.length;
	const point = Math.max(0, Math.min(count - 1,
		Math.floor(position * count)));
	graph.cursor.setAttribute("d", `M${point + 0.5} 0V${PLOT_HEIGHT}`);
	tooltips.set(key, [
		formatTime(data.end - (count - point - 0.5) * data.step),
		`RX ${formatRate(port.rx[point], bytes)}`,
		`TX ${formatRate(port.tx[point], bytes)}`]);
	tooltipKey = null;
	showTooltip(key, x, y);
	hovered = { key, position, x, y };
}

/* Lay the graph out as trees growing rightwards, one leaf per row */
function layOut(data, showHosts) {
	const isShown = (node) =>
		showHosts || !["host", "segment"].includes(node.kind);
	const nodes = new Map(data.nodes.filter(isShown).map((node) =>
		[node.id, { ...node, children: [] }]));
	const edges = data.edges.filter((edge) => nodes.has(edge.target))
		.map((edge) => ({
			...edge,
			source: nodes.get(edge.source),
			target: nodes.get(edge.target),
			links: [...edge.links].sort((a, b) =>
				(b.util ?? -1) - (a.util ?? -1)),
		}));
	for (const edge of edges) {
		if (edge.in_tree)
			edge.source.children.push(edge.target);
	}
	let row = 0;
	let depth = 0;
	const place = (node) => {
		depth = Math.max(depth, node.depth);
		node.children.forEach(place);
		const rows = node.children.map((child) => child.row);
		node.row = rows.length ? (rows[0] + rows.at(-1)) / 2 : row++;
		node.x = MARGIN + node.depth * COLUMN_WIDTH;
		node.y = MARGIN + (node.row + 0.5) * ROW_HEIGHT;
	};
	for (const node of nodes.values()) {
		if (node.depth === 0) {
			place(node);
			row += 0.5;
		}
	}
	return {
		nodes: [...nodes.values()],
		edges,
		width: 2 * MARGIN + depth * COLUMN_WIDTH + NODE_WIDTH,
		height: 2 * MARGIN + row * ROW_HEIGHT,
	};
}

function portNames(link) {
	return [link.source_port, link.target_port].filter(Boolean).join(" – ");
}

function linkSummary(link) {
	const load = link.util === null ? ""
		: `, load ${(link.util * 100).toFixed(1)}%`;
	const inferred = link.inferred ? ", from the forwarding tables" : "";
	return `${portNames(link)}: ${link.speed}, → ${link.forward}, `
		+ `← ${link.backward}${load}${inferred}`;
}

function edgeShape(edge) {
	const [link] = edge.links;
	const { source, target } = edge;
	const key = `link ${source.id} ${target.id}`;
	const classes = `link ${link.level} ${link.inferred ? "inferred" : ""}`;
	const group = shape("g", { "data-key": key, tabindex: 0 });
	const more = edge.links.length > 1 ? ` +${edge.links.length - 1}` : "";
	let path, x, y;
	if (edge.in_tree) {
		x = source.x + NODE_WIDTH + TRUNK_WIDTH;
		y = target.y;
		path = `M${x} ${y}H${target.x}`;
		group.append(shape("path", {
			class: "trunk", d: `M${x - TRUNK_WIDTH} ${source.y}H${x}V${y}`,
		}));
	} else {
		const right = Math.max(source.x, target.x) + NODE_WIDTH;
		x = right + 3 * TRUNK_WIDTH;
		y = (source.y + target.y) / 2;
		path = `M${source.x + NODE_WIDTH} ${source.y}`
			+ `C${x} ${source.y} ${x} ${target.y} `
			+ `${target.x + NODE_WIDTH} ${target.y}`;
	}
	group.append(
		shape("path", { class: classes, d: path }),
		shape("path", { class: "hit", d: path }),
		shape("text", { class: "port-label", x: x + 6, y: y - 6 },
			shorten(`${portNames(link)}${more} · ${link.speed}`, 32)),
		shape("text", { class: "rate-label", x: x + 6, y: y + 14 },
			`→ ${link.forward}  ← ${link.backward}`));
	tooltips.set(key, [`${source.label} → ${target.label}`,
		...edge.links.map(linkSummary)]);
	return group;
}

function nodeShape(node) {
	const key = `node ${node.id}`;
	const top = node.y - NODE_HEIGHT / 2;
	const detail = node.kind === "segment" ? "" : node.details[0] ?? "";
	const group = shape("g", {
		"data-key": key, tabindex: 0,
		class: `node ${node.kind} ${node.error ? "error" : ""}`,
	});
	group.append(
		shape("rect", {
			x: node.x, y: top, width: NODE_WIDTH, height: NODE_HEIGHT, rx: 6,
		}),
		shape("text", { x: node.x + 10, y: node.y + (detail ? -2 : 4) },
			shorten(node.label, 25)));
	if (detail)
		group.append(shape("text", {
			class: "node-detail", x: node.x + 10, y: node.y + 12,
		}, shorten(node.error ? `${detail} – no answer` : detail, 30)));
	tooltips.set(key, [node.label, ...node.details,
		...(node.error ? ["No answer to SNMP requests"] : [])]);
	return group;
}

function legend() {
	const items = [
		["", "load below 50%"], ["warning", "50% to 80%"],
		["alert", "above 80%"],
		["inferred", "deduced from the forwarding tables"],
	];
	return element("div", { class: "legend" }, ...items.map(([level, text]) =>
		element("span", {}, shape("svg", {},
			shape("path", { class: `link ${level}`, d: "M0 4H26" })), text)));
}

function renderTopology() {
	const focused = document.activeElement?.dataset?.key;
	const graph = layOut(lastGraph, params.get("hosts") !== "0");
	tooltips = new Map();
	const load = (edge) => edge.links[0].util ?? -1;
	graph.edges.sort((a, b) => load(a) - load(b));
	const extra = graph.edges.some((edge) => !edge.in_tree)
		? COLUMN_WIDTH / 2 : 0;
	const svg = shape("svg", {
		width: graph.width + extra, height: graph.height, role: "group",
		"aria-label": "Network topology",
	});
	svg.append(...graph.edges.map(edgeShape), ...graph.nodes.map(nodeShape));
	for (const group of svg.children)
		group.setAttribute("aria-label",
			tooltips.get(group.dataset.key).join("\n"));
	$("content").replaceChildren(legend(), svg);
	if (focused)
		[...svg.children].find((group) => group.dataset.key === focused)
			?.focus({ preventScroll: true });
	fillTooltip();
}

function fillTooltip() {
	const lines = tooltips.get(tooltipKey);
	if (!lines) {
		hideTooltip();
		return;
	}
	$("tooltip").replaceChildren(
		...lines.map((line) => element("div", {}, line)));
}

function showTooltip(key, x, y) {
	const tooltip = $("tooltip");
	tooltip.hidden = false;
	if (key !== tooltipKey) {
		tooltipKey = key;
		fillTooltip();
	}
	const { width, height } = tooltip.getBoundingClientRect();
	tooltip.style.left =
		`${Math.max(0, Math.min(x + 14, innerWidth - width - 8))}px`;
	tooltip.style.top = y + 14 + height > innerHeight
		? `${Math.max(0, y - height - 10)}px` : `${y + 14}px`;
}

function hideTooltip() {
	graphs?.get(hovered?.key)?.cursor.removeAttribute("d");
	hovered = null;
	tooltipKey = null;
	$("tooltip").hidden = true;
}

$("views").addEventListener("click", (event) => {
	const { view } = event.target.dataset;
	if (!view)
		return;
	setParam("view", view);
	refresh();
});

$("controls").addEventListener("change", ({ target }) => {
	setParam(target.name,
		target.type === "checkbox" ? Number(target.checked) : target.value);
	refresh();
});

$("controls").addEventListener("submit", (event) => event.preventDefault());

$("content").addEventListener("pointermove", (event) => {
	const plot = event.target.closest(".plot");
	if (plot) {
		const { left, width } = plot.getBoundingClientRect();
		hoverGraph({
			key: plot.closest("[data-graph]").dataset.graph,
			position: (event.clientX - left) / width,
			x: event.clientX, y: event.clientY,
		});
		return;
	}
	const key = event.target.closest("[data-key]")?.dataset.key;
	if (key)
		showTooltip(key, event.clientX, event.clientY);
	else
		hideTooltip();
});

$("content").addEventListener("pointerleave", hideTooltip);

$("content").addEventListener("click", ({ target }) => {
	const control = target.closest(".graph button, .plot");
	if (!control)
		return;
	const key = control.closest("[data-graph]").dataset.graph;
	if (control.matches(".save")) {
		saveGraph(graphs.get(key)).catch(console.error);
		return;
	}
	const { card, button } = graphs.get(key);
	const isEnlarged = card.classList.toggle("enlarged");
	button.setAttribute("aria-expanded", isEnlarged);
	if (isEnlarged)
		enlarged.add(key);
	else
		enlarged.delete(key);
	hideTooltip();
});

$("content").addEventListener("focusin", ({ target }) => {
	const key = target.dataset.key;
	if (!key || !target.matches(":focus-visible"))
		return;
	const box = target.getBoundingClientRect();
	showTooltip(key, box.left, box.bottom);
});

$("content").addEventListener("focusout", hideTooltip);

document.addEventListener("keydown", (event) => {
	if (event.key === "Escape")
		hideTooltip();
});

refresh();
