"use strict";
const $ = id => document.getElementById(id);
const issuer = document.body.dataset.issuer;
let operatorToken = "";
let roles = [];
const notify = text => { $("notice").textContent = text; };
const cell = text => { const el = document.createElement("td"); el.textContent = String(text ?? "—"); return el; };
const badge = text => { const el = document.createElement("span"); el.className = `badge ${text}`; el.textContent = text; return el; };
function row(values) { const tr = document.createElement("tr"); values.forEach(value => tr.append(cell(value))); return tr; }
async function api(path, options = {}, token = operatorToken) {
  const response = await fetch(path, {...options, headers: {"Content-Type": "application/json", "Authorization": `Bearer ${token}`, ...options.headers}});
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Request rejected (${response.status})`);
  return data;
}
function busy(button, fn) {
  button.disabled = true;
  return Promise.resolve().then(fn).catch(error => notify(error.message)).finally(() => { button.disabled = false; });
}
async function refresh() {
  if (!operatorToken) { notify("Sign in with Keycloak to view operator data."); return; }
  const [agents, approvals, audit, evaluations] = await Promise.all(["agents", "approvals", "audit", "evaluations"].map(name => api(`/api/${name}`)));
  $("agent-count").textContent = agents.length;
  $("approval-count").textContent = approvals.filter(a => a.status === "pending" && new Date(a.expires_at) > new Date()).length;
  $("agents").replaceChildren(...agents.map(a => row([a.id, a.department, a.role, a.owner, a.enabled ? "Active" : "Disabled"])));
  $("audit-list").replaceChildren(...audit.map(a => {
    const tr = row([new Date(a.created_at).toLocaleTimeString(), a.agent_id, `${a.action} · ${a.resource_id}`, a.decision, a.reason, a.policy_version]);
    tr.children[3].replaceChildren(badge(a.decision));
    tr.title = `Audit ${a.id} · ${a.outcome}`;
    return tr;
  }));
  if (!audit.length) $("audit-list").append(row(["No events yet."]));
  $("approval-list").replaceChildren(...approvals.map(a => {
    const box = document.createElement("article"); box.className = "approval";
    const title = document.createElement("strong"); title.textContent = `${a.agent_id} → ${a.request.action} ${a.request.resource_id}`;
    const details = document.createElement("p"); details.textContent = `ID: ${a.id} · Expires: ${new Date(a.expires_at).toLocaleString()} · Policy: ${a.policy_version}`;
    box.append(title, details, badge(a.status));
    if (a.status === "pending" && new Date(a.expires_at) > new Date() && roles.includes("reviewer")) {
      for (const [label, approve] of [["Approve", true], ["Reject", false]]) {
        const button = document.createElement("button"); button.textContent = label;
        button.addEventListener("click", () => busy(button, async () => {
          await api(`/api/approvals/${a.id}`, {method: "POST", body: JSON.stringify({approve})});
          notify(`Request ${approve ? "approved" : "rejected"}. An approved request must be retried by its original agent.`);
          await refresh();
        })); box.append(button);
      }
    }
    return box;
  }));
  if (!approvals.length) $("approval-list").textContent = "No approval requests yet. Try finance-payroll with a finance agent token.";
  if (evaluations.length) showEvaluation(evaluations[0]);
}
function showEvaluation(run) {
  $("accuracy").textContent = `${(run.report.accuracy * 100).toFixed(1)}%`;
  $("evaluation-result").textContent = JSON.stringify(run, null, 2);
}
$("execute-form").addEventListener("submit", event => {
  event.preventDefault();
  busy(event.submitter, async () => {
    const body = {resource_id: $("resource").value, action: $("action").value};
    if ($("approval-id").value.trim()) body.approval_id = $("approval-id").value.trim();
    const result = await api("/api/execute", {method: "POST", body: JSON.stringify(body)}, $("agent-token").value.trim());
    $("result").textContent = JSON.stringify(result, null, 2);
    if (result.approval_id) $("approval-id").value = result.approval_id;
    notify(`Request ${result.decision}: ${result.reason}`);
    if (operatorToken) await refresh();
  });
});
$("refresh").addEventListener("click", event => busy(event.target, refresh));
$("run-evaluation").addEventListener("click", event => busy(event.target, async () => {
  showEvaluation(await api("/api/evaluations", {method: "POST"}));
  notify("Policy fixture evaluation completed. These measurements do not score LLM planning.");
}));
$("run-enforcement").addEventListener("click", event => busy(event.target, async () => {
  showEvaluation(await api("/api/evaluations/enforcement", {method: "POST"}));
  notify("Isolated enforcement evaluation completed. Live Keycloak and model behavior require separate checks.");
}));
function base64url(bytes) { return btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", ""); }
$("login").addEventListener("click", event => busy(event.target, async () => {
  const verifier = base64url(crypto.getRandomValues(new Uint8Array(32)));
  const state = base64url(crypto.getRandomValues(new Uint8Array(24)));
  sessionStorage.setItem("iam-pkce", JSON.stringify({verifier, state, created: Date.now()}));
  const challenge = base64url(new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier))));
  const params = new URLSearchParams({client_id: "iam-console", response_type: "code", scope: "openid", redirect_uri: `${location.origin}/`, state, code_challenge: challenge, code_challenge_method: "S256", prompt: "login"});
  location.assign(`${issuer}/protocol/openid-connect/auth?${params}`);
}));
$("logout").addEventListener("click", () => { operatorToken = ""; roles = []; sessionStorage.removeItem("iam-pkce"); location.assign("/"); });
async function finishLogin() {
  const params = new URLSearchParams(location.search);
  if (!params.has("code") && !params.has("error")) return;
  const stored = sessionStorage.getItem("iam-pkce");
  sessionStorage.removeItem("iam-pkce");
  history.replaceState({}, "", "/");
  if (params.has("error")) throw new Error("Keycloak sign-in was not completed.");
  const pending = stored ? JSON.parse(stored) : null;
  if (!pending || pending.state !== params.get("state") || Date.now() - pending.created > 300000) throw new Error("Sign-in state expired or invalid. Please sign in again.");
  const response = await fetch(`${issuer}/protocol/openid-connect/token`, {method: "POST", headers: {"Content-Type": "application/x-www-form-urlencoded"}, body: new URLSearchParams({grant_type: "authorization_code", client_id: "iam-console", redirect_uri: `${location.origin}/`, code: params.get("code"), code_verifier: pending.verifier})});
  if (!response.ok) throw new Error("Keycloak token exchange failed. Please sign in again.");
  operatorToken = (await response.json()).access_token;
  const me = await api("/api/me"); roles = me.roles;
  $("login").hidden = true; $("logout").hidden = false;
  notify("Signed in. Operator tokens stay in memory and are cleared when this page closes or reloads.");
  await refresh();
}
finishLogin().catch(error => notify(error.message));
