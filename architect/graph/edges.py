"""Typed edge definition for the infrastructure graph."""

from dataclasses import dataclass
from enum import Enum


class Relationship(str, Enum):
    TRIGGERS          = "triggers"
    READS_FROM        = "reads_from"
    WRITES_TO         = "writes_to"
    INVOKES           = "invokes"
    ROUTES_TO         = "routes_to"
    SUBSCRIBES_TO     = "subscribes_to"
    AUTHENTICATES_VIA = "authenticates_via"
    LOGS_TO           = "logs_to"


@dataclass
class InfraEdge:
    source_id:    str
    target_id:    str
    relationship: Relationship
    protocol:     str        = "aws-sdk"
    port:         int | None = None
    label:        str | None = None

    @property
    def display_label(self) -> str:
        if self.label:
            return self.label
        base = self.relationship.value.replace("_", " ")
        if self.protocol not in ("aws-sdk",):
            return f"{base} ({self.protocol})"
        return base
