"""
Input schema for The Architect.

The upstream application is responsible for scanning source code and producing
an UpstreamPayload. The Architect validates it, builds the infrastructure graph,
and emits the outputs for the downstream Terraform generator.
"""

from __future__ import annotations
from enum import Enum
from typing import Any
from pydantic import BaseModel, Field


# ── Enums ──────────────────────────────────────────────────────────────────────

class ComputeTarget(str, Enum):
    LAMBDA      = "lambda"
    ECS         = "ecs"
    ECS_GPU     = "ecs-gpu"
    BATCH       = "batch"


class IngressType(str, Enum):
    ALB                  = "alb"
    API_GATEWAY_HTTP     = "api-gateway-http"
    API_GATEWAY_REST     = "api-gateway-rest"
    API_GATEWAY_WS       = "api-gateway-websocket"
    NLB                  = "nlb"
    NONE                 = "none"


class DependencyType(str, Enum):
    RDS          = "rds"
    ELASTICACHE  = "elasticache"
    S3           = "s3"
    SQS          = "sqs"
    SNS          = "sns"
    DYNAMODB     = "dynamodb"
    SECRET       = "secret"
    SSM          = "ssm"
    EVENTBRIDGE  = "eventbridge"
    COGNITO      = "cognito"
    MSK          = "msk"
    OPENSEARCH   = "opensearch"


class DbEngine(str, Enum):
    POSTGRES        = "postgres"
    MYSQL           = "mysql"
    AURORA_POSTGRES = "aurora-postgres"
    AURORA_MYSQL    = "aurora-mysql"


class BillingMode(str, Enum):
    PAY_PER_REQUEST = "PAY_PER_REQUEST"
    PROVISIONED     = "PROVISIONED"


class CostTier(str, Enum):
    DEV        = "dev"
    STAGING    = "staging"
    PRODUCTION = "production"


class ComplianceFlag(str, Enum):
    PCI     = "pci"
    HIPAA   = "hipaa"
    GDPR    = "gdpr"
    SOX     = "sox"
    FEDRAMP = "fedramp"


class Environment(str, Enum):
    DEV        = "dev"
    STAGING    = "staging"
    PRODUCTION = "production"


# ── Sub-models ─────────────────────────────────────────────────────────────────

class AwsTarget(BaseModel):
    region:      str
    account_id:  str
    environment: Environment = Environment.PRODUCTION


class ComputeConfig(BaseModel):
    target:                   ComputeTarget
    runtime:                  str            # e.g. python3.12, nodejs20.x, container:python:3.12
    memory_mb:                int            = 512
    timeout_sec:              int            = 30
    entry_point:              str | None     = None   # Lambda handler string
    reserved_concurrency:     int | None     = None
    provisioned_concurrency:  int | None     = None
    # ECS / Batch
    cpu:                      int | None     = None   # Fargate CPU units
    desired_count:            int | None     = None
    min_count:                int | None     = None
    max_count:                int | None     = None
    dockerfile:               bool           = False


class IngressConfig(BaseModel):
    type:               IngressType = IngressType.ALB
    port:               int         = 443
    health_check_path:  str         = "/health"
    internal:           bool        = False


class Dependency(BaseModel):
    type:         DependencyType
    logical_name: str
    env_var:      str | None  = None   # env var the compute reads to connect

    # RDS
    engine:         DbEngine | None = None
    multi_az:       bool            = False
    instance_class: str | None      = None

    # ElastiCache
    node_type:  str | None = None

    # S3
    versioning:    bool      = True
    lifecycle_days: int | None = None

    # SQS
    fifo:                  bool = False
    visibility_timeout_sec: int = 30
    dlq:                   bool = False

    # DynamoDB
    billing_mode:            BillingMode = BillingMode.PAY_PER_REQUEST
    point_in_time_recovery:  bool        = True

    # Secret / SSM
    rotation: str | None = None   # e.g. rds-single-user


class EgressRule(BaseModel):
    name:         str
    url:          str
    port:         int  = 443
    protocol:     str  = "https"
    vpc_internal: bool = False


class SecurityConfig(BaseModel):
    waf:            bool = False
    vpc_flow_logs:  bool = False
    cloudtrail:     bool = False
    guardduty:      bool = False
    force_ssl:      bool = True


class Alarm(BaseModel):
    metric:     str
    threshold:  float
    period_sec: int
    action:     str   # pagerduty | slack | email


class ObservabilityConfig(BaseModel):
    log_retention_days: int         = 30
    xray_tracing:       bool        = False
    custom_metrics:     bool        = False
    alarms:             list[Alarm] = Field(default_factory=list)


class Tags(BaseModel):
    team:        str | None = None
    owner:       str | None = None
    repo:        str | None = None
    cost_center: str | None = None
    extra:       dict[str, str] = Field(default_factory=dict)


# ── Root payload ───────────────────────────────────────────────────────────────

class UpstreamPayload(BaseModel):
    """
    The complete input contract from the upstream application to The Architect.
    The upstream app scans the source repo and produces this payload.
    The Architect never touches source code — it only processes this payload.
    """

    # Required
    service:      str
    aws:          AwsTarget
    compute:      ComputeConfig

    # Optional but strongly recommended
    ingress:      IngressConfig              = Field(default_factory=IngressConfig)
    dependencies: list[Dependency]           = Field(default_factory=list)
    egress:       list[EgressRule]           = Field(default_factory=list)
    compliance:   list[ComplianceFlag]       = Field(default_factory=list)
    security:     SecurityConfig             = Field(default_factory=SecurityConfig)
    observability: ObservabilityConfig       = Field(default_factory=ObservabilityConfig)
    cost:         CostTier                   = CostTier.PRODUCTION
    tags:         Tags                       = Field(default_factory=Tags)
