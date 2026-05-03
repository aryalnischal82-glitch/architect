"""
Build the InfraGraph purely from the validated UpstreamPayload.
No source scanning. No heuristics. Every node and edge is explicitly derived
from what the upstream application declared.
"""

from __future__ import annotations
from dataclasses import dataclass, field

from ..schema import (
    UpstreamPayload, DependencyType, ComputeTarget,
    ComplianceFlag, CostTier, IngressType,
)
from .edges import InfraEdge, Relationship
from .nodes import InfraNode


@dataclass
class InfraGraph:
    nodes:        dict[str, InfraNode] = field(default_factory=dict)
    edges:        list[InfraEdge]      = field(default_factory=list)
    warnings:     list[str]            = field(default_factory=list)
    service_name: str                  = "service"
    alarms:       list[dict]           = field(default_factory=list)
    aws_region:   str                  = "us-east-1"
    aws_env:      str                  = "production"

    def add_node(self, node: InfraNode) -> None:
        self.nodes[node.node_id] = node

    def add_edge(self, edge: InfraEdge) -> None:
        self.edges.append(edge)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)


# ── Terraform resource type mapping ────────────────────────────────────────────

_COMPUTE_AWS_TYPE = {
    ComputeTarget.LAMBDA:  "aws_lambda_function",
    ComputeTarget.ECS:     "aws_ecs_service",
    ComputeTarget.ECS_GPU: "aws_ecs_service",
    ComputeTarget.BATCH:   "aws_batch_job_definition",
}

_DEPENDENCY_AWS_TYPE = {
    DependencyType.RDS:         "aws_db_instance",
    DependencyType.ELASTICACHE: "aws_elasticache_cluster",
    DependencyType.S3:          "aws_s3_bucket",
    DependencyType.SQS:         "aws_sqs_queue",
    DependencyType.SNS:         "aws_sns_topic",
    DependencyType.DYNAMODB:    "aws_dynamodb_table",
    DependencyType.SECRET:      "aws_secretsmanager_secret",
    DependencyType.SSM:         "aws_ssm_parameter",
    DependencyType.EVENTBRIDGE: "aws_cloudwatch_event_bus",
    DependencyType.COGNITO:     "aws_cognito_user_pool",
    DependencyType.MSK:         "aws_msk_cluster",
    DependencyType.OPENSEARCH:  "aws_opensearch_domain",
}

_DEPENDENCY_SUBNET = {
    DependencyType.RDS:         "private",
    DependencyType.ELASTICACHE: "private",
    DependencyType.S3:          "external",
    DependencyType.SQS:         "external",
    DependencyType.SNS:         "external",
    DependencyType.DYNAMODB:    "external",
    DependencyType.SECRET:      "external",
    DependencyType.SSM:         "external",
    DependencyType.EVENTBRIDGE: "external",
    DependencyType.COGNITO:     "external",
    DependencyType.MSK:         "private",
    DependencyType.OPENSEARCH:  "private",
}

_DEPENDENCY_IAM = {
    DependencyType.S3:       ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket"],
    DependencyType.SQS:      ["sqs:SendMessage", "sqs:ReceiveMessage", "sqs:DeleteMessage"],
    DependencyType.SNS:      ["sns:Publish"],
    DependencyType.DYNAMODB: ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:Query",
                               "dynamodb:Scan", "dynamodb:UpdateItem", "dynamodb:DeleteItem"],
    DependencyType.SECRET:   ["secretsmanager:GetSecretValue"],
    DependencyType.SSM:      ["ssm:GetParameter", "ssm:GetParameters"],
    DependencyType.EVENTBRIDGE: ["events:PutEvents"],
    DependencyType.COGNITO:  ["cognito-idp:InitiateAuth", "cognito-idp:GetUser"],
}

