"use strict";

const SVG = "http://www.w3.org/2000/svg";
const NODE_WIDTH = 190;
const COLUMN_WIDTH = 410;
const ROW_HEIGHT = 48;
const NODE_HEIGHT = 36;
const TRUNK_WIDTH = 20;
const MARGIN = 10;
const RETRY_SECONDS = 3;

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.hash.slice(1));

let request = null;
let timer = null;
let lastGraph = null;
let tooltips = new Map();
let tooltipKey = null;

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
	const key = event.target.closest("[data-key]")?.dataset.key;
	if (key)
		showTooltip(key, event.clientX, event.clientY);
	else
		hideTooltip();
});

$("content").addEventListener("pointerleave", hideTooltip);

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
