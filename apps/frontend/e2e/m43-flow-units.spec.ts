/** Mission 43: pure checks of the shared workflow-graph helpers (src/lib/flow-graph.ts). Synthetic nodes only. */
import { expect, test } from "@playwright/test";
import { FLOW_NODE_H, FLOW_NODE_W, FLOW_STATES, autoLayout, collapseGroups, combineStates, fittedLayout, flowState, foldedLayout, groupBoxes, matchNodes, orderFault, type FlowNodeData } from "../src/lib/flow-graph";

const n = (id: string, o: Partial<FlowNodeData> = {}): FlowNodeData => ({ id, label: id, kind: "media", ...o });
const nodes = [n("start"), n("voice", { group: "Media" }), n("picture", { group: "Media" }), n("render"), n("check", { kind: "control", state: "waiting_approval", tags: ["qa"] })];
const edges = [["start", "voice"], ["start", "picture"], ["voice", "render"], ["picture", "render"], ["render", "check"]].map(([source, target]) => ({ source, target }));

test("automatic layout: steps follow their predecessors, branches run side by side and nothing overlaps", () => {
  const at = autoLayout(nodes, edges);
  for (const e of edges) expect(at[e.target].x).toBeGreaterThanOrEqual(at[e.source].x + FLOW_NODE_W);
  expect(at.voice.x).toBe(at.picture.x);
  const list = Object.values(at);
  list.forEach((a, i) => list.slice(i + 1).forEach((b) => expect(Math.abs(a.x - b.x) >= FLOW_NODE_W || Math.abs(a.y - b.y) >= FLOW_NODE_H).toBe(true)));
  expect(autoLayout(nodes, edges)).toEqual(at); // same graph, same picture
  expect(Object.keys(autoLayout([n("a")], [{ source: "a", target: "gone" }]))).toEqual(["a"]);
});

test("a broken order is found: twice, to nowhere, to itself, in a circle; a sound one passes", () => {
  const n = (...ids: string[]) => ids.map((id) => ({ id }));
  const e = (...p: string[]) => p.map((x) => ({ source: x[0], target: x[1] }));
  expect(orderFault(n("a", "b", "c", "d"), e("ab", "ac", "bd", "cd"))).toBeNull();
  expect(orderFault([], [])).toBeNull();
  expect(orderFault(n("a", "a"), [])).toContain("twice");
  expect(orderFault(n("a"), e("ab"))).toContain("not in the list");
  expect(orderFault(n("a"), e("aa"))).toContain("itself");
  expect(orderFault(n("a", "b", "c", "d"), e("ab", "bc", "cb", "cd"))).toContain("circle");
});

test("a group frame encloses exactly its own steps", () => {
  const at = autoLayout(nodes, edges);
  const [box, ...rest] = groupBoxes(nodes, at);
  expect(rest).toEqual([]);
  expect(box.label).toBe("Media");
  const inside = (id: string) => at[id].x >= box.x && at[id].y >= box.y && at[id].x + FLOW_NODE_W <= box.x + box.width && at[id].y + FLOW_NODE_H <= box.y + box.height;
  expect(nodes.filter((x) => inside(x.id)).map((x) => x.id)).toEqual(["voice", "picture"]);
});

test("search and state filter; an unknown state is shown as reported, never as success", () => {
  expect(matchNodes(nodes, "QA")).toEqual(["check"]);
  expect(matchNodes(nodes, "waiting approval")).toEqual(["check"]);
  expect(matchNodes(nodes, "", "waiting_approval")).toEqual(["check"]);
  expect(matchNodes(nodes, "render picture")).toEqual([]);
  expect(flowState("sent_to_moon")).toMatchObject({ label: "sent to moon", tone: "idle" });
  expect(flowState(null).label).toBe("State not reported");
  expect(Object.keys(FLOW_STATES)).toHaveLength(11);
});

test("a long chain is folded into rows without overlaps; a short graph is left as it is", () => {
  const ids = Array.from({ length: 10 }, (_, i) => `s${i}`);
  const chain = ids.slice(1).map((target, i) => ({ source: ids[i], target }));
  const at = foldedLayout(ids.map((i) => n(i)), chain);
  const list = Object.values(at);
  expect(new Set(list.map((p) => p.y)).size).toBe(3); // 4 + 4 + 2
  expect(at.s4.x).toBe(at.s0.x);
  list.forEach((a, i) => list.slice(i + 1).forEach((b) => expect(Math.abs(a.x - b.x) >= FLOW_NODE_W || Math.abs(a.y - b.y) >= FLOW_NODE_H).toBe(true)));
  expect(foldedLayout(nodes, edges)).toEqual(autoLayout(nodes, edges));
});

test("a long grouped chain is folded into rows; a folded group never frames a step of another group", () => {
  const chain = Array.from({ length: 14 }, (_, i) => n(`s${i}`, i > 2 && i < 11 ? { group: "Agents" } : {}));
  const link = chain.slice(1).map((x, i) => ({ source: chain[i].id, target: x.id }));
  const at = foldedLayout(chain, link, 5);
  const list = Object.values(at);
  expect(Math.max(...list.map((p) => p.x)) + FLOW_NODE_W).toBeLessThanOrEqual(5 * (FLOW_NODE_W + 62));
  list.forEach((a, i) => list.slice(i + 1).forEach((b) => expect(Math.abs(a.x - b.x) >= FLOW_NODE_W || Math.abs(a.y - b.y) >= FLOW_NODE_H).toBe(true)));
  const frames = groupBoxes(chain, at);
  expect(frames.length).toBeGreaterThan(1);
  for (const f of frames) for (const x of chain) if (!x.group) expect(at[x.id].x + FLOW_NODE_W <= f.x || at[x.id].x >= f.x + f.width || at[x.id].y + FLOW_NODE_H <= f.y || at[x.id].y >= f.y + f.height).toBe(true);
});

test("a closed group is one step with an honest combined state and keeps its connections", () => {
  const list = [n("a", { state: "completed" }), n("b", { group: "G", state: "completed" }), n("c", { group: "G", state: "running" }), n("d", { state: "queued" })];
  const link = [["a", "b"], ["b", "c"], ["c", "d"]].map(([source, target]) => ({ source, target }));
  const closed = collapseGroups(list, link, new Set());
  expect(closed.nodes.map((x) => [x.id, x.state])).toEqual([["a", "completed"], ["grp:G", "running"], ["d", "queued"]]);
  expect(closed.edges.map((e) => `${e.source}>${e.target}`)).toEqual(["a>grp:G", "grp:G>d"]);
  expect(collapseGroups(list, link, new Set(["G"])).nodes).toHaveLength(4);
  expect(combineStates(["completed", "failed", "running"])).toBe("failed");
  expect(combineStates(["skipped", "completed"])).toBe("completed");
  expect(combineStates([])).toBe("not_started");
});

test("the fold depends on the canvas: a narrow one gets a column, a wide one rows", () => {
  const chain = Array.from({ length: 9 }, (_, i) => n(`s${i}`));
  const link = chain.slice(1).map((x, i) => ({ source: chain[i].id, target: x.id }));
  const cols = (w: number, h: number) => new Set(Object.values(fittedLayout(chain, link, w, h)).map((p) => p.x)).size;
  expect(cols(300, 900)).toBeLessThanOrEqual(2);
  expect(cols(1200, 600)).toBeGreaterThanOrEqual(3);
});
