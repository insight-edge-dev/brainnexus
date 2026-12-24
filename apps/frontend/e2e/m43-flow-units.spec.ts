/** Mission 43: pure checks of the shared workflow-graph helpers (src/lib/flow-graph.ts). Synthetic nodes only. */
import { expect, test } from "@playwright/test";
import { FLOW_NODE_H, FLOW_NODE_W, FLOW_STATES, autoLayout, flowState, groupBoxes, matchNodes, type FlowNodeData } from "../src/lib/flow-graph";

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
