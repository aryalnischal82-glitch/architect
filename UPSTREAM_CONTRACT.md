# Upstream Application Contract

## What is this document?

This document defines the exact payload the upstream application must produce
and send to **The Architect**. The Architect is a pure transformer — it does
not scan source code, make guesses, or infer missing fields. Everything it
needs to build the infrastructure graph must be present in this payload.

The upstream application owns source code analysis. The Architect owns
infrastructure graph generation. This document is the boundary between them.

---

## Delivery format

The payload must be a single **JSON** or **YAML** file passed to The Architect
as its first argument:

```bash
architect payload.json ./output
architect payload.yaml ./output
```

The Architect validates the payload against its schema on startup. Any
validation error will halt execution and print the exact field that failed.

---

## Top-level structure

```
payload
├── service        (required)
├── aws            (required)
├── compute        (required)
├── ingress        (optional, defaults to ALB on port 443)
├── dependencies   (optional, list)
├── egress         (optional, list)
├── compliance     (optional, list)
├── security       (optional, defaults to all false)
├── observability  (optional)
├── cost           (optional, defaults to "production")
└── tags           (optional)
```

The three required blocks — `service`, `aws`, `compute` — are the minimum
for The Architect to produce any output. Every other block adds fidelity.

---

## 1. `service` — required

```json
"service": "order-service"
```

| Rule | Detail |
|---|---|
| Type | String |
| Format | Lowercase, hyphens only. No spaces, underscores, or dots. |
| Used for | Terraform resource name prefix, CloudWatch log group path, IAM role name, all node IDs in the graph |
| Example | `"payments-api"`, `"user-auth-service"`, `"inventory-worker"` |

This value becomes the prefix for every AWS resource The Architect generates.
Choose it carefully — it propagates everywhere.

---

## 2. `aws` — required

```json
"aws": {
  "region":      "us-east-1",
  "account_id":  "123456789012",
  "environment": "production"
}
```

| Field | Type | Required | Values | Purpose |
|---|---|---|---|---|
| `region` | string | yes | Any valid AWS region | Terraform provider region |
| `account_id` | string | yes | 12-digit AWS account ID | IAM ARN construction |
| `environment` | string | yes | `dev` `staging` `production` | Drives cost tier defaults, multi-AZ decisions, deletion protection |

**Effect of `environment` on downstream resources:**

| Setting | `dev` | `staging` | `production` |
|---|---|---|---|
| RDS multi-AZ | false | false | true |
| RDS deletion protection | false | false | true |
| RDS instance class default | db.t3.micro | db.t3.small | db.t3.medium |
| ElastiCache node type default | cache.t3.micro | cache.t3.micro | cache.t3.small |
| Secret recovery window | 0 days (immediate) | 0 days | 7 days |

---

## 3. `compute` — required

Describes the runtime unit that runs the application code.

```json
"compute": {
  "target":     "ecs",
  "runtime":    "container:python:3.12-slim",
  "memory_mb":  2048,
  "timeout_sec": 60,
  "entry_point": "uvicorn app.main:app --host 0.0.0.0 --port 8080",
  "dockerfile":  true,
  "cpu":         1024,
  "desired_count": 3,
  "min_count":   2,
  "max_count":   10
}
```

### 3.1 `target` — required

| Value | Terraform resource | Use when |
|---|---|---|
| `lambda` | `aws_lambda_function` | No Dockerfile, event-driven or short HTTP, timeout ≤ 15min, memory ≤ 10GB |
| `ecs` | `aws_ecs_service` | Dockerfile present, long-running HTTP server, needs more than Lambda allows |
| `ecs-gpu` | `aws_ecs_service` | ECS with GPU-enabled instance type (ML workloads) |
| `batch` | `aws_batch_job_definition` | Long-running jobs, no persistent server, triggered on demand |

### 3.2 `runtime` — required

Format depends on target:

| Target | Format | Examples |
|---|---|---|
| `lambda` | AWS Lambda runtime string | `python3.12` `nodejs20.x` `java21` `provided.al2023` |
| `ecs` / `ecs-gpu` / `batch` | `container:<image>` | `container:python:3.12-slim` `container:node:20-alpine` `container:openjdk:21` |

### 3.3 Fields by target

**Lambda fields:**

| Field | Type | Default | Purpose |
|---|---|---|---|
| `memory_mb` | int | 512 | Lambda memory allocation. 128–10240 MB |
| `timeout_sec` | int | 30 | Max execution time. 1–900 seconds |
| `entry_point` | string | null | Handler in `module.function` format e.g. `app.handler` |
| `reserved_concurrency` | int | null | Hard cap on simultaneous executions. null = unreserved |
| `provisioned_concurrency` | int | null | Pre-warmed instances. null = none |

