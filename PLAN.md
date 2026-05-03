# The Architect — Design Plan

## What Is This?

The Architect is a static analysis tool that scans a source code repository and
produces a structured, machine-readable infrastructure graph. That graph is the
contract between The Architect and a downstream Terraform code generator.

It does not provision anything. It does not know about Terraform. It only
answers the question: "Given this codebase, what AWS infrastructure does it
need?"

---

## Phase 1 — What to Extract from the Repository

### 1.1 Language & Runtime

| Signal | Where Found | AWS Implication |
|---|---|---|
| Language (Python, Node, Go, Java) | File extensions, `package.json`, `pyproject.toml`, `go.mod`, `pom.xml` | Lambda runtime, container base image, ECS task definition |
| Framework (FastAPI, Express, Spring) | Dependency manifests | ALB routing rules, health check paths |
| Entry point / main file | `main.py`, `index.js`, `Dockerfile CMD` | Lambda handler string |
| Dockerfile presence | Root `Dockerfile` | ECS vs Lambda deployment target |

### 1.2 Environment Variables

Every `os.environ`, `process.env`, `os.Getenv`, `System.getenv` call is
extracted. Each variable is classified:

| Pattern | Classification | AWS Resource |
|---|---|---|
| `*_DSN`, `DATABASE_URL`, `DB_HOST` | Database connection | RDS / Aurora, SSM Parameter or Secrets Manager |
| `REDIS_URL`, `CACHE_URL` | Cache | ElastiCache |
| `*_BUCKET`, `S3_*` | Object storage | S3 bucket |
| `*_QUEUE_URL`, `SQS_*` | Queue | SQS queue |
| `*_TOPIC_ARN`, `SNS_*` | Notification | SNS topic |
| `*_TABLE`, `DYNAMO_*` | NoSQL | DynamoDB table |
| `*_SECRET*`, `*_API_KEY*`, `*PASSWORD*` | Secret | Secrets Manager |
| `*_ENDPOINT`, `*_URL` (external) | External dependency | VPC egress rule, possibly PrivateLink |
| `PORT`, `HOST` | Network | Security group ingress port |
| `AWS_REGION`, `AWS_ACCOUNT_ID` | Deployment target | Provider config |
| `JWT_*`, `AUTH_*`, `OAUTH_*` | Auth | Cognito or custom authorizer hint |
| `LOG_LEVEL`, `LOG_FORMAT` | Observability | CloudWatch Log Group config |

### 1.3 Inbound Traffic Profile

| Signal | Where Found | AWS Implication |
|---|---|---|
| HTTP server (FastAPI, Express, Gin, Spring MVC) | Imports / deps | ALB or API Gateway (HTTP API) |
| WebSocket server | `websockets`, `socket.io`, `gorilla/websocket` | API Gateway (WebSocket API) |
| gRPC server | `grpcio`, `@grpc/grpc-js` | NLB or App Mesh |
| Event consumer (SQS, SNS, Kafka) | boto3 SQS recv, `@aws-sdk/client-sqs` | Lambda event source mapping or ECS service with SQS trigger |
| Cron / scheduled job | `schedule`, `APScheduler`, cron annotations | EventBridge Scheduled Rule → Lambda |
| CLI / one-shot script | No server, argparse / cobra / commander | Lambda invoked manually or Batch job |

### 1.4 Outbound Service Calls

Scan imports and SDK client instantiations:

| SDK / Import | AWS Resource Implied |
|---|---|
| `boto3.client('s3')` | S3 bucket + IAM policy |
| `boto3.client('dynamodb')` | DynamoDB table + IAM policy |
| `boto3.client('sqs')` | SQS queue + IAM policy |
| `boto3.client('ses')` | SES identity + IAM policy |
| `boto3.client('secretsmanager')` | Secrets Manager + IAM policy |
| `boto3.client('ssm')` | SSM Parameter Store + IAM policy |
| `boto3.client('cognito-idp')` | Cognito User Pool |
| `boto3.client('events')` | EventBridge custom bus |
| `boto3.client('lambda')` | Lambda invocation (service-to-service) |
| `psycopg2`, `asyncpg`, `pg` | RDS PostgreSQL |
| `pymysql`, `mysql2` | RDS MySQL |
| `redis`, `ioredis` | ElastiCache Redis |
| `kafka-python`, `confluent-kafka` | MSK (Managed Kafka) |
| `elasticsearch`, `opensearch-py` | OpenSearch Service |
| `httpx`, `axios`, `requests` (to external URL) | NAT Gateway or VPC endpoint |

### 1.5 Compute Sizing Hints

