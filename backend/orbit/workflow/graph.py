"""Versioned, bounded workflow graph. The model does not supply or execute nodes."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

NodeKey = Literal["approval", "landing", "ads", "wait", "email", "converted", "crm", "end"]


class Node(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: NodeKey
    next: NodeKey | None = None
    otherwise: NodeKey | None = None
    seconds: Annotated[int, Field(strict=True, ge=1, le=300)] | None = None

    @model_validator(mode="after")
    def validate_edges(self) -> Self:
        if self.key == "end":
            if self.next is not None:
                raise ValueError("The end node cannot advance.")
        elif self.next is None:
            raise ValueError("A nonterminal node needs a successor.")
        if (self.key == "converted") != (self.otherwise is not None):
            raise ValueError("Only the conversion condition has two branches.")
        if self.key == "converted" and self.next == self.otherwise:
            raise ValueError("Condition branches must be distinct.")
        if (self.key in {"wait", "converted"}) != (self.seconds is not None):
            raise ValueError("Wait and condition nodes require a bounded duration.")
        return self


class Graph(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal["local-trial-v1"]
    entry: Literal["approval"]
    nodes: Annotated[tuple[Node, ...], Field(min_length=2, max_length=8)]

    @model_validator(mode="after")
    def validate_graph(self) -> Self:
        index = {node.key: node for node in self.nodes}
        if len(index) != len(self.nodes) or self.entry not in index or "end" not in index:
            raise ValueError("Node keys must be unique and include approval and end.")
        visited: set[NodeKey] = set()

        def visit(key: NodeKey, path: set[NodeKey]) -> None:
            if key in path or key not in index:
                raise ValueError("Workflow edges must refer to existing nodes without cycles.")
            if key in visited:
                return
            node = index[key]
            for target in (node.next, node.otherwise):
                if target:
                    visit(target, path | {key})
            visited.add(key)

        visit(self.entry, set())
        if visited != set(index):
            raise ValueError("All nodes must be reachable from approval.")
        return self

    def node(self, key: str) -> Node:
        return next(node for node in self.nodes if node.key == key)


def local_trial(wait_seconds: int, conversion_seconds: int) -> Graph:
    return Graph(
        version="local-trial-v1",
        entry="approval",
        nodes=(
            Node(key="approval", next="landing"),
            Node(key="landing", next="ads"),
            Node(key="ads", next="wait"),
            Node(key="wait", next="email", seconds=wait_seconds),
            Node(key="email", next="converted"),
            Node(key="converted", next="crm", otherwise="end", seconds=conversion_seconds),
            Node(key="crm", next="end"),
            Node(key="end"),
        ),
    )
