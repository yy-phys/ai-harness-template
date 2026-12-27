import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const rootArg = args.find((a) => a.startsWith("--root="));
const baseArg = args.find((a) => a.startsWith("--base="));
const dryRun = args.includes("--dry-run");
const githubSummary = args.includes("--github-summary");
const reviewSurfaceOnly = args.includes("--review-surface") || githubSummary;
const changedMode = args.includes("--changed") || reviewSurfaceOnly;
const positional = args.filter((a) => !a.startsWith("--"));
const explicitSlice = positional[0] ?? null;
const baseRef = baseArg ? baseArg.slice("--base=".length) : null;

const ROOT = path.resolve(
  rootArg ? rootArg.slice("--root=".length) : process.env.HARNESS_ROOT || path.resolve(SCRIPT_DIR, "..")
);
const CONFIG_PATH = path.join(ROOT, "harness.config.json");
const PLACEHOLDER_RE = /\{\{[A-Z0-9_]+\}\}/;

const toRelPosix = (p) => p.split(path.sep).join("/").replace(/^\.\//, "");
const normalizeRelPath = (p) => p.replace(/\\/g, "/").replace(/^(?:\.\/)+/, "").replace(/\/+$/, "");
const isConfigured = (val) =>
  typeof val === "string" && val.trim().length > 0 && val.trim() !== "該当なし" && !PLACEHOLDER_RE.test(val);

function appendMetric(config, entry) {
  if (dryRun || reviewSurfaceOnly || process.env.HARNESS_NO_TELEMETRY === "1") return;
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
  console.error(`[verify:task] FAIL: ${msg}`);
  if (fix) console.error(`  [FIX] ${fix}`);
  process.exit(1);
}

function validateSliceName(name) {
  if (!/^[a-zA-Z0-9._-]+$/.test(name) || name.includes("..")) {
    fail(
      `不正なスライス名です: "${name}"`,
      "英数字・ドット・ハイフン・アンダースコアのみで構成されたスライス名を指定してください"
    );
  }
}

function runGitLines(gitArgs) {
  const res = spawnSync("git", ["-c", "core.quotepath=false", ...gitArgs], { cwd: ROOT, encoding: "utf8" });
  if (res.error) {
    fail(`git の実行に失敗しました: ${res.error.message}`);
  }
  if (res.status !== 0) {
    return null;
  }
  return res.stdout
    .split(/\r?\n/)
    .map((line) => toRelPosix(line.trim()))
    .filter(Boolean);
}

function collectChangedFiles() {
  const inside = runGitLines(["rev-parse", "--is-inside-work-tree"]);
  if (!inside || inside[0] !== "true") {
    fail(
      "--changed は Git リポジトリ内でのみ使用できます",
      "Git リポジトリを初期化するか、スライス名を明示指定してください (node scripts/verify-task.mjs <slice>)"
    );
  }

  const files = new Set();
  const modifiedTracked = new Set();
  const addAll = (target, list) => {
    if (!list) return;
    for (const f of list) target.add(f);
  };

  if (baseRef) {
    const baseDiff = runGitLines(["diff", "--name-only", `${baseRef}...HEAD`]);
    if (baseDiff === null) {
      fail(`ベース参照 '${baseRef}' の差分を取得できませんでした`, "有効なブランチ名またはコミット参照を --base=<ref> に指定してください");
    }
    addAll(files, baseDiff);
    addAll(modifiedTracked, runGitLines(["diff", "--diff-filter=MDR", "--name-only", `${baseRef}...HEAD`]));
  }

  addAll(files, runGitLines(["diff", "--name-only"]));
  addAll(files, runGitLines(["diff", "--cached", "--name-only"]));
  addAll(files, runGitLines(["ls-files", "--others", "--exclude-standard"]));
  addAll(modifiedTracked, runGitLines(["diff", "--diff-filter=MDR", "--name-only"]));
  addAll(modifiedTracked, runGitLines(["diff", "--cached", "--diff-filter=MDR", "--name-only"]));

  let usedHeadFallback = false;
  if (files.size === 0 && !baseRef) {
    const hasPrev = runGitLines(["rev-parse", "--verify", "HEAD~1"]);
    if (hasPrev) {
      usedHeadFallback = true;
      addAll(files, runGitLines(["diff", "--name-only", "HEAD~1..HEAD"]));
      addAll(modifiedTracked, runGitLines(["diff", "--diff-filter=MDR", "--name-only", "HEAD~1..HEAD"]));
    }
  }

  return { changedFiles: [...files].sort(), modifiedTracked, usedHeadFallback };
}

function hasExistingTestWeakening(file, usedHeadFallback) {
  if (!fs.existsSync(path.join(ROOT, file))) return true;
  const diffCmds = [];
  if (baseRef) {
    diffCmds.push(["diff", "-U0", `${baseRef}...HEAD`, "--", file]);
  }
  if (usedHeadFallback) {
    diffCmds.push(["diff", "-U0", "HEAD~1..HEAD", "--", file]);
  } else {
    diffCmds.push(["diff", "-U0", "--", file]);
    diffCmds.push(["diff", "--cached", "-U0", "--", file]);
  }
  for (const diffArgs of diffCmds) {
    const diffRes = spawnSync("git", ["-c", "core.quotepath=false", ...diffArgs], {
      cwd: ROOT,
      encoding: "utf8",
    });
    if (diffRes.status !== 0) return true;
    let inHunk = false;
    for (const line of diffRes.stdout.split(/\r?\n/)) {
      if (line.startsWith("diff --git ")) {
        inHunk = false;
        continue;
      }
      if (line.startsWith("@@")) {
        inHunk = true;
        continue;
      }
      if (inHunk && line.startsWith("-")) {
        return true;
      }
    }
  }
  return false;
}

// Language-agnostic path matchers only; stack-specific manifests/configs/ORM migrations belong in verify.fullTriggerPaths.
const SQL_OR_MIGRATION_RE = /(?:^|\/)migrations?\/|\.sql$/i;
const AUTH_PATH_RE = /(^|[\/._-])(?:auth|authentication|authorization)([\/._-]|$)/i;

function getConfiguredTriggerPaths(config) {
  const out = [];
  if (Array.isArray(config.verify?.fullTriggerPaths)) {
    for (const p of config.verify.fullTriggerPaths) {
      if (isConfigured(p)) {
        const norm = normalizeRelPath(p);
        if (norm) out.push(norm);
      }
    }
  }
  return out;
}

const matchesPathPrefix = (file, normPath) => file === normPath || file.startsWith(`${normPath}/`);

function getConfiguredSliceDirs(config) {
  const out = new Set();
  const b = config.boundary ?? {};
  if (isConfigured(b.sliceDir)) {
    const norm = normalizeRelPath(b.sliceDir);
    if (norm) out.add(norm);
  }
  if (Array.isArray(b.sliceDirs)) {
    for (const rel of b.sliceDirs) {
      if (!isConfigured(rel)) continue;
      const norm = normalizeRelPath(rel);
      if (norm) out.add(norm);
    }
  }
  return [...out];
}

function compileSlicePathPatterns(config) {
  const rawList = config.boundary?.slicePathPatterns;
  if (!Array.isArray(rawList)) return [];
  const compiled = [];
  for (const raw of rawList) {
    if (!isConfigured(raw)) continue;
    const pattern = normalizeRelPath(raw);
    if (!pattern.includes("{slice}")) continue;
    const SLICE_TOKEN = "__HARNESS_SLICE_TOKEN__";
    const GLOB_DS_SLASH = "__HARNESS_DS_SLASH__";
    const GLOB_SLASH_DS_SLASH = "__HARNESS_SLASH_DS_SLASH__";
    const GLOB_SLASH_DS = "__HARNESS_SLASH_DS__";
    const GLOB_DS = "__HARNESS_DS__";
    const GLOB_STAR = "__HARNESS_STAR__";
    const GLOB_Q = "__HARNESS_Q__";

    let expr = pattern
      .replaceAll("{slice}", SLICE_TOKEN)
      .replace(/\/\*\*\//g, GLOB_SLASH_DS_SLASH)
      .replace(/\*\*\//g, GLOB_DS_SLASH)
      .replace(/\/\*\*$/g, GLOB_SLASH_DS)
      .replace(/\*\*/g, GLOB_DS)
      .replace(/\*/g, GLOB_STAR)
      .replace(/\?/g, GLOB_Q)
      .replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
      .replaceAll(GLOB_SLASH_DS_SLASH, "(?:/.+/|/)")
      .replaceAll(GLOB_DS_SLASH, "(?:.+/)?")
      .replaceAll(GLOB_SLASH_DS, "(?:/.*)?")
      .replaceAll(GLOB_DS, ".*")
      .replaceAll(GLOB_STAR, "[^/]*")
      .replaceAll(GLOB_Q, "[^/]");

    let first = true;
    expr = expr.replaceAll(SLICE_TOKEN, () => {
      if (first) {
        first = false;
        return "([A-Za-z0-9._-]+)";
      }
      return "\\1";
    });
    compiled.push(new RegExp(`^${expr}$`));
  }
  return compiled;
}

function matchSliceFromPatterns(file, compiledPatterns) {
  for (const regex of compiledPatterns) {
    const m = file.match(regex);
    if (m && m[1]) return m[1];
  }
  return null;
}

function getSliceRoots(config) {
  const roots = [];
  for (const dir of [...getConfiguredSliceDirs(config), config.sdd?.unitTestDir, config.sdd?.e2eTestDir]) {
    if (isConfigured(dir)) {
      const norm = normalizeRelPath(dir);
      if (norm && !roots.includes(norm)) roots.push(norm);
    }
  }
  return roots;
}

function classifyChanges(changedFiles, config) {
  const b = config.boundary ?? {};
  const sliceDirs = getConfiguredSliceDirs(config);
  const slicePrefixes = sliceDirs.map((d) => `${d}/`);
  const sliceRootPrefixes = getSliceRoots(config).map((d) => `${d}/`);
  const compiledSlicePatterns = compileSlicePathPatterns(config);
  const fullTriggerDirs = [
    b.sharedDir,
    b.sharedUiDir,
    b.sharedDomainDir,
    b.appDir,
    "scripts/project-checks",
    ".ai-rules",
    ...getConfiguredTriggerPaths(config),
  ]
    .filter(isConfigured)
    .map(normalizeRelPath)
    .filter(Boolean);

  const productSpec = isConfigured(config.sdd?.productSpecPath)
    ? normalizeRelPath(config.sdd.productSpecPath)
    : "docs/PRODUCT_SPEC.md";
  const fullTriggerExact = new Set([
    "harness.config.json",
    "AGENTS.md",
    "DESIGN.md",
    productSpec,
    ".github/workflows/ci.yml",
    ".mwgrc",
  ]);

  const fullReasons = [];
  const sliceSet = new Set();

  for (const file of changedFiles) {
    const isExactFull = fullTriggerExact.has(file);
    const isPrefixFull = fullTriggerDirs.some((p) => matchesPathPrefix(file, p));
    const isAuth = AUTH_PATH_RE.test(file);
    const isSqlOrMigration = SQL_OR_MIGRATION_RE.test(file);

    if (isExactFull || isPrefixFull || isAuth || isSqlOrMigration) {
      fullReasons.push(file);
    }

    let matchedSlice = false;
    if (slicePrefixes.length > 0) {
      for (const prefix of sliceRootPrefixes) {
        if (!file.startsWith(prefix)) continue;
        const seg = file.slice(prefix.length).split("/")[0];
        if (seg && !seg.startsWith(".") && !seg.startsWith("_")) {
          const existsInAny = slicePrefixes.some((sp) => {
            const sliceAbs = path.join(ROOT, sp, seg);
            return fs.existsSync(sliceAbs) && fs.statSync(sliceAbs).isDirectory();
          });
          if (existsInAny) {
            sliceSet.add(seg);
            matchedSlice = true;
          }
        }
        break;
      }
    }
    if (!matchedSlice && compiledSlicePatterns.length > 0) {
      const seg = matchSliceFromPatterns(file, compiledSlicePatterns);
      if (seg && !seg.startsWith(".") && !seg.startsWith("_")) {
        const existsInAny =
          slicePrefixes.length === 0 ||
          slicePrefixes.some((sp) => {
            const sliceAbs = path.join(ROOT, sp, seg);
            return fs.existsSync(sliceAbs) && fs.statSync(sliceAbs).isDirectory();
          });
        if (existsInAny) sliceSet.add(seg);
      }
    }
  }

  return { fullReasons, slices: [...sliceSet].sort() };
}

function printReviewSurface(changedFiles, modifiedTracked, config, usedHeadFallback = false) {
  if (changedFiles.length === 0) {
    console.log("[verify:task] Review Surface: 変更ファイルなし");
    return;
  }
  const changedSet = new Set(changedFiles);
  const b = config.boundary ?? {};
  const sdd = config.sdd ?? {};
  const specName = sdd.specFileName ?? "SPEC.md";
  const unitRe = new RegExp(sdd.unitTestRegex ?? "\\.(test|spec)\\.(ts|tsx|js|jsx)$");
  const e2eRe = new RegExp(sdd.e2eTestRegex ?? "\\.e2e\\.(ts|tsx|js|jsx)$");
  const productSpec = isConfigured(sdd.productSpecPath) ? normalizeRelPath(sdd.productSpecPath) : "docs/PRODUCT_SPEC.md";
  const slicePrefixes = getConfiguredSliceDirs(config).map((d) => `${d}/`);
  const sliceRootPrefixes = getSliceRoots(config).map((d) => `${d}/`);
  const compiledSlicePatterns = compileSlicePathPatterns(config);
  const rawApis = Array.isArray(b.publicApiFiles) ? b.publicApiFiles.filter(isConfigured) : [];
  const apiExact = new Set(rawApis.map((f) => f.replace(/^\/+|\/+$/g, "")));
  const configuredTriggers = getConfiguredTriggerPaths(config);
  const configExact = new Set(["harness.config.json", "AGENTS.md", ".mwgrc"]);

  const specs = [];
  const contractsAndData = [];
  const securityAndConfig = [];
  const specLessTestEdits = [];
  let internalCount = 0;

  for (const file of changedFiles) {
    const base = path.posix.basename(file);
    const isSpec =
      file === productSpec ||
      file === "DESIGN.md" ||
      file.endsWith(`/${specName}`) ||
      file === specName ||
      file.startsWith("docs/decisions/");
    const isSlicePublicApi =
      slicePrefixes.length > 0 &&
      apiExact.size > 0 &&
      slicePrefixes.some((sp) => {
        if (!file.startsWith(sp)) return false;
        const rest = file.slice(sp.length).split("/");
        return rest.length === 2 && apiExact.has(rest[1]);
      });
    const isContractOrSchema = isSlicePublicApi || SQL_OR_MIGRATION_RE.test(file);
    const isSecOrCfg =
      AUTH_PATH_RE.test(file) ||
      configExact.has(file) ||
      configuredTriggers.some((p) => matchesPathPrefix(file, p)) ||
      file.startsWith(".ai-rules/") ||
      file.startsWith(".agents/skills/") ||
      file.startsWith(".github/") ||
      file.startsWith("scripts/");
    const isExistingTestEdit =
      modifiedTracked.has(file) &&
      (unitRe.test(base) || e2eRe.test(base)) &&
      (() => {
        if (changedSet.has(productSpec)) return false;
        if (slicePrefixes.length > 0) {
          let seg = null;
          for (const prefix of sliceRootPrefixes) {
            if (!file.startsWith(prefix)) continue;
            seg = file.slice(prefix.length).split("/")[0] || null;
            break;
          }
          if (!seg && compiledSlicePatterns.length > 0) {
            seg = matchSliceFromPatterns(file, compiledSlicePatterns);
          }
          if (seg && slicePrefixes.some((sp) => changedSet.has(`${sp}${seg}/${specName}`))) return false;
        }
        return true;
      })() &&
      hasExistingTestWeakening(file, usedHeadFallback);

    if (isSpec) specs.push(file);
    else if (isContractOrSchema) contractsAndData.push(file);
    else if (isSecOrCfg) securityAndConfig.push(file);
    else if (isExistingTestEdit) specLessTestEdits.push(file);
    else internalCount++;
  }

  const fmt = (items) => (items.length > 0 ? items.join(", ") : "なし");
  console.log("[verify:task] Review Surface (人間レビュー優先面 / 機械検証面):");
  console.log(`  - 仕様・Why (${specs.length}): ${fmt(specs)}`);
  console.log(`  - 公開契約・DB変更 (${contractsAndData.length}): ${fmt(contractsAndData)}`);
  console.log(`  - 認可・設定・ガード (${securityAndConfig.length}): ${fmt(securityAndConfig)}`);
  console.log(
    `  - 仕様未変更の既存テスト変更 (${specLessTestEdits.length}): ${
      specLessTestEdits.length > 0 ? `[要確認] ${specLessTestEdits.join(", ")}` : "なし"
    }`
  );
  console.log(`  - スライス内部実装・新規/同期テスト: ${internalCount} ファイル（ハーネス＋自動テストで検証）`);

  if (githubSummary) {
    for (const file of specLessTestEdits) {
      console.log(
        `::warning file=${file}::Existing test modified or deleted without corresponding ${specName} change. Verify assertions were not weakened.`
      );
    }
    const summaryPath = process.env.GITHUB_STEP_SUMMARY;
    if (summaryPath) {
      const nonCodeRe = /\.(?:md|txt|json|ya?ml|toml|lock)$/i;
      const codeOrSqlTargets = changedFiles.filter((f) => !nonCodeRe.test(f) && !f.startsWith("docs/"));
      const allowLineRe = /^\+(?!\+\+).*(?:\/\/|--|#)\s*harness-allow:/;
      let allowAdds = 0;
      if (codeOrSqlTargets.length > 0) {
        const diffCmds = baseRef
          ? [["diff", "-U0", `${baseRef}...HEAD`, "--", ...codeOrSqlTargets]]
          : [
              ["diff", "-U0", "--", ...codeOrSqlTargets],
              ["diff", "--cached", "-U0", "--", ...codeOrSqlTargets],
            ];
        for (const diffArgs of diffCmds) {
          const diffRes = spawnSync("git", ["-c", "core.quotepath=false", ...diffArgs], {
            cwd: ROOT,
            encoding: "utf8",
          });
          if (diffRes.status === 0) {
            allowAdds += diffRes.stdout.split(/\r?\n/).filter((l) => allowLineRe.test(l)).length;
          }
        }
      }
      const mdList = (items, emptyLabel = "_No changes_") =>
        items.length > 0 ? items.map((f) => `- \`${f}\``).join("\n") : emptyLabel;
      const md = [
        "### Human Review Surface (AI-Driven PR Triage)",
        "",
        "#### 1. Specs & Decisions (Why / Acceptance Criteria)",
        mdList(specs),
        "",
        "#### 2. Public Contracts & DB Schema / Migrations",
        mdList(contractsAndData),
        "",
        `#### 3. Auth, Guards & Configuration (New \`harness-allow\` lines: ${allowAdds})`,
        mdList(securityAndConfig),
        "",
        "#### 4. Existing Tests Modified/Deleted Without Spec Change (Oracle Drift Check)",
        mdList(specLessTestEdits, "_None_"),
        "",
        "#### 5. Machine-Verified Slice Internals & New/Synced Tests",
        `- **${internalCount}** file(s) covered by \`check:harness\` + \`verify:full\``,
        "",
      ].join("\n");
      fs.appendFileSync(summaryPath, md, "utf8");
    }
  }
}

function executeCommand(name, cmd, stepResults) {
  if (dryRun) {
    console.log(`[DRY-RUN] [${name}] ${cmd}`);
    return { ok: true, sec: 0 };
  }
  console.log(`\n[RUN] [${name}] ${cmd}`);
  const started = Date.now();
  const stepEnv = { ...process.env };
  delete stepEnv.HARNESS_ROOT;
  if (/\bcheck-harness\.mjs\b/.test(cmd)) {
    stepEnv.HARNESS_NO_TELEMETRY = "1";
  }
  const res = spawnSync(cmd, {
    cwd: ROOT,
    shell: true,
    stdio: "inherit",
    env: stepEnv,
  });
  const secNum = Number(((Date.now() - started) / 1000).toFixed(2));
  const sec = secNum.toFixed(1);

  if (res.error) {
    stepResults.push({ name, ok: false, sec: secNum });
    return {
      ok: false,
      sec: secNum,
      exitCode: 1,
      msg: `ステップ '${name}' の起動に失敗しました: ${res.error.message}`,
    };
  }
  if (res.status !== 0) {
    const exitCode = res.status ?? 1;
    stepResults.push({ name, ok: false, sec: secNum });
    return {
      ok: false,
      sec: secNum,
      exitCode,
      msg: `ステップ '${name}' が終了コード ${exitCode} で失敗しました (${sec}s)`,
      fix: `失敗したコマンドを個別確認してください: ${cmd}`,
    };
  }
  stepResults.push({ name, ok: true, sec: secNum });
  console.log(`[PASS] [${name}] (${sec}s)`);
  return { ok: true, sec: secNum };
}

if (changedMode && explicitSlice !== null) {
  fail(
    "--changed とスライス名指定は同時に使用できません",
    "`node scripts/verify-task.mjs --changed` または `node scripts/verify-task.mjs <slice>` のどちらかを選んでください"
  );
}

if (explicitSlice !== null) {
  validateSliceName(explicitSlice);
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

let targetSlices = [];
if (changedMode) {
  const { changedFiles, modifiedTracked, usedHeadFallback } = collectChangedFiles();
  printReviewSurface(changedFiles, modifiedTracked, config, usedHeadFallback);
  if (reviewSurfaceOnly) {
    process.exit(0);
  }
  const { fullReasons, slices } = classifyChanges(changedFiles, config);

  if (fullReasons.length > 0) {
    const escStarted = Date.now();
    console.log("[verify:task] --changed: 全体検証対象の変更を検知したため verify:full へ昇格します:");
    for (const f of fullReasons) {
      console.log(`  - ${f}`);
    }
    const localFull = path.join(ROOT, "scripts/verify-full.mjs");
    const fullScript = fs.existsSync(localFull) ? localFull : path.join(SCRIPT_DIR, "verify-full.mjs");
    const fullArgs = [fullScript, `--root=${ROOT}`, ...(dryRun ? ["--dry-run"] : [])];
    const escEnv = { ...process.env, HARNESS_ESCALATED_FROM_TASK: "1" };
    delete escEnv.HARNESS_ROOT;
    const res = spawnSync(process.execPath, fullArgs, {
      cwd: ROOT,
      stdio: "inherit",
      env: escEnv,
    });
    const exitCode = res.status ?? 1;
    appendMetric(config, {
      tool: "verify-task",
      mode: "changed",
      escalated: true,
      fullReasons: fullReasons.slice(0, 20),
      slices,
      ok: exitCode === 0,
      ...(exitCode !== 0 ? { exitCode } : {}),
      totalSec: Number(((Date.now() - escStarted) / 1000).toFixed(2)),
    });
    process.exit(exitCode);
  }

  targetSlices = slices;
  if (targetSlices.length > 0) {
    console.log(`[verify:task] --changed: 変更スライスを検出 (${slices.join(", ")})`);
  } else {
    console.log("[verify:task] --changed: スライス変更なし（デフォルト検証を実行します）");
  }
} else if (explicitSlice !== null) {
  const sliceDirs = getConfiguredSliceDirs(config);
  const existingRoots = sliceDirs.map((d) => path.join(ROOT, d)).filter((p) => fs.existsSync(p));
  if (existingRoots.length > 0) {
    const found = existingRoots.some((sliceRoot) => {
      const targetDir = path.join(sliceRoot, explicitSlice);
      return fs.existsSync(targetDir) && fs.statSync(targetDir).isDirectory();
    });
    if (!found) {
      fail(
        `スライス '${explicitSlice}' が ${sliceDirs.join(", ")} 配下にディレクトリとして見つかりません`,
        `${sliceDirs.join(", ")} 配下に存在するスライスディレクトリ名を指定してください`
      );
    }
  }
  targetSlices = [explicitSlice];
}

const steps = config.verify?.task;
if (!Array.isArray(steps) || steps.length === 0) {
  fail(
    "harness.config.json の verify.task が未設定です",
    "harness.config.json の verify.task に直列実行する検証ステップを配列で設定してください"
  );
}
const e2eExemptSlices = new Set(Array.isArray(config.sdd?.e2eExemptSlices) ? config.sdd.e2eExemptSlices : []);

const startedAll = Date.now();
const stepResults = [];
const runMode = changedMode ? "changed" : explicitSlice !== null ? "slice" : "default";
console.log(
  `[verify:task] Start${targetSlices.length > 0 ? ` (slice: ${targetSlices.join(", ")})` : " (all/default)"}${dryRun ? " [dry-run]" : ""}`
);

for (let i = 0; i < steps.length; i++) {
  const step = typeof steps[i] === "string" ? { name: `step-${i + 1}`, cmd: steps[i] } : steps[i];
  const name = step?.name || `step-${i + 1}`;
  const hasTargets = targetSlices.length > 0;
  const skipIfE2eExempt = step?.skipIfE2eExempt === true;
  const hasNoSliceOverride = Boolean(step && typeof step === "object" && Object.hasOwn(step, "cmdWhenNoSlice"));
  const rawCmd = hasTargets ? step?.cmd : (hasNoSliceOverride ? step.cmdWhenNoSlice : step?.cmd);

  if (rawCmd === null || rawCmd === undefined || String(rawCmd).trim() === "" || String(rawCmd).trim() === "該当なし") {
    console.log(`[SKIP] ${name}`);
    continue;
  }

  const cmdText = String(rawCmd).trim();
  if (PLACEHOLDER_RE.test(cmdText)) {
    fail(
      `ステップ '${name}' に未置換のプレースホルダが残っています: ${cmdText}`,
      "harness.config.json の verify.task を実コマンドへ置換してください（不要なステップは null）"
    );
  }

  if (cmdText.includes("{slice}")) {
    if (!hasTargets) {
      fail(
        `ステップ '${name}' はスライス指定が必要です: ${cmdText}`,
        "node scripts/verify-task.mjs <slice>（または --changed）を指定するか、harness.config.json に cmdWhenNoSlice を設定してください"
      );
    }
    for (const slice of targetSlices) {
      const label = targetSlices.length > 1 ? `${name}:${slice}` : name;
      if (skipIfE2eExempt && e2eExemptSlices.has(slice)) {
        console.log(`[SKIP] ${label} (sdd.e2eExemptSlices)`);
        continue;
      }
      const outcome = executeCommand(label, cmdText.replaceAll("{slice}", slice), stepResults);
      if (!outcome.ok) {
        appendMetric(config, {
          tool: "verify-task",
          mode: runMode,
          escalated: false,
          slices: targetSlices,
          ok: false,
          failedStep: label,
          exitCode: outcome.exitCode,
          totalSec: Number(((Date.now() - startedAll) / 1000).toFixed(2)),
          steps: stepResults,
        });
        fail(outcome.msg, outcome.fix);
      }
    }
  } else {
    if (skipIfE2eExempt && hasTargets && targetSlices.every((slice) => e2eExemptSlices.has(slice))) {
      console.log(`[SKIP] ${name} (sdd.e2eExemptSlices)`);
      continue;
    }
    const outcome = executeCommand(name, cmdText, stepResults);
    if (!outcome.ok) {
      appendMetric(config, {
        tool: "verify-task",
        mode: runMode,
        escalated: false,
        slices: targetSlices,
        ok: false,
        failedStep: name,
        exitCode: outcome.exitCode,
        totalSec: Number(((Date.now() - startedAll) / 1000).toFixed(2)),
        steps: stepResults,
      });
      fail(outcome.msg, outcome.fix);
    }
  }
}

const totalSecNum = Number(((Date.now() - startedAll) / 1000).toFixed(2));
appendMetric(config, {
  tool: "verify-task",
  mode: runMode,
  escalated: false,
  slices: targetSlices,
  ok: true,
  totalSec: totalSecNum,
  steps: stepResults,
});
console.log(`\n[verify:task] All steps passed (${totalSecNum.toFixed(1)}s).`);
