"""Generate a visual HTML report for client/stakeholder review."""

from datetime import datetime
from pathlib import Path

from ..graph.builder import InfraGraph
from ..graph.edges import Relationship

_TIER_COLOR = {
    "public":   {"bg": "#EBF5FB", "border": "#2E86C1", "label": "Public Subnet"},
    "private":  {"bg": "#EAFAF1", "border": "#1E8449", "label": "Private Subnet"},
    "external": {"bg": "#FEF9E7", "border": "#D4AC0D", "label": "AWS Managed"},
}

_TYPE_ICON = {
    "aws_lambda_function":        ("λ",  "#FF9900", "#FFF3E0"),
    "aws_ecs_service":            ("⬡",  "#FF9900", "#FFF3E0"),
    "aws_batch_job_definition":   ("⚙",  "#FF9900", "#FFF3E0"),
    "aws_db_instance":            ("🗄", "#1A6B2A", "#E8F5E9"),
    "aws_elasticache_cluster":    ("⚡", "#C0392B", "#FDEDEC"),
    "aws_s3_bucket":              ("🪣", "#1A6B2A", "#E8F5E9"),
    "aws_sqs_queue":              ("📬", "#7D3C98", "#F5EEF8"),
    "aws_sns_topic":              ("📣", "#922B21", "#FDEDEC"),
    "aws_dynamodb_table":         ("⚡", "#1A6B2A", "#E8F5E9"),
    "aws_secretsmanager_secret":  ("🔒", "#922B21", "#FDEDEC"),
    "aws_ssm_parameter":          ("🔒", "#922B21", "#FDEDEC"),
    "aws_lb":                     ("⚖", "#1A5276", "#EBF5FB"),
    "aws_apigatewayv2_api":       ("⚖", "#1A5276", "#EBF5FB"),
    "aws_cloudwatch_log_group":   ("📋", "#884EA0", "#F5EEF8"),
    "aws_wafv2_web_acl":          ("🛡", "#1B2631", "#EAEDED"),
    "aws_xray_group":             ("🔍", "#1A5276", "#EBF5FB"),
    "aws_cognito_user_pool":      ("👤", "#7B241C", "#FDEDEC"),
    "aws_cloudwatch_event_bus":   ("🚌", "#7D3C98", "#F5EEF8"),
    "aws_msk_cluster":            ("📡", "#7D3C98", "#F5EEF8"),
    "aws_opensearch_domain":      ("🔎", "#1A6B2A", "#E8F5E9"),
    "external_endpoint":          ("🌐", "#555555", "#F2F3F4"),
}

_EDGE_COLOR = {
    "triggers":          "#E74C3C",
    "reads_from":        "#27AE60",
    "writes_to":         "#E74C3C",
    "invokes":           "#F39C12",
    "routes_to":         "#8E44AD",
    "subscribes_to":     "#2980B9",
    "authenticates_via": "#C0392B",
    "logs_to":           "#95A5A6",
}

_COMPUTE_TYPES = {
    "aws_lambda_function", "aws_ecs_service", "aws_batch_job_definition",
}


