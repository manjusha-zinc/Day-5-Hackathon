// Usage: k6 run -e BASE_URL=https://<app>.azurecontainerapps.io tests/load/k6_stress_test.js
// Ramp 50 -> 500 -> 1000 VUs; thresholds = spec (P95 < 2500 ms, errors < 1%).
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Rate, Counter } from 'k6/metrics';

const SCALE = parseFloat(__ENV.SCALE || '1'); // 1 = full 7-minute spec ramp
const d = (m) => `${Math.max(5, Math.round(m * 60 * SCALE))}s`;
const BASE = __ENV.BASE_URL || 'http://localhost:8000';
const breaker = new Counter('sre_degraded_responses');
const errs = new Rate('errors');

export const options = {
  stages: [
    { duration: d(1), target: 50 }, { duration: d(2), target: 500 },
    { duration: d(2), target: 1000 }, { duration: d(1), target: 1000 }, { duration: d(1), target: 0 },
  ],
  thresholds: { http_req_duration: ['p(95)<2500'], errors: ['rate<0.01'] },
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

const QUERIES = [
  'What is the contraindication between Fluconazole and Warfarin and why?',
  'Does Eliquis need prior authorization for CKD patients?',
  'Which enzyme metabolizes Zocor and what inhibits it?',
  'What ICD-10 code applies to Chronic Kidney Disease?',
  'What regulations govern Protected Health Information?',
  'Does Apixaban need renal dosage adjustment for CKD and prior authorization?',
];

export default function () {
  // 70% repeated queries (cache path) / 30% unique (multi-hop path) to exercise both latencies
  const q = Math.random() < 0.7 ? QUERIES[Math.floor(Math.random() * QUERIES.length)]
                               : `${QUERIES[Math.floor(Math.random() * QUERIES.length)]} (ref ${__VU}-${__ITER})`;
  const res = http.post(`${BASE}/query`, JSON.stringify({ query: q, tenant: `hospital-${__VU % 5}` }),
    { headers: { 'Content-Type': 'application/json' } });
  const ok = check(res, { 'status 200': (r) => r.status === 200, 'cited': (r) => r.body.includes('[Source:') });
  errs.add(!ok);
  if (res.status === 200 && res.body.includes('circuit breaker')) breaker.add(1);
  sleep(1);
}

export function handleSummary(data) {
  return { 'tests/load/k6_summary.json': JSON.stringify(data, null, 2) };
}