**ECS / Batch fields:**

| Field | Type | Default | Purpose |
|---|---|---|---|
| `memory_mb` | int | 512 | Container memory in MB |
| `timeout_sec` | int | 30 | Task/job timeout |
| `entry_point` | string | null | Container CMD override |
| `dockerfile` | bool | false | Signals a Dockerfile is present. Set to true for ECS. |
| `cpu` | int | null | Fargate CPU units. Valid: 256, 512, 1024, 2048, 4096 |
| `desired_count` | int | null | Target number of running tasks |
| `min_count` | int | null | Minimum tasks for auto-scaling |
| `max_count` | int | null | Maximum tasks for auto-scaling |

---

## 4. `ingress` — optional

Describes how traffic enters the service. Defaults to ALB on port 443 if omitted.

```json
"ingress": {
  "type":              "alb",
  "port":              443,
  "health_check_path": "/health",
  "internal":          false
}
```

| Field | Type | Default | Values |
|---|---|---|---|
| `type` | string | `alb` | See table below |
| `port` | int | 443 | Any valid port number |
| `health_check_path` | string | `/health` | URL path for ALB/NLB health checks |
| `internal` | bool | false | `true` = VPC-internal only, no internet-facing ALB |

**Ingress type → Terraform resource mapping:**

| Value | Terraform resource | Use when |
|---|---|---|
| `alb` | `aws_lb` (application) | HTTP/HTTPS, path-based routing, most services |
| `api-gateway-http` | `aws_apigatewayv2_api` | Lightweight HTTP APIs, Lambda backends |
| `api-gateway-rest` | `aws_api_gateway_rest_api` | REST APIs needing usage plans, API keys, request validation |
| `api-gateway-websocket` | `aws_apigatewayv2_api` | WebSocket connections |
| `nlb` | `aws_lb` (network) | TCP/UDP, gRPC, extreme low latency, static IPs needed |
| `none` | — | Background workers, batch jobs, event consumers — no inbound traffic |

---

## 5. `dependencies` — optional, list

Each entry represents one AWS resource the service needs to connect to.
Every dependency becomes a node in the infrastructure graph with a directed
edge from the compute resource.

```json
"dependencies": [
  { "type": "rds",      ... },
  { "type": "s3",       ... },
  { "type": "sqs",      ... }
]
```

### Common fields on every dependency

| Field | Type | Required | Purpose |
|---|---|---|---|
| `type` | string | yes | Resource type. See full list below. |
| `logical_name` | string | yes | Human name used as the Terraform resource identifier and graph node label. Lowercase, hyphens only. |
| `env_var` | string | recommended | The environment variable the application reads to connect. Passed through to the graph edge label so the Terraform generator knows which SSM/Secrets Manager path to wire at runtime. |

### 5.1 `type: rds` — Relational database

```json
{
  "type":           "rds",
  "logical_name":   "orders-db",
  "env_var":        "DATABASE_URL",
  "engine":         "aurora-postgres",
  "multi_az":       true,
  "instance_class": "db.r6g.large"
}
```

| Field | Type | Default | Values / Notes |
|---|---|---|---|
| `engine` | string | `postgres` | `postgres` `mysql` `aurora-postgres` `aurora-mysql` |
| `multi_az` | bool | false | Set true for production. Drives Multi-AZ standby replica. |
| `instance_class` | string | env-dependent | e.g. `db.t3.micro` `db.t3.medium` `db.r6g.large`. Omit to use environment default. |

**What The Architect emits for RDS:**
- `aws_db_instance` or `aws_rds_cluster` node in the private subnet
- `storage_encrypted: true` always
- `deletion_protection: true` when `environment=production`
- Compliance: if `hipaa` declared, `kms_key_id` field added as a placeholder

### 5.2 `type: elasticache` — Redis / Memcached cache

```json
{
  "type":         "elasticache",
  "logical_name": "session-cache",
  "env_var":      "REDIS_URL",
  "node_type":    "cache.r6g.large"
}
```

| Field | Type | Default | Notes |
|---|---|---|---|
| `node_type` | string | env-dependent | e.g. `cache.t3.micro` `cache.r6g.large`. Omit to use environment default. |

### 5.3 `type: s3` — Object storage bucket