def write(graph: InfraGraph, output_path: Path) -> None:
    now        = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    compliance = sorted({t for n in graph.nodes.values() for t in n.compliance_tags})

    nodes_js   = _build_nodes_js(graph)
    edges_js   = _build_edges_js(graph)
    stats      = _build_stats(graph)
    resources  = _build_resources_table(graph)
    iam_list   = _build_iam_list(graph)
    conn_rows  = _build_connections_table(graph)
    warn_html  = _build_warnings(graph)
    tags_table = _build_tags_table(graph)
    alarms_sec = _build_alarms(graph)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Architecture — {graph.service_name}</title>
  <script src="https://unpkg.com/vis-network@9.1.9/dist/vis-network.min.js"></script>
  <link  href="https://unpkg.com/vis-network@9.1.9/dist/vis-network.min.css" rel="stylesheet">
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}

    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #F4F6F8;
      color: #1C2833;
      font-size: 14px;
    }}

    /* ── Header ── */
    header {{
      background: linear-gradient(135deg, #1A252F 0%, #2C3E50 100%);
      color: #fff;
      padding: 28px 40px;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    header h1 {{ font-size: 22px; font-weight: 600; letter-spacing: .3px; }}
    header h1 span {{ color: #F39C12; }}
    header .meta {{ font-size: 12px; color: #BDC3C7; text-align: right; line-height: 1.8; }}
    .badge {{
      display: inline-block;
      padding: 2px 10px;
      border-radius: 12px;
      font-size: 11px;
      font-weight: 700;
      letter-spacing: .5px;
      margin-left: 6px;
    }}
    .badge-pci    {{ background: #E74C3C; color: #fff; }}
    .badge-hipaa  {{ background: #8E44AD; color: #fff; }}
    .badge-gdpr   {{ background: #2980B9; color: #fff; }}
    .badge-sox    {{ background: #16A085; color: #fff; }}
    .badge-prod   {{ background: #27AE60; color: #fff; }}
    .badge-dev    {{ background: #7F8C8D; color: #fff; }}

    /* ── Layout ── */
    .container {{ max-width: 1400px; margin: 0 auto; padding: 32px 24px; }}

    /* ── Stat cards ── */
    .stats {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
      gap: 16px;
      margin-bottom: 32px;
    }}
    .stat-card {{
      background: #fff;
      border-radius: 10px;
      padding: 20px 16px;
      text-align: center;
      box-shadow: 0 2px 8px rgba(0,0,0,.06);
      border-top: 4px solid var(--accent);
    }}
    .stat-card .num  {{ font-size: 32px; font-weight: 700; color: var(--accent); }}
    .stat-card .lbl  {{ font-size: 12px; color: #7F8C8D; margin-top: 4px; text-transform: uppercase; letter-spacing: .5px; }}

    /* ── Section cards ── */
    .card {{
      background: #fff;
      border-radius: 10px;
      box-shadow: 0 2px 8px rgba(0,0,0,.06);
      margin-bottom: 28px;
      overflow: hidden;
    }}
    .card-header {{
      padding: 16px 24px;
      background: #FAFAFA;
      border-bottom: 1px solid #EDEFF0;
      font-weight: 600;
      font-size: 15px;
      display: flex;
      align-items: center;
      gap: 8px;
    }}
    .card-body {{ padding: 24px; }}

    /* ── Graph canvas ── */
    #graph-canvas {{
      width: 100%;
      height: 580px;
      border-radius: 8px;
      background: #FAFBFC;
      border: 1px solid #EDEFF0;
    }}
    .legend {{
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      margin-top: 16px;
    }}
    .legend-item {{
      display: flex;
      align-items: center;
      gap: 6px;
      font-size: 12px;
      color: #555;
    }}
    .legend-dot {{
      width: 12px; height: 12px;
      border-radius: 3px;
      flex-shrink: 0;
    }}

    /* ── Tables ── */
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
    th {{
      text-align: left;
      padding: 10px 14px;
      background: #F8F9FA;
      color: #555;
      font-weight: 600;
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: .5px;
      border-bottom: 2px solid #EDEFF0;
    }}
    td {{ padding: 10px 14px; border-bottom: 1px solid #F2F3F4; vertical-align: middle; }}
    tr:last-child td {{ border-bottom: none; }}
    tr:hover td {{ background: #FAFAFA; }}

    .chip {{
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 3px 10px;
      border-radius: 12px;
      font-size: 11px;
      font-weight: 600;
      white-space: nowrap;
    }}
    code {{
      background: #F2F3F4;
      padding: 2px 7px;
      border-radius: 4px;
      font-size: 12px;
      font-family: "SF Mono", "Fira Code", monospace;
      color: #C0392B;
    }}

    /* ── IAM pills ── */
    .iam-grid {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }}
    .iam-pill {{
      background: #EBF5FB;
      color: #1A5276;
      border: 1px solid #AED6F1;
      padding: 4px 12px;
      border-radius: 20px;
      font-size: 12px;
      font-family: "SF Mono", "Fira Code", monospace;
    }}

    /* ── Warnings ── */
    .warn-box {{
      background: #FEF9E7;
      border-left: 4px solid #F39C12;
      border-radius: 6px;
      padding: 14px 18px;
      margin-bottom: 12px;
      font-size: 13px;
    }}
    .warn-box:last-child {{ margin-bottom: 0; }}

    /* ── Connection arrows ── */
    .rel-badge {{
      padding: 2px 9px;
      border-radius: 10px;
      font-size: 11px;
      font-weight: 600;
      color: #fff;
    }}

    /* ── Two-col layout ── */
    .two-col {{ display: grid; grid-template-columns: 1fr 1fr; gap: 24px; }}
    @media (max-width: 900px) {{ .two-col {{ grid-template-columns: 1fr; }} }}

    /* ── Tags ── */
    .tag-chip {{
      display: inline-block;
      background: #EBF5FB;
      border: 1px solid #AED6F1;
      color: #1A5276;
      padding: 3px 10px;
      border-radius: 12px;
      font-size: 11px;
      margin: 3px;
    }}

    /* ── Alarms ── */
    .alarm-row {{ display: flex; align-items: center; gap: 12px; padding: 10px 0; border-bottom: 1px solid #F2F3F4; }}
    .alarm-row:last-child {{ border-bottom: none; }}
    .alarm-metric {{ font-family: "SF Mono", "Fira Code", monospace; font-size: 12px; font-weight: 600; color: #2C3E50; min-width: 280px; }}
    .alarm-threshold {{ color: #7F8C8D; font-size: 12px; }}
    .action-badge {{ padding: 2px 10px; border-radius: 12px; font-size: 11px; font-weight: 700; }}
    .action-pagerduty {{ background: #FDEDEC; color: #C0392B; }}
    .action-slack     {{ background: #EBF5FB; color: #2980B9; }}
    .action-email     {{ background: #E9F7EF; color: #1E8449; }}

    footer {{
      text-align: center;
      padding: 24px;
      color: #BDC3C7;
      font-size: 12px;
    }}
  </style>
</head>
<body>

<header>
  <div>
    <h1>⬡ <span>{graph.service_name}</span> — Infrastructure Report</h1>
    <div style="margin-top:8px;">
      {''.join(f'<span class="badge badge-{c}">{c.upper()}</span>' for c in compliance)}
      <span class="badge badge-prod">PRODUCTION</span>
    </div>
  </div>
  <div class="meta">
    Generated by <strong>The Architect</strong><br>
    {now}<br>
    {graph.aws_region} &nbsp;·&nbsp; {graph.aws_env}<br>
    {len(graph.nodes)} resources &nbsp;·&nbsp; {len(graph.edges)} connections
  </div>
</header>

<div class="container">

  <!-- Stats -->
  <div class="stats">
{stats}
  </div>

  <!-- Graph -->
  <div class="card">
    <div class="card-header">🗺 Infrastructure Graph</div>
    <div class="card-body">
      <div id="graph-canvas"></div>
      <div class="legend">
        <div class="legend-item"><div class="legend-dot" style="background:#FF9900"></div>Compute</div>
        <div class="legend-item"><div class="legend-dot" style="background:#1A6B2A"></div>Data</div>
        <div class="legend-item"><div class="legend-dot" style="background:#C0392B"></div>Cache</div>
        <div class="legend-item"><div class="legend-dot" style="background:#7D3C98"></div>Messaging</div>
        <div class="legend-item"><div class="legend-dot" style="background:#922B21"></div>Secrets</div>
        <div class="legend-item"><div class="legend-dot" style="background:#1A5276"></div>Ingress / Networking</div>
        <div class="legend-item"><div class="legend-dot" style="background:#555"></div>External</div>
      </div>
    </div>
  </div>

  <!-- Resources + Connections side by side -->
  <div class="two-col">

    <div class="card">
      <div class="card-header">📦 Resources</div>
      <div class="card-body" style="padding:0;">
        <table>
          <thead><tr>
            <th>Resource</th><th>Type</th><th>Tier</th><th>Env Var</th>
          </tr></thead>
          <tbody>{resources}</tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <div class="card-header">🔗 Connections</div>
      <div class="card-body" style="padding:0;">
        <table>
          <thead><tr>
            <th>From</th><th></th><th>To</th>
          </tr></thead>
          <tbody>{conn_rows}</tbody>
        </table>
      </div>
    </div>

  </div>

  <!-- IAM -->
  <div class="card">
    <div class="card-header">🔐 IAM Execution Role — Required Actions</div>
    <div class="card-body">
      <div class="iam-grid">
{iam_list}
      </div>
    </div>
  </div>

  <!-- Tags + Alarms side by side -->
  <div class="two-col">

    <div class="card">
      <div class="card-header">🏷 Resource Tags</div>
      <div class="card-body">
        {tags_table}
      </div>
    </div>

    <div class="card">
      <div class="card-header">🚨 CloudWatch Alarms</div>
      <div class="card-body">
        {alarms_sec}
      </div>
    </div>

  </div>

  <!-- Warnings -->
  {"" if not graph.warnings else f'''
  <div class="card">
    <div class="card-header">⚠ Warnings — Human Review Required</div>
    <div class="card-body">
      {warn_html}
    </div>
  </div>
  '''}

</div>

<footer>The Architect &nbsp;·&nbsp; {now}</footer>

<script>
const nodes = new vis.DataSet({nodes_js});
const edges = new vis.DataSet({edges_js});

const container = document.getElementById("graph-canvas");
const data      = {{ nodes, edges }};
const options   = {{
  layout: {{
    hierarchical: {{
      enabled: true,
      direction: "LR",
      sortMethod: "directed",
      nodeSpacing: 130,
      levelSeparation: 220,
    }}
  }},
  physics: {{ enabled: false }},
  nodes: {{
    shape: "box",
    borderWidth: 2,
    borderWidthSelected: 3,
    font: {{ size: 12, face: "-apple-system, BlinkMacSystemFont, Segoe UI, sans-serif" }},
    margin: {{ top: 10, bottom: 10, left: 14, right: 14 }},
    shadow: {{ enabled: true, size: 4, x: 2, y: 2, color: "rgba(0,0,0,.08)" }},
  }},
  edges: {{
    arrows: {{ to: {{ enabled: true, scaleFactor: 0.6 }} }},
    smooth: {{ type: "curvedCW", roundness: 0.15 }},
    font: {{ size: 10, align: "middle", background: "rgba(255,255,255,.85)" }},
    width: 1.5,
  }},
  interaction: {{
    hover: true,
    tooltipDelay: 100,
    zoomView: true,
    dragView: true,
  }},
}};

new vis.Network(container, data, options);
</script>
</body>
</html>"""

    output_path.write_text(html)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _build_stats(graph: InfraGraph) -> str:
    compute  = sum(1 for n in graph.nodes.values() if n.aws_type in _COMPUTE_TYPES)
    data     = sum(1 for n in graph.nodes.values() if n.aws_type in (
                   "aws_db_instance", "aws_elasticache_cluster", "aws_dynamodb_table"))
    msgs     = sum(1 for n in graph.nodes.values() if n.aws_type in ("aws_sqs_queue", "aws_sns_topic"))
    secrets  = sum(1 for n in graph.nodes.values() if n.aws_type in (
                   "aws_secretsmanager_secret", "aws_ssm_parameter"))
    warnings = len(graph.warnings)

    cards = [
        ("#FF9900", compute,           "Compute"),
        ("#1A6B2A", data,              "Data Stores"),
        ("#7D3C98", msgs,              "Messaging"),
        ("#922B21", secrets,           "Secrets"),
        ("#2C3E50", len(graph.nodes),  "Total Resources"),
        ("#E74C3C" if warnings else "#27AE60", warnings, "Warnings"),
    ]
    out = []
    for color, val, label in cards:
        out.append(
            f'    <div class="stat-card" style="--accent:{color}">'
            f'<div class="num">{val}</div>'
            f'<div class="lbl">{label}</div>'
            f'</div>'
        )
    return "\n".join(out)


def _build_nodes_js(graph: InfraGraph) -> str:
    entries = []
    for node in graph.nodes.values():
        icon, color, bg = _TYPE_ICON.get(node.aws_type, ("•", "#888", "#F2F3F4"))
        cfg_tip = ", ".join(f"{k}: {v}" for k, v in list(node.config.items())[:3])
        label   = f"{icon}  {node.logical_name}\\n{node.aws_type.replace('aws_', '')}"
        tooltip = f"{node.aws_type}\\n{cfg_tip}"
        entry = (
            f'{{"id":"{node.node_id}",'
            f'"label":"{label}",'
            f'"title":"{tooltip}",'
            f'"color":{{"background":"{bg}","border":"{color}"}},'
            f'"font":{{"color":"{color}"}}}}'
        )
        entries.append(entry)
    return "[" + ",".join(entries) + "]"


def _build_edges_js(graph: InfraGraph) -> str:
    entries = []
    for i, edge in enumerate(graph.edges):
        color  = _EDGE_COLOR.get(edge.relationship.value, "#95A5A6")
        dashes = "true" if edge.relationship.value == "logs_to" else "false"
        label  = edge.display_label.replace('"', "'")
        entry = (
            f'{{"id":{i},'
            f'"from":"{edge.source_id}",'
            f'"to":"{edge.target_id}",'
            f'"label":"{label}",'
            f'"dashes":{dashes},'
            f'"color":{{"color":"{color}","highlight":"{color}"}}}}'
        )
        entries.append(entry)
    return "[" + ",".join(entries) + "]"


def _build_resources_table(graph: InfraGraph) -> str:
    rows = []
    for node in graph.nodes.values():
        icon, color, bg = _TYPE_ICON.get(node.aws_type, ("•", "#888", "#F2F3F4"))
        tier_cfg = _TIER_COLOR.get(node.subnet_tier, {"bg": "#fff", "border": "#ccc", "label": node.subnet_tier})
        env = f"<code>{node.source_env_var}</code>" if node.source_env_var else "<span style='color:#BDC3C7'>—</span>"
        rows.append(
            f"<tr>"
            f"<td><span class='chip' style='background:{bg};color:{color}'>{icon} {node.logical_name}</span></td>"
            f"<td><code>{node.aws_type.replace('aws_', '')}</code></td>"
            f"<td><span style='font-size:11px;color:{tier_cfg['border']}'>{tier_cfg['label']}</span></td>"
            f"<td>{env}</td>"
            f"</tr>"
        )
    return "\n".join(rows)


def _build_connections_table(graph: InfraGraph) -> str:
    rows  = []
    seen: set[tuple] = set()
    for edge in graph.edges:
        src = graph.nodes.get(edge.source_id)
        tgt = graph.nodes.get(edge.target_id)
        if not src or not tgt:
            continue
        key = (edge.source_id, edge.target_id)
        if key in seen:
            continue
        seen.add(key)
        color = _EDGE_COLOR.get(edge.relationship.value, "#95A5A6")
        label = edge.relationship.value.replace("_", " ")
        rows.append(
            f"<tr>"
            f"<td><code>{src.logical_name}</code></td>"
            f"<td><span class='rel-badge' style='background:{color}'>{label}</span></td>"
            f"<td><code>{tgt.logical_name}</code></td>"
            f"</tr>"
        )
    return "\n".join(rows)


def _build_iam_list(graph: InfraGraph) -> str:
    actions: set[str] = set()
    for node in graph.nodes.values():
        actions.update(node.iam_actions)
    return "\n".join(
        f'        <span class="iam-pill">{a}</span>'
        for a in sorted(actions)
    )


def _build_warnings(graph: InfraGraph) -> str:
    if not graph.warnings:
        return "<p style='color:#27AE60'>✓ No warnings</p>"
    return "\n".join(
        f'<div class="warn-box">⚠ {w}</div>'
        for w in graph.warnings
    )


def _build_tags_table(graph: InfraGraph) -> str:
    tags = next((n.tags for n in graph.nodes.values() if n.tags), {})
    if not tags:
        return "<p style='color:#BDC3C7'>No tags configured.</p>"
    chips = "".join(
        f'<span class="tag-chip"><strong>{k}</strong> = {v}</span>'
        for k, v in tags.items()
    )
    return f"<div>{chips}</div>"


def _build_alarms(graph: InfraGraph) -> str:
    if not graph.alarms:
        return "<p style='color:#BDC3C7'>No alarms configured.</p>"
    rows = []
    for a in graph.alarms:
        action_cls = f"action-{a['action']}"
        rows.append(
            f'<div class="alarm-row">'
            f'<div class="alarm-metric">{a["metric"]}</div>'
            f'<div class="alarm-threshold">threshold: <strong>{a["threshold"]}</strong> &nbsp;·&nbsp; every {a["period_sec"]}s</div>'
            f'<span class="action-badge {action_cls}">{a["action"]}</span>'
            f'</div>'
        )
    return "\n".join(rows)
