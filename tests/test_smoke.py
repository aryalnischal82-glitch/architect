"""Smoke test: scan the fixture repo and assert the graph contains expected nodes."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from architect.scanner import manifest, env_vars, sdk_calls, hints
from architect.classifier import env_classifier, compute_selector
from architect.graph import builder
from architect.output import dot_writer, json_writer

FIXTURE = Path(__file__).parent / "fixture_repo"


def test_manifest_detects_python_and_fastapi():
    result = manifest.scan(FIXTURE)
    assert result.language == "python"
    assert result.framework == "fastapi"


def test_env_vars_extracted():
    reads = env_vars.scan(FIXTURE)
    names = {r.name for r in reads}
    assert "DATABASE_URL" in names
    assert "PAYMENTS_BUCKET" in names
    assert "EVENTS_QUEUE_URL" in names
    assert "STRIPE_API_KEY" in names


def test_sdk_calls_extracted():
    result = sdk_calls.scan(FIXTURE)
    services = {c.service for c in result.calls}
    assert "s3" in services
    assert "sqs" in services
    assert "sns" in services
    assert "postgres" in result.db_drivers


def test_env_classifier():
    resources = env_classifier.classify_all([
        "DATABASE_URL", "PAYMENTS_BUCKET", "EVENTS_QUEUE_URL",
        "NOTIFICATIONS_TOPIC_ARN", "ORDERS_TABLE", "STRIPE_API_KEY",
    ])
    types = {r.resource_type.name for r in resources}
    assert "RDS" in types
    assert "S3" in types
    assert "SQS" in types
    assert "SNS" in types
    assert "DYNAMODB" in types
    assert "SECRETS_MANAGER" in types


def test_compute_decision_is_lambda():
    m = manifest.scan(FIXTURE)
    s = sdk_calls.scan(FIXTURE)
    h = hints.scan(FIXTURE)
    decision = compute_selector.select(m, s, h)
    assert decision.target.name == "LAMBDA"
    assert decision.memory_mb == 512
    assert decision.timeout_sec == 30


def test_graph_build():
    m = manifest.scan(FIXTURE)
    e = env_vars.scan(FIXTURE)
    s = sdk_calls.scan(FIXTURE)
    h = hints.scan(FIXTURE)

    resources = env_classifier.classify_all([r.name for r in e])
    decision = compute_selector.select(m, s, h)
    graph = builder.build(m, resources, s, decision, h)

    assert len(graph.nodes) >= 6
    assert len(graph.edges) >= 5

    node_types = {n.aws_type for n in graph.nodes.values()}
    assert "aws_lambda_function" in node_types
    assert "aws_s3_bucket" in node_types
    assert "aws_sqs_queue" in node_types
    assert "aws_sns_topic" in node_types

    assert "PCI" in str([c for n in graph.nodes.values() for c in n.compliance_tags]).upper()


def test_dot_output(tmp_path):
    m = manifest.scan(FIXTURE)
    e = env_vars.scan(FIXTURE)
    s = sdk_calls.scan(FIXTURE)
    h = hints.scan(FIXTURE)

    resources = env_classifier.classify_all([r.name for r in e])
    decision = compute_selector.select(m, s, h)
    graph = builder.build(m, resources, s, decision, h)

    dot_path = tmp_path / "architecture.dot"
    dot_writer.write(graph, dot_path)

    content = dot_path.read_text()
    assert "digraph architecture" in content
    assert "aws_lambda_function" in content
    assert "aws_s3_bucket" in content
    assert "cluster_private_subnet" in content
    assert "cluster_external" in content


def test_json_output(tmp_path):
    m = manifest.scan(FIXTURE)
    e = env_vars.scan(FIXTURE)
    s = sdk_calls.scan(FIXTURE)
    h = hints.scan(FIXTURE)

    resources = env_classifier.classify_all([r.name for r in e])
    decision = compute_selector.select(m, s, h)
    graph = builder.build(m, resources, s, decision, h)

    json_path = tmp_path / "architecture.json"
    iam_path = tmp_path / "iam_policy.json"
    digest = json_writer.write(graph, json_path)
    json_writer.write_iam(graph, iam_path)

    import json
    data = json.loads(json_path.read_text())
    assert data["service"] == "payments-api"
    assert len(data["nodes"]) >= 6
    assert data["graph_sha256"] == digest

    iam_data = json.loads(iam_path.read_text())
    assert len(iam_data) >= 1
    actions = iam_data[next(iter(iam_data))]["Statement"][0]["Action"]
    assert "s3:GetObject" in actions