| Signal | Source | Implication |
|---|---|---|
| Memory annotations | `# architect: memory=1024` | Lambda memory, ECS task memory |
| CPU-intensive patterns | `multiprocessing`, `concurrent.futures`, heavy math | ECS preferred over Lambda, min vCPU hint |
| Timeout hints | `# architect: timeout=900` | Lambda/ALB timeout config |
| Concurrency hints | `# architect: concurrency=100` | Lambda reserved concurrency |
| GPU hints | `torch`, `tensorflow` | ECS with GPU instance type |

### 1.6 Networking & Security

| Signal | Implication |
|---|---|
| DB connection strings (non-RDS Proxy) | Needs RDS Proxy recommendation |
| Hardcoded IPs / CIDR blocks | Security group rules |
| `0.0.0.0` bind | Public-facing: internet-facing ALB or public subnet |
| Localhost-only bind | Private subnet, internal ALB |
| mTLS / cert loading | ACM certificate, NLB TLS listener |

### 1.7 Observability

| Signal | Implication |
|---|---|
| `logging`, `structlog`, `winston` | CloudWatch Log Group with retention |
| `prometheus_client`, `statsd` | CloudWatch custom metrics or AMP |
| `opentelemetry` | X-Ray or ADOT collector sidecar |
| `sentry_sdk` | External — note as non-AWS dependency |

### 1.8 IaC Hints (if already present)

If a `serverless.yml`, `cdk.json`, `terraform.tfvars`, or `.chalice/config.json`
exists, parse them as ground truth that overrides heuristics.

---

## Phase 2 — The Output Format (Infrastructure Graph)

### Why Not Just JSON?

The downstream Terraform generator needs to understand **relationships**, not
just lists. A flat JSON blob of resources loses the edges: "this Lambda reads
from that SQS queue which triggers from that SNS topic."

### Chosen Format: Annotated DOT Graph (Graphviz)

**Primary machine-readable format:** `architecture.dot`
**Secondary human-readable format:** `architecture.svg` (rendered from DOT)

Why DOT over alternatives:

| Option | Pro | Con |
|---|---|---|
| **DOT / Graphviz** | Native directed graph, edge attributes, cluster subgraphs for VPCs/subnets, universally parseable, renderable to SVG/PNG | Verbose for large graphs |
| PlantUML | Clean syntax, AWS icon library | Harder to parse programmatically, less native graph semantics |
| Mermaid | GitHub-native rendering | No cluster subgraphs, limited edge metadata |
| JSON Schema / HCL | Easy to parse | No graph structure, no visual output |
| AWS CDK Construct Tree | Native to CDK | Tightly couples to one IaC tool |
| Draw.io XML | Great visuals | Hard to generate, very verbose |

The DOT graph nodes and edges carry AWS-specific attributes that the Terraform
generator reads directly. The SVG is for human review.

### Graph Schema

**Node attributes:**
- `aws_type` — e.g. `aws_lambda_function`, `aws_sqs_queue`
- `logical_name` — human name derived from env var or service name
- `config` — JSON-encoded resource configuration hints
- `iam_needs` — comma-separated list of actions this resource needs to perform

**Edge attributes:**
- `relationship` — `triggers`, `reads_from`, `writes_to`, `invokes`, `routes_to`
- `protocol` — `http`, `grpc`, `sqs`, `event`
- `port` — numeric if applicable

**Subgraph clusters:**
- `cluster_vpc` — resources inside the VPC
- `cluster_public_subnet` — ALB, NAT
- `cluster_private_subnet` — Lambda, ECS, RDS
- `cluster_external` — S3, DynamoDB, SQS (AWS-managed, outside VPC)

---

## Phase 3 — Application Architecture

```
repo/
│
├── architect/
│   ├── scanner/
│   │   ├── manifest.py       # Parse package.json, pyproject.toml, go.mod, pom.xml
│   │   ├── env_vars.py       # AST + regex scan for env var reads
│   │   ├── sdk_calls.py      # AST scan for AWS SDK client instantiations
│   │   ├── http_profile.py   # Detect inbound traffic type
│   │   ├── docker.py         # Parse Dockerfile for CMD, EXPOSE, base image
│   │   └── hints.py          # Parse # architect: comments
│   │
│   ├── classifier/
│   │   ├── env_classifier.py    # Env var → AWS resource mapping
│   │   ├── sdk_classifier.py    # SDK call → IAM action mapping
│   │   └── compute_selector.py  # Lambda vs ECS vs Batch decision logic
│   │
│   ├── graph/
│   │   ├── builder.py        # Assemble InfraGraph from scanner + classifier output
│   │   ├── nodes.py          # Typed node definitions
│   │   └── edges.py          # Typed edge definitions
│   │
│   ├── output/
│   │   ├── dot_writer.py     # Serialize InfraGraph → .dot
│   │   ├── svg_renderer.py   # Call graphviz to render .dot → .svg
│   │   └── json_writer.py    # Serialize InfraGraph → .json (secondary)
│   │
│   └── main.py               # CLI entry point
```

