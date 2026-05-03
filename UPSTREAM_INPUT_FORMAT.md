# Upstream Input Format

This is what the upstream application should provide to The Architect.
The Architect can infer a lot from raw source code alone, but a structured
input contract makes every inference higher-confidence and removes ambiguity
on things the scanner can never know (team ownership, cost budget, target
AWS account, etc.).

---

## Format: `architect-manifest.yaml`

This file lives at the repo root. The upstream application creates it.
The Architect reads it first, before scanning any source code, and treats
it as ground truth that overrides anything the scanner infers.

```yaml
# ─────────────────────────────────────────────────────────────────
# REQUIRED
# ─────────────────────────────────────────────────────────────────

# Unique name for this service. Becomes the Terraform module name,
# resource name prefix, and log group path.
service: payments-api

# AWS deployment target
aws:
  region: us-east-1
  account_id: "123456789012"
  environment: production          # dev | staging | production

# ─────────────────────────────────────────────────────────────────
# COMPUTE — override or confirm the scanner's decision
# ─────────────────────────────────────────────────────────────────
compute:
  # Options: lambda | ecs | ecs-gpu | batch
  # If omitted, The Architect decides based on Dockerfile + deps.
  target: lambda

  memory_mb: 512
  timeout_sec: 30

  # Lambda-specific
  reserved_concurrency: 100        # null = unreserved
  provisioned_concurrency: 10      # null = none

  # ECS-specific (ignored if target=lambda)
  cpu: 256                         # Fargate CPU units
  desired_count: 2
  min_count: 1
  max_count: 10

# ─────────────────────────────────────────────────────────────────
# INBOUND TRAFFIC
# ─────────────────────────────────────────────────────────────────
ingress:
  # Options: alb | api-gateway-http | api-gateway-rest |
  #          api-gateway-websocket | nlb | none
  type: alb
  port: 443
  health_check_path: /health
  internal: false                  # true = VPC-internal only

# ─────────────────────────────────────────────────────────────────
# DEPENDENCIES — what this service needs
# Each entry becomes a node in the infrastructure graph.
# ─────────────────────────────────────────────────────────────────
dependencies:

  # Relational database
  - type: rds
    logical_name: payments-db
    engine: postgres               # postgres | mysql | aurora-postgres | aurora-mysql
    env_var: DATABASE_URL          # which env var holds the connection string
    multi_az: true
    instance_class: db.t3.medium   # omit for aurora (uses serverless v2)

  # Cache
  - type: elasticache
    logical_name: session-cache
    engine: redis
    env_var: REDIS_URL
    node_type: cache.t3.micro

  # Object storage
  - type: s3
    logical_name: payment-receipts
    env_var: PAYMENTS_BUCKET
    versioning: true
    lifecycle_days: 90             # expire objects after N days (null = never)

  # Queue
  - type: sqs
    logical_name: payment-events
    env_var: EVENTS_QUEUE_URL
    fifo: false
    visibility_timeout_sec: 30
    dlq: true                      # auto-create a dead-letter queue

  # Notification topic
  - type: sns
    logical_name: payment-notifications
    env_var: NOTIFICATIONS_TOPIC_ARN

  # NoSQL table
  - type: dynamodb
    logical_name: orders
    env_var: ORDERS_TABLE
    billing_mode: PAY_PER_REQUEST  # PAY_PER_REQUEST | PROVISIONED
    point_in_time_recovery: true

  # Secrets (values the service reads at runtime but does not own)
  - type: secret
    logical_name: stripe-api-key
    env_var: STRIPE_API_KEY
    # rotation: rds-single-user    # uncomment to wire Lambda rotation

  - type: secret
    logical_name: jwt-secret
    env_var: JWT_SECRET

# ─────────────────────────────────────────────────────────────────
# OUTBOUND — external services this app calls
# Drives NAT Gateway / VPC endpoint / security group egress rules.
# ─────────────────────────────────────────────────────────────────
egress:
  - name: stripe-api
    url: https://api.stripe.com
    port: 443
    protocol: https

  - name: internal-auth-service
    url: https://auth.internal.example.com
    port: 443
    protocol: https
    vpc_internal: true             # true = use VPC DNS, no NAT needed

# ─────────────────────────────────────────────────────────────────
# COMPLIANCE & SECURITY
# ─────────────────────────────────────────────────────────────────
compliance:
  - pci                            # pci | hipaa | gdpr | sox | fedramp

security:
  waf: true                        # attach WAF to ALB
  vpc_flow_logs: true
  cloudtrail: true
  guardduty: true
  force_ssl: true                  # redirect HTTP → HTTPS on ALB

# ─────────────────────────────────────────────────────────────────
# OBSERVABILITY
# ─────────────────────────────────────────────────────────────────
observability:
  log_retention_days: 90
  xray_tracing: true
  custom_metrics: true             # emit CloudWatch custom metrics namespace
  alarms:
    - metric: Errors
      threshold: 10
      period_sec: 60
      action: pagerduty            # pagerduty | slack | email
    - metric: Duration
      threshold: 25000             # ms (p99)
      period_sec: 300
      action: slack

# ─────────────────────────────────────────────────────────────────
# COST
# ─────────────────────────────────────────────────────────────────
cost:
  tier: production                 # dev | staging | production
  # production  → multi-AZ RDS, provisioned ElastiCache, reserved Lambda
  # staging     → single-AZ RDS, small ElastiCache
  # dev         → minimal everything, no multi-AZ

# ─────────────────────────────────────────────────────────────────
# TEAM / OWNERSHIP — not used by Terraform but tagged on every resource
# ─────────────────────────────────────────────────────────────────
tags:
  team: payments
  owner: nischal@example.com
  repo: github.com/example/payments-api
  cost_center: "CC-4201"
```