```json
{
  "type":           "s3",
  "logical_name":   "order-documents",
  "env_var":        "DOCUMENTS_BUCKET",
  "versioning":     true,
  "lifecycle_days": 365
}
```

| Field | Type | Default | Notes |
|---|---|---|---|
| `versioning` | bool | true | Enable S3 versioning |
| `lifecycle_days` | int | null | Expire objects after N days. null = never expire. |

**What The Architect always sets on S3:**
- `server_side_encryption: aws:kms`
- IAM actions: `s3:GetObject` `s3:PutObject` `s3:DeleteObject` `s3:ListBucket`

### 5.4 `type: sqs` — Queue

```json
{
  "type":                   "sqs",
  "logical_name":           "order-created-queue",
  "env_var":                "ORDER_CREATED_QUEUE_URL",
  "fifo":                   false,
  "visibility_timeout_sec": 60,
  "dlq":                    true
}
```

| Field | Type | Default | Notes |
|---|---|---|---|
| `fifo` | bool | false | FIFO queue for strict ordering. Name will be suffixed `.fifo` by Terraform generator. |
| `visibility_timeout_sec` | int | 30 | Must be ≥ your Lambda/ECS task timeout. |
| `dlq` | bool | false | **Set true to auto-generate a dead-letter queue.** The DLQ is a separate `aws_sqs_queue` resource with 14-day retention. It does not need its own dependency entry. |

**IAM actions emitted:** `sqs:SendMessage` `sqs:ReceiveMessage` `sqs:DeleteMessage`

### 5.5 `type: sns` — Notification topic

```json
{
  "type":         "sns",
  "logical_name": "order-events-topic",
  "env_var":      "ORDER_EVENTS_TOPIC_ARN"
}
```

No additional fields. **IAM action emitted:** `sns:Publish`

### 5.6 `type: dynamodb` — NoSQL table

```json
{
  "type":                   "dynamodb",
  "logical_name":           "order-sessions",
  "env_var":                "SESSIONS_TABLE",
  "billing_mode":           "PAY_PER_REQUEST",
  "point_in_time_recovery": true
}
```

| Field | Type | Default | Notes |
|---|---|---|---|
| `billing_mode` | string | `PAY_PER_REQUEST` | `PAY_PER_REQUEST` or `PROVISIONED` |
| `point_in_time_recovery` | bool | true | 35-day PITR backup |

**What The Architect always sets:** `server_side_encryption: true`

**IAM actions emitted:** `dynamodb:GetItem` `dynamodb:PutItem` `dynamodb:Query` `dynamodb:Scan` `dynamodb:UpdateItem` `dynamodb:DeleteItem`

### 5.7 `type: secret` — Secrets Manager secret

```json
{
  "type":         "secret",
  "logical_name": "db-credentials",
  "env_var":      "DB_SECRET_ARN",
  "rotation":     "rds-single-user"
}
```

| Field | Type | Default | Notes |
|---|---|---|---|
| `rotation` | string | null | If set, The Architect auto-generates a rotation Lambda node. Value is passed as the rotation strategy to the Terraform generator. Use `rds-single-user` for RDS password rotation. |

**What The Architect always sets:** `recovery_window_in_days: 7` (production) or `0` (dev/staging)

**IAM action emitted:** `secretsmanager:GetSecretValue`

### 5.8 `type: ssm` — SSM Parameter Store

```json
{
  "type":         "ssm",
  "logical_name": "feature-flags",
  "env_var":      "FEATURE_FLAGS_PATH"
}
```

**IAM actions emitted:** `ssm:GetParameter` `ssm:GetParameters`

### 5.9 `type: eventbridge` — EventBridge custom bus

```json
{
  "type":         "eventbridge",
  "logical_name": "domain-events-bus",
  "env_var":      "EVENT_BUS_ARN"
}
```

**IAM action emitted:** `events:PutEvents`

### 5.10 `type: cognito` — Cognito User Pool

```json
{
  "type":         "cognito",
  "logical_name": "customer-pool",
  "env_var":      "COGNITO_USER_POOL_ID"
}
```

**IAM actions emitted:** `cognito-idp:InitiateAuth` `cognito-idp:GetUser`

### 5.11 `type: msk` — Managed Streaming for Kafka

```json
{
  "type":         "msk",
  "logical_name": "events-kafka",
  "env_var":      "KAFKA_BOOTSTRAP_SERVERS"
}
```

Placed in the **private subnet**. No IAM actions emitted (MSK uses network-level access control).

### 5.12 `type: opensearch` — OpenSearch Service domain

