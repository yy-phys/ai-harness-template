import fs from "node:fs";
import path from "node:path";
import { execFileSync, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const rootArg = args.find((a) => a.startsWith("--root="));
const ROOT = path.resolve(
  rootArg ? rootArg.slice("--root=".length) : process.env.HARNESS_ROOT || path.resolve(SCRIPT_DIR, "..")
);
const CONFIG_PATH = path.join(ROOT, "harness.config.json");

const runAll = args.includes("--all");
const onlyArg = args.find((a) => a.startsWith("--only="));
const selectedStages = onlyArg
  ? onlyArg
      .slice("--only=".length)
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean)
  : null;

const VALID_STAGES = ["rules", "sdd", "trace", "migration-safety", "allow", "fitness", "custom"];

if (selectedStages) {
  const unknown = selectedStages.filter((s) => !VALID_STAGES.includes(s));
  if (unknown.length > 0) {
    console.error(`[check-harness] Unknown stage(s): ${unknown.join(", ")}`);
    console.error(`[FIX] Valid stages: ${VALID_STAGES.join(", ")}`);
    process.exit(1);
  }
}

const IGNORED_DIRS = new Set([
  "node_modules",
  "target",
  "dist",
  "build",
  "out",
  "coverage",
  "test-results",
  "playwright-report",
  "__pycache__",
  "venv",
]);

/** @param {string} p */
const toPosix = (p) => p.split(path.sep).join("/");

/** @param {string} p */
const normalizeRelPath = (p) => p.replace(/\\/g, "/").replace(/^(?:\.\/)+/, "").replace(/\/+$/, "");

/** @param {unknown} rel */
const isConfigured = (rel) =>
  typeof rel === "string" && rel.trim().length > 0 && rel.trim() !== "該当なし" && !/\{\{[A-Z0-9_]+\}\}/.test(rel);

const isPlainObject = (v) => Boolean(v) && typeof v === "object" && !Array.isArray(v);
const isStringOrNull = (v) => v === null || typeof v === "string";
const isStringArray = (v) => Array.isArray(v) && v.every((item) => typeof item === "string");
const isSlicePathPatterns = (v) => isStringArray(v) && v.every((p) => !isConfigured(p) || p.includes("{slice}"));

function compileSlicePathPatterns(config) {
  const rawList = config.boundary?.slicePathPatterns;
  if (!Array.isArray(rawList)) return [];
  /** @type {Array<{ regex: RegExp, staticPrefix: string }>} */
  const compiled = [];
  for (const raw of rawList) {
    if (!isConfigured(raw)) continue;
    const pattern = normalizeRelPath(raw);
    if (!pattern.includes("{slice}")) continue;
    const firstMeta = pattern.search(/\{slice\}|\*|\?/);
    const beforeMeta = firstMeta === -1 ? pattern : pattern.slice(0, firstMeta);
    const lastSlash = beforeMeta.lastIndexOf("/");
    const staticPrefix = lastSlash === -1 ? "" : beforeMeta.slice(0, lastSlash);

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
    compiled.push({ regex: new RegExp(`^${expr}$`), staticPrefix });
  }
  return compiled;
}

function collectSlicePatternFiles(config) {
  const patterns = compileSlicePathPatterns(config);
  if (patterns.length === 0) return [];
  /** @type {Set<string>} */
  const seen = new Set();
  /** @type {Array<{ absPath: string, relPath: string, sliceName: string }>} */
  const out = [];
  for (const { regex, staticPrefix } of patterns) {
    const startDir = staticPrefix ? path.join(ROOT, staticPrefix) : ROOT;
    for (const fileAbs of collectFiles(startDir, /.*/)) {
      const resolved = path.resolve(fileAbs);
      if (seen.has(resolved)) continue;
      const relPath = toPosix(path.relative(ROOT, resolved));
      const match = relPath.match(regex);
      if (!match || !match[1]) continue;
      seen.add(resolved);
      out.push({ absPath: resolved, relPath, sliceName: match[1] });
    }
  }
  return out;
}

/** @param {string} dir @param {RegExp} fileRegex */
function collectFiles(dir, fileRegex) {
  if (!fs.existsSync(dir)) return [];
  /** @type {string[]} */
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.isDirectory() && (entry.name.startsWith(".") || IGNORED_DIRS.has(entry.name))) continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...collectFiles(full, fileRegex));
    } else if (fileRegex.test(entry.name)) {
      out.push(full);
    }
  }
  return out;
}

/** @param {string} name */
const isListableDirName = (name) => !name.startsWith(".") && !name.startsWith("_") && !IGNORED_DIRS.has(name);

/** @param {string} absDir */
function listSubdirs(absDir) {
  if (!fs.existsSync(absDir) || !fs.statSync(absDir).isDirectory()) return [];
  return fs
    .readdirSync(absDir, { withFileTypes: true })
    .filter((e) => e.isDirectory() && isListableDirName(e.name))
    .map((e) => e.name)
    .sort();
}

/** @param {string} raw */
const countLines = (raw) => {
  const content = raw.replace(/\r\n/g, "\n").trim();
  return content ? content.split("\n").length : 0;
};

/** @param {string} text @param {number} index */
function lineIndexAt(text, index) {
  let line = 0;
  for (let i = 0; i < index; i++) {
    if (text.charCodeAt(i) === 10) line++;
  }
  return line;
}

/**
 * Check `<commentPrefix> harness-allow: <reason>` on any of the given 0-based line indices
 * or as a standalone comment on the immediately preceding line.
 * @param {string[]} rawLines
 * @param {number[]} lineIndices
 * @param {string} [commentPrefix]
 */
function checkAllowDirective(rawLines, lineIndices, commentPrefix = "--|\\/\\/") {
  const inlineRe = new RegExp(`(?:${commentPrefix})\\s*harness-allow(?::(.*))?$`);
  const precedingRe = new RegExp(`^\\s*(?:${commentPrefix})\\s*harness-allow(?::(.*))?$`);
  const inlineIndices = new Set(lineIndices);
  const precedingIndices = new Set();
  for (const idx of lineIndices) {
    if (idx > 0 && !inlineIndices.has(idx - 1)) {
      precedingIndices.add(idx - 1);
    }
  }
  let sawInvalid = false;
  for (const idx of inlineIndices) {
    const match = (rawLines[idx] ?? "").match(inlineRe);
    if (match) {
      const reason = (match[1] ?? "").trim();
      if (reason.length >= 5) return { allowed: true, invalidReason: false, reason };
      sawInvalid = true;
    }
  }
  for (const idx of precedingIndices) {
    const match = (rawLines[idx] ?? "").match(precedingRe);
    if (match) {
      const reason = (match[1] ?? "").trim();
      if (reason.length >= 5) return { allowed: true, invalidReason: false, reason };
      sawInvalid = true;
    }
  }
  return { allowed: false, invalidReason: sawInvalid, reason: "" };
}

