"""The time-aware concept graph: what was taught, when, and what depends on what.

Nodes are concepts found in delivered lectures, stamped with the first week
they were actually taught. Edges run from a prerequisite to the concept that
needs it. The graph is plain JSON in SQLite; NetworkX does the graph work
(cycle removal, transitive reduction, ancestor walks).
"""

from __future__ import annotations

import re
from typing import Any

import networkx as nx
from rapidfuzz import fuzz

DEPTH_RANK = {"mentioned": 0, "introduced": 1, "developed": 2}
BASIS_RANK = {"stated": 3, "implied": 2, "domain": 1}
BASIS_CONFIDENCE = {"stated": 0.95, "implied": 0.75}
MIN_DOMAIN_CONFIDENCE = 0.6
FUZZY_MATCH = 93


def norm_key(name: str) -> str:
    """A comparison key: case, punctuation, articles and simple plurals removed."""
    s = (name or "").lower().strip()
    s = s.replace("&", " and ").replace("’", "'")
    s = re.sub(r"\(.*?\)", " ", s) if len(re.sub(r"\(.*?\)", " ", s).strip()) >= 3 else s
    s = re.sub(r"[^a-z0-9²³+#' ]+", " ", s)
    words = [w for w in s.split() if w not in {"the", "a", "an"}]
    out = []
    for w in words:
        if len(w) > 4 and w.endswith("ies"):
            w = w[:-3] + "y"
        elif len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
            w = w[:-1]
        out.append(w)
    return " ".join(out)