```json
{
  "type":         "opensearch",
  "logical_name": "product-search",
  "env_var":      "OPENSEARCH_ENDPOINT"
}
```

Placed in the **private subnet**.

---

## 6. `egress` — optional, list

Every external service the application calls over the network. Each entry
becomes an `external_endpoint` node with an outbound edge from the compute
resource. The Terraform generator uses this to emit security group egress
rules and NAT Gateway configuration.

```json
"egress": [
  {
    "name":         "stripe-payments",
    "url":          "https://api.stripe.com",
    "port":         443,
    "protocol":     "https",
    "vpc_internal": false
  },
  {
    "name":         "inventory-service",
    "url":          "https://inventory.internal",
    "port":         8080,
    "protocol":     "https",
    "vpc_internal": true
  }
]
```

| Field | Type | Default | Notes |
|---|---|---|---|
| `name` | string | — | Short identifier. Becomes the node label in the graph. |
| `url` | string | — | Full URL of the external service. |
| `port` | int | 443 | Egress port for the security group rule. |
| `protocol` | string | `https` | `https` `http` `grpc` `tcp` |
| `vpc_internal` | bool | false | `true` = target is reachable over VPC DNS, no NAT Gateway needed. `false` = public internet, NAT Gateway or VPC endpoint required. |

---

## 7. `compliance` — optional, list

Compliance flags that apply to this service. Each flag triggers additional
resource configuration and validation warnings.

```json
"compliance": ["pci", "gdpr"]
```

**Accepted values:** `pci` `hipaa` `gdpr` `sox` `fedramp`

**What each flag does:**

| Flag | Effect on graph | Warnings emitted if security config is incomplete |
|---|---|---|
| `pci` | Tags all resources with `pci`. Forces `storage_encrypted: true` on RDS and S3. | If `security.waf=false`, `security.vpc_flow_logs=false`, or `security.cloudtrail=false` |
| `hipaa` | Adds `kms_key_id: TBD` placeholder to all RDS, S3, DynamoDB nodes. | If `security.cloudtrail=false` or `security.guardduty=false` |
| `gdpr` | Tags all resources with `gdpr`. | Always warns to verify S3 bucket region restriction and CloudWatch log retention tags. |
| `sox` | Tags all resources with `sox`. | No automatic resource changes. Human review required. |
| `fedramp` | Tags all resources with `fedramp`. | No automatic resource changes. Human review required. |

Multiple flags can be combined: `["pci", "gdpr"]`

---

## 8. `security` — optional

```json
"security": {
  "waf":           true,
  "vpc_flow_logs": true,
  "cloudtrail":    true,
  "guardduty":     true,
  "force_ssl":     true
}
```

All fields default to **false** except `force_ssl` which defaults to **true**.

| Field | Default | What The Architect emits when true |
|---|---|---|
| `waf` | false | `aws_wafv2_web_acl` node in the public subnet, edge from WAF → ingress |
| `vpc_flow_logs` | false | Noted in graph metadata. Terraform generator emits `aws_flow_log` resource. |
| `cloudtrail` | false | Noted in graph metadata. Terraform generator emits `aws_cloudtrail` resource. |
| `guardduty` | false | Noted in graph metadata. Terraform generator emits `aws_guardduty_detector` resource. |
| `force_ssl` | true | ALB listener rule to redirect HTTP → HTTPS. |

**If compliance flags are declared, The Architect will emit warnings for any
required security fields that are set to false.** See section 7.

---

## 9. `observability` — optional

```json
"observability": {
  "log_retention_days": 90,
  "xray_tracing":       true,
  "custom_metrics":     true,
  "alarms": [
    {
      "metric":     "HTTPCode_Target_5XX_Count",
      "threshold":  10,
      "period_sec": 60,
      "action":     "pagerduty"
    },
    {
      "metric":     "TargetResponseTime",
      "threshold":  2.0,
      "period_sec": 60,
      "action":     "slack"
    }
  ]
}
```

| Field | Type | Default | Notes |
|---|---|---|---|
| `log_retention_days` | int | 30 | CloudWatch log group retention. Set to 90+ for compliance workloads. |
| `xray_tracing` | bool | false | Adds `aws_xray_group` node and `xray:PutTraceSegments` + `xray:PutTelemetryRecords` to the IAM role. |
| `custom_metrics` | bool | false | Noted in graph metadata. Terraform generator emits CloudWatch namespace. |
| `alarms` | list | [] | Each entry becomes an `aws_cloudwatch_metric_alarm` resource in the Terraform generator. |

