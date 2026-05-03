"""Serialize InfraGraph to annotated Graphviz DOT format."""

import json
from pathlib import Path

from ..graph.builder import InfraGraph
from ..graph.nodes import InfraNode

_SUBNET_CLUSTER = {
    "public":   "cluster_public_subnet",
    "private":  "cluster_private_subnet",
    "external": "cluster_external",
}

_NODE_COLORS = {
    "aws_lambda_function":        "#FF9900",
    "aws_ecs_service":            "#FF9900",
    "aws_batch_job_definition":   "#FF9900",
    "aws_db_instance":            "#3F8624",
    "aws_elasticache_cluster":    "#C7131F",
    "aws_s3_bucket":              "#3F8624",
    "aws_sqs_queue":              "#FF4F8B",
    "aws_sns_topic":              "#E7157B",
    "aws_dynamodb_table":         "#3F8624",
    "aws_secretsmanager_secret":  "#DD344C",
    "aws_ssm_parameter":          "#DD344C",
    "aws_lb":                     "#8C4FFF",
    "aws_apigatewayv2_api":       "#8C4FFF",
    "aws_api_gateway_rest_api":   "#8C4FFF",
    "aws_cloudwatch_log_group":   "#FF9900",
    "aws_cognito_user_pool":      "#BF0816",
    "aws_cloudwatch_event_bus":   "#E7157B",
    "aws_wafv2_web_acl":          "#232F3E",
    "aws_xray_group":             "#8C4FFF",
    "aws_msk_cluster":            "#FF4F8B",
    "aws_opensearch_domain":      "#3F8624",
    "external_endpoint":          "#AAAAAA",
}

_EDGE_COLORS = {
    "triggers":          "#E7157B",
    "reads_from":        "#3F8624",
    "writes_to":         "#FF4F8B",
    "invokes":           "#FF9900",
    "routes_to":         "#8C4FFF",
    "subscribes_to":     "#3399FF",
    "authenticates_via": "#DD344C",
    "logs_to":           "#999999",
}


def write(graph: InfraGraph, output_path: Path) -> None:
    lines = []
    lines.append("digraph architecture {")
    lines.append(f'  graph [label="AWS Infrastructure — {graph.service_name}"')
    lines.append('         labelloc="t" fontsize="18" fontname="Helvetica"')
    lines.append('         bgcolor="#F8F8F8" pad="0.5" nodesep="0.8" ranksep="1.2"];')
    lines.append('  node [fontname="Helvetica" fontsize="11" style="filled" shape="box"')
    lines.append('        fillcolor="#FFFFFF" penwidth="1.5"];')
    lines.append('  edge [fontname="Helvetica" fontsize="9" penwidth="1.2"];')
    lines.append("")

    tiers: dict[str, list[InfraNode]] = {"public": [], "private": [], "external": []}
    for node in graph.nodes.values():
        tiers[node.subnet_tier].append(node)

    tier_labels = {
        "public":   "Public Subnet (Internet-facing)",
        "private":  "Private Subnet (Application tier)",
        "external": "AWS Managed Services",
    }
    tier_colors = {
        "public":   "#E8F4FD",
        "private":  "#FFF9E6",
        "external": "#F0FFF0",
    }

    for tier, nodes in tiers.items():
        if not nodes:
            continue
        lines.append(f"  subgraph {_SUBNET_CLUSTER[tier]} {{")
        lines.append(f'    label="{tier_labels[tier]}";')
        lines.append(f'    style="filled";')
        lines.append(f'    color="#CCCCCC";')
        lines.append(f'    fillcolor="{tier_colors[tier]}";')
        lines.append(f'    fontsize="12";')
        for node in nodes:
            lines.append(_render_node(node))
        lines.append("  }")
        lines.append("")

    for edge in graph.edges:
        color = _EDGE_COLORS.get(edge.relationship.value, "#666666")
        style = "dashed" if edge.relationship.value == "logs_to" else "solid"
        lines.append(
            f'  "{edge.source_id}" -> "{edge.target_id}" '
            f'[label="{edge.display_label}" color="{color}" '
            f'style="{style}" fontcolor="{color}"];'
        )

    lines.append("}")
    output_path.write_text("\n".join(lines))


def _render_node(node: InfraNode) -> str:
    color   = _NODE_COLORS.get(node.aws_type, "#DDDDDD")
    cfg_str = json.dumps(node.config)
    iam_str = ",".join(node.iam_actions)
    tags_str = json.dumps(node.tags)

    label = f"{node.logical_name}\\n{node.aws_type}"
    if node.compliance_tags:
        label += f"\\n[{','.join(t.upper() for t in node.compliance_tags)}]"

    tooltip = f"aws_type={node.aws_type} env_var={node.source_env_var or ''}"

    return (
        f'    "{node.node_id}" ['
        f'label="{label}" '
        f'fillcolor="{color}" '
        f'color="#444444" '
        f'aws_type="{node.aws_type}" '
        f'config=\'{cfg_str}\' '
        f'iam_needs="{iam_str}" '
        f'tags=\'{tags_str}\' '
        f'tooltip="{tooltip}"'
        f'];'
    )