_DEPENDENCY_RELATIONSHIP = {
    DependencyType.RDS:         Relationship.READS_FROM,
    DependencyType.ELASTICACHE: Relationship.READS_FROM,
    DependencyType.S3:          Relationship.READS_FROM,
    DependencyType.SQS:         Relationship.READS_FROM,
    DependencyType.SNS:         Relationship.WRITES_TO,
    DependencyType.DYNAMODB:    Relationship.READS_FROM,
    DependencyType.SECRET:      Relationship.READS_FROM,
    DependencyType.SSM:         Relationship.READS_FROM,
    DependencyType.EVENTBRIDGE: Relationship.WRITES_TO,
    DependencyType.COGNITO:     Relationship.AUTHENTICATES_VIA,
    DependencyType.MSK:         Relationship.READS_FROM,
    DependencyType.OPENSEARCH:  Relationship.READS_FROM,
}


def build(payload: UpstreamPayload) -> InfraGraph:
    graph = InfraGraph(
        service_name=payload.service,
        aws_region=payload.aws.region,
        aws_env=payload.aws.environment.value,
        alarms=[
            {
                "metric":     a.metric,
                "threshold":  a.threshold,
                "period_sec": a.period_sec,
                "action":     a.action,
            }
            for a in payload.observability.alarms
        ],
    )
    compliance = [c.value for c in payload.compliance]
    tags = _build_tags(payload)

    # ── Compute ────────────────────────────────────────────────────
    compute_id = f"{payload.service}-compute"
    compute_node = InfraNode(
        node_id=compute_id,
        aws_type=_COMPUTE_AWS_TYPE[payload.compute.target],
        logical_name=payload.service,
        subnet_tier="private",
        config=_compute_config(payload),
        iam_actions=["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"],
        compliance_tags=compliance,
        tags=tags,
    )
    graph.add_node(compute_node)

    # ── Ingress ────────────────────────────────────────────────────
    if payload.ingress.type != IngressType.NONE:
        ingress_id = f"{payload.service}-ingress"
        ingress_node = InfraNode(
            node_id=ingress_id,
            aws_type=_ingress_aws_type(payload.ingress.type),
            logical_name=f"{payload.service}-{payload.ingress.type.value}",
            subnet_tier="public" if not payload.ingress.internal else "private",
            config={
                "port": payload.ingress.port,
                "health_check_path": payload.ingress.health_check_path,
                "internal": payload.ingress.internal,
            },
            compliance_tags=compliance,
            tags=tags,
        )
        graph.add_node(ingress_node)
        graph.add_edge(InfraEdge(
            source_id=ingress_id,
            target_id=compute_id,
            relationship=Relationship.ROUTES_TO,
            protocol="http",
            port=payload.ingress.port,
        ))

    # ── CloudWatch Log Group ───────────────────────────────────────
    log_id = f"{payload.service}-logs"
    graph.add_node(InfraNode(
        node_id=log_id,
        aws_type="aws_cloudwatch_log_group",
        logical_name=f"/aws/{payload.service}",
        subnet_tier="external",
        config={"retention_in_days": payload.observability.log_retention_days},
        iam_actions=["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"],
        compliance_tags=compliance,
        tags=tags,
    ))
    graph.add_edge(InfraEdge(
        source_id=compute_id,
        target_id=log_id,
        relationship=Relationship.LOGS_TO,
    ))

    # ── X-Ray ─────────────────────────────────────────────────────
    if payload.observability.xray_tracing:
        xray_id = f"{payload.service}-xray"
        graph.add_node(InfraNode(
            node_id=xray_id,
            aws_type="aws_xray_group",
            logical_name=f"{payload.service}-xray",
            subnet_tier="external",
            config={},
            iam_actions=["xray:PutTraceSegments", "xray:PutTelemetryRecords"],
            compliance_tags=compliance,
            tags=tags,
        ))
        graph.add_edge(InfraEdge(
            source_id=compute_id,
            target_id=xray_id,
            relationship=Relationship.WRITES_TO,
            label="traces",
        ))
        compute_node.iam_actions += ["xray:PutTraceSegments", "xray:PutTelemetryRecords"]

    # ── Dependencies ───────────────────────────────────────────────
    for dep in payload.dependencies:
        dep_id = f"{payload.service}-{dep.logical_name}"
        dep_config = _dependency_config(dep, payload.cost)
        dep_iam = _DEPENDENCY_IAM.get(dep.type, [])
        dep_subnet = _DEPENDENCY_SUBNET.get(dep.type, "external")

        node = InfraNode(
            node_id=dep_id,
            aws_type=_DEPENDENCY_AWS_TYPE[dep.type],
            logical_name=dep.logical_name,
            subnet_tier=dep_subnet,
            config=dep_config,
            iam_actions=dep_iam,
            compliance_tags=compliance,
            source_env_var=dep.env_var,
            tags=tags,
        )
        graph.add_node(node)

        rel = _DEPENDENCY_RELATIONSHIP.get(dep.type, Relationship.READS_FROM)
        graph.add_edge(InfraEdge(
            source_id=compute_id,
            target_id=dep_id,
            relationship=rel,
            label=dep.env_var or dep.logical_name,
        ))

        # SQS dead-letter queue
        if dep.type == DependencyType.SQS and dep.dlq:
            dlq_id = f"{dep_id}-dlq"
            graph.add_node(InfraNode(
                node_id=dlq_id,
                aws_type="aws_sqs_queue",
                logical_name=f"{dep.logical_name}-dlq",
                subnet_tier="external",
                config={"message_retention_seconds": 1209600},
                iam_actions=["sqs:ReceiveMessage", "sqs:DeleteMessage"],
                compliance_tags=compliance,
                tags=tags,
            ))
            graph.add_edge(InfraEdge(
                source_id=dep_id,
                target_id=dlq_id,
                relationship=Relationship.ROUTES_TO,
                label="dead-letter",
            ))

        # Secret rotation Lambda
        if dep.type == DependencyType.SECRET and dep.rotation:
            rot_id = f"{dep_id}-rotation"
            graph.add_node(InfraNode(
                node_id=rot_id,
                aws_type="aws_lambda_function",
                logical_name=f"{dep.logical_name}-rotation",
                subnet_tier="private",
                config={"rotation_strategy": dep.rotation},
                iam_actions=["secretsmanager:RotateSecret"],
                compliance_tags=compliance,
                tags=tags,
            ))
            graph.add_edge(InfraEdge(
                source_id=dep_id,
                target_id=rot_id,
                relationship=Relationship.TRIGGERS,
                label="rotate",
            ))

    # ── Egress (NAT / VPC endpoint hints) ─────────────────────────
    for rule in payload.egress:
        egress_id = f"{payload.service}-egress-{rule.name}"
        graph.add_node(InfraNode(
            node_id=egress_id,
            aws_type="external_endpoint",
            logical_name=rule.name,
            subnet_tier="external",
            config={
                "url": rule.url,
                "port": rule.port,
                "protocol": rule.protocol,
                "vpc_internal": rule.vpc_internal,
            },
            tags=tags,
        ))
        graph.add_edge(InfraEdge(
            source_id=compute_id,
            target_id=egress_id,
            relationship=Relationship.INVOKES,
            protocol=rule.protocol,
            port=rule.port,
        ))

    # ── WAF ────────────────────────────────────────────────────────
    if payload.security.waf:
        waf_id = f"{payload.service}-waf"
        graph.add_node(InfraNode(
            node_id=waf_id,
            aws_type="aws_wafv2_web_acl",
            logical_name=f"{payload.service}-waf",
            subnet_tier="public",
            config={"scope": "REGIONAL"},
            compliance_tags=compliance,
            tags=tags,
        ))
        ingress_id = f"{payload.service}-ingress"
        if ingress_id in graph.nodes:
            graph.add_edge(InfraEdge(
                source_id=waf_id,
                target_id=ingress_id,
                relationship=Relationship.ROUTES_TO,
                label="inspects",
            ))

    # ── Compliance warnings ────────────────────────────────────────
    _apply_compliance_warnings(graph, payload)

    return graph