**Alarm fields:**

| Field | Type | Required | Notes |
|---|---|---|---|
| `metric` | string | yes | CloudWatch metric name e.g. `HTTPCode_Target_5XX_Count` `Errors` `Duration` `TargetResponseTime` `UnHealthyHostCount` |
| `threshold` | float | yes | The value that triggers the alarm |
| `period_sec` | int | yes | Evaluation period in seconds. Common values: `60` `300` |
| `action` | string | yes | `pagerduty` `slack` `email`. The Terraform generator maps these to SNS topic ARNs. |

---

## 10. `cost` — optional

```json
"cost": "production"
```

| Value | Effect |
|---|---|
| `dev` | Smallest instance sizes. No multi-AZ. Immediate secret deletion. |
| `staging` | Small instance sizes. No multi-AZ. |
| `production` | Medium instance sizes. Multi-AZ for RDS. 7-day secret recovery. |

This field acts as a global default for any resource-level size fields that
are omitted. It does not override fields that are explicitly set in
`dependencies`.

---

## 11. `tags` — optional

```json
"tags": {
  "team":        "platform-engineering",
  "owner":       "nischal@example.com",
  "repo":        "github.com/example/order-service",
  "cost_center": "CC-1042",
  "extra": {
    "project": "replatform-2025"
  }
}
```

| Field | Purpose |
|---|---|
| `team` | Applied as `team` tag on every AWS resource |
| `owner` | Applied as `owner` tag. Use an email or team alias. |
| `repo` | Applied as `repo` tag. Used for cost attribution and drift tracking. |
| `cost_center` | Applied as `cost_center` tag. Used by finance for AWS cost allocation. |
| `extra` | Any additional key-value pairs. Applied as-is to every resource. |

The Architect automatically adds `service` and `environment` tags to every
resource regardless of what is provided here.

---

## Validation rules

The Architect will reject the payload and halt with an error if any of these
are violated:

| Rule | Error |
|---|---|
| `service` contains spaces, uppercase, or dots | ValidationError on `service` |
| `aws.account_id` is not 12 digits | ValidationError on `aws.account_id` |
| `aws.environment` is not `dev`, `staging`, or `production` | ValidationError on `aws.environment` |
| `compute.target` is not a recognised value | ValidationError on `compute.target` |
| `compute.runtime` is missing | ValidationError on `compute.runtime` |
| Any `dependency.type` is not a recognised value | ValidationError on `dependencies[n].type` |
| Any `dependency.logical_name` is missing | ValidationError on `dependencies[n].logical_name` |
| `ingress.type` is not a recognised value | ValidationError on `ingress.type` |
| `compliance` contains an unrecognised flag | ValidationError on `compliance` |

---

## What The Architect will NOT accept

- Source code paths or file references
- Raw environment variable values (secrets, connection strings)
- Terraform-specific syntax or HCL
- AWS ARNs for resources that don't exist yet (use logical names)
- Empty string values for required fields

---

## Minimal valid payload

This is the smallest payload that will produce a useful output:

```json
{
  "service": "my-service",
  "aws": {
    "region":      "us-east-1",
    "account_id":  "123456789012",
    "environment": "production"
  },
  "compute": {
    "target":  "lambda",
    "runtime": "python3.12"
  }
}
```

This produces a Lambda node, an ALB, a CloudWatch log group, and a minimal
IAM role. No warnings. Suitable as a starting point before dependencies are known.

---

## Complete annotated reference payload