/** @param {any} config @returns {string[]} */
function getConfiguredSliceDirs(config) {
  /** @type {Set<string>} */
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

/** @param {any} config */
function listSlices(config) {
  /** @type {Array<{ name: string, rootRel: string, relDir: string, absDir: string }>} */
  const out = [];
  for (const rootRel of getConfiguredSliceDirs(config)) {
    for (const name of listSubdirs(path.join(ROOT, rootRel))) {
      out.push({ name, rootRel, relDir: `${rootRel}/${name}`, absDir: path.join(ROOT, rootRel, name) });
    }
  }
  return out;
}

const isPositiveNumber = (v) => typeof v === "number" && Number.isFinite(v) && v > 0;
const isUnitInterval = (v) => typeof v === "number" && Number.isFinite(v) && v > 0 && v <= 1;

const CONFIG_SCHEMA = {
  topKeys: new Set([
    "_initRequired",
    "boundary",
    "sdd",
    "trace",
    "migrationSafety",
    "fitness",
    "telemetry",
    "customChecks",
    "verify",
  ]),
  sections: {
    boundary: {
      sliceDir: ["string|null", isStringOrNull],
      sliceDirs: ["string[]", isStringArray],
      slicePathPatterns: ["string[] (each containing {slice})", isSlicePathPatterns],
      publicApiFiles: ["string[]", isStringArray],
      sharedDir: ["string|null", isStringOrNull],
      sharedUiDir: ["string|null", isStringOrNull],
      sharedDomainDir: ["string|null", isStringOrNull],
      appDir: ["string|null", isStringOrNull],
    },
    sdd: {
      productSpecPath: ["string|null", isStringOrNull],
      specFileName: ["string", (v) => typeof v === "string"],
      maxSpecLines: ["number", isPositiveNumber],
      unitTestDir: ["string|null", isStringOrNull],
      e2eTestDir: ["string|null", isStringOrNull],
      unitTestRegex: ["string", (v) => typeof v === "string"],
      e2eTestRegex: ["string", (v) => typeof v === "string"],
      requireUnitTest: ["boolean", (v) => typeof v === "boolean"],
      requireE2eTest: ["boolean", (v) => typeof v === "boolean"],
      e2eExemptSlices: ["string[]", isStringArray],
    },
    trace: {
      enabled: ["boolean", (v) => typeof v === "boolean"],
      acPattern: ["string", (v) => typeof v === "string"],
    },
    migrationSafety: {
      enabled: ["boolean", (v) => typeof v === "boolean"],
      dirs: ["string[]", isStringArray],
    },
    fitness: {
      enabled: ["boolean", (v) => typeof v === "boolean"],
      failOnWarn: ["boolean", (v) => typeof v === "boolean"],
      maxSlices: ["number", isPositiveNumber],
      maxFilesPerSlice: ["number", isPositiveNumber],
      maxFileLines: ["number", isPositiveNumber],
      maxSharedRatio: ["number (0-1]", isUnitInterval],
      maxVerifyTaskSec: ["number", isPositiveNumber],
      maxVerifyFullSec: ["number", isPositiveNumber],
      maxFullEscalationRate: ["number (0-1]", isUnitInterval],
      maxDirectFullRate: ["number (0-1]", isUnitInterval],
      minTelemetryRuns: ["number (>=1)", (v) => typeof v === "number" && Number.isFinite(v) && v >= 1],
      repeatedFailureThreshold: ["number (>=2)", (v) => typeof v === "number" && Number.isFinite(v) && v >= 2],
      maxCoChangeSlices: ["number (>=2)", (v) => typeof v === "number" && Number.isFinite(v) && v >= 2],
      maxMutableLines: ["number", isPositiveNumber],
      maxSkills: ["number", isPositiveNumber],
      extraDirs: ["string[]", isStringArray],
      failureRecoveryPasses: ["number (>=1)", (v) => typeof v === "number" && Number.isFinite(v) && v >= 1],
    },
    telemetry: {
      enabled: ["boolean", (v) => typeof v === "boolean"],
      path: ["string|null", isStringOrNull],
      maxEntries: ["number", isPositiveNumber],
    },
    verify: {
      fullTriggerPaths: ["string[]", isStringArray],
      task: ["array", (v) => Array.isArray(v)],
      full: ["array", (v) => Array.isArray(v)],
    },
  },
};

/** @param {unknown} config */
function validateConfig(config) {
  /** @type {Array<{ msg: string, fix: string }>} */
  const violations = [];
  if (!isPlainObject(config)) {
    return [
      {
        msg: "harness.config.json のルートは JSON オブジェクトである必要があります",
        fix: "harness.config.json をオブジェクト形式で記述してください",
      },
    ];
  }

  for (const key of Object.keys(config)) {
    if (!CONFIG_SCHEMA.topKeys.has(key)) {
      violations.push({
        msg: `harness.config.json に未知のキー '${key}' があります`,
        fix: `タイポを確認し、有効なキーのみ記述してください（有効なトップレベルキー: ${[...CONFIG_SCHEMA.topKeys].join(", ")}）`,
      });
    }
  }

  if ("_initRequired" in config && typeof config._initRequired !== "boolean") {
    violations.push({
      msg: "harness.config.json の '_initRequired' は boolean である必要があります",
      fix: "初期化完了時は '_initRequired' を削除してください",
    });
  }
  if ("customChecks" in config && !Array.isArray(config.customChecks)) {
    violations.push({
      msg: "harness.config.json の 'customChecks' は array である必要があります",
      fix: "harness.config.json の 'customChecks' を配列形式で設定してください",
    });
  }

  for (const [section, fieldSpec] of Object.entries(CONFIG_SCHEMA.sections)) {
    if (!(section in config) || config[section] === undefined) continue;
    const val = config[section];
    if ((section === "trace" || section === "fitness" || section === "telemetry") && typeof val === "boolean") continue;
    if (!isPlainObject(val)) {
      violations.push({
        msg: `harness.config.json の '${section}' はオブジェクトである必要があります`,
        fix: `harness.config.json の '${section}' をオブジェクト形式で記述してください`,
      });
      continue;
    }
    const allowedKeys = Object.keys(fieldSpec);
    for (const k of Object.keys(val)) {
      if (!(k in fieldSpec)) {
        violations.push({
          msg: `harness.config.json の '${section}' に未知のキー '${k}' があります`,
          fix: `タイポを確認してください（${section} の有効キー: ${allowedKeys.join(", ")}）`,
        });
        continue;
      }
      const [expected, check] = fieldSpec[k];
      if (!check(val[k])) {
        violations.push({
          msg: `harness.config.json の '${section}.${k}' は ${expected} である必要があります`,
          fix: `harness.config.json の '${section}.${k}' を ${expected} 形式で設定してください`,
        });
      }
    }
  }

  return violations;
}

function loadConfig() {
  if (!fs.existsSync(CONFIG_PATH)) {
    return {
      ok: false,
      violations: [
        {
          msg: "harness.config.json が存在しません",
          fix: "テンプレートから harness.config.json を配置し、ブートストラップ手順で確定値を記入してください",
        },
      ],
    };
  }
  try {
    const parsed = JSON.parse(fs.readFileSync(CONFIG_PATH, "utf8"));
    const configViolations = validateConfig(parsed);
    if (configViolations.length > 0) {
      return { ok: false, violations: configViolations };
    }
    return { ok: true, config: parsed };
  } catch (err) {
    return {
      ok: false,
      violations: [
        {
          msg: `harness.config.json のJSON構文エラー: ${err instanceof Error ? err.message : String(err)}`,
          fix: "harness.config.json の構文を修正してください",
        },
      ],
    };
  }
}

// --- Stage 1: rules ---
function checkRules() {
  const localSyncScript = path.join(ROOT, "scripts/sync-ai-rules.mjs");
  const syncScript = fs.existsSync(localSyncScript) ? localSyncScript : path.join(SCRIPT_DIR, "sync-ai-rules.mjs");
  try {
    execFileSync(process.execPath, [syncScript, "--check"], {
      stdio: "pipe",
      encoding: "utf8",
      env: { ...process.env, HARNESS_ROOT: ROOT },
    });
    return { violations: [] };
  } catch (err) {
    const stderr = (err && typeof err === "object" && "stderr" in err ? String(err.stderr) : "").trim();
    return {
      violations: [
        {
          msg: stderr || "sync-ai-rules.mjs --check が失敗しました",
          fix: "未初期化マーカーやプレースホルダを解消し `node scripts/sync-ai-rules.mjs` を実行してください",
        },
      ],
    };
  }
}

/**
 * スライス配下および任意設定の分離テストディレクトリ（sdd.unitTestDir / sdd.e2eTestDir）からテストファイルを収集する。
 * @param {string} sliceAbs @param {string} sliceName @param {any} sdd
 */
function collectSliceTests(sliceAbs, sliceName, sdd) {
  const unitRe = new RegExp(sdd.unitTestRegex ?? "\\.(test|spec)\\.(ts|tsx|js|jsx)$");
  const e2eRe = new RegExp(sdd.e2eTestRegex ?? "\\.e2e\\.(ts|tsx|js|jsx)$");

  const unitDirs = [sliceAbs];
  if (isConfigured(sdd.unitTestDir)) {
    unitDirs.push(path.join(ROOT, normalizeRelPath(sdd.unitTestDir), sliceName));
  }
  const e2eDirs = [sliceAbs];
  if (isConfigured(sdd.e2eTestDir)) {
    e2eDirs.push(path.join(ROOT, normalizeRelPath(sdd.e2eTestDir), sliceName));
  }

  const unitFiles = [
    ...new Set(
      unitDirs.flatMap((d) =>
        collectFiles(d, /.*/).filter((f) => unitRe.test(path.basename(f)) && !e2eRe.test(path.basename(f)))
      )
    ),
  ];
  const e2eFiles = [
    ...new Set(e2eDirs.flatMap((d) => collectFiles(d, /.*/).filter((f) => e2eRe.test(path.basename(f))))),
  ];
  return { unitFiles, e2eFiles, allTestFiles: [...new Set([...unitFiles, ...e2eFiles])] };
}

// --- Stage 2: sdd ---
function checkSdd(config) {
  const sliceDirs = getConfiguredSliceDirs(config);
  if (sliceDirs.length === 0) {
    return { violations: [], skipped: "boundary.sliceDir / boundary.sliceDirs 未設定のためスキップ" };
  }
  const existingDirs = sliceDirs.filter((d) => fs.existsSync(path.join(ROOT, d)));
  if (existingDirs.length === 0) {
    return { violations: [], skipped: `${sliceDirs.join(", ")} 未作成のためスキップ` };
  }

  const sdd = config.sdd ?? {};
  const specName = sdd.specFileName ?? "SPEC.md";
  const maxLines = sdd.maxSpecLines ?? 50;
  const e2eExemptSlices = new Set(Array.isArray(sdd.e2eExemptSlices) ? sdd.e2eExemptSlices : []);
  const productSpecRel = sdd.productSpecPath ?? "docs/PRODUCT_SPEC.md";
  const checkProductSpec = isConfigured(productSpecRel);
  const productSpecPath = checkProductSpec ? path.join(ROOT, productSpecRel) : null;
  const productSpecExists = Boolean(productSpecPath && fs.existsSync(productSpecPath));
  const productSpecRaw = productSpecExists && productSpecPath ? fs.readFileSync(productSpecPath, "utf8") : "";
  const productSpecReady = productSpecRaw.trim().length > 0;

  const violations = [];

  if (checkProductSpec && !productSpecExists) {
    violations.push({
      msg: `${productSpecRel} が存在しません`,
      fix: `プロダクト全体仕様 (${productSpecRel}) を作成し、目的・主要データ不変条件・横断業務ルールを記載してください`,
    });
  } else if (checkProductSpec && !productSpecReady) {
    violations.push({
      msg: `${productSpecRel} が空です`,
      fix: `${productSpecRel} にプロダクト概要と横断的な業務ルール・不変条件を記載してください`,
    });
  }

  const slices = listSlices(config);
  if (slices.length === 0 && violations.length === 0) {
    return { violations: [], skipped: `${existingDirs.join(", ")} 配下にスライス未作成のためスキップ` };
  }

  const unitHintDir = isConfigured(sdd.unitTestDir) ? `${normalizeRelPath(sdd.unitTestDir)}/<slice>` : null;
  const e2eHintDir = isConfigured(sdd.e2eTestDir) ? `${normalizeRelPath(sdd.e2eTestDir)}/<slice>` : null;
  for (const slice of slices) {
    const { name: sliceName, absDir: dirAbs, relDir } = slice;

    const specPath = path.join(dirAbs, specName);
    if (!fs.existsSync(specPath)) {
      violations.push({
        msg: `${relDir}/${specName} が存在しません`,
        fix: `目的・関連画面/公開API・観測可能な受け入れ基準（AC-01...）・主要異常系を ${maxLines} 行以内で ${relDir}/${specName} に作成してください`,
      });
    } else {
      const lines = countLines(fs.readFileSync(specPath, "utf8"));
      if (lines > maxLines) {
        violations.push({
          msg: `${relDir}/${specName} が上限 ${maxLines} 行を超えています (${lines} 行)`,
          fix: `Living Spec を20〜30行程度へ簡潔に整理するか、責務過多ならスライス分割を検討してください`,
        });
      }
    }

    const { unitFiles, e2eFiles } = collectSliceTests(dirAbs, sliceName, sdd);

    if (sdd.requireUnitTest !== false && unitFiles.length === 0) {
      const targetHint = unitHintDir ? `${relDir} または ${unitHintDir.replace("<slice>", sliceName)}` : relDir;
      violations.push({
        msg: `${relDir} に単体/結合テストがありません`,
        fix: `${relDir}/${specName} の受け入れ基準に基づき ${targetHint} へ単体/結合テストを追加してください`,
      });
    }
    const isExempt = e2eExemptSlices.has(sliceName) || e2eExemptSlices.has(relDir);
    if (sdd.requireE2eTest !== false && !isExempt && e2eFiles.length === 0) {
      const targetHint = e2eHintDir ? `${relDir} または ${e2eHintDir.replace("<slice>", sliceName)}` : relDir;
      violations.push({
        msg: `${relDir} に実ブラウザE2Eテストがありません`,
        fix: `${relDir}/${specName} の主要導線・異常系を検証する E2E テストを ${targetHint} へ追加してください（UIを持たない純粋ドメイン/API専用スライスのみ harness.config.json の sdd.e2eExemptSlices へ明示登録可）`,
      });
    }
  }

  return { violations };
}

// --- Stage 3: trace (pure language-agnostic bidirectional SPEC.md AC-* <-> slice test ID matching) ---
function checkTrace(config) {
  const tr = config.trace;
  const enabled = tr === true || (tr && typeof tr === "object" && tr.enabled === true);
  if (!enabled) {
    return { violations: [], skipped: "trace 無効または未設定のためスキップ" };
  }

  const acSource =
    tr && typeof tr === "object" && typeof tr.acPattern === "string" && tr.acPattern.length > 0
      ? tr.acPattern
      : "AC-\\d{2,}";
  let acRe;
  try {
    acRe = new RegExp(`(?<![A-Za-z0-9_-])(?:${acSource})(?![A-Za-z0-9_-])`, "g");
  } catch (err) {
    return {
      violations: [
        {
          msg: `harness.config.json の trace.acPattern 正規表現が不正です: ${err instanceof Error ? err.message : String(err)}`,
          fix: "trace.acPattern の正規表現構文を修正してください",
        },
      ],
    };
  }

  const slices = listSlices(config);
  if (slices.length === 0) {
    return { violations: [], skipped: "検証対象のスライスが未作成のためスキップ" };
  }

  const sdd = config.sdd ?? {};
  const specName = sdd.specFileName ?? "SPEC.md";

  const violations = [];

  for (const slice of slices) {
    const specRel = `${slice.relDir}/${specName}`;
    const specAbs = path.join(slice.absDir, specName);
    if (!fs.existsSync(specAbs)) continue;

    const specCleaned = fs.readFileSync(specAbs, "utf8").replace(/<!--[\s\S]*?-->/g, "");
    const specAcSet = new Set(specCleaned.match(acRe) ?? []);
    if (specAcSet.size === 0) {
      violations.push({
        msg: `${specRel} に受け入れ基準 ID（例: AC-01）が定義されていません`,
        fix: `${specRel} の各受け入れ基準に AC-01, AC-02 ... を付与し、対応するテストで参照してください`,
      });
    }

    /** @type {Set<string>} */
    const coveredAc = new Set();
    const { allTestFiles: sliceTests } = collectSliceTests(slice.absDir, slice.name, sdd);

    for (const testAbs of sliceTests) {
      const relFile = toPosix(path.relative(ROOT, testAbs));
      const rawLines = fs.readFileSync(testAbs, "utf8").replace(/\r\n/g, "\n").split("\n");
      /** @type {Set<string>} */
      const seenOrphans = new Set();

      for (let i = 0; i < rawLines.length; i++) {
        for (const acId of rawLines[i].match(acRe) ?? []) {
          if (!specAcSet.has(acId)) {
            if (!seenOrphans.has(acId)) {
              seenOrphans.add(acId);
              violations.push({
                msg: `${relFile}:${i + 1}: ${specRel} に存在しない受け入れ基準 ID '${acId}' を参照しています`,
                fix: `${specRel} に '${acId}' を定義するか、廃止された受け入れ基準のテスト参照を整理してください`,
              });
            }
          } else {
            coveredAc.add(acId);
          }
        }
      }
    }

    for (const acId of specAcSet) {
      if (!coveredAc.has(acId)) {
        violations.push({
          msg: `${specRel} の受け入れ基準 '${acId}' を検証するテストがありません`,
          fix: `${slice.relDir} 内のテスト名またはコメントに '${acId}' を明記した検証を追加してください`,
        });
      }
    }
  }

  return { violations };
}

// --- Stage 4: migration-safety (Fail-Closed destructive SQL DDL guard) ---
function stripSqlCommentsAndStrings(source) {
  const normalized = source.replace(/\r\n/g, "\n");
  const len = normalized.length;
  /** @type {string[]} */
  const out = [];
  let i = 0;
  while (i < len) {
    const ch = normalized[i];
    const next = i + 1 < len ? normalized[i + 1] : "";
    if (ch === "-" && next === "-") {
      out.push("  ");
      i += 2;
      while (i < len && normalized[i] !== "\n") {
        out.push(" ");
        i++;
      }
      continue;
    }
    if (ch === "/" && next === "*") {
      out.push("  ");
      i += 2;
      while (i < len) {
        if (normalized[i] === "*" && i + 1 < len && normalized[i + 1] === "/") {
          out.push("  ");
          i += 2;
          break;
        }
        out.push(normalized[i] === "\n" ? "\n" : " ");
        i++;
      }
      continue;
    }
    if (ch === "'") {
      out.push("'");
      i++;
      while (i < len) {
        const c = normalized[i];
        if (c === "'" && normalized[i + 1] === "'") {
          out.push("  ");
          i += 2;
          continue;
        }
        if (c === "\\" && i + 1 < len) {
          out.push(" ", normalized[i + 1] === "\n" ? "\n" : " ");
          i += 2;
          continue;
        }
        if (c === "'") {
          out.push("'");
          i++;
          break;
        }
        out.push(c === "\n" ? "\n" : " ");
        i++;
      }
      continue;
    }
    out.push(ch);
    i++;
  }
  return out.join("");
}

function checkMigrationSafety(config) {
  const ms = config.migrationSafety ?? {};
  if (ms.enabled === false) {
    return { violations: [], skipped: "migrationSafety 無効のためスキップ" };
  }
  const candidateDirs = Array.isArray(ms.dirs)
    ? ms.dirs.filter(isConfigured).map(normalizeRelPath)
    : ["migrations", "prisma/migrations", "drizzle", "supabase/migrations", "db/migrations"];

  const sqlFiles = [...new Set(candidateDirs.flatMap((d) => collectFiles(path.join(ROOT, d), /\.sql$/i)))];
  if (sqlFiles.length === 0) {
    return { violations: [], skipped: "マイグレーションSQL未作成のためスキップ" };
  }

  const violations = [];
  const allows = [];

  for (const fileAbs of sqlFiles) {
    const relFile = toPosix(path.relative(ROOT, fileAbs));
    const raw = fs.readFileSync(fileAbs, "utf8").replace(/\r\n/g, "\n");
    const rawLines = raw.split("\n");
    const stripped = stripSqlCommentsAndStrings(raw);

    let stmtStart = 0;
    for (let pos = 0; pos <= stripped.length; pos++) {
      if (pos < stripped.length && stripped[pos] !== ";") continue;
      const chunk = stripped.slice(stmtStart, pos);
      const prevStart = stmtStart;
      stmtStart = pos + 1;
      const nonSpaceOffset = chunk.search(/\S/);
      if (nonSpaceOffset === -1) continue;

      const firstCharIdx = prevStart + nonSpaceOffset;
      const lastCharIdx = prevStart + chunk.trimEnd().length - 1;
      const startLine = lineIndexAt(stripped, firstCharIdx);
      const endLine = lineIndexAt(stripped, Math.max(firstCharIdx, lastCharIdx));
      const stmtText = chunk.trim();

      /** @type {Array<{ msg: string, fix: string }>} */
      const hits = [];
      if (/\bDROP\s+TABLE\b/i.test(stmtText)) {
        hits.push({
          msg: "破壊的DDL (DROP TABLE) が検出されました",
          fix: "稼働データの消失を防ぐため二段階移行（参照削除リリース後の別マイグレーション）とし、人間承認済みの場合のみ `-- harness-allow: <5文字以上の理由>` を明記してください",
        });
      }
      if (/\bDROP\s+COLUMN\b/i.test(stmtText)) {
        hits.push({
          msg: "破壊的DDL (DROP COLUMN) が検出されました",
          fix: "後方互換デプロイのため先にアプリ側のカラム参照を廃止し、人間承認済みの削除フェーズのみ `-- harness-allow: <5文字以上の理由>` を明記してください",
        });
      }
      if (/\bTRUNCATE\b/i.test(stmtText)) {
        hits.push({
          msg: "データ全削除DDL (TRUNCATE) が検出されました",
          fix: "マイグレーション内での TRUNCATE を避けてください（人間承認済みの場合のみ `-- harness-allow: <5文字以上の理由>` を明記）",
        });
      }
      if (/^\s*ALTER\s+TABLE\b/i.test(stmtText)) {
        let collapsed = stmtText;
        while (/\([^()]*\)/.test(collapsed)) {
          collapsed = collapsed.replace(/\([^()]*\)/g, "");
        }
        for (const clause of collapsed.split(",")) {
          if (
            /\bADD\s+(?:COLUMN\s+)?(?!(?:CONSTRAINT|PRIMARY|FOREIGN|UNIQUE|CHECK)\b)/i.test(clause) &&
            /\bNOT\s+NULL\b/i.test(clause) &&
            !/\b(?:DEFAULT|GENERATED|IDENTITY)\b/i.test(clause)
          ) {
            hits.push({
              msg: "後方互換性のない NOT NULL カラム追加（DEFAULT 未指定）が検出されました",
              fix: "既存行への適用失敗を防ぐため DEFAULT 値を付与するか、NULL許容で追加→バックフィル→NOT NULL制約付与の段階移行にしてください（空テーブル確定時のみ `-- harness-allow: <理由>` 可）",
            });
            break;
          }
        }
      }

      if (hits.length === 0) continue;
      const rangeIndices = [];
      for (let ln = startLine; ln <= endLine; ln++) rangeIndices.push(ln);
      const directive = checkAllowDirective(rawLines, rangeIndices, "--|\\/\\/");

      if (directive.invalidReason) {
        violations.push({
          msg: `${relFile}:${startLine + 1}: harness-allow の理由が不足しています`,
          fix: "`-- harness-allow: <5文字以上の具体的な理由>` を明記してください",
        });
      } else if (directive.allowed) {
        allows.push({ stage: "migration-safety", file: relFile, line: startLine + 1, reason: directive.reason });
      } else {
        for (const h of hits) {
          violations.push({ msg: `${relFile}:${startLine + 1}: ${h.msg}`, fix: h.fix });
        }
      }
    }
  }

  return { violations, allows };
}

// --- Telemetry helpers (self-contained JSONL log) ---
function getTelemetryOptions(config) {
  const t = config?.telemetry;
  if (t === false || process.env.HARNESS_NO_TELEMETRY === "1") return { enabled: false };
  if (isPlainObject(t) && t.enabled === false) return { enabled: false };
  const relPath = isPlainObject(t) && isConfigured(t.path) ? normalizeRelPath(t.path) : ".harness/metrics.jsonl";
  const maxEntries = isPlainObject(t) && isPositiveNumber(t.maxEntries) ? Math.floor(t.maxEntries) : 500;
  return { enabled: true, absPath: path.join(ROOT, relPath), maxEntries };
}

function appendMetric(config, entry) {
  const opts = getTelemetryOptions(config);
  if (!opts.enabled) return;
  try {
    fs.mkdirSync(path.dirname(opts.absPath), { recursive: true });
    const line = `${JSON.stringify({ ts: new Date().toISOString(), ...entry })}\n`;
    fs.appendFileSync(opts.absPath, line, "utf8");
    const lines = fs.readFileSync(opts.absPath, "utf8").split("\n").filter(Boolean);
    if (lines.length > opts.maxEntries) {
      fs.writeFileSync(opts.absPath, `${lines.slice(-opts.maxEntries).join("\n")}\n`, "utf8");
    }
  } catch {
    // Telemetry must never break harness execution
  }
}

function readTelemetry(config) {
  const t = config?.telemetry;
  const relPath = isPlainObject(t) && isConfigured(t.path) ? normalizeRelPath(t.path) : ".harness/metrics.jsonl";
  const absPath = path.join(ROOT, relPath);
  if (!fs.existsSync(absPath)) return { exists: false, entries: [] };
  /** @type {any[]} */
  const entries = [];
  try {
    for (const line of fs.readFileSync(absPath, "utf8").split(/\r?\n/)) {
      const trimmed = line.trim();
      if (!trimmed) continue;
      try {
        const parsed = JSON.parse(trimmed);
        if (isPlainObject(parsed)) entries.push(parsed);
      } catch {
        // Ignore malformed lines
      }
    }
  } catch {
    return { exists: false, entries: [] };
  }
  return { exists: true, entries };
}

// --- Stage 5: allow (language-agnostic source harness-allow audit & telemetry count) ---
const SOURCE_ALLOW_RE = /(?:^|[\s;)}])(?:\/\/|#|--|\/\*)\s*harness-allow(?::(.*?))?(?:\*\/)?\s*$/;

function checkAllowAudit(config) {
  const b = config.boundary ?? {};
  const sdd = config.sdd ?? {};
  const f = isPlainObject(config.fitness) ? config.fitness : {};
  const targetDirs = [
    ...listSlices(config).map((s) => s.absDir),
    ...[
      b.sharedDir,
      b.sharedDomainDir,
      b.sharedUiDir,
      b.appDir,
      sdd.unitTestDir,
      sdd.e2eTestDir,
      ...(Array.isArray(f.extraDirs) ? f.extraDirs : []),
    ]
      .filter(isConfigured)
      .map((d) => path.join(ROOT, normalizeRelPath(d))),
  ];

  /** @type {Set<string>} */
  const sourceFiles = new Set();
  for (const absDir of targetDirs) {
    for (const fileAbs of collectFiles(absDir, /.*/)) {
      if (NON_SOURCE_EXT_RE.test(fileAbs) || /\.sql$/i.test(fileAbs)) continue;
      sourceFiles.add(path.resolve(fileAbs));
    }
  }
  for (const { absPath } of collectSlicePatternFiles(config)) {
    if (NON_SOURCE_EXT_RE.test(absPath) || /\.sql$/i.test(absPath)) continue;
    sourceFiles.add(absPath);
  }

  if (sourceFiles.size === 0) {
    return { violations: [], allows: [], skipped: "検査対象のソースファイル未作成のためスキップ" };
  }

  const violations = [];
  const allows = [];
  for (const fileAbs of [...sourceFiles].sort()) {
    try {
      const stat = fs.statSync(fileAbs);
      if (stat.size > MAX_FITNESS_FILE_BYTES) continue;
      const relFile = toPosix(path.relative(ROOT, fileAbs));
      const rawLines = fs.readFileSync(fileAbs, "utf8").replace(/\r\n/g, "\n").split("\n");
      for (let i = 0; i < rawLines.length; i++) {
        const match = rawLines[i].match(SOURCE_ALLOW_RE);
        if (!match) continue;
        const reason = (match[1] ?? "").trim();
        if (reason.length >= 5) {
          allows.push({ stage: "allow", file: relFile, line: i + 1, reason });
        } else {
          violations.push({
            msg: `${relFile}:${i + 1}: harness-allow の理由が不足しています`,
            fix: "`// harness-allow: <5文字以上の具体的な理由>`（または言語のコメント形式）を明記してください",
          });
        }
      }
    } catch {
      // Ignore unreadable files
    }
  }

  return { violations, allows };
}

// --- Stage 6: fitness (language-agnostic architecture & evolution telemetry sensors) ---
const NON_SOURCE_EXT_RE = /\.(?:md|json|lock|svg|png|jpg|jpeg|webp|gif|ico|woff|woff2|map|snap|pdf|zip)$/i;
const MAX_FITNESS_FILE_BYTES = 512 * 1024;

function median(values) {
  if (values.length === 0) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 0 ? (sorted[mid - 1] + sorted[mid]) / 2 : sorted[mid];
}

function checkFitness(config) {
  const f = config.fitness;
  if (f === false || (isPlainObject(f) && f.enabled === false)) {
    return { violations: [], warnings: [], skipped: "fitness 無効のためスキップ" };
  }

  const opts = isPlainObject(f) ? f : {};
  const failOnWarn = opts.failOnWarn === true;
  const maxSlices = isPositiveNumber(opts.maxSlices) ? opts.maxSlices : 10;
  const maxFilesPerSlice = isPositiveNumber(opts.maxFilesPerSlice) ? opts.maxFilesPerSlice : 20;
  const maxFileLines = isPositiveNumber(opts.maxFileLines) ? opts.maxFileLines : 400;
  const maxSharedRatio = isUnitInterval(opts.maxSharedRatio) ? opts.maxSharedRatio : 0.45;
  const maxVerifyTaskSec = isPositiveNumber(opts.maxVerifyTaskSec) ? opts.maxVerifyTaskSec : 60;
  const maxVerifyFullSec = isPositiveNumber(opts.maxVerifyFullSec) ? opts.maxVerifyFullSec : 180;
  const maxFullEscalationRate = isUnitInterval(opts.maxFullEscalationRate) ? opts.maxFullEscalationRate : 0.6;
  const maxDirectFullRate = isUnitInterval(opts.maxDirectFullRate) ? opts.maxDirectFullRate : 0.8;
  const minTelemetryRuns = isPositiveNumber(opts.minTelemetryRuns) ? opts.minTelemetryRuns : 5;
  const repeatedFailureThreshold =
    isPositiveNumber(opts.repeatedFailureThreshold) && opts.repeatedFailureThreshold >= 2
      ? opts.repeatedFailureThreshold
      : 3;
  const failureRecoveryPasses =
    isPositiveNumber(opts.failureRecoveryPasses) && opts.failureRecoveryPasses >= 1
      ? Math.floor(opts.failureRecoveryPasses)
      : 2;
  const maxCoChangeSlices =
    isPositiveNumber(opts.maxCoChangeSlices) && opts.maxCoChangeSlices >= 2 ? opts.maxCoChangeSlices : 3;
  const maxMutableLines = isPositiveNumber(opts.maxMutableLines) ? opts.maxMutableLines : 35;
  const maxSkills = isPositiveNumber(opts.maxSkills) ? opts.maxSkills : 10;

  const slices = listSlices(config);
  const telemetry = readTelemetry(config);
  const mutablePath = path.join(ROOT, ".ai-rules/20-project-mutable.md");
  const mutableExists = fs.existsSync(mutablePath);
  const skillsDir = path.join(ROOT, ".agents/skills");
  const skillCount = listSubdirs(skillsDir).filter((name) =>
    fs.existsSync(path.join(skillsDir, name, "SKILL.md"))
  ).length;

  if (slices.length === 0 && !telemetry.exists && !mutableExists && skillCount === 0) {
    return { violations: [], warnings: [], skipped: "計測対象のスライスおよびテレメトリが未作成のためスキップ" };
  }

  /** @type {Array<{ msg: string, fix: string }>} */
  const findings = [];
  /** @type {string[]} */
  const infos = [];
  const specName = config.sdd?.specFileName ?? "SPEC.md";

  // 1. スライス数
  if (slices.length > maxSlices) {
    findings.push({
      msg: `スライス数が閾値を超えています (${slices.length} > ${maxSlices})`,
      fix: ".agents/skills/architecture-evolution/SKILL.md を参照し、テストDB分離・E2E並列化・trace.enabled: true の導入を検討してください",
    });
  }

  // 2. スライス内ファイル数 & 3. 単一ファイル行数 & 4. 共有比率（絶対パス Set で重複排除）
  /** @type {Set<string>} */
  const sliceFileSet = new Set();
  /** @type {Set<string>} */
  const sharedFileSet = new Set();
  /** @type {Set<string>} */
  const extraLineCheckSet = new Set();
  /** @type {Array<{ rel: string, lines: number }>} */
  const largeFiles = [];

  const checkSourceLines = (absPath) => {
    if (NON_SOURCE_EXT_RE.test(absPath)) return;
    try {
      const stat = fs.statSync(absPath);
      if (stat.size > MAX_FITNESS_FILE_BYTES) return;
      const lines = countLines(fs.readFileSync(absPath, "utf8"));
      if (lines > maxFileLines) {
        largeFiles.push({ rel: toPosix(path.relative(ROOT, absPath)), lines });
      }
    } catch {
      // Ignore unreadable files
    }
  };

  for (const slice of slices) {
    const files = collectFiles(slice.absDir, /.*/).filter((p) => path.basename(p) !== specName);
    if (files.length > maxFilesPerSlice) {
      findings.push({
        msg: `${slice.relDir} のファイル数が閾値を超えています (${files.length} > ${maxFilesPerSlice})`,
        fix: ".agents/skills/architecture-evolution/SKILL.md に従い、責務単位でスライス分割を検討してください",
      });
    }
    for (const fileAbs of files) {
      sliceFileSet.add(path.resolve(fileAbs));
    }
  }

  const b = config.boundary ?? {};
  for (const dirRel of [b.sharedDir, b.sharedDomainDir, b.sharedUiDir]) {
    if (!isConfigured(dirRel)) continue;
    const absDir = path.join(ROOT, normalizeRelPath(dirRel));
    for (const fileAbs of collectFiles(absDir, /.*/)) {
      sharedFileSet.add(path.resolve(fileAbs));
    }
  }

  // appDir・fitness.extraDirs・boundary.slicePathPatterns は行数監視に含めるが sharedRatio の計算には混ぜない
  for (const dirRel of [b.appDir, ...(Array.isArray(opts.extraDirs) ? opts.extraDirs : [])]) {
    if (!isConfigured(dirRel)) continue;
    const absDir = path.join(ROOT, normalizeRelPath(dirRel));
    for (const fileAbs of collectFiles(absDir, /.*/)) {
      extraLineCheckSet.add(path.resolve(fileAbs));
    }
  }
  for (const { absPath } of collectSlicePatternFiles(config)) {
    extraLineCheckSet.add(absPath);
  }

  const inspected = new Set([...sliceFileSet, ...sharedFileSet, ...extraLineCheckSet]);
  for (const absPath of inspected) {
    checkSourceLines(absPath);
  }

  if (largeFiles.length > 0) {
    largeFiles.sort((a, bItem) => bItem.lines - a.lines);
    const top = largeFiles
      .slice(0, 5)
      .map((item) => `${item.rel} (${item.lines}行)`)
      .join(", ");
    const rest = largeFiles.length > 5 ? ` 他${largeFiles.length - 5}件` : "";
    findings.push({
      msg: `単一ファイル行数が閾値 (${maxFileLines}行) を超えています: ${top}${rest}`,
      fix: "責務単位でファイルを分割し、変更範囲と認知負荷を抑えてください",
    });
  }

  const totalTracked = sharedFileSet.size + sliceFileSet.size;
  if (slices.length >= 3 && totalTracked >= 10) {
    const ratio = sharedFileSet.size / totalTracked;
    if (ratio > maxSharedRatio) {
      findings.push({
        msg: `共有領域のファイル比率が高くなっています (${(ratio * 100).toFixed(1)}% > ${(maxSharedRatio * 100).toFixed(1)}%, shared=${sharedFileSet.size} / total=${totalTracked})`,
        fix: ".agents/skills/architecture-evolution/SKILL.md を参照し、sharedDomainDir のドメイン別サブ分割やスライス内への戻し入れを検討してください",
      });
    }
  }

  // 5. Telemetry 指標
  if (telemetry.entries.length > 0) {
    const recentTask = telemetry.entries
      .filter((e) => e.tool === "verify-task" && e.escalated !== true && typeof e.totalSec === "number")
      .slice(-10);
    if (recentTask.length >= minTelemetryRuns) {
      const secs = recentTask.map((e) => e.totalSec);
      const med = median(secs);
      const latest = secs[secs.length - 1];
      if (med > maxVerifyTaskSec || latest > maxVerifyTaskSec) {
        findings.push({
          msg: `verify:task が遅延しています (中央値 ${med.toFixed(1)}s / 最新 ${latest.toFixed(1)}s > ${maxVerifyTaskSec}s)`,
          fix: ".agents/skills/architecture-evolution/SKILL.md を参照し、ビルド分離・テストDB分離・E2E並列化を検討してください",
        });
      }
    }

    const recentFull = telemetry.entries
      .filter((e) => e.tool === "verify-full" && typeof e.totalSec === "number")
      .slice(-10);
    if (recentFull.length >= minTelemetryRuns) {
      const secs = recentFull.map((e) => e.totalSec);
      const med = median(secs);
      const latest = secs[secs.length - 1];
      if (med > maxVerifyFullSec || latest > maxVerifyFullSec) {
        findings.push({
          msg: `verify:full が遅延しています (中央値 ${med.toFixed(1)}s / 最新 ${latest.toFixed(1)}s > ${maxVerifyFullSec}s)`,
          fix: ".agents/skills/architecture-evolution/SKILL.md を参照し、E2E並列化や CI シャーディングを検討してください",
        });
      }
    }

    const recentChanged = telemetry.entries
      .filter((e) => e.tool === "verify-task" && e.mode === "changed")
      .slice(-10);
    if (recentChanged.length >= minTelemetryRuns) {
      const escalatedRuns = recentChanged.filter((e) => e.escalated === true);
      const rate = escalatedRuns.length / recentChanged.length;
      if (rate >= maxFullEscalationRate) {
        /** @type {Map<string, number>} */
        const reasonCounts = new Map();
        for (const run of escalatedRuns) {
          if (Array.isArray(run.fullReasons)) {
            for (const r of run.fullReasons) {
              if (typeof r === "string") reasonCounts.set(r, (reasonCounts.get(r) ?? 0) + 1);
            }
          }
        }
        const topReasons = [...reasonCounts.entries()]
          .sort((a, bItem) => bItem[1] - a[1])
          .slice(0, 3)
          .map(([p, c]) => `${p}(${c})`)
          .join(", ");
        findings.push({
          msg: `verify:full 昇格率が閾値を超えています (${(rate * 100).toFixed(0)}% >= ${(maxFullEscalationRate * 100).toFixed(0)}%${topReasons ? `, 上位: ${topReasons}` : ""})`,
          fix: "ナビ・ルート定義のレジストリ化や共有領域のサブ分割で日常変更をスライス内へ閉じてください",
        });
      }
    }

    const recentVerifyRuns = telemetry.entries
      .filter((e) => e.tool === "verify-task" || (e.tool === "verify-full" && e.escalatedFromTask !== true))
      .slice(-10);
    if (recentVerifyRuns.length >= minTelemetryRuns) {
      const directFullCount = recentVerifyRuns.filter((e) => e.tool === "verify-full").length;
      const directRate = directFullCount / recentVerifyRuns.length;
      if (directRate > maxDirectFullRate) {
        findings.push({
          msg: `verify:full の直接実行比率が高くなっています (${(directRate * 100).toFixed(0)}% > ${(maxDirectFullRate * 100).toFixed(0)}%, direct=${directFullCount}/${recentVerifyRuns.length})`,
          fix: "日常タスクの検証は verify:task --changed を経由してください（共有領域・設定変更時は自動で verify:full へ昇格し、昇格率テレメトリも蓄積されます）",
        });
      }
    }

    // 同一失敗の反復判定（ツール別窓 + 連続 PASS による 3 段階回復減衰）
    /** @type {Map<string, number>} */
    const activeFailures = new Map();
    /** @type {Array<{ key: string, passesAfter: number }>} */
    const recoveringFailures = [];

    const classifyFailureState = (key, count, passesAfter) => {
      if (passesAfter >= failureRecoveryPasses) return;
      if (passesAfter > 0) {
        recoveringFailures.push({ key, passesAfter });
      } else {
        activeFailures.set(key, count);
      }
    };

    const recordVerifyToolFailures = (toolName, predicate) => {
      const windowEntries = telemetry.entries.filter(predicate).slice(-20);
      /** @type {Map<string, { count: number, lastFailIdx: number }>} */
      const stats = new Map();
      for (let i = 0; i < windowEntries.length; i++) {
        const step = windowEntries[i].failedStep;
        if (typeof step !== "string" || !step) continue;
        const cur = stats.get(step) ?? { count: 0, lastFailIdx: -1 };
        cur.count++;
        cur.lastFailIdx = i;
        stats.set(step, cur);
      }
      for (const [step, { count, lastFailIdx }] of stats.entries()) {
        if (count < repeatedFailureThreshold) continue;
        let passesAfter = 0;
        for (let i = lastFailIdx + 1; i < windowEntries.length; i++) {
          const e = windowEntries[i];
          const passedStep =
            e.ok === true || (Array.isArray(e.steps) && e.steps.some((s) => s && s.name === step && s.ok === true));
          if (passedStep) passesAfter++;
        }
        classifyFailureState(`${toolName}:${step}`, count, passesAfter);
      }
    };

    recordVerifyToolFailures("verify-task", (e) => e.tool === "verify-task" && e.escalated !== true);
    recordVerifyToolFailures("verify-full", (e) => e.tool === "verify-full");

    const harnessWindow = telemetry.entries.filter((e) => e.tool === "check-harness").slice(-20);
    /** @type {Map<string, { count: number, lastFailIdx: number }>} */
    const harnessStats = new Map();
    for (let i = 0; i < harnessWindow.length; i++) {
      const failedStages = harnessWindow[i].failedStages;
      if (!Array.isArray(failedStages)) continue;
      for (const stageName of failedStages) {
        if (typeof stageName !== "string" || !stageName) continue;
        const cur = harnessStats.get(stageName) ?? { count: 0, lastFailIdx: -1 };
        cur.count++;
        cur.lastFailIdx = i;
        harnessStats.set(stageName, cur);
      }
    }
    for (const [stageName, { count, lastFailIdx }] of harnessStats.entries()) {
      if (count < repeatedFailureThreshold) continue;
      let passesAfter = 0;
      for (let i = lastFailIdx + 1; i < harnessWindow.length; i++) {
        const e = harnessWindow[i];
        const ranStage = !Array.isArray(e.stages) || e.stages.includes(stageName);
        const failedStage = Array.isArray(e.failedStages) && e.failedStages.includes(stageName);
        if (ranStage && !failedStage) passesAfter++;
      }
      classifyFailureState(`check-harness:${stageName}`, count, passesAfter);
    }

    const repeated = [...activeFailures.entries()].sort((a, bItem) => bItem[1] - a[1]);
    if (repeated.length > 0) {
      const summary = repeated
        .slice(0, 3)
        .map(([k, c]) => `${k}(${c}回)`)
        .join(", ");
      findings.push({
        msg: `直近の実行で同一の失敗が繰り返されています: ${summary}`,
        fix: ".agents/skills/harness-evolution/SKILL.md に従い、原因解消または Linter / scripts/project-checks/* への機械化昇格を行ってください",
      });
    }
    if (recoveringFailures.length > 0) {
      const summary = recoveringFailures
        .slice(0, 3)
        .map((r) => `${r.key}(${r.passesAfter}/${failureRecoveryPasses})`)
        .join(", ");
      infos.push(`回復確認中 (直近PASS済み・再実行不要): ${summary}`);
    }
  }

  // 6. Git 複数スライス同時変更ホットスポット
  const sliceDirPrefixes = getConfiguredSliceDirs(config).map((d) => `${d}/`);
  const compiledSlicePatterns = compileSlicePathPatterns(config);
  if (
    (sliceDirPrefixes.length > 0 || compiledSlicePatterns.length > 0) &&
    slices.length >= maxCoChangeSlices &&
    fs.existsSync(path.join(ROOT, ".git"))
  ) {
    const gitRes = spawnSync("git", ["-c", "core.quotepath=false", "log", "--name-only", "--pretty=format:---", "-n", "20"], {
      cwd: ROOT,
      encoding: "utf8",
    });
    if (gitRes.status === 0 && gitRes.stdout) {
      const validSliceRelDirs = new Set(slices.map((s) => s.relDir));
      /** @type {Map<string, string[]>} */
      const sliceNameToRelDirs = new Map();
      for (const s of slices) {
        const list = sliceNameToRelDirs.get(s.name) ?? [];
        list.push(s.relDir);
        sliceNameToRelDirs.set(s.name, list);
      }
      let hotspotCommits = 0;
      const commits = gitRes.stdout.split(/^---$/m);
      for (const block of commits) {
        /** @type {Set<string>} */
        const touched = new Set();
        for (const rawLine of block.split(/\r?\n/)) {
          const file = rawLine.trim().replace(/\\/g, "/");
          if (!file) continue;
          let matched = false;
          for (const prefix of sliceDirPrefixes) {
            if (!file.startsWith(prefix)) continue;
            const seg = file.slice(prefix.length).split("/")[0];
            const relDir = seg ? `${prefix}${seg}` : "";
            if (relDir && validSliceRelDirs.has(relDir)) touched.add(relDir);
            matched = true;
            break;
          }
          if (!matched && compiledSlicePatterns.length > 0) {
            for (const { regex } of compiledSlicePatterns) {
              const m = file.match(regex);
              if (!m || !m[1]) continue;
              const relDirs = sliceNameToRelDirs.get(m[1]);
              if (relDirs && relDirs.length === 1) touched.add(relDirs[0]);
              else if (relDirs && relDirs.length > 1) touched.add(m[1]);
              break;
            }
          }
        }
        if (touched.size >= maxCoChangeSlices) hotspotCommits++;
      }
      if (hotspotCommits >= 3) {
        findings.push({
          msg: `直近20コミット中 ${hotspotCommits} 件で ${maxCoChangeSlices} スライス以上の同時変更（ホットスポット）を検知しました`,
          fix: ".agents/skills/architecture-evolution/SKILL.md を参照し、オーケストレーションスライス・非同期イベント分離・境界再設計を検討してください",
        });
      }
    }
  }

  // 7. 剪定センサー（20-project-mutable.md 行数 / .agents/skills/ 総数）
  if (mutableExists) {
    const rawMutable = fs
      .readFileSync(mutablePath, "utf8")
      .replace(/\r\n/g, "\n")
      .replace(/<!--[\s\S]*?-->/g, "")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
    const mutableLines = rawMutable ? rawMutable.split("\n").length : 0;
    if (mutableLines > maxMutableLines) {
      findings.push({
        msg: `.ai-rules/20-project-mutable.md が警告閾値を超えています (${mutableLines}行 > ${maxMutableLines}行 / 上限50行)`,
        fix: ".agents/skills/harness-evolution/SKILL.md に従い、再発項目を Linter / scripts/project-checks/* へ機械化昇格し、不要メモを剪定してください",
      });
    }
  }

  if (skillCount > maxSkills) {
    findings.push({
      msg: `.agents/skills/ のスキル総数が閾値を超えています (${skillCount}個 > ${maxSkills}個)`,
      fix: ".agents/skills/harness-evolution/SKILL.md に従い、完了済み Temporary Skill の削除や Project Skill の統合を行ってください",
    });
  }

  if (failOnWarn) {
    return { violations: findings, warnings: [], infos };
  }
  return { violations: [], warnings: findings, infos };
}

// --- Stage 7: custom (project-specific extensible checks) ---
function checkCustom(config) {
  const checks = Array.isArray(config.customChecks) ? config.customChecks : [];
  if (checks.length === 0) {
    return { violations: [], skipped: "customChecks 未設定のためスキップ" };
  }

  const violations = [];
  for (let i = 0; i < checks.length; i++) {
    const item = typeof checks[i] === "string" ? { name: `custom-${i + 1}`, cmd: checks[i] } : checks[i];
    const name = item?.name || `custom-${i + 1}`;
    const rawCmd = item?.cmd;
    if (!isConfigured(rawCmd)) continue;

    const cmd = rawCmd.trim();
    const res = spawnSync(cmd, {
      cwd: ROOT,
      shell: true,
      encoding: "utf8",
      env: { ...process.env, HARNESS_ROOT: ROOT },
    });
    if (res.error) {
      violations.push({
        msg: `customCheck '${name}' の起動に失敗しました: ${res.error.message}`,
        fix: `harness.config.json の customChecks['${name}'] コマンドを確認してください: ${cmd}`,
      });
    } else if (res.status !== 0) {
      const detail = (res.stderr || res.stdout || "").trim().split("\n").slice(0, 3).join(" / ");
      violations.push({
        msg: `customCheck '${name}' が失敗しました (exit ${res.status ?? 1})${detail ? `: ${detail}` : ""}`,
        fix: `個別実行して違反を解消してください: ${cmd}`,
      });
    }
  }

  return { violations };
}

// --- Runner (Fail-Fast by default) ---
function main() {
  const loaded = loadConfig();
  if (!loaded.ok) {
    for (const v of loaded.violations) {
      console.error(`[FAIL:config] ${v.msg}\n  [FIX] ${v.fix}`);
    }
    process.exit(1);
  }
  const config = loaded.config;

  const stageMap = {
    rules: () => checkRules(),
    sdd: () => checkSdd(config),
    trace: () => checkTrace(config),
    "migration-safety": () => checkMigrationSafety(config),
    allow: () => checkAllowAudit(config),
    fitness: () => checkFitness(config),
    custom: () => checkCustom(config),
  };

  const stagesToRun = selectedStages ?? VALID_STAGES;
  const startedAll = Date.now();
  let failedCount = 0;
  /** @type {string[]} */
  const failedStages = [];
  /** @type {string[]} */
  const warningStages = [];
  const allAllows = [];

  for (const stage of stagesToRun) {
    const res = stageMap[stage]();
    if (Array.isArray(res.allows) && res.allows.length > 0) {
      allAllows.push(...res.allows);
    }
    if (Array.isArray(res.infos) && res.infos.length > 0) {
      for (const info of res.infos) {
        console.log(`[INFO] ${stage}: ${info}`);
      }
    }
    if (res.violations.length > 0) {
      failedCount++;
      failedStages.push(stage);
      console.error(`\n[FAIL] stage: ${stage} (${res.violations.length}件)`);
      for (const v of res.violations) {
        console.error(`  - ${v.msg}`);
        if (v.fix) console.error(`    [FIX] ${v.fix}`);
      }
      console.error(`  [RE-RUN] node scripts/check-harness.mjs --only=${stage}`);
      if (!runAll) {
        appendMetric(config, {
          tool: "check-harness",
          ok: false,
          totalSec: Number(((Date.now() - startedAll) / 1000).toFixed(2)),
          stages: stagesToRun,
          failedStages,
          warningStages,
          allowCount: allAllows.length,
        });
        console.error(`\n[check-harness] Fail-Fast: '${stage}' で停止しました（全件確認は --all）。`);
        process.exit(1);
      }
    } else if (Array.isArray(res.warnings) && res.warnings.length > 0) {
      warningStages.push(stage);
      console.log(`\n[WARN] stage: ${stage} (${res.warnings.length}件)`);
      for (const w of res.warnings) {
        console.log(`  - ${w.msg}`);
        if (w.fix) console.log(`    [FIX] ${w.fix}`);
      }
    } else if (res.skipped) {
      console.log(`[SKIP] ${stage}: ${res.skipped}`);
    } else {
      console.log(`[PASS] ${stage}`);
    }
  }

  appendMetric(config, {
    tool: "check-harness",
    ok: failedCount === 0,
    totalSec: Number(((Date.now() - startedAll) / 1000).toFixed(2)),
    stages: stagesToRun,
    failedStages,
    warningStages,
    allowCount: allAllows.length,
  });

  if (allAllows.length > 0) {
    console.log(`\n[INFO] harness-allow 検出 (${allAllows.length}件):`);
    for (const item of allAllows) {
      console.log(`  - [${item.stage}] ${item.file}:${item.line} - ${item.reason}`);
    }
  }

  if (failedCount > 0) {
    process.exit(1);
  }
  if (warningStages.length > 0) {
    console.log(`\n[check-harness] Checks completed with warnings (${warningStages.join(", ")}).`);
  } else {
    console.log(`\n[check-harness] All checks passed (${stagesToRun.join(", ")}).`);
  }
}

main();
