import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const CHECK_HARNESS = path.join(SCRIPT_DIR, "check-harness.mjs");
const SYNC_AI_RULES = path.join(SCRIPT_DIR, "sync-ai-rules.mjs");
const VERIFY_TASK = path.join(SCRIPT_DIR, "verify-task.mjs");
const VERIFY_FULL = path.join(SCRIPT_DIR, "verify-full.mjs");

/** @param {Record<string, string>} files */
function createWorkspace(files) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ai-webapp-harness-test-"));
  for (const [rel, content] of Object.entries(files)) {
    const abs = path.join(dir, rel);
    fs.mkdirSync(path.dirname(abs), { recursive: true });
    fs.writeFileSync(abs, content, "utf8");
  }
  return dir;
}

/** @param {string} scriptPath @param {string} rootDir @param {string[]} extraArgs */
function runNode(scriptPath, rootDir, extraArgs = []) {
  return spawnSync(process.execPath, [scriptPath, `--root=${rootDir}`, ...extraArgs], {
    encoding: "utf8",
    env: { ...process.env, HARNESS_ROOT: rootDir },
  });
}

function baseConfig(overrides = {}) {
  return {
    boundary: {
      sliceDir: "src/features",
      publicApiFiles: ["index.ts", "server.ts"],
      sharedDir: "src/shared",
      sharedUiDir: "src/shared/ui",
      sharedDomainDir: "src/shared/domain",
      appDir: "src/app",
      ...(overrides.boundary ?? {}),
    },
    sdd: {
      productSpecPath: "docs/PRODUCT_SPEC.md",
      specFileName: "SPEC.md",
      maxSpecLines: 50,
      unitTestRegex: "\\.(test|spec)\\.(ts|tsx|js|jsx)$",
      e2eTestRegex: "\\.e2e\\.(ts|tsx|js|jsx)$",
      requireUnitTest: true,
      requireE2eTest: true,
      e2eExemptSlices: [],
      ...(overrides.sdd ?? {}),
    },
    customChecks: overrides.customChecks ?? [],
    verify: overrides.verify ?? {
      fullTriggerPaths: [],
      task: [
        {
          name: "unit",
          cmd: `${process.execPath} -e "console.log('unit:{slice}')"`,
          cmdWhenNoSlice: `${process.execPath} -e "console.log('unit:all')"`,
        },
      ],
      full: [{ name: "all", cmd: `${process.execPath} -e "console.log('full:ok')"` }],
    },
  };
}