# ── Config builders ────────────────────────────────────────────────────────────

def _compute_config(payload: UpstreamPayload) -> dict:
    c = payload.compute
    base = {
        "runtime": c.runtime,
        "memory_size": c.memory_mb,
        "timeout": c.timeout_sec,
        "handler": c.entry_point,
    }
    if c.target == ComputeTarget.LAMBDA:
        base["reserved_concurrent_executions"] = c.reserved_concurrency
        base["provisioned_concurrency"] = c.provisioned_concurrency
    else:
        base["cpu"] = c.cpu
        base["desired_count"] = c.desired_count
        base["min_count"] = c.min_count
        base["max_count"] = c.max_count
    return {k: v for k, v in base.items() if v is not None}


def _dependency_config(dep, cost_tier: CostTier) -> dict:
    is_prod = cost_tier == CostTier.PRODUCTION

    if dep.type == DependencyType.RDS:
        return {
            "engine": dep.engine.value if dep.engine else "postgres",
            "instance_class": dep.instance_class or ("db.t3.medium" if is_prod else "db.t3.micro"),
            "multi_az": dep.multi_az,
            "storage_encrypted": True,
            "deletion_protection": is_prod,
        }
    if dep.type == DependencyType.ELASTICACHE:
        return {
            "engine": "redis",
            "node_type": dep.node_type or ("cache.t3.small" if is_prod else "cache.t3.micro"),
        }
    if dep.type == DependencyType.S3:
        cfg = {"versioning": dep.versioning, "server_side_encryption": "aws:kms"}
        if dep.lifecycle_days:
            cfg["lifecycle_days"] = dep.lifecycle_days
        return cfg
    if dep.type == DependencyType.SQS:
        return {
            "fifo": dep.fifo,
            "visibility_timeout_seconds": dep.visibility_timeout_sec,
            "message_retention_seconds": 86400,
        }
    if dep.type == DependencyType.DYNAMODB:
        return {
            "billing_mode": dep.billing_mode.value,
            "point_in_time_recovery": dep.point_in_time_recovery,
            "server_side_encryption": True,
        }
    if dep.type == DependencyType.SECRET:
        return {"recovery_window_in_days": 7 if is_prod else 0}
    return {}