### Decision Engine: Lambda vs ECS

```
if Dockerfile present:
    → ECS Fargate

elif any(GPU libraries):
    → ECS with GPU

elif max_timeout > 900s OR memory > 10GB:
    → ECS Fargate

elif event_driven_only (no persistent HTTP server):
    → Lambda

elif http_server present AND expected_concurrency < 1000:
    → Lambda + Function URL OR API Gateway

else:
    → ECS Fargate + ALB
```

---

## Phase 4 — Things Nobody Thinks About (Outside the Box)

### 4.1 IAM Least-Privilege Graph
Every edge in the DOT graph carries the exact IAM actions needed. The Terraform
generator can emit a single least-privilege role per compute resource rather
than `*` wildcards. This is the hardest part to get right and the most
valuable.

### 4.2 Secret Rotation Hints
If a secret env var pattern is detected AND a DB connection is present,
annotate the Secrets Manager node with `rotation: rds-single-user` so the
downstream generator wires up the Lambda rotation function automatically.

### 4.3 Multi-Service Repos (Monorepos)
If the scanner finds multiple `Dockerfile`s or multiple entry points at
different directory levels, emit one subgraph per service. The VPC and shared
resources (RDS, ElastiCache) remain top-level graph nodes with edges from
multiple service subgraphs.

### 4.4 Cost Tier Annotation
Based on detected workload patterns, annotate each compute node with an
estimated cost tier: `dev` (t3.micro, 128MB Lambda), `prod` (m5.large, 1GB
Lambda). The downstream generator uses this to parameterize instance types.

### 4.5 Data Residency / Compliance Hints
If env vars like `GDPR=true`, `PCI=true`, `HIPAA=true` are found, annotate
the graph with compliance requirements:
- HIPAA → enable RDS encryption, CloudTrail, GuardDuty
- PCI → WAF on ALB, VPC Flow Logs, dedicated subnets
- GDPR → S3 bucket policy for EU-only, data retention tags on CloudWatch

### 4.6 Dependency Version → EOL Warning
Cross-reference runtime versions (Node 16, Python 3.8) against AWS Lambda
supported runtimes. Emit a warning node if the runtime is EOL or near EOL.

### 4.7 Drift Detection Hook
The output DOT graph is content-addressable (SHA256 of the graph). Future runs
can diff the graph to detect infrastructure drift caused by code changes —
before any Terraform is run.

### 4.8 Confidence Scores
Every inferred resource carries a confidence score (0.0–1.0). A
`DATABASE_URL` env var that's also backed by a `psycopg2` import is 0.95
confident it needs RDS. An env var named `THING_URL` with no SDK import is 0.4.
The downstream generator can prompt for human confirmation on low-confidence
nodes.

---

## Phase 5 — Tech Stack

| Component | Choice | Reason |
|---|---|---|
| Language | Python 3.12 | Best AST library, rich boto3 knowledge base |
| AST parsing | `ast` (stdlib) + `tree-sitter` | stdlib for Python repos, tree-sitter for multi-language |
| Graph library | `networkx` | Directed graph with attribute support, exports to DOT |
| DOT rendering | `graphviz` (Python bindings) | Direct `.dot` → `.svg` without subprocess |
| Config parsing | `tomllib`, `pyyaml`, `json` | Cover all manifest formats |
| CLI | `typer` | Modern, typed CLI with rich output |
| Output validation | `pydantic` | Typed InfraGraph schema, validated before serialization |

---

## Phase 6 — Output Artifacts

```
output/
├── architecture.dot      ← PRIMARY: machine-readable graph for Terraform generator
├── architecture.svg      ← SECONDARY: human-readable visual
├── architecture.json     ← SECONDARY: structured resource list with metadata
├── warnings.json         ← EOL runtimes, low-confidence nodes, missing secrets
└── iam_policy.json       ← Least-privilege IAM policy skeleton per compute resource
```

---

## Summary

The Architect scans code → classifies signals → builds a directed infrastructure
graph → serializes to annotated DOT format. The DOT file is the API contract.
It carries enough typed, attributed, relationally-structured metadata for a
Terraform generator to emit complete, correct, least-privilege infrastructure
with zero human input on the happy path.
