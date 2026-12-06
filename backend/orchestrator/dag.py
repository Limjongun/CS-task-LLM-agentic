"""Struktur DAG Task untuk Orkestra-CS."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Set


@dataclass
class DAGNode:
    id: str
    agent: str
    deps: List[str] = field(default_factory=list)
    args: Dict[str, Any] = field(default_factory=dict)
    status: str = "pending"  # pending | queued | running | done | failed | skipped
    model: str = ""
    result: Dict[str, Any] = field(default_factory=dict)


class ExecutionDAG:
    def __init__(self, nodes: List[DAGNode]) -> None:
        self.nodes: Dict[str, DAGNode] = {n.id: n for n in nodes}
        self.order: List[str] = [n.id for n in nodes]

    def ready_nodes(self) -> List[DAGNode]:
        ready = []
        for nid in self.order:
            node = self.nodes[nid]
            if node.status != "pending":
                continue
            if all(
                self.nodes[d].status in ("done", "skipped")
                for d in node.deps
                if d in self.nodes
            ):
                ready.append(node)
        return ready

    def has_pending(self) -> bool:
        return any(n.status in ("pending", "queued", "running") for n in self.nodes.values())

    def completed_ids(self) -> Set[str]:
        return {nid for nid, n in self.nodes.items() if n.status == "done"}

    def to_graph_spec(self) -> Dict[str, Any]:
        nodes_out = [
            {
                "id": n.id,
                "agent": n.agent,
                "model": n.model,
                "status": n.status,
                "deps": n.deps,
            }
            for n in self.nodes.values()
        ]
        edges_out = []
        for n in self.nodes.values():
            for d in n.deps:
                if d in self.nodes:
                    edges_out.append({"id": f"{d}->{n.id}", "source": d, "target": n.id})
        return {"nodes": nodes_out, "edges": edges_out}