---

## Why each field exists

| Field | Why The Architect needs it | What happens without it |
|---|---|---|
| `service` | Names every resource, log group, and IAM role | Scanner guesses from directory name — often wrong |
| `aws.environment` | Drives `cost.tier` defaults and multi-AZ decisions | Defaults to `production` (safest but most expensive) |
| `compute.target` | Overrides the Dockerfile heuristic | Scanner decides — usually right, occasionally wrong for monorepos |
| `compute.reserved_concurrency` | Lambda throttle control for PCI isolation | Emitted as `null` — Lambda scales unbounded |
| `dependencies[].logical_name` | Human name for the Terraform resource and graph node | Scanner derives from env var name — `payments-db` vs `database` |
| `dependencies[].env_var` | Tells the Terraform generator exactly which SSM/Secrets Manager path to wire | Graph edge has no env var label — downstream has to guess |
| `dependencies[].dlq: true` | SQS dead-letter queue is a separate resource | Never auto-inferred — invisible to scanner |
| `egress` | Security group egress rules + NAT Gateway decision | Outbound access is `0.0.0.0/0` — too permissive |
| `compliance` | Enables encryption-at-rest, WAF, CloudTrail on affected resources | Nothing is hardened — scanner can't read business context |
| `security.waf` | WAF is a separate AWS resource, can't be inferred | Emitted as a warning, never provisioned |
| `observability.alarms` | CloudWatch alarms require threshold values — code has none | No alarms emitted |
| `tags` | Every AWS resource gets these tags for cost attribution | Resources are untagged — billing is impossible to attribute |

---

## Minimal viable input (just the required fields)

If the upstream app can only provide a subset, this is enough for The Architect
to produce a useful graph with no ambiguity on the critical decisions:

```yaml
service: payments-api

aws:
  region: us-east-1
  account_id: "123456789012"
  environment: production

compute:
  target: lambda
  memory_mb: 512
  timeout_sec: 30

compliance:
  - pci

tags:
  team: payments
  owner: nischal@example.com
```

Everything else the scanner infers from source code. The manifest resolves
the decisions the scanner cannot make from code alone.
```
