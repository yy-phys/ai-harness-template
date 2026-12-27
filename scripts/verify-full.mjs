import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const rootArg = args.find((a) => a.startsWith("--root="));
const dryRun = args.includes("--dry-run");
const escalatedFromTask = process.env.HARNESS_ESCALATED_FROM_TASK === "1";

const ROOT = path.resolve(
  rootArg ? rootArg.slice("--root=".length) : process.env.HARNESS_ROOT || path.resolve(SCRIPT_DIR, "..")
);
const CONFIG_PATH = path.join(ROOT, "harness.config.json");
const PLACEHOLDER_RE = /\{\{[A-Z0-9_]+\}\}/;

const normalizeRelPath = (p) => p.replace(/\\/g, "/").replace(/^(?:\.\/)+/, "").replace(/\/+$/, "");
const isConfigured = (val) =>
  typeof val === "string" && val.trim().length > 0 && val.trim() !== "該当なし" && !PLACEHOLDER_RE.test(val);

function appendMetric(config, entry) {
  if (dryRun || process.env.HARNESS_NO_TELEMETRY === "1") return;
  const t = config?.telemetry;
  if (t === false || (t && typeof t === "object" && t.enabled === false)) return;
  const relPath =
    t && typeof t === "object" && isConfigured(t.path) ? normalizeRelPath(t.path) : ".harness/metrics.jsonl";
  const maxEntries =
    t && typeof t === "object" && typeof t.maxEntries === "number" && Number.isFinite(t.maxEntries) && t.maxEntries > 0
      ? Math.floor(t.maxEntries)
      : 500;
  try {
    const absPath = path.join(ROOT, relPath);
    fs.mkdirSync(path.dirname(absPath), { recursive: true });
    fs.appendFileSync(absPath, `${JSON.stringify({ ts: new Date().toISOString(), ...entry })}\n`, "utf8");
    const lines = fs.readFileSync(absPath, "utf8").split("\n").filter(Boolean);
    if (lines.length > maxEntries) {
      fs.writeFileSync(absPath, `${lines.slice(-maxEntries).join("\n")}\n`, "utf8");
    }
  } catch {
    // Telemetry must never break verification
  }
}

function fail(msg, fix) {
  console.error(`[verify:full] FAIL: ${msg}`);
  if (fix) console.error(`  [FIX] ${fix}`);
  process.exit(1);
}

if (!fs.existsSync(CONFIG_PATH)) {
  fail("harness.config.json が存在しません", "テンプレートの harness.config.json を配置して初期化してください");
}

let config;
try {
  config = JSON.parse(fs.readFileSync(CONFIG_PATH, "utf8"));
} catch (err) {
  fail(
    `harness.config.json のJSON構文エラー: ${err instanceof Error ? err.message : String(err)}`,
    "harness.config.json の構文を修正してください"
  );
}

const steps = config.verify?.full;
if (!Array.isArray(steps) || steps.length === 0) {
  fail(
    "harness.config.json の verify.full が未設定です",
    "harness.config.json の verify.full に直列実行する検証ステップを配列で設定してください"
  );
}

const startedAll = Date.now();
const stepResults = [];
console.log(`[verify:full] Start${dryRun ? " [dry-run]" : ""}`);

for (let i = 0; i < steps.length; i++) {
  const step = typeof steps[i] === "string" ? { name: `step-${i + 1}`, cmd: steps[i] } : steps[i];
  const name = step?.name || `step-${i + 1}`;
  const rawCmd = step?.cmd;

  if (rawCmd === null || rawCmd === undefined || String(rawCmd).trim() === "" || String(rawCmd).trim() === "該当なし") {
    console.log(`[SKIP] ${name}`);
    continue;
  }

  const cmdText = String(rawCmd).trim();
  if (PLACEHOLDER_RE.test(cmdText)) {
    fail(
      `ステップ '${name}' に未置換のプレースホルダが残っています: ${cmdText}`,
      "harness.config.json の verify.full を実コマンドへ置換してください（不要なステップは null）"
    );
  }

  if (dryRun) {
    console.log(`[DRY-RUN] [${name}] ${cmdText}`);
    continue;
  }

  console.log(`\n[RUN] [${name}] ${cmdText}`);
  const started = Date.now();
  const stepEnv = { ...process.env };
  delete stepEnv.HARNESS_ROOT;
  if (/\bcheck-harness\.mjs\b/.test(cmdText)) {
    stepEnv.HARNESS_NO_TELEMETRY = "1";
  }
  const res = spawnSync(cmdText, {
    cwd: ROOT,
    shell: true,
    stdio: "inherit",
    env: stepEnv,
  });
  const secNum = Number(((Date.now() - started) / 1000).toFixed(2));
  const sec = secNum.toFixed(1);

  if (res.error) {
    stepResults.push({ name, ok: false, sec: secNum });
    appendMetric(config, {
      tool: "verify-full",
      ...(escalatedFromTask ? { escalatedFromTask: true } : {}),
      ok: false,
      failedStep: name,
      exitCode: 1,
      totalSec: Number(((Date.now() - startedAll) / 1000).toFixed(2)),
      steps: stepResults,
    });
    fail(`ステップ '${name}' の起動に失敗しました: ${res.error.message}`);
  }
  if (res.status !== 0) {
    const exitCode = res.status ?? 1;
    stepResults.push({ name, ok: false, sec: secNum });
    appendMetric(config, {
      tool: "verify-full",
      ...(escalatedFromTask ? { escalatedFromTask: true } : {}),
      ok: false,
      failedStep: name,
      exitCode,
      totalSec: Number(((Date.now() - startedAll) / 1000).toFixed(2)),
      steps: stepResults,
    });
    fail(
      `ステップ '${name}' が終了コード ${exitCode} で失敗しました (${sec}s)`,
      `失敗したコマンドを個別確認してください: ${cmdText}`
    );
  }
  stepResults.push({ name, ok: true, sec: secNum });
  console.log(`[PASS] [${name}] (${sec}s)`);
}

const totalSecNum = Number(((Date.now() - startedAll) / 1000).toFixed(2));
appendMetric(config, {
  tool: "verify-full",
  ...(escalatedFromTask ? { escalatedFromTask: true } : {}),
  ok: true,
  totalSec: totalSecNum,
  steps: stepResults,
});
const totalSec = totalSecNum.toFixed(1);
console.log(`\n[verify:full] All steps passed (${totalSec}s).`);