def slug(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-") or "concept"


class _UnionFind:
    def __init__(self, n: int):
        self.p = list(range(n))

    def find(self, x: int) -> int:
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def premerge(lectures: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group per-lecture concept entries that share a name or alias.

    `lectures` items: {lecture_no, week, concepts: [...], relations: [...]}.
    Returns groups: {id, name, keys, entries} where entries carry lecture and week.
    """
    entries: list[dict[str, Any]] = []
    for lec in lectures:
        for c in lec.get("concepts", []):
            name = (c.get("name") or "").strip()
            if not name or not norm_key(name):
                continue
            keys = {norm_key(name)} | {norm_key(a) for a in c.get("aliases", []) if norm_key(a)}
            entries.append(
                {
                    "name": name,
                    "keys": keys,
                    "aliases": [a.strip() for a in c.get("aliases", []) if a and a.strip()],
                    "depth": c.get("depth", "introduced"),
                    "summary": (c.get("summary") or "").strip(),
                    "refs": list(c.get("refs", [])),
                    "lecture_no": lec["lecture_no"],
                    "week": lec["week"],
                }
            )

    uf = _UnionFind(len(entries))
    seen: dict[str, int] = {}
    for i, e in enumerate(entries):
        # Aliases shorter than 3 characters are too ambiguous to merge on.
        for k in e["keys"]:
            if len(k) < 3 and k != norm_key(e["name"]):
                continue
            if k in seen:
                uf.union(i, seen[k])
            else:
                seen[k] = i

    grouped: dict[int, list[dict[str, Any]]] = {}
    for i, e in enumerate(entries):
        grouped.setdefault(uf.find(i), []).append(e)

    groups = []
    for gid, (_root, members) in enumerate(sorted(grouped.items()), start=1):
        members.sort(key=lambda e: (e["week"], e["lecture_no"]))
        names = [m["name"] for m in members]
        name = max(set(names), key=lambda n: (names.count(n), -names.index(n)))
        keys: set[str] = set()
        for m in members:
            keys |= m["keys"]
        groups.append({"id": gid, "name": name, "keys": keys, "entries": members})
    return groups


def build_graph(
    groups: list[dict[str, Any]],
    lectures: list[dict[str, Any]],
    merges: list[dict[str, Any]],
    domain_edges: list[dict[str, Any]],
    ref_week: dict[str, int],
) -> dict[str, Any]:
    """Assemble the final graph from pre-merged groups and the consolidation output."""
    by_id = {g["id"]: g for g in groups}
    order = sorted(by_id)
    pos = {gid: i for i, gid in enumerate(order)}
    uf = _UnionFind(len(order))
    canonical: dict[int, str] = {}

    for m in merges:
        ids = [i for i in m.get("ids", []) if i in by_id]
        if len(ids) < 2:
            continue
        for other in ids[1:]:
            uf.union(pos[ids[0]], pos[other])
        root = order[uf.find(pos[ids[0]])]
        if (m.get("canonical") or "").strip():
            canonical[root] = m["canonical"].strip()

    clusters: dict[int, list[dict[str, Any]]] = {}
    for gid in order:
        clusters.setdefault(order[uf.find(pos[gid])], []).append(by_id[gid])

    nodes: dict[str, dict[str, Any]] = {}
    group_to_node: dict[int, str] = {}
    key_to_node: dict[str, str] = {}
    for root, members in clusters.items():
        entries = sorted(
            (e for g in members for e in g["entries"]), key=lambda e: (e["week"], e["lecture_no"])
        )
        name = canonical.get(root) or members[0]["name"]
        node_id = base = slug(norm_key(name))
        n = 2
        while node_id in nodes:
            node_id = f"{base}-{n}"
            n += 1

        taught = [e for e in entries if DEPTH_RANK.get(e["depth"], 1) >= 1]
        depth = max((e["depth"] for e in entries), key=lambda d: DEPTH_RANK.get(d, 1))
        refs: list[str] = []
        for e in sorted(entries, key=lambda e: (-DEPTH_RANK.get(e["depth"], 1), e["week"])):
            for r in e["refs"]:
                if r in ref_week and r not in refs:
                    refs.append(r)
        best = max(entries, key=lambda e: (DEPTH_RANK.get(e["depth"], 1), -e["week"]))
        aliases = sorted(
            {a for e in entries for a in [e["name"], *e["aliases"]] if norm_key(a) != norm_key(name)},
            key=str.lower,
        )
        taught_weeks = [ref_week[r] for e in taught for r in e["refs"] if r in ref_week] or [
            e["week"] for e in taught
        ]
        nodes[node_id] = {
            "id": node_id,
            "name": name,
            "aliases": aliases[:8],
            "summary": best["summary"],
            "depth": depth,
            "first_week": min(taught_weeks) if taught_weeks else None,
            "first_mention_week": min(e["week"] for e in entries),
            "lectures": sorted({e["lecture_no"] for e in entries}),
            "taught_in": sorted({e["lecture_no"] for e in taught}),
            "refs": refs[:12],
        }
        for g in members:
            group_to_node[g["id"]] = node_id
            for k in g["keys"]:
                key_to_node.setdefault(k, node_id)
        key_to_node.setdefault(norm_key(name), node_id)

    def resolve(name: str) -> str | None:
        k = norm_key(name)
        if k in key_to_node:
            return key_to_node[k]
        best_id, best_score = None, 0.0
        for cand, nid in key_to_node.items():
            sc = fuzz.ratio(k, cand)
            if sc > best_score:
                best_id, best_score = nid, sc
        return best_id if best_score >= FUZZY_MATCH else None

    edges: dict[tuple[str, str], dict[str, Any]] = {}

    def add_edge(a: str | None, b: str | None, basis: str, confidence: float, ref: str = "") -> None:
        if not a or not b or a == b:
            return
        cand = {"from": a, "to": b, "basis": basis, "confidence": round(float(confidence), 2), "ref": ref}
        cur = edges.get((a, b))
        if cur is None or (BASIS_RANK[basis], confidence) > (BASIS_RANK[cur["basis"]], cur["confidence"]):
            edges[(a, b)] = cand

    dropped_retro = 0
    for lec in lectures:
        for r in lec.get("relations", []):
            basis = r.get("basis") if r.get("basis") in BASIS_CONFIDENCE else "implied"
            ref = r.get("ref") if r.get("ref") in ref_week else ""
            a, b = resolve(r.get("prerequisite", "")), resolve(r.get("concept", ""))
            # A lecture can only show what a concept depends on when that lecture teaches it.
            # A later lecture that merely compares or revisits an earlier concept cannot make
            # it depend on something newer: that is a misread comparison, not a dependency.
            if a and b and a != b:
                wa, wb = nodes[a]["first_week"], nodes[b]["first_week"]
                if wa is not None and wb is not None and wa > wb and lec["week"] > wb:
                    dropped_retro += 1
                    continue
            add_edge(a, b, basis, BASIS_CONFIDENCE[basis], ref)

    for e in domain_edges:
        conf = float(e.get("confidence", 0) or 0)
        if conf < MIN_DOMAIN_CONFIDENCE:
            continue
        add_edge(group_to_node.get(e.get("prerequisite_id")), group_to_node.get(e.get("concept_id")), "domain", conf)

    g = nx.DiGraph()
    g.add_nodes_from(nodes)
    for (a, b), e in edges.items():
        g.add_edge(a, b, **e)

    removed: list[dict[str, Any]] = []
    while True:
        try:
            cycle = nx.find_cycle(g)
        except nx.NetworkXNoCycle:
            break
        a, b = min(
            ((u, v) for u, v, *_ in cycle),
            key=lambda uv: (g.edges[uv]["confidence"], BASIS_RANK[g.edges[uv]["basis"]]),
        )
        removed.append(dict(g.edges[a, b]))
        g.remove_edge(a, b)

    reduced = set(nx.transitive_reduction(g).edges()) if g.number_of_edges() else set()
    edge_list = []
    for a, b, data in g.edges(data=True):
        edge_list.append({**{k: data[k] for k in ("from", "to", "basis", "confidence", "ref")}, "direct": (a, b) in reduced})
    edge_list.sort(key=lambda e: (e["from"], e["to"]))

    late = []
    for e in edge_list:
        a, b = nodes[e["from"]], nodes[e["to"]]
        if a["first_week"] is not None and b["first_week"] is not None and a["first_week"] > b["first_week"]:
            late.append(
                {
                    "prerequisite": a["name"],
                    "prerequisite_week": a["first_week"],
                    "concept": b["name"],
                    "concept_week": b["first_week"],
                    "basis": e["basis"],
                }
            )

    node_list = sorted(nodes.values(), key=lambda n: (n["first_week"] or n["first_mention_week"] or 0, n["name"].lower()))
    return {
        "nodes": node_list,
        "edges": edge_list,
        "insights": {
            "late_prerequisites": late,
            "mentioned_only": [n["name"] for n in node_list if n["first_week"] is None],
            "cycle_edges_removed": len(removed),
        },
        "stats": {
            "concepts": len(node_list),
            "edges": len(edge_list),
            "lectures": len(lectures),
        },
    }


class ConceptGraph:
    """Read-only view used by agents and checks."""

    def __init__(self, data: dict[str, Any] | None):
        data = data or {"nodes": [], "edges": []}
        self.data = data
        self.nodes: dict[str, dict[str, Any]] = {n["id"]: n for n in data.get("nodes", [])}
        self.edges: list[dict[str, Any]] = list(data.get("edges", []))
        self._keys: dict[str, str] = {}
        for n in self.nodes.values():
            for label in [n["name"], *n.get("aliases", [])]:
                k = norm_key(label)
                if k:
                    self._keys.setdefault(k, n["id"])
        self._g = nx.DiGraph()
        self._g.add_nodes_from(self.nodes)
        for e in self.edges:
            if e["from"] in self.nodes and e["to"] in self.nodes:
                self._g.add_edge(e["from"], e["to"], **e)

    def __bool__(self) -> bool:
        return bool(self.nodes)

    def match(self, name: str) -> dict[str, Any] | None:
        k = norm_key(name)
        if not k:
            return None
        if k in self._keys:
            return self.nodes[self._keys[k]]
        best_id, best = None, 0.0
        for cand, nid in self._keys.items():
            sc = fuzz.ratio(k, cand)
            if sc > best:
                best_id, best = nid, sc
        return self.nodes[best_id] if best_id and best >= FUZZY_MATCH else None

    def prerequisites(self, node_id: str, max_depth: int = 2) -> list[tuple[dict[str, Any], dict[str, Any], int]]:
        """Ancestors up to max_depth: (node, the edge that leads toward node_id, distance)."""
        out: list[tuple[dict[str, Any], dict[str, Any], int]] = []
        seen = {node_id}
        frontier = [node_id]
        for dist in range(1, max_depth + 1):
            nxt = []
            for cur in frontier:
                for pred in self._g.predecessors(cur):
                    if pred in seen:
                        continue
                    seen.add(pred)
                    out.append((self.nodes[pred], dict(self._g.edges[pred, cur]), dist))
                    nxt.append(pred)
            frontier = nxt
        return out

    def dependents(self, node_id: str) -> list[dict[str, Any]]:
        return [self.nodes[s] for s in self._g.successors(node_id)]

    def describe(self, name: str, assessment_week: int | None = None) -> dict[str, Any]:
        """What the lookup_concept tool returns to an agent."""
        node = self.match(name)
        if node is None:
            return {"found": False, "name": name, "note": "No concept with this name is in the course concept graph."}
        out: dict[str, Any] = {
            "found": True,
            "name": node["name"],
            "also_called": node.get("aliases", [])[:5],
            "depth": node["depth"],
            "first_taught_week": node["first_week"],
            "first_mentioned_week": node["first_mention_week"],
            "lectures": node["lectures"],
            "what_the_lectures_say": node["summary"],
            "passages": node["refs"][:6],
            "prerequisites": [
                {"name": p["name"], "first_taught_week": p["first_week"], "basis": e["basis"]}
                for p, e, d in self.prerequisites(node["id"], 1)
            ],
        }
        if assessment_week is not None and node["first_week"] is not None:
            out["taught_before_assessment"] = node["first_week"] <= assessment_week
        if node["first_week"] is None:
            out["note"] = "Only mentioned in the lectures; never explained."
        return out
