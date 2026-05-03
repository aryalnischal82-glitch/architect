"""Typed node definition for the infrastructure graph."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class InfraNode:
    node_id:         str
    aws_type:        str
    logical_name:    str
    subnet_tier:     str                  = "private"   # public | private | external
    config:          dict[str, Any]       = field(default_factory=dict)
    iam_actions:     list[str]            = field(default_factory=list)
    compliance_tags: list[str]            = field(default_factory=list)
    source_env_var:  str | None           = None
    tags:            dict[str, str]       = field(default_factory=dict)
    warnings:        list[str]            = field(default_factory=list)