def _ingress_aws_type(ingress_type: IngressType) -> str:
    return {
        IngressType.ALB:              "aws_lb",
        IngressType.API_GATEWAY_HTTP: "aws_apigatewayv2_api",
        IngressType.API_GATEWAY_REST: "aws_api_gateway_rest_api",
        IngressType.API_GATEWAY_WS:   "aws_apigatewayv2_api",
        IngressType.NLB:              "aws_lb",
    }.get(ingress_type, "aws_lb")


def _build_tags(payload: UpstreamPayload) -> dict:
    t = {
        "service": payload.service,
        "environment": payload.aws.environment.value,
    }
    if payload.tags.team:
        t["team"] = payload.tags.team
    if payload.tags.owner:
        t["owner"] = payload.tags.owner
    if payload.tags.repo:
        t["repo"] = payload.tags.repo
    if payload.tags.cost_center:
        t["cost_center"] = payload.tags.cost_center
    t.update(payload.tags.extra)
    return t


def _apply_compliance_warnings(graph: InfraGraph, payload: UpstreamPayload) -> None:
    flags = {c.value for c in payload.compliance}

    if "pci" in flags:
        if not payload.security.waf:
            graph.warn("PCI: WAF is required but security.waf=false — set to true.")
        if not payload.security.vpc_flow_logs:
            graph.warn("PCI: VPC Flow Logs required — set security.vpc_flow_logs=true.")
        if not payload.security.cloudtrail:
            graph.warn("PCI: CloudTrail required — set security.cloudtrail=true.")

    if "hipaa" in flags:
        for node in graph.nodes.values():
            if node.aws_type in ("aws_db_instance", "aws_s3_bucket", "aws_dynamodb_table"):
                node.config["storage_encrypted"] = True
                node.config["kms_key_id"] = "TBD — provide KMS CMK ARN"
        if not payload.security.cloudtrail:
            graph.warn("HIPAA: CloudTrail required — set security.cloudtrail=true.")
        if not payload.security.guardduty:
            graph.warn("HIPAA: GuardDuty required — set security.guardduty=true.")

    if "gdpr" in flags:
        graph.warn("GDPR: Verify S3 bucket policy restricts data to required regions.")
        graph.warn("GDPR: Set data retention tags on CloudWatch log groups.")