```json
{
  "service": "order-service",

  "aws": {
    "region":      "us-east-1",
    "account_id":  "123456789012",
    "environment": "production"
  },

  "compute": {
    "target":        "ecs",
    "runtime":       "container:python:3.12-slim",
    "memory_mb":     2048,
    "timeout_sec":   60,
    "entry_point":   "uvicorn app.main:app --host 0.0.0.0 --port 8080",
    "dockerfile":    true,
    "cpu":           1024,
    "desired_count": 3,
    "min_count":     2,
    "max_count":     10
  },

  "ingress": {
    "type":              "alb",
    "port":              443,
    "health_check_path": "/health",
    "internal":          false
  },

  "dependencies": [
    {
      "type":           "rds",
      "logical_name":   "orders-db",
      "env_var":        "DATABASE_URL",
      "engine":         "aurora-postgres",
      "multi_az":       true,
      "instance_class": "db.r6g.large"
    },
    {
      "type":         "elasticache",
      "logical_name": "session-cache",
      "env_var":      "REDIS_URL",
      "node_type":    "cache.r6g.large"
    },
    {
      "type":           "s3",
      "logical_name":   "order-documents",
      "env_var":        "DOCUMENTS_BUCKET",
      "versioning":     true,
      "lifecycle_days": 365
    },
    {
      "type":                   "sqs",
      "logical_name":           "order-created-queue",
      "env_var":                "ORDER_CREATED_QUEUE_URL",
      "fifo":                   false,
      "visibility_timeout_sec": 60,
      "dlq":                    true
    },
    {
      "type":                   "sqs",
      "logical_name":           "order-fulfillment-queue",
      "env_var":                "ORDER_FULFILLMENT_QUEUE_URL",
      "fifo":                   true,
      "visibility_timeout_sec": 120,
      "dlq":                    true
    },
    {
      "type":         "sns",
      "logical_name": "order-events-topic",
      "env_var":      "ORDER_EVENTS_TOPIC_ARN"
    },
    {
      "type":                   "dynamodb",
      "logical_name":           "order-sessions",
      "env_var":                "SESSIONS_TABLE",
      "billing_mode":           "PAY_PER_REQUEST",
      "point_in_time_recovery": true
    },
    {
      "type":         "secret",
      "logical_name": "db-credentials",
      "env_var":      "DB_SECRET_ARN",
      "rotation":     "rds-single-user"
    },
    {
      "type":         "secret",
      "logical_name": "stripe-key",
      "env_var":      "STRIPE_SECRET_KEY"
    },
    {
      "type":         "cognito",
      "logical_name": "customer-pool",
      "env_var":      "COGNITO_USER_POOL_ID"
    }
  ],

  "egress": [
    {
      "name":         "stripe-payments",
      "url":          "https://api.stripe.com",
      "port":         443,
      "protocol":     "https",
      "vpc_internal": false
    },
    {
      "name":         "shippo-shipping",
      "url":          "https://api.goshippo.com",
      "port":         443,
      "protocol":     "https",
      "vpc_internal": false
    },
    {
      "name":         "inventory-service",
      "url":          "https://inventory.internal",
      "port":         8080,
      "protocol":     "https",
      "vpc_internal": true
    }
  ],

  "compliance": ["pci", "gdpr"],

  "security": {
    "waf":           true,
    "vpc_flow_logs": true,
    "cloudtrail":    true,
    "guardduty":     true,
    "force_ssl":     true
  },

  "observability": {
    "log_retention_days": 90,
    "xray_tracing":       true,
    "custom_metrics":     true,
    "alarms": [
      {
        "metric":     "HTTPCode_Target_5XX_Count",
        "threshold":  10,
        "period_sec": 60,
        "action":     "pagerduty"
      },
      {
        "metric":     "TargetResponseTime",
        "threshold":  2.0,
        "period_sec": 60,
        "action":     "slack"
      },
      {
        "metric":     "UnHealthyHostCount",
        "threshold":  1,
        "period_sec": 60,
        "action":     "pagerduty"
      }
    ]
  },

  "cost": "production",

  "tags": {
    "team":        "platform-engineering",
    "owner":       "nischal@example.com",
    "repo":        "github.com/example/order-service",
    "cost_center": "CC-1042"
  }
}
```

---

## Quick reference — all accepted string values

| Field | Accepted values |
|---|---|
| `aws.environment` | `dev` `staging` `production` |
| `compute.target` | `lambda` `ecs` `ecs-gpu` `batch` |
| `compute.runtime` (Lambda) | `python3.12` `python3.11` `nodejs20.x` `nodejs18.x` `java21` `java17` `go1.x` `provided.al2023` |
| `compute.runtime` (ECS/Batch) | `container:<any valid Docker image>` |
| `ingress.type` | `alb` `api-gateway-http` `api-gateway-rest` `api-gateway-websocket` `nlb` `none` |
| `dependency.type` | `rds` `elasticache` `s3` `sqs` `sns` `dynamodb` `secret` `ssm` `eventbridge` `cognito` `msk` `opensearch` |
| `dependency.engine` (RDS only) | `postgres` `mysql` `aurora-postgres` `aurora-mysql` |
| `dependency.billing_mode` (DynamoDB only) | `PAY_PER_REQUEST` `PROVISIONED` |
| `compliance[]` | `pci` `hipaa` `gdpr` `sox` `fedramp` |
| `cost` | `dev` `staging` `production` |
| `observability.alarms[].action` | `pagerduty` `slack` `email` |