test("config validation: rejects unknown keys and wrong types fail-closed", () => {
  const dir = createWorkspace({
    "harness.config.json": JSON.stringify({
      ...baseConfig({
        boundary: {
          sliceDir: "src/features",
          sliceDirs: "not-an-array",
          slicePathPatterns: ["templates/no-placeholder.html"],
          unknownBoundaryKey: true,
        },
      }),
      fitness: {
        enabled: true,
        maxSharedRatio: 1.5,
        maxDirectFullRate: 2,
        extraDirs: "not-an-array",
        failureRecoveryPasses: 0,
        unknownFitnessKey: true,
      },
      telemetry: {
        enabled: "yes",
        unknownTelemetryKey: true,
      },
      unknownTopKey: true,
    }),
  });
  try {
    const res = runNode(CHECK_HARNESS, dir, ["--only=sdd"]);
    assert.equal(res.status, 1);
    assert.match(res.stderr, /未知のキー 'unknownTopKey'/);
    assert.match(res.stderr, /'boundary\.sliceDirs'/);
    assert.match(res.stderr, /'boundary\.slicePathPatterns'/);
    assert.match(res.stderr, /'boundary' に未知のキー 'unknownBoundaryKey'/);
    assert.match(res.stderr, /'fitness\.maxSharedRatio'/);
    assert.match(res.stderr, /'fitness\.maxDirectFullRate'/);
    assert.match(res.stderr, /'fitness\.extraDirs'/);
    assert.match(res.stderr, /'fitness\.failureRecoveryPasses'/);
    assert.match(res.stderr, /'fitness' に未知のキー 'unknownFitnessKey'/);
    assert.match(res.stderr, /'telemetry\.enabled'/);
    assert.match(res.stderr, /'telemetry' に未知のキー 'unknownTelemetryKey'/);

    // Boolean shorthand is accepted for fitness & telemetry
    fs.writeFileSync(
      path.join(dir, "harness.config.json"),
      JSON.stringify({ ...baseConfig(), fitness: false, telemetry: false }),
      "utf8"
    );
    const shortRes = runNode(CHECK_HARNESS, dir, ["--only=fitness"]);
    assert.equal(shortRes.status, 0, shortRes.stderr);
    assert.match(shortRes.stdout, /\[SKIP\] fitness:/);
    assert.equal(fs.existsSync(path.join(dir, ".harness/metrics.jsonl")), false);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("sdd: validates SPEC.md, PRODUCT_SPEC.md, configurable test regexes, e2eExemptSlices, and skips when empty", () => {
  const dir = createWorkspace({
    "harness.config.json": JSON.stringify(
      baseConfig({
        sdd: {
          unitTestRegex: "_test\\.rs$",
          e2eTestRegex: "\\.e2e\\.ts$",
          e2eExemptSlices: ["calc-core"],
        },
      })
    ),
    "docs/PRODUCT_SPEC.md": "# Product\n- Cross-cutting invariants\n",
    "src/features/tasks/SPEC.md": "# Feature: tasks\n- ok\n",
    "src/features/tasks/tasks_test.rs": "// unit test\n",
    "src/features/tasks/tasks.e2e.ts": "// e2e test\n",
    "src/features/calc-core/SPEC.md": "# Feature: calc-core\n- pure domain\n",
    "src/features/calc-core/calc_test.rs": "// unit test\n",
  });
  try {
    const okRes = runNode(CHECK_HARNESS, dir, ["--only=sdd"]);
    assert.equal(okRes.status, 0, okRes.stderr);

    fs.rmSync(path.join(dir, "src/features/tasks/tasks.e2e.ts"));
    const failRes = runNode(CHECK_HARNESS, dir, ["--only=sdd"]);
    assert.equal(failRes.status, 1);
    assert.match(failRes.stderr, /src\/features\/tasks に実ブラウザE2Eテストがありません/);

    fs.rmSync(path.join(dir, "docs/PRODUCT_SPEC.md"));
    const missingSpecRes = runNode(CHECK_HARNESS, dir, ["--only=sdd"]);
    assert.equal(missingSpecRes.status, 1);
    assert.match(missingSpecRes.stderr, /docs\/PRODUCT_SPEC\.md が存在しません/);

    fs.writeFileSync(path.join(dir, "docs/PRODUCT_SPEC.md"), "# Product\n- ok\n", "utf8");
    fs.rmSync(path.join(dir, "src/features/tasks"), { recursive: true, force: true });
    fs.rmSync(path.join(dir, "src/features/calc-core"), { recursive: true, force: true });
    const emptySkipRes = runNode(CHECK_HARNESS, dir, ["--only=sdd"]);
    assert.equal(emptySkipRes.status, 0, emptySkipRes.stderr);
    assert.match(emptySkipRes.stdout, /\[SKIP\] sdd:/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("trace stage: pure language-agnostic bidirectional AC-* ID matching (missing & orphan detection)", () => {
  const dir = createWorkspace({
    "harness.config.json": JSON.stringify({
      ...baseConfig({
        sdd: { unitTestRegex: "_test\\.rb$", e2eTestRegex: "_e2e\\.py$" },
      }),
      trace: { enabled: true },
    }),
    "docs/PRODUCT_SPEC.md": "# Product\n- Cross-cutting rule\n",
    "src/features/labels/SPEC.md": [
      "# Feature: Labels",
      "- [ ] AC-01: Create label",
      "- [ ] AC-02: Render label",
    ].join("\n"),
    "src/features/labels/labels_test.rb": 'test "AC-01 creates label" do\n  assert true\nend\n',
    "src/features/labels/labels_e2e.py": "# AC-02\ndef test_render(): assert True\n",
  });
  try {
    const passRes = runNode(CHECK_HARNESS, dir, ["--only=trace"]);
    assert.equal(passRes.status, 0, passRes.stderr);

    // Missing AC-01 and orphan AC-99 must fail
    fs.writeFileSync(
      path.join(dir, "src/features/labels/labels_test.rb"),
      'test "AC-99 orphan" do\n  assert true\nend\n',
      "utf8"
    );
    const failRes = runNode(CHECK_HARNESS, dir, ["--only=trace"]);
    assert.equal(failRes.status, 1);
    assert.match(failRes.stderr, /受け入れ基準 'AC-01' を検証するテストがありません/);
    assert.match(failRes.stderr, /存在しない受け入れ基準 ID 'AC-99'/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("migration-safety: skips when no SQL, blocks destructive DDL & non-default NOT NULL ADD COLUMN, and audits allows", () => {
  const dir = createWorkspace({
    "harness.config.json": JSON.stringify(baseConfig()),
  });
  try {
    const skipRes = runNode(CHECK_HARNESS, dir, ["--only=migration-safety"]);
    assert.equal(skipRes.status, 0, skipRes.stderr);
    assert.match(skipRes.stdout, /\[SKIP\] migration-safety:/);

    const migFile = path.join(dir, "migrations/0002_update.sql");
    fs.mkdirSync(path.dirname(migFile), { recursive: true });
    fs.writeFileSync(
      migFile,
      [
        "-- DROP TABLE old_comments_do_not_trigger;",
        "CREATE TABLE tasks (id TEXT PRIMARY KEY, title TEXT NOT NULL);",
        "INSERT INTO audit_log (note) VALUES ('DROP TABLE users; TRUNCATE tasks;');",
        "ALTER TABLE tasks ADD COLUMN status TEXT NOT NULL DEFAULT 'todo';",
        "-- harness-allow: 参照削除リリース完了後の旧カラム削除フェーズ2",
        "ALTER TABLE tasks DROP COLUMN legacy_flag;",
      ].join("\n"),
      "utf8"
    );
    const okRes = runNode(CHECK_HARNESS, dir, ["--only=migration-safety"]);
    assert.equal(okRes.status, 0, okRes.stderr);
    assert.match(okRes.stdout, /\[INFO\] harness-allow 検出 \(1件\)/);

    fs.writeFileSync(
      migFile,
      [
        "ALTER TABLE tasks\n  ADD COLUMN tenant_id TEXT NOT NULL;",
        "ALTER TABLE tasks DROP COLUMN title;",
        "TRUNCATE TABLE tasks;",
        "DROP TABLE tasks;",
      ].join("\n"),
      "utf8"
    );
    const failRes = runNode(CHECK_HARNESS, dir, ["--only=migration-safety"]);
    assert.equal(failRes.status, 1);
    assert.match(failRes.stderr, /後方互換性のない NOT NULL カラム追加（DEFAULT 未指定）/);
    assert.match(failRes.stderr, /破壊的DDL \(DROP COLUMN\)/);
    assert.match(failRes.stderr, /データ全削除DDL \(TRUNCATE\)/);
    assert.match(failRes.stderr, /破壊的DDL \(DROP TABLE\)/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("custom stage: skips when empty, passes on zero exit, and reports failures from project checks", () => {
  const dir = createWorkspace({
    "harness.config.json": JSON.stringify(baseConfig({ customChecks: [] })),
  });
  try {
    const skipRes = runNode(CHECK_HARNESS, dir, ["--only=custom"]);
    assert.equal(skipRes.status, 0, skipRes.stderr);
    assert.match(skipRes.stdout, /\[SKIP\] custom/);

    fs.writeFileSync(
      path.join(dir, "harness.config.json"),
      JSON.stringify(
        baseConfig({
          customChecks: [{ name: "fail-check", cmd: `${process.execPath} -e "console.error('raw button'); process.exit(1)"` }],
        })
      ),
      "utf8"
    );
    const failRes = runNode(CHECK_HARNESS, dir, ["--only=custom"]);
    assert.equal(failRes.status, 1);
    assert.match(failRes.stderr, /customCheck 'fail-check' が失敗しました/);
    assert.match(failRes.stderr, /raw button/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("sync-ai-rules: detects uninitialized markers/placeholders, CRLF, and 50-line mutable limit", () => {
  const dir = createWorkspace({
    ".ai-rules/00-core-immutable.md": "# Core\n- rule 1\n",
    ".ai-rules/10-project-config.md": "<!-- INIT_REQUIRED -->\n# Config\n- {{STACK}}\n",
    ".ai-rules/20-project-mutable.md": "# Notes\n- note 1\n",
    "docs/PRODUCT_SPEC.md": "# Product\n- overview\n",
    "DESIGN.md": "# Design\n- minimal\n",
    "harness.config.json": JSON.stringify(baseConfig()),
    ".github/workflows/ci.yml": "name: CI\n",
    "README.md": "# My App\n",
    "BOOTSTRAP.md": "# Bootstrap\n",
  });
  try {
    const uninitRes = runNode(SYNC_AI_RULES, dir, ["--check"]);
    assert.equal(uninitRes.status, 1);
    assert.match(uninitRes.stderr, /init marker/);
    assert.match(uninitRes.stderr, /unresolved placeholders/);
    assert.match(uninitRes.stderr, /BOOTSTRAP\.md still exists/);

    fs.writeFileSync(path.join(dir, ".ai-rules/10-project-config.md"), "# Config\n- Stack\n", "utf8");
    fs.rmSync(path.join(dir, "BOOTSTRAP.md"));

    assert.equal(runNode(SYNC_AI_RULES, dir).status, 0);
    assert.equal(runNode(SYNC_AI_RULES, dir, ["--check"]).status, 0);

    const lfAgents = fs.readFileSync(path.join(dir, "AGENTS.md"), "utf8");
    fs.writeFileSync(path.join(dir, "AGENTS.md"), lfAgents.replace(/\n/g, "\r\n"), "utf8");
    const crlfRes = runNode(SYNC_AI_RULES, dir, ["--check"]);
    assert.equal(crlfRes.status, 1);
    assert.match(crlfRes.stderr, /CRLF line endings \(LF required\)/);
    assert.equal(runNode(SYNC_AI_RULES, dir).status, 0);

    const overLines = ["# Notes", ...Array.from({ length: 50 }, (_, i) => `- item ${i + 1}`)].join("\n") + "\n";
    fs.writeFileSync(path.join(dir, ".ai-rules/20-project-mutable.md"), overLines, "utf8");
    const overRes = runNode(SYNC_AI_RULES, dir, ["--check"]);
    assert.equal(overRes.status, 1);
    assert.match(overRes.stderr, /exceeds 50 lines/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("verify-task & verify-full: serial execution, {slice}, skipIfE2eExempt, fullTriggerPaths escalation, and Review Surface", () => {
  const dir = createWorkspace({
    "docs/PRODUCT_SPEC.md": "# Product\n- Why & invariants\n",
    "docs/NOTES.md": "# Notes\n",
    "README.md": "# App\n",
    "manifest.toml": "name = 'app'\n",
    "db/migrate/001_init.rb": "class Init; end\n",
    "harness.config.json": JSON.stringify(
      baseConfig({
        boundary: { publicApiFiles: ["api.go"] },
        sdd: {
          unitTestRegex: "_test\\.go$",
          e2eTestRegex: "\\.e2e\\.ts$",
          e2eExemptSlices: ["calc-core"],
        },
        verify: {
          fullTriggerPaths: ["manifest.toml", "db/migrate"],
          task: [
            { name: "static", cmd: `${process.execPath} -e "console.log('RUN:static')"` },
            {
              name: "unit",
              cmd: `${process.execPath} -e "console.log('RUN:unit:{slice}')"`,
              cmdWhenNoSlice: `${process.execPath} -e "console.log('RUN:unit:default')"`,
            },
            {
              name: "e2e-slice",
              cmd: `${process.execPath} -e "console.log('RUN:e2e:{slice}')"`,
              cmdWhenNoSlice: null,
              skipIfE2eExempt: true,
            },
          ],
          full: [{ name: "full-1", cmd: `${process.execPath} -e "console.log('RUN:full-escalated')"` }],
        },
      })
    ),
    "migrations/0001_init.sql": "CREATE TABLE t (id INT);\n",
    "src/features/tasks/SPEC.md": "# tasks\n- [ ] AC-01: ok\n",
    "src/features/tasks/api.go": "package tasks\n",
    "src/features/tasks/tasks_test.go": "package tasks\n",
    "src/features/calc-core/api.go": "package calccore\n",
    "src/features/author/api.go": "package author\n",
    "src/features/receipt/SPEC.md": "# receipt\n- [ ] AC-01: ok\n",
    "src/features/receipt/receipt_test.go": "package receipt\n",
  });
  try {
    const git = (gitArgs) =>
      spawnSync("git", ["-c", "user.name=Test", "-c", "user.email=test@example.com", ...gitArgs], {
        cwd: dir,
        encoding: "utf8",
      });
    assert.equal(git(["init", "-b", "main"]).status, 0);
    assert.equal(git(["add", "-A"]).status, 0);
    assert.equal(git(["commit", "-m", "init"]).status, 0);

    // 1. Explicit exempt slice skips skipIfE2eExempt step
    const exemptRes = runNode(VERIFY_TASK, dir, ["calc-core"]);
    assert.equal(exemptRes.status, 0, exemptRes.stderr);
    assert.match(exemptRes.stdout, /^RUN:unit:calc-core$/m);
    assert.match(exemptRes.stdout, /\[SKIP\] e2e-slice \(sdd\.e2eExemptSlices\)/);
    assert.doesNotMatch(exemptRes.stdout, /RUN:e2e:calc-core/);

    // 2. 'author' slice does NOT falsely trigger auth escalation
    fs.appendFileSync(path.join(dir, "src/features/author/api.go"), "// tweak\n", "utf8");
    const authorRes = runNode(VERIFY_TASK, dir, ["--changed"]);
    assert.equal(authorRes.status, 0, authorRes.stderr);
    assert.match(authorRes.stdout, /^RUN:unit:author$/m);
    assert.doesNotMatch(authorRes.stdout, /verify:full へ昇格/);
    assert.equal(git(["checkout", "--", "src/features/author/api.go"]).status, 0);

    // 3. Configured fullTriggerPaths (file or dir) and SQL migrations escalate to verify:full + appear in Review Surface
    for (const trigger of ["manifest.toml", "db/migrate/001_init.rb", "migrations/0001_init.sql"]) {
      fs.appendFileSync(path.join(dir, trigger), "\n", "utf8");
      const escRes = runNode(VERIFY_TASK, dir, ["--changed"]);
      assert.equal(escRes.status, 0, `${trigger}: ${escRes.stderr}`);
      assert.match(escRes.stdout, /verify:full へ昇格/, `expected escalation for ${trigger}`);
      assert.match(escRes.stdout, /RUN:full-escalated/);
      assert.equal(git(["checkout", "--", trigger]).status, 0);
    }

    // Pure append to an existing test without SPEC change must NOT trigger Oracle Drift
    fs.appendFileSync(path.join(dir, "src/features/receipt/receipt_test.go"), "// appended regression test\n", "utf8");
    const appendOnlyRes = runNode(VERIFY_TASK, dir, ["--review-surface"]);
    assert.equal(appendOnlyRes.status, 0, appendOnlyRes.stderr);
    assert.match(appendOnlyRes.stdout, /仕様未変更の既存テスト変更 \(0\): なし/);
    assert.equal(git(["checkout", "--", "src/features/receipt/receipt_test.go"]).status, 0);

    // 4. Review Surface classifies specs, public API, fullTriggerPaths, spec-less test rewrite, and counts code/SQL harness-allow
    fs.appendFileSync(path.join(dir, "src/features/tasks/SPEC.md"), "- [ ] AC-02: edit\n", "utf8");
    fs.appendFileSync(path.join(dir, "src/features/tasks/api.go"), "// harness-allow: 移行期間中の公開口互換\n", "utf8");
    fs.appendFileSync(path.join(dir, "src/features/tasks/tasks_test.go"), "// synced\n", "utf8");
    fs.writeFileSync(path.join(dir, "src/features/receipt/receipt_test.go"), "// weakened!\n", "utf8");
    fs.appendFileSync(path.join(dir, "manifest.toml"), "# dep update\n", "utf8");
    fs.appendFileSync(path.join(dir, "docs/NOTES.md"), "- mention harness-allow: in markdown\n", "utf8");

    const summaryFile = path.join(dir, ".step-summary.md");
    const surfaceRes = spawnSync(
      process.execPath,
      [VERIFY_TASK, `--root=${dir}`, "--review-surface", "--github-summary"],
      {
        encoding: "utf8",
        env: { ...process.env, HARNESS_ROOT: dir, GITHUB_STEP_SUMMARY: summaryFile },
      }
    );
    assert.equal(surfaceRes.status, 0, surfaceRes.stderr);
    assert.match(surfaceRes.stdout, /仕様・Why \(1\): src\/features\/tasks\/SPEC\.md/);
    assert.match(surfaceRes.stdout, /公開契約・DB変更 \(1\): src\/features\/tasks\/api\.go/);
    assert.match(surfaceRes.stdout, /認可・設定・ガード \(1\): manifest\.toml/);
    assert.match(surfaceRes.stdout, /仕様未変更の既存テスト変更 \(1\): \[要確認\] src\/features\/receipt\/receipt_test\.go/);
    assert.match(surfaceRes.stdout, /::warning file=src\/features\/receipt\/receipt_test\.go::/);
    const md = fs.readFileSync(summaryFile, "utf8");
    assert.match(md, /New `harness-allow` lines: 1\)/);

    // 4b. Deleting a tracked test file without SPEC change triggers Oracle Drift
    fs.rmSync(path.join(dir, "src/features/receipt/receipt_test.go"));
    const delRes = runNode(VERIFY_TASK, dir, ["--review-surface"]);
    assert.equal(delRes.status, 0, delRes.stderr);
    assert.match(delRes.stdout, /仕様未変更の既存テスト変更 \(1\): \[要確認\] src\/features\/receipt\/receipt_test\.go/);

    // 5. verify-full Fail-Fast + exitCode telemetry + verify-task failure exitCode telemetry
    fs.writeFileSync(
      path.join(dir, "harness.config.json"),
      JSON.stringify(
        baseConfig({
          verify: {
            task: [{ name: "t-fail", cmd: `${process.execPath} -e "process.exit(3)"` }],
            full: [
              { name: "first", cmd: `${process.execPath} -e "console.log('step-1')"` },
              { name: "second", cmd: `${process.execPath} -e "process.exit(2)"` },
              { name: "third", cmd: `${process.execPath} -e "console.log('step-3-should-not-run')"` },
            ],
          },
        })
      ),
      "utf8"
    );
    const fullFailRes = runNode(VERIFY_FULL, dir);
    assert.equal(fullFailRes.status, 1);
    assert.match(fullFailRes.stdout, /step-1/);
    assert.doesNotMatch(fullFailRes.stdout, /step-3-should-not-run/);
    const taskFailRes = runNode(VERIFY_TASK, dir, ["tasks"]);
    assert.equal(taskFailRes.status, 1);
    const failMetrics = fs
      .readFileSync(path.join(dir, ".harness/metrics.jsonl"), "utf8")
      .trim()
      .split("\n")
      .map((l) => JSON.parse(l));
    const fullFailEntry = failMetrics.findLast((e) => e.tool === "verify-full" && e.ok === false);
    const taskFailEntry = failMetrics.findLast((e) => e.tool === "verify-task" && e.ok === false);
    assert.equal(fullFailEntry?.exitCode, 2);
    assert.equal(taskFailEntry?.exitCode, 3);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("pre-commit: blocks Core Rules edits/renames while allowing Project Config & Project Skills with notice", () => {
  const repoRoot = path.resolve(SCRIPT_DIR, "..");
  const dir = createWorkspace({
    ".ai-rules/00-core-immutable.md": "# Core\n- rule\n",
    ".ai-rules/10-project-config.md": "# Config\n- stack\n",
    ".ai-rules/20-project-mutable.md": "# Mutable\n- note\n",
    ".agents/skills/independent-evaluate/SKILL.md": "---\nname: independent-evaluate\ndescription: eval\n---\n",
    "docs/PRODUCT_SPEC.md": "# Product\n- overview\n",
    "DESIGN.md": "# Design\n- minimal\n",
    "harness.config.json": JSON.stringify(baseConfig()),
    ".github/workflows/ci.yml": "name: CI\n",
    "README.md": "# App\n",
  });
  try {
    fs.mkdirSync(path.join(dir, "scripts"), { recursive: true });
    fs.mkdirSync(path.join(dir, ".githooks"), { recursive: true });
    for (const name of ["check-harness.mjs", "sync-ai-rules.mjs"]) {
      fs.copyFileSync(path.join(SCRIPT_DIR, name), path.join(dir, "scripts", name));
    }
    const hookDst = path.join(dir, ".githooks/pre-commit");
    fs.copyFileSync(path.join(repoRoot, ".githooks/pre-commit"), hookDst);
    fs.chmodSync(hookDst, 0o755);
    assert.equal(runNode(path.join(dir, "scripts/sync-ai-rules.mjs"), dir).status, 0);

    const git = (gitArgs, envExtra = {}) => {
      const env = { ...process.env, PATH: `${path.dirname(process.execPath)}:${process.env.PATH ?? ""}`, ...envExtra };
      if (!("HARNESS_ROOT" in envExtra)) delete env.HARNESS_ROOT;
      return spawnSync("git", ["-c", "user.name=Test", "-c", "user.email=test@example.com", ...gitArgs], {
        cwd: dir,
        encoding: "utf8",
        env,
      });
    };

    assert.equal(git(["init", "-b", "main"]).status, 0);
    assert.equal(git(["config", "core.hooksPath", ".githooks"]).status, 0);
    assert.equal(git(["config", "diff.renames", "true"]).status, 0);
    assert.equal(git(["add", "-A"]).status, 0);
    assert.equal(git(["commit", "-m", "initial"]).status, 0);

    fs.writeFileSync(path.join(dir, ".ai-rules/10-project-config.md"), "# Config\n- updated\n", "utf8");
    assert.equal(runNode(path.join(dir, "scripts/sync-ai-rules.mjs"), dir).status, 0);
    assert.equal(git(["add", ".ai-rules/10-project-config.md", "AGENTS.md"]).status, 0);
    const cfgRes = git(["commit", "-m", "chore: update config"]);
    assert.equal(cfgRes.status, 0, cfgRes.stderr);
    assert.match(cfgRes.stderr, /NOTICE: Project Configuration file\(s\) modified/);

    // Adding a Project Skill is allowed without blocking
    fs.mkdirSync(path.join(dir, ".agents/skills/my-custom-skill"), { recursive: true });
    fs.writeFileSync(
      path.join(dir, ".agents/skills/my-custom-skill/SKILL.md"),
      "---\nname: my-custom-skill\ndescription: custom\n---\n",
      "utf8"
    );
    assert.equal(git(["add", ".agents/skills/my-custom-skill/SKILL.md"]).status, 0);
    const skillRes = git(["commit", "-m", "feat: add project skill"]);
    assert.equal(skillRes.status, 0, skillRes.stderr);

    fs.writeFileSync(path.join(dir, ".ai-rules/00-core-immutable.md"), "# Core\n- tampered\n", "utf8");
    assert.equal(runNode(path.join(dir, "scripts/sync-ai-rules.mjs"), dir).status, 0);
    assert.equal(git(["add", ".ai-rules/00-core-immutable.md", "AGENTS.md"]).status, 0);
    const coreRes = git(["commit", "-m", "chore: tamper"]);
    assert.equal(coreRes.status, 1);
    assert.match(coreRes.stderr, /Direct modification of Core Rules \/ harness file\(s\) is blocked/);
    assert.equal(git(["reset", "--hard", "HEAD"]).status, 0);

    assert.equal(
      git(["mv", ".agents/skills/independent-evaluate/SKILL.md", ".agents/skills/MOVED.md"]).status,
      0
    );
    const renameRes = git(["commit", "-m", "chore: rename core skill"]);
    assert.equal(renameRes.status, 1);
    assert.match(renameRes.stderr, /\.agents\/skills\/independent-evaluate\/SKILL\.md/);
    assert.equal(git(["reset", "--hard", "HEAD"]).status, 0);

    fs.writeFileSync(path.join(dir, ".ai-rules/00-core-immutable.md"), "# Core\n- intentional\n", "utf8");
    assert.equal(git(["add", ".ai-rules/00-core-immutable.md"]).status, 0);
    const desyncRes = git(["commit", "-m", "chore: unsynced"], { ALLOW_IMMUTABLE_EDIT: "1" });
    assert.equal(desyncRes.status, 1);
    assert.match(desyncRes.stderr, /AGENTS\.md is out of sync/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("template integrity: harness.config.json, pre-commit syntax, and Core Rules protection lists stay in sync", () => {
  const repoRoot = path.resolve(SCRIPT_DIR, "..");

  const rawConfig = fs.readFileSync(path.join(repoRoot, "harness.config.json"), "utf8");
  const parsedConfig = JSON.parse(rawConfig);
  assert.ok(Array.isArray(parsedConfig.verify?.task) && parsedConfig.verify.task.length > 0);
  assert.ok(Array.isArray(parsedConfig.verify?.full) && parsedConfig.verify.full.length > 0);
  const e2eSliceStep = parsedConfig.verify.task.find((s) => s && typeof s === "object" && s.name === "e2e-slice");
  assert.equal(e2eSliceStep?.skipIfE2eExempt, true);
  const bootstrapExists = fs.existsSync(path.join(repoRoot, "BOOTSTRAP.md"));
  assert.equal(Boolean(parsedConfig._initRequired), bootstrapExists);

  const hookPath = path.join(repoRoot, ".githooks/pre-commit");
  const shCheck = spawnSync("sh", ["-n", hookPath], { encoding: "utf8" });
  assert.equal(shCheck.status, 0, shCheck.stderr);

  const extractPipeCase = (filePath, firstEntryPattern) => {
    const text = fs.readFileSync(filePath, "utf8");
    const re = new RegExp(`^\\s*(${firstEntryPattern}(?:\\|[^\\s)]+)+)\\)\\s*$`, "m");
    const m = text.match(re);
    assert.ok(m, `Could not find case list starting with ${firstEntryPattern} in ${filePath}`);
    return m[1].split("|").sort();
  };
  const extractBackticksOnLine = (filePath, markerRe, exclude = []) => {
    const line = fs
      .readFileSync(filePath, "utf8")
      .split(/\r?\n/)
      .find((l) => markerRe.test(l));
    assert.ok(line, `Could not find line matching ${markerRe} in ${filePath}`);
    const excludeSet = new Set(exclude);
    return [...line.matchAll(/`([^`]+)`/g)].map((m) => m[1]).filter((p) => !excludeSet.has(p)).sort();
  };

  const ciPath = path.join(repoRoot, ".github/workflows/ci.yml");
  const preCommitList = extractPipeCase(hookPath, "\\.ai-rules/00-core-immutable\\.md");
  const ciList = extractPipeCase(ciPath, "\\.ai-rules/00-core-immutable\\.md");
  const preCommitConfigList = extractPipeCase(hookPath, "\\.ai-rules/10-project-config\\.md");
  const ciConfigList = extractPipeCase(ciPath, "\\.ai-rules/10-project-config\\.md");
  const coreDocList = extractBackticksOnLine(
    path.join(repoRoot, ".ai-rules/00-core-immutable.md"),
    /対象:.*\.ai-rules\/00-core-immutable\.md/,
    ["AGENTS.md"]
  );

  assert.deepEqual(ciList, preCommitList, "ci.yml Core Rules list must match .githooks/pre-commit");
  assert.deepEqual(ciConfigList, preCommitConfigList, "ci.yml Project Config list must match .githooks/pre-commit");
  assert.deepEqual(coreDocList, preCommitList, "00-core-immutable.md Core Rules list must match .githooks/pre-commit");

  if (bootstrapExists) {
    assert.equal(
      fs.existsSync(path.join(repoRoot, "docs/AI_DEV_PLAYBOOK.md")),
      false,
      "docs/AI_DEV_PLAYBOOK.md must be removed"
    );
    for (const skillName of ["architecture-evolution", "harness-evolution", "independent-evaluate"]) {
      const skillPath = path.join(repoRoot, ".agents/skills", skillName, "SKILL.md");
      assert.ok(fs.existsSync(skillPath), `Core Skill ${skillName} must exist`);
      const skillText = fs.readFileSync(skillPath, "utf8");
      assert.match(skillText, /^---\r?\n[\s\S]*?\bname:\s*\S+[\s\S]*?\bdescription:\s*\S+[\s\S]*?\r?\n---/);
    }

    const bootstrapList = extractBackticksOnLine(
      path.join(repoRoot, "BOOTSTRAP.md"),
      /編集禁止（Core Rules）:/
    );
    assert.deepEqual(bootstrapList, preCommitList, "BOOTSTRAP.md Core Rules list must match .githooks/pre-commit");

    assert.ok(fs.existsSync(path.join(repoRoot, "LICENSE")), "LICENSE must exist in template repository");
    assert.ok(fs.existsSync(path.join(repoRoot, "DESIGN.md")), "DESIGN.md template must exist in template repository");
    const codeownersPath = path.join(repoRoot, ".github/CODEOWNERS");
    assert.ok(fs.existsSync(codeownersPath), ".github/CODEOWNERS template must exist in template repository");
    const codeownersText = fs.readFileSync(codeownersPath, "utf8");
    for (const protectedPath of [...preCommitList, ".github/workflows/ci.yml", ".github/CODEOWNERS"]) {
      const escaped = protectedPath.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      assert.match(
        codeownersText,
        new RegExp(`^#?\\s*/${escaped}\\s+\\S+`, "m"),
        `.github/CODEOWNERS must include entry for /${protectedPath}`
      );
    }
  }
});

test("sdd, trace, and verify-task: support separated unitTestDir/e2eTestDir and ignore dot-prefixed dirs", () => {
  const dir = createWorkspace({
    "harness.config.json": JSON.stringify({
      ...baseConfig({
        boundary: { sliceDir: "lib/features", publicApiFiles: ["feature.dart"] },
        sdd: {
          unitTestDir: "test/features",
          e2eTestDir: "e2e/features",
          unitTestRegex: "_test\\.dart$",
          e2eTestRegex: "\\.e2e\\.ts$",
        },
        verify: {
          fullTriggerPaths: [],
          task: [
            {
              name: "unit",
              cmd: `${process.execPath} -e "console.log('RUN:unit:{slice}')"`,
              cmdWhenNoSlice: `${process.execPath} -e "console.log('RUN:unit:all')"`,
            },
          ],
          full: [{ name: "full", cmd: `${process.execPath} -e "console.log('RUN:full')"` }],
        },
      }),
      trace: { enabled: true },
    }),
    "docs/PRODUCT_SPEC.md": "# Product\n- rules\n",
    "lib/features/player/SPEC.md": "# Player\n- [ ] AC-01: move\n- [ ] AC-02: render\n",
    "lib/features/player/feature.dart": "void move() {}\n",
    // Dot-prefixed cache dir containing a fake test must be ignored automatically
    "lib/features/player/.dart_tool/fake_test.dart": "// AC-99 should be ignored\n",
    "test/features/player/player_test.dart": "// AC-01\nvoid main() {}\n",
    "e2e/features/player/player.e2e.ts": 'test("AC-02", async () => {});\n',
  });
  try {
    // 1. sdd and trace find separated tests and ignore .dart_tool
    const harnessRes = runNode(CHECK_HARNESS, dir, ["--only=sdd,trace"]);
    assert.equal(harnessRes.status, 0, harnessRes.stderr);

    // 2. verify-task --changed detects slice from test/features/player edit and treats synced SPEC edit properly
    const git = (gitArgs) =>
      spawnSync("git", ["-c", "user.name=Test", "-c", "user.email=test@example.com", ...gitArgs], {
        cwd: dir,
        encoding: "utf8",
      });
    assert.equal(git(["init", "-b", "main"]).status, 0);
    assert.equal(git(["add", "-A"]).status, 0);
    assert.equal(git(["commit", "-m", "init"]).status, 0);

    // Spec-less rewrite of separated test triggers Oracle Drift warning + runs unit:player
    fs.writeFileSync(path.join(dir, "test/features/player/player_test.dart"), "// AC-01 modified\nvoid main() {}\n", "utf8");
    const driftRes = runNode(VERIFY_TASK, dir, ["--changed"]);
    assert.equal(driftRes.status, 0, driftRes.stderr);
    assert.match(driftRes.stdout, /^RUN:unit:player$/m);
    assert.match(driftRes.stdout, /仕様未変更の既存テスト変更 \(1\): \[要確認\] test\/features\/player\/player_test\.dart/);

    // Editing SPEC.md together clears the Oracle Drift warning
    fs.appendFileSync(path.join(dir, "lib/features/player/SPEC.md"), "- [ ] AC-03: jump\n", "utf8");
    const syncedRes = runNode(VERIFY_TASK, dir, ["--review-surface"]);
    assert.equal(syncedRes.status, 0, syncedRes.stderr);
    assert.match(syncedRes.stdout, /仕様未変更の既存テスト変更 \(0\): なし/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("fitness stage: skips when empty, warns on structural/telemetry/co-change thresholds, and fails when failOnWarn=true", () => {
  const dir = createWorkspace({
    "harness.config.json": JSON.stringify(baseConfig()),
  });
  try {
    const skipRes = runNode(CHECK_HARNESS, dir, ["--only=fitness"], );
    assert.equal(skipRes.status, 0, skipRes.stderr);
    assert.match(skipRes.stdout, /\[SKIP\] fitness:/);

    // Build 3 slices + shared files (deduplicated across sharedDir, sharedUiDir, sharedDomainDir)
    const files = {
      "src/features/alpha/SPEC.md": "# alpha\n",
      "src/features/alpha/a1.ts": Array.from({ length: 12 }, (_, i) => `export const a${i} = ${i};`).join("\n"),
      "src/features/alpha/a2.ts": "export const a = 2;\n",
      "src/features/beta/SPEC.md": "# beta\n",
      "src/features/beta/b1.ts": "export const b = 1;\n",
      "src/features/beta/b2.ts": "export const b = 2;\n",
      "src/features/gamma/SPEC.md": "# gamma\n",
      "src/features/gamma/c1.ts": "export const c = 1;\n",
      "src/features/gamma/c2.ts": "export const c = 2;\n",
      "src/shared/ui/btn.ts": "export const btn = 1;\n",
      "src/shared/ui/card.ts": "export const card = 1;\n",
      "src/shared/domain/money.ts": "export const money = 1;\n",
      "src/shared/domain/time.ts": "export const time = 1;\n",
      "src/shared/util.ts": "export const util = 1;\n",
      ".ai-rules/20-project-mutable.md": "# Notes <!-- comment -->\n- n1\n- n2\n- n3\n- n4\n- n5\n",
      ".agents/skills/s1/SKILL.md": "---\nname: s1\ndescription: s1\n---\n",
      ".agents/skills/s2/SKILL.md": "---\nname: s2\ndescription: s2\n---\n",
      ".agents/skills/s3/SKILL.md": "---\nname: s3\ndescription: s3\n---\n",
      ".agents/skills/empty-dir/README.md": "not a skill\n",
    };
    for (const [rel, content] of Object.entries(files)) {
      const abs = path.join(dir, rel);
      fs.mkdirSync(path.dirname(abs), { recursive: true });
      fs.writeFileSync(abs, content, "utf8");
    }

    // Seed telemetry triggering task latency, full latency, escalation rate, and repeated failure
    const metricEntries = [
      ...Array.from({ length: 5 }, () => ({
        tool: "verify-task",
        mode: "changed",
        escalated: false,
        totalSec: 75,
        ok: true,
      })),
      ...Array.from({ length: 5 }, () => ({
        tool: "verify-task",
        mode: "changed",
        escalated: true,
        fullReasons: ["src/shared/ui/btn.ts"],
        totalSec: 20,
        ok: true,
      })),
      ...Array.from({ length: 5 }, () => ({
        tool: "verify-full",
        totalSec: 210,
        ok: true,
      })),
      { tool: "check-harness", ok: false, failedStages: ["sdd"] },
      { tool: "check-harness", ok: false, failedStages: ["sdd"] },
      { tool: "check-harness", ok: false, failedStages: ["sdd"] },
    ];
    fs.mkdirSync(path.join(dir, ".harness"), { recursive: true });
    fs.writeFileSync(
      path.join(dir, ".harness/metrics.jsonl"),
      metricEntries.map((e) => JSON.stringify(e)).join("\n") + "\n",
      "utf8"
    );

    // Seed git history with 3 co-change commits touching 3 slices
    const git = (gitArgs) =>
      spawnSync("git", ["-c", "user.name=Test", "-c", "user.email=test@example.com", ...gitArgs], {
        cwd: dir,
        encoding: "utf8",
      });
    assert.equal(git(["init", "-b", "main"]).status, 0);
    for (let i = 1; i <= 3; i++) {
      fs.appendFileSync(path.join(dir, "src/features/alpha/a2.ts"), `// c${i}\n`, "utf8");
      fs.appendFileSync(path.join(dir, "src/features/beta/b2.ts"), `// c${i}\n`, "utf8");
      fs.appendFileSync(path.join(dir, "src/features/gamma/c2.ts"), `// c${i}\n`, "utf8");
      assert.equal(git(["add", "-A"]).status, 0);
      assert.equal(git(["commit", "-m", `cochange ${i}`]).status, 0);
    }

    const fitnessCfg = {
      enabled: true,
      maxSlices: 2,
      maxFilesPerSlice: 1,
      maxFileLines: 10,
      maxSharedRatio: 0.4,
      maxVerifyTaskSec: 60,
      maxVerifyFullSec: 180,
      maxFullEscalationRate: 0.5,
      minTelemetryRuns: 5,
      repeatedFailureThreshold: 3,
      maxCoChangeSlices: 3,
      maxMutableLines: 5,
      maxSkills: 2,
    };
    fs.writeFileSync(
      path.join(dir, "harness.config.json"),
      JSON.stringify({ ...baseConfig(), fitness: fitnessCfg, telemetry: { enabled: false } }),
      "utf8"
    );

    const warnRes = runNode(CHECK_HARNESS, dir, ["--only=fitness"]);
    assert.equal(warnRes.status, 0, warnRes.stderr);
    assert.match(warnRes.stdout, /\[WARN\] stage: fitness/);
    assert.match(warnRes.stdout, /スライス数が閾値を超えています/);
    assert.match(warnRes.stdout, /ファイル数が閾値を超えています/);
    assert.match(warnRes.stdout, /単一ファイル行数が閾値/);
    assert.match(warnRes.stdout, /共有領域のファイル比率が高くなっています \(45\.5%/);
    assert.match(warnRes.stdout, /verify:task が遅延しています/);
    assert.match(warnRes.stdout, /verify:full が遅延しています/);
    assert.match(warnRes.stdout, /verify:full 昇格率が閾値を超えています/);
    assert.match(warnRes.stdout, /同一の失敗が繰り返されています: check-harness:sdd\(3回\)/);
    assert.match(warnRes.stdout, /ホットスポット/);
    assert.match(warnRes.stdout, /\.ai-rules\/20-project-mutable\.md が警告閾値を超えています \(6行 > 5行 \/ 上限50行\)/);
    assert.match(warnRes.stdout, /\.agents\/skills\/ のスキル総数が閾値を超えています \(3個 > 2個\)/);

    // failOnWarn: true turns warnings into exit code 1
    fs.writeFileSync(
      path.join(dir, "harness.config.json"),
      JSON.stringify({
        ...baseConfig(),
        fitness: { ...fitnessCfg, failOnWarn: true },
        telemetry: { enabled: false },
      }),
      "utf8"
    );
    const failRes = runNode(CHECK_HARNESS, dir, ["--only=fitness"]);
    assert.equal(failRes.status, 1);
    assert.match(failRes.stderr, /\[FAIL\] stage: fitness/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("telemetry & review-surface: records metrics JSONL with trimming, skips dry-run/disabled, classifies skills without escalating", () => {
  const dir = createWorkspace({
    "docs/PRODUCT_SPEC.md": "# Product\n- rules\n",
    "src/features/tasks/SPEC.md": "# tasks\n",
    "src/features/tasks/tasks.ts": "export const ok = true;\n",
    "src/features/tasks/tasks.test.ts": "// unit\n",
    "src/features/tasks/tasks.e2e.ts": "// e2e\n",
    ".agents/skills/custom-flow/SKILL.md": "---\nname: custom-flow\ndescription: flow\n---\n",
    "harness.config.json": JSON.stringify({
      ...baseConfig({
        verify: {
          fullTriggerPaths: [],
          task: [{ name: "unit", cmd: `${process.execPath} -e "process.exit(0)"` }],
          full: [{ name: "full-step", cmd: `${process.execPath} -e "process.exit(0)"` }],
        },
      }),
      telemetry: { enabled: true, maxEntries: 3 },
    }),
  });
  try {
    const metricsPath = path.join(dir, ".harness/metrics.jsonl");
    const git = (gitArgs) =>
      spawnSync("git", ["-c", "user.name=Test", "-c", "user.email=test@example.com", ...gitArgs], {
        cwd: dir,
        encoding: "utf8",
      });
    assert.equal(git(["init", "-b", "main"]).status, 0);
    assert.equal(git(["add", "-A"]).status, 0);
    assert.equal(git(["commit", "-m", "init"]).status, 0);

    // 1. --dry-run and --review-surface do NOT create metrics.jsonl
    assert.equal(runNode(VERIFY_TASK, dir, ["--dry-run"]).status, 0);
    assert.equal(runNode(VERIFY_TASK, dir, ["--review-surface"]).status, 0);
    assert.equal(fs.existsSync(metricsPath), false);

    // 2. Editing a Project Skill shows up in Review Surface under 認可・設定・ガード without escalating verify:full
    fs.appendFileSync(path.join(dir, ".agents/skills/custom-flow/SKILL.md"), "\n# updated\n", "utf8");
    const skillRes = runNode(VERIFY_TASK, dir, ["--changed"]);
    assert.equal(skillRes.status, 0, skillRes.stderr);
    assert.match(skillRes.stdout, /認可・設定・ガード \(1\): \.agents\/skills\/custom-flow\/SKILL\.md/);
    assert.doesNotMatch(skillRes.stdout, /verify:full へ昇格/);

    // 3. Running verify-full, check-harness, and escalated verify-task records & trims to maxEntries=3
    assert.equal(runNode(VERIFY_FULL, dir).status, 0);
    assert.equal(runNode(CHECK_HARNESS, dir, ["--only=sdd"]).status, 0);
    fs.appendFileSync(path.join(dir, "docs/PRODUCT_SPEC.md"), "- rule 2\n", "utf8");
    assert.equal(runNode(VERIFY_TASK, dir, ["--changed"]).status, 0);

    const lines = fs.readFileSync(metricsPath, "utf8").trim().split("\n").map((l) => JSON.parse(l));
    assert.equal(lines.length, 3, `expected trimmed length 3, got ${lines.length}`);
    assert.equal(lines[0].tool, "check-harness");
    assert.equal(lines[1].tool, "verify-full");
    assert.equal(lines[2].tool, "verify-task");
    assert.equal(lines[2].escalated, true);
    assert.deepEqual(lines[2].fullReasons, ["docs/PRODUCT_SPEC.md"]);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("HARNESS_ROOT isolation & double-telemetry suppression in verify-task and verify-full", () => {
  const dir = createWorkspace({
    "docs/PRODUCT_SPEC.md": "# Product\n- rules\n",
    "src/features/tasks/SPEC.md": "# tasks\n",
    "src/features/tasks/tasks.ts": "export const ok = true;\n",
    "src/features/tasks/tasks.test.ts": "// unit\n",
    "src/features/tasks/tasks.e2e.ts": "// e2e\n",
    "harness.config.json": JSON.stringify(
      baseConfig({
        verify: {
          fullTriggerPaths: [],
          task: [
            {
              name: "env-check",
              cmd: `${process.execPath} -e "if (process.env.HARNESS_ROOT) { console.error('LEAK:' + process.env.HARNESS_ROOT); process.exit(1); }"`,
            },
            { name: "harness", cmd: `${process.execPath} "${CHECK_HARNESS}" --only=sdd` },
          ],
          full: [
            {
              name: "env-check",
              cmd: `${process.execPath} -e "if (process.env.HARNESS_ROOT) { console.error('LEAK:' + process.env.HARNESS_ROOT); process.exit(1); }"`,
            },
            { name: "harness", cmd: `${process.execPath} "${CHECK_HARNESS}" --only=sdd` },
          ],
        },
      })
    ),
  });
  try {
    const taskRes = runNode(VERIFY_TASK, dir, ["tasks"]);
    assert.equal(taskRes.status, 0, taskRes.stderr);

    const fullRes = runNode(VERIFY_FULL, dir);
    assert.equal(fullRes.status, 0, fullRes.stderr);

    const metricsPath = path.join(dir, ".harness/metrics.jsonl");
    const lines = fs.readFileSync(metricsPath, "utf8").trim().split("\n").map((l) => JSON.parse(l));
    assert.deepEqual(
      lines.map((e) => e.tool),
      ["verify-task", "verify-full"],
      "nested check-harness calls inside verify-* must not double-log telemetry"
    );
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("allow stage: scans source files across languages, ignores normal comments/md/sql, fails short reasons, updates allowCount", () => {
  const dir = createWorkspace({
    "harness.config.json": JSON.stringify({
      ...baseConfig(),
      fitness: { enabled: true, extraDirs: ["src/server"] },
    }),
    "docs/PRODUCT_SPEC.md": "# Product\n",
    "src/features/tasks/SPEC.md": "# harness-allow: markdown must be ignored\n",
    "src/features/tasks/tasks.ts": [
      "// Note: avoid harness-allow in docs",
      'const url = "https://harness-allow:foo";',
      "export const stub = 1; // harness-allow: 外部決済APIの境界スタブ",
    ].join("\n"),
    "src/shared/helper.py": "# harness-allow: legacy api fallback\n",
    "src/app/theme.css": "/* harness-allow: token override */\n",
    "src/server/db.sql": "-- harness-allow: sql handled by migration-safety\n",
  });
  try {
    const passRes = runNode(CHECK_HARNESS, dir, ["--only=allow"]);
    assert.equal(passRes.status, 0, passRes.stderr);
    assert.match(passRes.stdout, /\[INFO\] harness-allow 検出 \(3件\)/);
    assert.match(passRes.stdout, /src\/features\/tasks\/tasks\.ts:3 - 外部決済APIの境界スタブ/);
    assert.match(passRes.stdout, /src\/shared\/helper\.py:1 - legacy api fallback/);
    assert.match(passRes.stdout, /src\/app\/theme\.css:1 - token override/);

    const metrics = fs
      .readFileSync(path.join(dir, ".harness/metrics.jsonl"), "utf8")
      .trim()
      .split("\n")
      .map((l) => JSON.parse(l));
    assert.equal(metrics[metrics.length - 1].allowCount, 3);

    // Short / empty reason must fail-closed
    fs.writeFileSync(path.join(dir, "src/server/short.ts"), "export const x = 1; // harness-allow: ok\n", "utf8");
    const failRes = runNode(CHECK_HARNESS, dir, ["--only=allow"]);
    assert.equal(failRes.status, 1);
    assert.match(failRes.stderr, /src\/server\/short\.ts:1: harness-allow の理由が不足しています/);

    fs.writeFileSync(path.join(dir, "src/server/short.ts"), "export const x = 1; // harness-allow\n", "utf8");
    const emptyRes = runNode(CHECK_HARNESS, dir, ["--only=allow"]);
    assert.equal(emptyRes.status, 1);
    assert.match(emptyRes.stderr, /src\/server\/short\.ts:1: harness-allow の理由が不足しています/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("fitness recovery decay, appDir/extraDirs line checks (without skewing sharedRatio), and multi boundary.sliceDirs", () => {
  const dir = createWorkspace({
    "harness.config.json": JSON.stringify({
      ...baseConfig({
        boundary: {
          sliceDir: null,
          sliceDirs: ["apps/web/features", "apps/admin/features"],
          publicApiFiles: ["index.ts"],
          sharedDir: "src/shared",
          sharedUiDir: "src/shared/ui",
          sharedDomainDir: "src/shared/domain",
          appDir: "src/app",
        },
        sdd: {
          unitTestRegex: "\\.test\\.ts$",
          e2eTestRegex: "\\.e2e\\.ts$",
          e2eExemptSlices: ["apps/admin/features/audit"],
        },
      }),
      trace: { enabled: true },
      fitness: {
        enabled: true,
        maxFileLines: 10,
        maxSharedRatio: 0.45,
        extraDirs: ["src/server"],
        repeatedFailureThreshold: 3,
        failureRecoveryPasses: 2,
        maxCoChangeSlices: 2,
      },
      telemetry: { enabled: false },
    }),
    "docs/PRODUCT_SPEC.md": "# Product\n- rules\n",
    "apps/web/features/tasks/SPEC.md": "# Tasks\n- [ ] AC-01: ok\n",
    "apps/web/features/tasks/index.ts": "export const tasks = true;\n",
    "apps/web/features/tasks/tasks.test.ts": "// AC-01\n",
    "apps/web/features/tasks/tasks.e2e.ts": "// e2e\n",
    "apps/admin/features/audit/SPEC.md": "# Audit\n- [ ] AC-01: ok\n",
    "apps/admin/features/audit/index.ts": "export const audit = true;\n",
    "apps/admin/features/audit/audit.test.ts": "// AC-01\n",
    "apps/admin/features/users/SPEC.md": "# Users\n- [ ] AC-01: ok\n",
    "apps/admin/features/users/users.test.ts": "// AC-01\n",
    "apps/admin/features/users/users.e2e.ts": "// e2e\n",
    "src/shared/a.ts": "export const a = 1;\n",
    "src/shared/b.ts": "export const b = 2;\n",
    "src/app/router.ts": Array.from({ length: 12 }, (_, i) => `export const r${i} = ${i};`).join("\n"),
    "src/server/entry.ts": Array.from({ length: 12 }, (_, i) => `export const s${i} = ${i};`).join("\n"),
  });
  try {
    // 1. sdd and trace support multi sliceDirs + relDir e2eExemptSlices
    const sddTraceRes = runNode(CHECK_HARNESS, dir, ["--only=sdd,trace"]);
    assert.equal(sddTraceRes.status, 0, sddTraceRes.stderr);

    // 2. Git co-change across multiple sliceDirs triggers hotspot warning
    const git = (gitArgs) =>
      spawnSync("git", ["-c", "user.name=Test", "-c", "user.email=test@example.com", ...gitArgs], {
        cwd: dir,
        encoding: "utf8",
      });
    assert.equal(git(["init", "-b", "main"]).status, 0);
    for (let i = 1; i <= 3; i++) {
      fs.appendFileSync(path.join(dir, "apps/web/features/tasks/index.ts"), `// c${i}\n`, "utf8");
      fs.appendFileSync(path.join(dir, "apps/admin/features/audit/index.ts"), `// c${i}\n`, "utf8");
      assert.equal(git(["add", "-A"]).status, 0);
      assert.equal(git(["commit", "-m", `multi ${i}`]).status, 0);
    }

    // 3. Recovery decay 3-state:
    // (a) 3 failures + 0 passes -> [WARN] (and exit 1 when failOnWarn=true)
    const metricsFile = path.join(dir, ".harness/metrics.jsonl");
    fs.mkdirSync(path.dirname(metricsFile), { recursive: true });
    const failingMetrics = [
      { tool: "verify-full", escalatedFromTask: true, ok: false, failedStep: "e2e" },
      { tool: "verify-full", escalatedFromTask: true, ok: false, failedStep: "e2e" },
      { tool: "verify-full", escalatedFromTask: true, ok: false, failedStep: "e2e" },
      { tool: "check-harness", ok: false, stages: ["sdd"], failedStages: ["sdd"] },
      { tool: "check-harness", ok: false, stages: ["sdd"], failedStages: ["sdd"] },
      { tool: "check-harness", ok: false, stages: ["sdd"], failedStages: ["sdd"] },
    ];
    fs.writeFileSync(metricsFile, failingMetrics.map((m) => JSON.stringify(m)).join("\n") + "\n", "utf8");

    const warn0 = runNode(CHECK_HARNESS, dir, ["--only=fitness"]);
    assert.equal(warn0.status, 0, warn0.stderr);
    assert.match(warn0.stdout, /src\/app\/router\.ts \(12行\)/);
    assert.match(warn0.stdout, /src\/server\/entry\.ts \(12行\)/);
    // sharedRatio = 2 / (2 + 8) = 20% (appDir & extraDirs excluded) -> NO shared ratio warning
    assert.doesNotMatch(warn0.stdout, /共有領域のファイル比率が高くなっています/);
    assert.match(warn0.stdout, /verify-full:e2e\(3回\)/);
    assert.match(warn0.stdout, /check-harness:sdd\(3回\)/);
    assert.match(warn0.stdout, /ホットスポット/);

    // (b) 3 failures + 1 pass -> [INFO] recovering (1/2) only, NO repeated-failure [WARN], even when failOnWarn=true
    const recoveringMetrics = [
      ...failingMetrics,
      { tool: "verify-full", escalatedFromTask: true, ok: true, steps: [{ name: "e2e", ok: true }] },
      { tool: "check-harness", ok: true, stages: ["sdd"], failedStages: [] },
    ];
    fs.writeFileSync(metricsFile, recoveringMetrics.map((m) => JSON.stringify(m)).join("\n") + "\n", "utf8");

    const cfgWithFailOnWarn = JSON.parse(fs.readFileSync(path.join(dir, "harness.config.json"), "utf8"));
    cfgWithFailOnWarn.fitness = { ...cfgWithFailOnWarn.fitness, failOnWarn: true, maxFileLines: 100, maxCoChangeSlices: 99 };
    fs.writeFileSync(path.join(dir, "harness.config.json"), JSON.stringify(cfgWithFailOnWarn), "utf8");

    const infoRes = runNode(CHECK_HARNESS, dir, ["--only=fitness"]);
    assert.equal(infoRes.status, 0, `recovering [INFO] must not fail even with failOnWarn=true: ${infoRes.stderr}`);
    assert.match(infoRes.stdout, /\[INFO\] fitness: 回復確認中.*verify-full:e2e\(1\/2\)/);
    assert.match(infoRes.stdout, /check-harness:sdd\(1\/2\)/);
    assert.doesNotMatch(infoRes.stdout, /同一の失敗が繰り返されています/);

    // (c) Adding a 2nd consecutive pass clears both [WARN] and [INFO]
    const recoveredMetrics = [
      ...recoveringMetrics,
      { tool: "verify-full", escalatedFromTask: true, ok: true, steps: [{ name: "e2e", ok: true }] },
      { tool: "check-harness", ok: true, stages: ["sdd"], failedStages: [] },
    ];
    fs.writeFileSync(metricsFile, recoveredMetrics.map((m) => JSON.stringify(m)).join("\n") + "\n", "utf8");
    const clearedRes = runNode(CHECK_HARNESS, dir, ["--only=fitness"]);
    assert.equal(clearedRes.status, 0, clearedRes.stderr);
    assert.doesNotMatch(clearedRes.stdout, /同一の失敗が繰り返されています/);
    assert.doesNotMatch(clearedRes.stdout, /回復確認中/);

    // 5. verify-task --changed & Review Surface recognize multi sliceDirs
    assert.equal(git(["checkout", "--", "harness.config.json"]).status, 0);
    fs.appendFileSync(path.join(dir, "apps/admin/features/audit/index.ts"), "// api\n", "utf8");
    fs.writeFileSync(path.join(dir, "apps/web/features/tasks/tasks.test.ts"), "// AC-01 rewritten\n", "utf8");
    const vtRes = runNode(VERIFY_TASK, dir, ["--changed"]);
    assert.equal(vtRes.status, 0, vtRes.stderr);
    assert.match(vtRes.stdout, /公開契約・DB変更 \(1\): apps\/admin\/features\/audit\/index\.ts/);
    assert.match(vtRes.stdout, /仕様未変更の既存テスト変更 \(1\): \[要確認\] apps\/web\/features\/tasks\/tasks\.test\.ts/);
    assert.match(vtRes.stdout, /unit:audit/);
    assert.match(vtRes.stdout, /unit:tasks/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("boundary.slicePathPatterns: maps non-colocated templates/JS to slices across verify-task, allow, and fitness", () => {
  const dir = createWorkspace({
    "harness.config.json": JSON.stringify({
      ...baseConfig({
        boundary: {
          sliceDir: "src/features",
          slicePathPatterns: ["templates/features/{slice}.*", "static/js/{slice}.*"],
          publicApiFiles: ["mod.rs"],
          sharedDir: "src/shared",
          sharedUiDir: "templates/ui",
          sharedDomainDir: "crates/domain",
          appDir: "src/app",
        },
        sdd: {
          unitTestRegex: "_test\\.rs$",
          e2eTestRegex: "\\.e2e\\.ts$",
        },
        verify: {
          fullTriggerPaths: [],
          task: [
            {
              name: "unit",
              cmd: `${process.execPath} -e "console.log('RUN:unit:{slice}')"`,
              cmdWhenNoSlice: `${process.execPath} -e "console.log('RUN:unit:all')"`,
            },
          ],
          full: [{ name: "full", cmd: `${process.execPath} -e "console.log('RUN:full')"` }],
        },
      }),
      fitness: { enabled: true, maxFileLines: 10, maxCoChangeSlices: 2 },
      telemetry: { enabled: false },
    }),
    "docs/PRODUCT_SPEC.md": "# Product\n- rules\n",
    "src/features/bench/SPEC.md": "# Bench\n",
    "src/features/bench/mod.rs": "pub fn run() {}\n",
    "src/features/history/SPEC.md": "# History\n",
    "src/features/history/mod.rs": "pub fn list() {}\n",
    "templates/features/bench.html": Array.from({ length: 12 }, (_, i) => `<div>${i}</div>`).join("\n"),
    "templates/features/history.html": "<div>history</div>\n",
    "static/js/bench.js": "export const x = 1; // harness-allow: legacy canvas helper\n",
  });
  try {
    const git = (gitArgs) =>
      spawnSync("git", ["-c", "user.name=Test", "-c", "user.email=test@example.com", ...gitArgs], {
        cwd: dir,
        encoding: "utf8",
      });
    assert.equal(git(["init", "-b", "main"]).status, 0);
    for (let i = 1; i <= 3; i++) {
      fs.appendFileSync(path.join(dir, "templates/features/bench.html"), `\n<!-- c${i} -->`, "utf8");
      fs.appendFileSync(path.join(dir, "templates/features/history.html"), `\n<!-- c${i} -->`, "utf8");
      assert.equal(git(["add", "-A"]).status, 0);
      assert.equal(git(["commit", "-m", `tpl ${i}`]).status, 0);
    }

    // 1. Editing non-colocated template & JS maps to 'bench' without escalating to verify:full
    fs.appendFileSync(path.join(dir, "templates/features/bench.html"), "\n<!-- edit -->", "utf8");
    fs.appendFileSync(path.join(dir, "static/js/bench.js"), "// edit\n", "utf8");
    const vtRes = runNode(VERIFY_TASK, dir, ["--changed"]);
    assert.equal(vtRes.status, 0, vtRes.stderr);
    assert.match(vtRes.stdout, /^RUN:unit:bench$/m);
    assert.doesNotMatch(vtRes.stdout, /verify:full へ昇格/);

    // 2. allow stage scans slicePathPatterns files
    const allowRes = runNode(CHECK_HARNESS, dir, ["--only=allow"]);
    assert.equal(allowRes.status, 0, allowRes.stderr);
    assert.match(allowRes.stdout, /\[INFO\] harness-allow 検出 \(1件\)/);
    assert.match(allowRes.stdout, /static\/js\/bench\.js:1 - legacy canvas helper/);

    // 3. fitness detects maxFileLines & multi-slice git hotspot through slicePathPatterns
    const fitRes = runNode(CHECK_HARNESS, dir, ["--only=fitness"]);
    assert.equal(fitRes.status, 0, fitRes.stderr);
    assert.match(fitRes.stdout, /templates\/features\/bench\.html/);
    assert.match(fitRes.stdout, /ホットスポット/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("direct verify-full bypass sensor: ignores escalatedFromTask runs and warns on direct verify-full overuse", () => {
  const dir = createWorkspace({
    "docs/PRODUCT_SPEC.md": "# Product\n- rules\n",
    "harness.config.json": JSON.stringify({
      ...baseConfig({
        verify: {
          fullTriggerPaths: [],
          task: [{ name: "t", cmd: `${process.execPath} -e "process.exit(0)"` }],
          full: [{ name: "full-ok", cmd: `${process.execPath} -e "process.exit(0)"` }],
        },
      }),
      fitness: { enabled: true, minTelemetryRuns: 5, maxDirectFullRate: 0.8 },
      telemetry: { enabled: true },
    }),
  });
  try {
    const git = (gitArgs) =>
      spawnSync("git", ["-c", "user.name=Test", "-c", "user.email=test@example.com", ...gitArgs], {
        cwd: dir,
        encoding: "utf8",
      });
    assert.equal(git(["init", "-b", "main"]).status, 0);
    assert.equal(git(["add", "-A"]).status, 0);
    assert.equal(git(["commit", "-m", "init"]).status, 0);

    // 1. Escalated runs via verify-task --changed tag verify-full with escalatedFromTask: true (no bypass warning)
    for (let i = 1; i <= 5; i++) {
      fs.appendFileSync(path.join(dir, "docs/PRODUCT_SPEC.md"), `- r${i}\n`, "utf8");
      const escRes = runNode(VERIFY_TASK, dir, ["--changed"]);
      assert.equal(escRes.status, 0, escRes.stderr);
    }
    const entriesAfterEsc = fs
      .readFileSync(path.join(dir, ".harness/metrics.jsonl"), "utf8")
      .trim()
      .split("\n")
      .map((l) => JSON.parse(l));
    assert.ok(entriesAfterEsc.filter((e) => e.tool === "verify-full").every((e) => e.escalatedFromTask === true));
    const fitNoWarn = runNode(CHECK_HARNESS, dir, ["--only=fitness"]);
    assert.equal(fitNoWarn.status, 0, fitNoWarn.stderr);
    assert.doesNotMatch(fitNoWarn.stdout, /verify:full の直接実行比率が高くなっています/);

    // 2. Direct verify-full runs (bypassing verify:task --changed) trigger warning
    fs.rmSync(path.join(dir, ".harness/metrics.jsonl"));
    for (let i = 1; i <= 5; i++) {
      const fullRes = runNode(VERIFY_FULL, dir);
      assert.equal(fullRes.status, 0, fullRes.stderr);
    }
    const fitWarn = runNode(CHECK_HARNESS, dir, ["--only=fitness"]);
    assert.equal(fitWarn.status, 0, fitWarn.stderr);
    assert.match(fitWarn.stdout, /verify:full の直接実行比率が高くなっています \(100% > 80%, direct=5\/5\)/);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
