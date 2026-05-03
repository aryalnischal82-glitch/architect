"""Serialize InfraGraph to structured JSON."""

import hashlib
import json
from pathlib import Path

from ..graph.builder import InfraGraph


def write(graph: InfraGraph, output_path: Path) -> str:
    payload = {
        "service": graph.service_name,
        "nodes": [
            {
                "id":              node.node_id,
                "aws_type":        node.aws_type,
                "logical_name":    node.logical_name,
                "subnet_tier":     node.subnet_tier,
                "config":          node.config,
                "iam_actions":     node.iam_actions,
                "compliance_tags": node.compliance_tags,
                "source_env_var":  node.source_env_var,
                "tags":            node.tags,
            }
            for node in graph.nodes.values()
        ],
        "edges": [
            {
                "source":       edge.source_id,
                "target":       edge.target_id,
                "relationship": edge.relationship.value,
                "protocol":     edge.protocol,
                "port":         edge.port,
                "label":        edge.display_label,
            }
            for edge in graph.edges
        ],
        "warnings": graph.warnings,
    }

    content = json.dumps(payload, indent=2)
    digest   = hashlib.sha256(content.encode()).hexdigest()
    payload["graph_sha256"] = digest

    output_path.write_text(json.dumps(payload, indent=2))
    return digest


def write_iam(graph: InfraGraph, output_path: Path) -> None:
    compute_types = {
        "aws_lambda_function", "aws_ecs_service", "aws_batch_job_definition",
    }
    policies: dict[str, dict] = {}

    for node in graph.nodes.values():
        if node.aws_type not in compute_types:
            continue

        actions: set[str] = set(node.iam_actions)
        for edge in graph.edges:
            if edge.source_id == node.node_id:
                target = graph.nodes.get(edge.target_id)
                if target:
                    actions.update(target.iam_actions)

        policies[node.node_id] = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect":   "Allow",
                    "Action":   sorted(actions),
                    "Resource": "*",
                    "_note":    "Replace * with specific ARNs before production.",
                }
            ],
        }

    output_path.write_text(json.dumps(policies, indent=2))
