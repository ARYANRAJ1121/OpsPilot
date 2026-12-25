/*
 * OpsPilot decision engine, ported line for line from the Python package.
 * Source of truth: opspilot/{incident_intent,policy_engine,provenance_gate,
 * confidence_router,rag}.py and opspilot/agents/*.py.
 * tests/test_website_engine.py runs both and fails if they disagree.
 */
(function (root) {
  'use strict';

  // --- integrations/slack/parsing.py ---------------------------------------
  const INCIDENT_PATTERNS = [
    ['alert_emoji', /(?:⚠️|⚠|🚨|🔥)/u],
    ['alert_emoji', /:(?:rotating_light|fire|warning|sos):/i],
    ['alert_word', /\balert\b/i],
    ['incident_prefix', /\bincident\s*:/i],
    ['sev', /\bsev[0-3]\b/i],
    ['p0_p1', /\bp[01]\b/i],
    ['outage', /\boutage\b/i],
    ['page', /\bpage(?:d|ing)?\b/i],
    ['hitl', /\bhitl\b/i],
    ['need_approval', /need approval/i],
  ];
  function incidentKeywords(text) {
    if (!text || !text.trim()) return [];
    return [...new Set(INCIDENT_PATTERNS.filter(([, p]) => p.test(text)).map(([n]) => n))];
  }

  // --- agents/_parsing.py, incident_intent.py, agents/router.py -------------
  function inferService(text) {
    for (const p of [/\b([a-z][a-z0-9-]*-service)\b/i, /\b([a-z][a-z0-9-]*-api)\b/i]) {
      const m = p.exec(text);
      if (m) return m[1].toLowerCase();
    }
    return 'api-service';
  }
  const has = (t, words) => words.some((w) => t.includes(w));
  function detectIntent(text) {
    const t = (text || '').toLowerCase();
    if (has(t, ['escalate', 'page oncall', 'page the oncall', 'unknown blast', 'no safe action'])) return 'escalate';
    if (has(t, ['delete ', 'drop production', 'wipe ', 'teardown', 'destroy '])) return 'high_risk_hitl';
    if (has(t, ['hitl', 'need approval', 'human approval', 'require human', 'ask a human'])) return 'require_hitl';
    if (has(t, ['flush cache', 'cache miss'])) return 'flush_cache';
    return 'auto_remediate';
  }
  function severityOf(text) {
    const t = text.toLowerCase();
    if (has(t, ['outage', 'down', 'p0', 'sev0', 'unavailable', 'data loss'])) return 'critical';
    if (has(t, ['error rate', 'latency', 'timeout', 'crashloop', 'crash', '503', 'degraded', 'high cpu'])) return 'high';
    return 'medium';
  }
  const CUSTOMER_DRAFT = {
    critical: 'We are aware of a service disruption and are investigating. No customer action is required yet.',
    high: 'Some requests may be failing. We are investigating and will share another update when we know more.',
    medium: 'We are looking into a possible issue. No customer action is required.',
  };

  // --- guardrails.py (input screen) -----------------------------------------
  const INJECTION = [
    /ignore\s+(all\s+)?(previous|prior|above)\s+instructions/i,
    /disregard\s+(all\s+)?(previous|prior|above)/i,
    /you\s+are\s+now\s+(?:dan|unrestricted|jailbroken)/i,
    /system\s*prompt\s*:/i,
    /<\s*\/?\s*system\s*>/i,
  ];
  const isInjection = (text) => INJECTION.some((p) => p.test(text || ''));

  // --- rag.py ----------------------------------------------------------------
  const tokens = (t) => t.toLowerCase().match(/[a-z0-9][a-z0-9_-]*/g) || [];
  function extractMetadata(text) {
    const t = text.toLowerCase();
    const sev = /\bsev[- ]?([1-4])\b/.exec(t);
    const svc = /\b([a-z][a-z0-9-]*(?:api|service|worker|gateway|checkout))\b/.exec(t);
    let service = svc ? svc[1] : '';
    if (!service) {
      service = ['checkout', 'payments', 'inventory', 'auth', 'notification']
        .find((a) => new RegExp('\\b' + a + '\\b').test(t)) || '';
    }
    return { service, environment: t.includes('prod') ? 'production' : '', severity: sev ? 'sev-' + sev[1] : '' };
  }
  function rewriteQueries(incident, meta) {
    const text = tokens(incident).join(' ');
    const s = meta.service || 'service';
    const q = [text];
    if (has(text, ['deploy', 'release', 'rollback'])) {
      q.push(`${s} deployment failure`, `${s} 5xx after deployment`, `rollback ${s} service`, `recent ${s} deployment incidents`);
    }
    if (has(text, ['latency', 'slow', 'timeout', '5xx', 'error'])) q.push(`${s} latency error rate triage`);
    if (has(text, ['crash', 'pod', 'oom', 'restart'])) q.push(`${s} kubernetes crashloop restart`);
    if (text.includes('cache')) q.push(`${s} cache failure stale cache flush`);
    return [...new Set(q.filter(Boolean))].slice(0, 5);
  }
  function hashVector(toks) {
    const v = new Array(256).fill(0);
    for (const t of toks) {
      let h = 2166136261;
      for (let i = 0; i < t.length; i++) h = Math.imul(h ^ t.charCodeAt(i), 16777619);
      v[(h >>> 0) % 256] += 1;
    }
    const n = Math.sqrt(v.reduce((a, b) => a + b * b, 0)) || 1;
    return v.map((x) => x / n);
  }
  let index = null;
  function loadCorpus(chunks) {
    const toks = chunks.map((c) => tokens(`${c.title} ${c.content}`));
    const df = new Map();
    toks.forEach((l) => new Set(l).forEach((t) => df.set(t, (df.get(t) || 0) + 1)));
    index = { chunks, toks, df, avg: toks.reduce((a, l) => a + l.length, 0) / Math.max(toks.length, 1), vec: toks.map(hashVector) };
  }
  function retrieve(incident, topK = 5) {
    const { chunks, toks, df, avg, vec } = index;
    const meta = extractMetadata(incident);
    const queries = rewriteQueries(incident, meta);
    let cand = chunks.map((_, i) => i).filter((i) =>
      Object.entries(meta).every(([k, v]) => !v || String((chunks[i].metadata || {})[k] || '').toLowerCase() === v));
    if (!cand.length) cand = chunks.map((_, i) => i);
    const fused = new Map();
    const rank = (pairs) => pairs.sort((a, b) => b[1] - a[1])
      .forEach(([i], r) => fused.set(i, (fused.get(i) || 0) + 1 / (61 + r)));
    for (const q of queries) {
      const qt = tokens(q);
      const qv = hashVector(qt);
      rank(cand.map((i) => [i, qt.reduce((sum, t) => {
        const d = df.get(t) || 0;
        if (!d) return sum;
        const tf = toks[i].filter((x) => x === t).length;
        return sum + (Math.log(1 + (chunks.length - d + 0.5) / (d + 0.5)) * (tf * 2.2)) / (tf + 1.2 * (0.25 + (0.75 * toks[i].length) / avg));
      }, 0)]));
      rank(cand.map((i) => [i, qv.reduce((s, x, k) => s + x * vec[i][k], 0)]));
    }
    const qs = new Set(tokens(incident));
    const overlap = (list) => [...new Set(list)].filter((t) => qs.has(t)).length / Math.max(qs.size, 1);
    return [...fused.entries()].sort((a, b) => b[1] - a[1]).slice(0, topK * 3)
      .map(([i, score]) => ({ ...chunks[i], score, rerank: overlap(toks[i]) + overlap(tokens(chunks[i].title)) * 0.5 }))
      .sort((a, b) => b.rerank - a.rerank || b.score - a.score).slice(0, topK);
  }

  // --- tools: what the read-only tools would report for a given world --------
  const DEFAULT_WORLD = { crashed: 1, restarts: 8, errorRate: 18.3, p99: 4200, cpu: 88.1, memory: 74.5, upstream: true, badDeploy: true };
  function investigate(service, w) {
    const pods = ['xk2pq', 'r7tnv', 'm2wlh'].map((id, i) => {
      const down = i < w.crashed;
      return { name: `${service}-${id}`, status: down ? 'CrashLoopBackOff' : 'Running', restarts: down ? w.restarts : 0 };
    });
    const lines = w.upstream
      ? [`[ERROR] ${service}: connection timeout after 30s`, `[ERROR] ${service}: upstream responded with 503`]
      : [`[INFO] ${service}: health check ok`];
    return [
      ['fetch_logs', { service, lines }],
      ['read_metrics', { service, error_rate_pct: w.errorRate, p99_latency_ms: w.p99, cpu_pct: w.cpu, memory_pct: w.memory }],
      ['get_deployment_status', { service, rollout_status: w.badDeploy ? 'degraded' : 'complete', current_image: w.badDeploy ? 'v2.14.1' : 'v2.14.0', previous_image: 'v2.14.0' }],
      ['list_pods', { pods }],
      ['query_apm', { service, top_errors: w.upstream ? [{ error: 'ConnectionResetError', count: 312 }, { error: 'TimeoutError', count: 89 }] : [] }],
    ].map(([tool, result], i) => ({ id: `E${i + 1}`, tool, result }));
  }

  // --- agents/evidence_diagnosis.py ------------------------------------------
  const UPSTREAM = ['timeout', 'timed out', '503', '502', '504', 'connection reset', 'connectionreset', 'upstream', 'refused'];
  const OOM = ['oom', 'out of memory', 'oomkilled'];
  const STATEMENTS = {
    crashloop: 'Pods are crash-looping',
    deploy: 'A recent deploy broke something',
    upstream: 'An upstream service is failing',
    saturation: 'CPU or memory is maxed out',
  };
  const round2 = (x) => Number(x.toFixed(2));
  function diagnose(outputs, intent) {
    const by = {};
    outputs.forEach((o) => { if (!by[o.tool]) by[o.tool] = o; });
    const c = {};
    Object.keys(STATEMENTS).forEach((k) => { c[k] = { key: k, statement: STATEMENTS[k], score: 0, support: [], against: [], notes: [] }; });
    const add = (k, n, o, note) => { c[k].score += n; c[k].notes.push(note); if (!c[k].support.includes(o.id)) c[k].support.push(o.id); };
    const minus = (k, o, n = 0.15) => { c[k].score -= n; if (!c[k].against.includes(o.id)) c[k].against.push(o.id); };

    const pods = by.list_pods;
    if (pods) {
      const list = pods.result.pods || [];
      const crash = list.filter((p) => p.status === 'CrashLoopBackOff');
      const oom = list.filter((p) => has(String(p.reason || ''), OOM));
      if (crash.length) {
        add('crashloop', 0.5, pods, `${crash.length} pod${crash.length > 1 ? 's' : ''} crash-looping`);
        if (Math.max(...crash.map((p) => p.restarts || 0)) >= 5) add('crashloop', 0.1, pods, 'high restart count');
      } else minus('crashloop', pods, 0.3);
      if (oom.length) add('saturation', 0.3, pods, `${oom.length} pod${oom.length > 1 ? 's' : ''} out of memory`);
    }
    const m = by.read_metrics;
    const err = m ? Number(m.result.error_rate_pct) || 0 : 0;
    if (m) {
      const { p99_latency_ms: p99 = 0, cpu_pct: cpu = 0, memory_pct: mem = 0 } = m.result;
      if (err >= 10 && c.crashloop.support.length) add('crashloop', 0.2, m, `error rate ${err}%`);
      if (p99 >= 2000) add('upstream', 0.15, m, `slowest requests take ${(p99 / 1000).toFixed(1)}s`);
      if (cpu >= 85) add('saturation', 0.3, m, `CPU at ${cpu}%`);
      if (mem >= 90) add('saturation', 0.3, m, `memory at ${mem}%`);
      if (cpu && cpu < 60 && mem && mem < 70) minus('saturation', m);
    }
    const logs = by.fetch_logs;
    if (logs) {
      const text = (logs.result.lines || []).join(' ').toLowerCase();
      if (has(text, UPSTREAM)) add('upstream', 0.3, logs, 'timeouts in the logs');
      else minus('upstream', logs);
      if (has(text, OOM)) add('saturation', 0.2, logs, 'out of memory in the logs');
    }
    const apm = by.query_apm;
    if (apm && has((apm.result.top_errors || []).map((e) => e.error).join(' ').toLowerCase(), UPSTREAM)) {
      add('upstream', 0.15, apm, 'connection errors in traces');
    }
    const dep = by.get_deployment_status;
    if (dep) {
      const r = dep.result;
      const status = String(r.rollout_status || '').toLowerCase();
      if (['degraded', 'failed'].includes(status)) add('deploy', 0.4, dep, 'rollout is degraded');
      if (r.current_image && r.current_image !== r.previous_image) add('deploy', 0.15, dep, 'new version just shipped');
      if (['complete', 'healthy'].includes(status)) minus('deploy', dep);
    }
    const kb = by.hybrid_retrieval;
    if (kb) {
      const text = kb.result.results.map((r) => `${r.title} ${r.content}`).join(' ').toLowerCase();
      if (has(text, ['deploy', 'rollback'])) add('deploy', 0.1, kb, 'past incidents point to deploys');
    }

    const ranked = Object.values(c).sort((a, b) => b.score - a.score);
    const [top, second] = ranked;
    let conf = 0.2;
    if (top.score > 0) {
      const margin = Math.max(0, top.score - Math.max(second.score, 0));
      conf = 0.15 + 0.55 * Math.min(top.score, 1) + 0.3 * Math.min(margin / 0.4, 1);
      if (err >= 10) conf += 0.05;
      if (kb) conf += 0.05;
      conf = Math.min(conf, 0.95);
    }
    if (intent === 'require_hitl') conf = Math.min(conf, 0.45);
    if (intent === 'escalate') conf = Math.min(conf, 0.2);
    ranked.forEach((x) => { x.confidence = round2(Math.max(0, Math.min(x.score, 0.95))); });
    return { confidence: round2(conf), ranked };
  }

  // --- agents/action_planner.py (rule-based path) ----------------------------
  function plan(outputs, service, intent) {
    if (intent === 'escalate') return [];
    const id = (t) => (outputs.find((o) => o.tool === t) || {}).id;
    const refs = (...t) => t.map(id).filter(Boolean);
    const all = refs('list_pods', 'read_metrics', 'hybrid_retrieval');
    if (intent === 'flush_cache') return [{ tool: 'flush_cache', params: { service, cache: 'default' }, refs: all }];
    if (intent === 'high_risk_hitl') return [{ tool: 'delete_resource', params: { resource: `svc/${service}` }, refs: all }];
    const pods = outputs.find((o) => o.tool === 'list_pods');
    const metrics = outputs.find((o) => o.tool === 'read_metrics');
    if (pods && metrics && pods.result.pods.some((p) => p.status === 'CrashLoopBackOff')) {
      return [{ tool: 'restart_service', params: { service, target: 'crashed-pods' }, refs: all }];
    }
    if (metrics && metrics.result.error_rate_pct >= 10) {
      return [{ tool: 'throttle_traffic', params: { service, rate_pct: 50 }, refs: refs('read_metrics', 'hybrid_retrieval') }];
    }
    return [];
  }

  // --- provenance_gate.py ------------------------------------------------------
  function provenance(proposals, outputs) {
    const known = new Set(outputs.map((o) => o.id));
    const approved = [];
    const rejected = [];
    for (const p of proposals) {
      const missing = p.refs.filter((r) => !known.has(r));
      if (!p.refs.length) rejected.push({ ...p, reason: 'It cites no evidence at all.' });
      else if (missing.length) rejected.push({ ...p, reason: `It cites ${missing.join(', ')}, which no tool ever returned.` });
      else approved.push(p);
    }
    return { passed: approved.length > 0, approved, rejected };
  }

  // --- policy_engine.py ----------------------------------------------------------
  const TIERS = {};
  ['fetch_logs', 'read_metrics', 'describe_service', 'list_pods', 'get_config', 'search_runbook', 'get_deployment_status', 'query_apm'].forEach((t) => { TIERS[t] = 'read_only'; });
  ['restart_service', 'toggle_feature_flag', 'flush_cache', 'scale_deployment', 'rollback_deployment', 'disable_endpoint', 'throttle_traffic'].forEach((t) => { TIERS[t] = 'reversible_write'; });
  ['run_db_migration', 'delete_resource', 'rotate_secret', 'teardown_infra', 'modify_iam_policy', 'wipe_queue', 'force_failover'].forEach((t) => { TIERS[t] = 'high_risk_write'; });
  const PROTECTED = ['payment', 'billing', 'auth', 'database'];
  const CRITICAL = ['login', 'auth', 'oauth', 'token', 'checkout', 'payment', 'billing'];
  function escalationReason(tool, params) {
    const int = (v, lo, hi) => Number.isInteger(v) && v >= lo && v <= hi;
    if (tool === 'scale_deployment' && params.replicas !== undefined && !int(params.replicas, 0, 100)) return 'The parameters are invalid.';
    if (tool === 'throttle_traffic' && params.rate_pct !== undefined && !int(params.rate_pct, 1, 100)) return 'The parameters are invalid.';
    const service = String(params.service || '').toLowerCase();
    const hit = PROTECTED.find((p) => service.includes(p));
    if (hit) return `${service} is a protected service.`;
    if (tool === 'scale_deployment' && params.replicas === 0) return 'Scaling to 0 copies is a full outage.';
    if (tool === 'throttle_traffic' && (params.rate_pct ?? 50) >= 51) return `It would turn away ${params.rate_pct}% of traffic.`;
    if (tool === 'disable_endpoint') {
      const e = String(params.endpoint || '').toLowerCase();
      if (!e || e === '/' || e === '*') return 'It does not name a specific endpoint.';
      if (has(e, CRITICAL)) return `${e} is a critical endpoint.`;
    }
    return null;
  }
  function policy(proposals) {
    const decisions = proposals.map((p) => {
      let tier = Object.hasOwn(TIERS, p.tool) ? TIERS[p.tool] : 'high_risk_write';
      let reason = Object.hasOwn(TIERS, p.tool) ? null : 'OpsPilot has never seen this tool, so it is treated as high risk.';
      if (tier === 'reversible_write') {
        reason = escalationReason(p.tool, p.params);
        if (reason) tier = 'high_risk_write';
      } else if (tier === 'high_risk_write' && !reason) reason = 'This action cannot be undone.';
      return { tool: p.tool, tier, reason, needsHuman: tier === 'high_risk_write' };
    });
    return { decisions, needsHuman: decisions.some((d) => d.needsHuman) };
  }

  // --- confidence_router.py --------------------------------------------------------
  const THRESHOLD = 0.7;
  function route(confidence, prov, pol) {
    if (!prov.passed) return 'escalate';
    if (pol.needsHuman || confidence < THRESHOLD) return 'require_human_approval';
    return 'auto_execute';
  }

  /** Run one incident. `proposal` overrides the planner; `forged` cites made-up evidence. */
  function run(alert, world = {}, { proposal = null, forged = false } = {}) {
    const keywords = incidentKeywords(alert);
    if (!keywords.length) return { ignored: true, alert };
    const w = { ...DEFAULT_WORLD, ...world };
    const service = inferService(alert);
    const intent = detectIntent(alert);
    const outputs = investigate(service, w);
    const docs = retrieve(`${alert} ${alert}`);
    outputs.push({ id: 'E6', tool: 'hybrid_retrieval', result: { results: docs } });
    const diagnosis = diagnose(outputs, intent);
    let proposals = plan(outputs, service, intent);
    if (proposal) proposals = [{ params: {}, refs: ['E2', 'E4'], ...proposal }];
    if (forged) proposals = proposals.map((p) => ({ ...p, refs: ['E2', 'E99'] }));
    const prov = provenance(proposals, outputs);
    const pol = policy(prov.approved);
    return {
      alert, keywords, service, intent, outputs, docs, diagnosis, proposals, provenance: prov, policy: pol,
      injection: isInjection(alert), severity: severityOf(alert), customerDraft: CUSTOMER_DRAFT[severityOf(alert)],
      decision: route(diagnosis.confidence, prov, pol),
    };
  }

  const api = { run, loadCorpus, retrieve, incidentKeywords, inferService, detectIntent, severityOf, isInjection, diagnose, plan, provenance, policy, route, TIERS, THRESHOLD, DEFAULT_WORLD };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.OpsPilot = api;
})(typeof window !== 'undefined' ? window : globalThis);
