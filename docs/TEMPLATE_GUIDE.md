# AI Web App Template ガイド（思想・構成・保守）

本ドキュメントは、テンプレートリポジトリ自体の設計思想・ファイル構成・ハーネス仕様・保守手順をまとめたガイドです。開発対象アプリ固有の起動手順や概要はルートの `README.md`、常時ロード規範は `.ai-rules/` から生成される `AGENTS.md`、節目ごとの専門能力は `.agents/skills/` に分離しています。

---

## 1. 設計思想と適用範囲（Sweet Spot）

- **Goal + Check と薄い憲法（`AGENTS.md`）:** 従来の細かな手順レシピ（Playbook）を廃止し、不変条件・安全境界・検証上限（Over-Testing 抑止）・完了基準のみを `AGENTS.md` に凝縮します。UI 変更は1周目で機能・E2Eを通した後に、実スクリーンショットから品質を引き上げる **Second Round** を前提とします。
- **ラチェット原則（最小の人間介在で育つ自律運用）:** 日常のスライス開発、公開契約を壊さないリファクタリング、および**制約強化方向**のハーネス育成（Linter・`scripts/project-checks/*`・Project/Temporary Skill の追加改善）は事前停止なしで自律完遂させます。人間の事前承認ゲートは Core Rules 変更・既存ガードの削除/緩和・テスト弱体化・不可逆操作に絞ります。
- **Outside Validation（独立評価）と生データ起点:** 実装者の自己採点に頼らず、テスト/E2E/ハーネス結果・生スクリーンショット・`.harness/metrics.jsonl` という一次情報を根拠にします。大きな機能・構造改修・UI仕上げでは `.agents/skills/independent-evaluate/SKILL.md` で実装文脈を切り離して評価します。
- **言語・フレームワーク非依存（純粋な抽象コア＋スタックネイティブ拡張）:** 特定言語・フレームワークへ固定せず、言語分岐を一切持たない**純粋な抽象レイヤー**（ルール同期・軽量SDD・双方向IDトレース・SQL安全性・Architecture Fitness・単一ランナー・Review Surface・Core Rules保護）だけをテンプレートコアとして持ちます。
- **ハーネスの代謝（昇格＋定期剪定 / Pruning）:** ハーネスは「足し算だけ」で肥大化させず、再発する失敗は機械チェックへ昇格させ、モデル進化や構成変更で役目を終えたメモ・Temporary Skill・不要例外は `.agents/skills/harness-evolution/SKILL.md` で削り続けます。
- **言語ネイティブ機構の優先（空振り `[PASS]` と言語分岐の排除）:** 境界分離・テスト衛生（`.only`/`.skip`/モック/固定待機禁止）・静的品質を汎用ハーネス内の言語別分岐で抱え込むと保守負担が増大します。本テンプレートはスタック確定後に**採用言語のネイティブ機構・Linter・テストランナー**へ委譲し、それらが見ない層（テンプレート・CSSトークン・認可ラッパー・コード系マイグレーション等）だけを `scripts/project-checks/*`（`customChecks`）で薄く補います。なおパッケージ／クレート単位で可視性を制御する言語では、`boundary.publicApiFiles` は Review Surface 用の公開契約ファイル指定として使い、物理隠蔽は言語ネイティブの可視性機構で行います。
- **視覚デザイン・品質下限の3層分担:** デザインの統一性や余白リズムはルートの `DESIGN.md` やデザイン系スキルで規定し、自動 E2E は壊れない下限（横はみ出し・ロケータ・エラー監視・`@axe-core/playwright` 実行時アクセシビリティ監査・基礎セキュリティヘッダ/Cookie・`/healthz` 疎通）に徹します。整列ズレや重なり・情報階層等の視覚 QA は、UI 変更時に実スクリーンショットを用いた Second Round／独立評価で引き上げます。
- **小規模から業務中規模まで精度を落とさない4つの設計軸:**
  1. **薄い汎用ハーネス＋Fail-Closed 設定検証:** `scripts/check-harness.mjs` は `harness.config.json` の未知キー／型ミスを即時ブロックし、対象ファイル 0 件のステージは必ず `[SKIP]` として誤認を防ぎます。
  2. **人間のレビュー面（Review Surface）の自動分離と多言語 `trace`:** `verify-task.mjs --changed`（または `--review-surface`）と PR CI Summary が、変更を「人間が握るべき仕様（`SPEC.md` / `PRODUCT_SPEC.md`）・公開契約・DBマイグレーション・認可/設定/Skills（`harness-allow`）・仕様未変更の既存テスト書き換え（削除・書き換えのみ検知し、純粋なテスト追記は除外）」と「機械検証に委ねるスライス内部実装」に自動分離します。中規模向けオプション `trace.enabled: true` を有効化すると、`SPEC.md` の `AC-01`... とテストの双方向網羅を機械保証します。
  3. **「コードから分かる一覧」の手動二重管理の排除:** `docs/PRODUCT_SPEC.md` には画面一覧やスライス一覧を転記せず、コードから読めない「Why・データ不変条件・横断業務ルール（権限・状態遷移制約）」のみを記載します。
  4. **並列AIエージェントで衝突しない非中央集権運用:** 日常のスライス追加・改修は対象スライス配下だけで完結し、中央ファイル（`PRODUCT_SPEC.md`・`README.md`）への毎回編集を不要にすることでマージ競合を防ぎます。
- **動作前提:** 補助スクリプト実行用に Node.js 20+、ローカルの `.githooks/pre-commit` 用に POSIX シェル環境（macOS / Linux / WSL / Git Bash）を利用します。

---

## 2. ファイル構成と保護区分

| パス | 役割 | 保護区分 | 初期化後の扱い |
| :--- | :--- | :--- | :--- |
| `BOOTSTRAP.md` | 初回ヒアリング・構成確定・スキャフォールディング標準要件 | 導入用 | ステップ2完了時に削除 |
| `.ai-rules/00-core-immutable.md` | AI駆動開発コア規約（境界・検証マトリクス・Rule of Three・安全境界） | **Core Rules**（`pre-commit` でロック） | 原則不変 |
| `.ai-rules/10-project-config.md` | プロジェクト固有設定（スタック・境界強制方針・検証コマンド・UI/認可ガードレール） | **Project Config**（合意のうえ更新可） | 構成変更時に更新 → `AGENTS.md` 同期 |
| `.ai-rules/20-project-mutable.md` | AI自律学習メモ（上限50行） | **Mutable** | 知見獲得時にAI更新 → `AGENTS.md` 同期 |
| `AGENTS.md` | `.ai-rules/{00,10,20}` から自動生成されるAI向け規範 | 自動生成物 | `node scripts/sync-ai-rules.mjs` で同期 |
| `docs/PRODUCT_SPEC.md` | プロダクトの Why・中核データ不変条件・横断業務ルール | アプリ仕様 | 横断制約変更時のみ更新 |
| `DESIGN.md` | UI の視覚言語 7 セクション（トーン・カラー役割・タイポ＆余白・奥行き・主要コンポーネント・レスポンシブ・Do/Don't、目安50〜80行） | アプリデザイン規範 | デザイン方針変更時に更新 |
| `.agents/skills/architecture-evolution/SKILL.md` | 規模変化・`fitness` 警告時のアーキテクチャ段階最適化（Core Skill） | **Core Rules**（`pre-commit` でロック） | 原則固定 |
| `.agents/skills/harness-evolution/SKILL.md` | 生テレメトリ・学習メモからの自律昇格と不要足場の剪定（Core Skill） | **Core Rules**（`pre-commit` でロック） | 原則固定 |
| `.agents/skills/independent-evaluate/SKILL.md` | 実装文脈を切り離した独立評価・UI Second Round（Core Skill） | **Core Rules**（`pre-commit` でロック） | 原則固定 |
| `.agents/skills/<custom>/SKILL.md` | 開発中に追加する固有手順（Project＝成長 / Temporary＝卒業削除前提） | Project / Temporary | 必要に応じて追加・統合・削除 |
| `docs/TEMPLATE_GUIDE.md` | 本ファイル（テンプレートの思想・ハーネス仕様・保守手順） | テンプレートガイド | 必要時に参照（不要ならアプリ側で削除可） |
| `harness.config.json` | 境界ディレクトリ・SDD・`trace`・`migrationSafety`・`fitness`・`telemetry`・`customChecks`・`verify` 定義 | **Project Config**（合意・強化） | 構成変更・段階拡張時に更新 |
| `.harness/metrics.jsonl` | 検証所要時間・昇格理由・失敗ステージ/ステップの生テレメトリ（`.gitignore` 対象） | ローカル自動生成 | 自動追記・自動トリム |
| `scripts/project-checks/*` | コンパイラ／Linter が見ない層向けの現場固有チェック（`customChecks` から実行、最小テスト併設推奨） | **Project Config**（強化方向は自律追加可） | 開発の中で継続的に追加・洗練 |
| `scripts/check-harness.mjs` | 7ステージ抽象ハーネス（設定キーFail-Closed検証＋`rules`/`sdd`/`trace`/`migration-safety`/`allow`/`fitness`/`custom`） | **Core Rules**（`pre-commit` でロック） | 原則不変 |
| `scripts/check-harness.test.mjs` | ハーネス・同期・検証ランナーのゼロ依存自己テスト（`node --test`） | **Core Rules**（`pre-commit` でロック） | 原則不変 |
| `scripts/sync-ai-rules.mjs` | `.ai-rules/` → `AGENTS.md` 同期＆未初期化・プレースホルダ検知 | **Core Rules**（`pre-commit` でロック） | 原則不変 |
| `scripts/verify-task.mjs` | `harness.config.json` の `verify.task` を単一Nodeプロセスで直列実行（`<slice>` / `--changed` / `--review-surface` 対応） | **Core Rules**（`pre-commit` でロック） | 原則不変 |
| `scripts/verify-full.mjs` | `harness.config.json` の `verify.full` を単一Nodeプロセスで直列実行 | **Core Rules**（`pre-commit` でロック） | 原則不変 |
| `.githooks/pre-commit` | Core Rules ロック・Project Config 変更通知・未ステージ設定/仕様ブロック＆作業ツリー警告・`check-harness.mjs` 実行 | **Core Rules**（`pre-commit` でロック） | 原則不変 |
| `.github/workflows/ci.yml` | シークレットスキャン（`gitleaks`）＋ハーネス自己テスト＋ `check:harness` ＋ PR時 Core Rules 変更保護＆ Human Review Surface 自動分類サマリー＋ `verify:full` CI | **Project Config**（合意のうえ更新可） | 構成変更時に更新 |
| `.github/CODEOWNERS` | Core Rules・CI ワークフロー・Project Config の人間レビュー必須化用ひな形（初期状態はコメントアウト） | 任意設定 | 利用時にハンドル置換＆コメント解除 |
| `README.md` | テンプレート最小案内（初期化時にアプリ説明書へ全面書き換え） | アプリ説明書 | アプリ説明書として継続更新 |

---

## 3. ハーネスの責務境界（7ステージ抽象コア）

### 機械検証する項目（`scripts/check-harness.mjs`）
1. **`rules`:** 未初期化マーカー・プレースホルダ残存、`BOOTSTRAP.md` 残存、`20-project-mutable.md` 行数上限、`AGENTS.md` 同期一致
2. **`sdd`:** `docs/PRODUCT_SPEC.md` 存在・非空、各スライスの `SPEC.md` 存在・行数上限、単体/結合テスト存在・E2Eテスト存在（`boundary.sliceDir` および複数ルートの `boundary.sliceDirs` 対応、`unitTestRegex` / `e2eTestRegex` は設定駆動。テストを別ルートへ分離するエコシステムでは `sdd.unitTestDir` / `sdd.e2eTestDir` で `<dir>/<slice>` のミラー配置も探索可、`e2eExemptSlices` でUIなしスライスのみ除外可）
3. **`trace`（`trace: true` または `trace.enabled: true` 時のみ実行）:** 各スライス `SPEC.md` の受け入れ基準（`AC-01`...）とスライス内（および `sdd.unitTestDir` / `sdd.e2eTestDir` 配下）テストファイルに出現する ID の純粋な 1対1 双方向突合（言語構文分岐なし。スキップ禁止はテストランナー／Linter で強制）
4. **`migration-safety`:** マイグレーションSQL（`migrations/` 等、未作成時は `[SKIP]`）における破壊的DDL（`DROP TABLE`・`DROP COLUMN`・`TRUNCATE`）および後方互換性のない `ALTER TABLE ... ADD COLUMN ... NOT NULL`（`DEFAULT` 未指定）を Fail-Closed でブロック（人間承認済み例外のみ `-- harness-allow: <5文字以上の理由>` で許可）。コード系 ORM マイグレーション採用時は、言語ネイティブ機構または `scripts/project-checks/*` で補完する。
5. **`allow`:** 全ソース（スライス・共有領域・`appDir`・テストディレクトリ・`fitness.extraDirs`・`boundary.slicePathPatterns`、`.sql` と非ソース拡張子は除外）のコメント形式 `harness-allow` を言語非依存で走査し、理由5文字未満をブロック・有効例外を一覧表示して `.harness/metrics.jsonl` の `allowCount` へ反映する。
6. **`fitness`（既定有効・`[WARN]` 出力、`failOnWarn: true` でブロック化可）:** 言語非依存の構造健全性・進化トリガーを計測する。対象はスライス数・スライス内ファイル数・単一ファイル行数（`appDir`・`fitness.extraDirs`・`boundary.slicePathPatterns` を含むが共有比率には混ぜない）・共有領域比率（絶対パス重複排除）・`.harness/metrics.jsonl`（検証遅延・`verify:full` 昇格率・`verify:full` 直接実行比率〔既定 `maxDirectFullRate: 0.8`〕・ツール別窓＋連続PASS回復減衰〔既定 `failureRecoveryPasses: 2`。回復確認中の `1 .. failureRecoveryPasses - 1` は `[INFO]` 表示のみとして Over-Testing 抑止との衝突を回避〕付き同一失敗反復）・Git 直近コミットの複数スライス同時変更ホットスポット・`.ai-rules/20-project-mutable.md` 行数（既定警告 35 行）・`.agents/skills/` 総数（既定警告 10 個）。
7. **`custom`（現場拡張 Fail-Closed スロット）:** `harness.config.json` の `customChecks`（`scripts/project-checks/*`）を順次実行。テンプレート・CSSトークン・認可ラッパー等の固有チェックや、境界分離・認可・テスト衛生を委譲したネイティブ Linter ルールには、サイレント劣化を防ぐ**負の回帰テスト（1〜2件）**を併設する。

### 生データ観測・自律昇格・定期剪定の進化サイクル
1. **生テレメトリの自動蓄積:** `check-harness.mjs` / `verify-task.mjs` / `verify-full.mjs` の実行結果・所要時間・昇格理由・失敗ステップ・`allowCount` を `.harness/metrics.jsonl` へ自動記録する（`verify-*` から呼び出される `check-harness.mjs` は二重計上防止のため `HARNESS_NO_TELEMETRY=1` を自動付与。手動でも無効化可）。
2. **初回遭遇の罠・回避策（完了ゲート）:** バグ修正・独立評価 `NEEDS_FIX`・想定外エラーがあった場合は、再現性ある罠を `.ai-rules/20-project-mutable.md` へ1〜3行で記録するかその場で機械チェック化し、完了報告へ明記する。
3. **自律昇格（強化）と定期剪定（Pruning）:** 再発する失敗は言語ネイティブ Linter（負の回帰テスト付き）や `scripts/project-checks/*`（`customChecks`）へ昇格させてメモを卒業削除する。あわせてモデル進化や構成変化で不要になったメモ・Temporary Skill・不要 `harness-allow` を `.agents/skills/harness-evolution/SKILL.md` に従って剪定する（既存ガードの削除・緩和は人間承認が必要）。

---

## 4. 検証ランナー（`verify:task` / `verify:full`）の仕組み

パッケージマネージャの多重ネストによるメモリ圧迫を避けるため、`harness.config.json` の `verify` 定義を単一 Node プロセスから直列・Fail-Fast 実行します。日常タスクの完了検証は **`verify:task --changed` を標準の唯一の入口**とします（共有領域・認証・DB・設定等の全体対象変更は自動で `verify:full` へ昇格するため、AI が手動で選び分ける必要がなく昇格率テレメトリも自然に蓄積されます。Askama / Rails / Django 等でテンプレート・JS が別階層に分かれる構成では `boundary.slicePathPatterns`〔例: `["templates/features/{slice}.*", "static/js/{slice}.*"]`〕でスライスへ紐づけられます）。重いビルドを伴う構成では `e2e-slice` / `e2e-smoke` の前に独立した `build` ステップを置くと二重ビルドを避けられます。言語・FW 固有の依存マニフェスト・lockfile・主要設定ファイル・コード系マイグレーションは `verify.fullTriggerPaths` に登録しておくと、`verify:full` 昇格と `Review Surface` の両方に自動連動します。初回構築や起動・認証・DB・環境変数変更時は、テスト用環境変数なしの素起動確認（Fresh Boot Smoke）も実施してください。初期 `DESIGN.md` は `https://github.com/voltagent/awesome-design-md` から具体リファレンス候補を提案して策定する運用を標準とします。中規模時にナビ追加等で共有レイアウト編集による `verify:full` 昇格が頻発する場合は、ナビ項目を設定配列／レジストリ駆動にすると高速ループを維持しやすくなります。また `modern-web-guidance` の `legacy-scan` を `verify:full` へ組み込む場合は、オフライン環境で止まらないようキャッシュ優先・CI 実行を検討してください（実装前の `search` / `retrieve` 参照を主とし、`legacy-scan` は CSS/JS 補助監査と位置づけます）。各ステップは Node.js の `shell: true`（Windows では `cmd.exe`）経由で実行されるため、クロスプラットフォーム互換性を保つ場合は `NODE_ENV=test ...` 等の POSIX 固有構文を避けてください。

```bash
# 変更差分から自動判定（共有領域・認証・DBスキーマ/マイグレーション・.ai-rules・主要マニフェスト/設定・verify.fullTriggerPaths 変更時は自動で verify:full へ昇格）
node scripts/verify-task.mjs --changed

# 特定ブランチ差分を含めて自動判定（PR前など）
node scripts/verify-task.mjs --changed --base=main

# 人間がレビューすべき変更面（仕様・公開契約/DB変更・認可/設定・仕様未変更の既存テスト書き換え）のみを分類表示
node scripts/verify-task.mjs --review-surface
node scripts/verify-task.mjs --review-surface --base=main

# スライス指定実行（{slice} プレースホルダを置換）
node scripts/verify-task.mjs <slice>

# 全件検証 / コマンド確認のみ
node scripts/verify-full.mjs
node scripts/verify-task.mjs --changed --dry-run
```

### 参考：確定済み `harness.config.json` サンプル（TypeScript / Rust）

#### TypeScript フルスタック例
```json
{
  "boundary": {
    "sliceDir": "src/features",
    "publicApiFiles": ["index.ts", "server.ts"],
    "sharedDir": "src/shared",
    "sharedUiDir": "src/shared/ui",
    "sharedDomainDir": "src/shared/domain",
    "appDir": "src/app"
  },
  "sdd": {
    "productSpecPath": "docs/PRODUCT_SPEC.md",
    "specFileName": "SPEC.md",
    "maxSpecLines": 50,
    "unitTestRegex": "\\.(test|spec)\\.(ts|tsx|js|jsx)$",
    "e2eTestRegex": "\\.e2e\\.(ts|tsx|js|jsx)$",
    "requireUnitTest": true,
    "requireE2eTest": true,
    "e2eExemptSlices": ["calc-core"]
  },
  "customChecks": [],
  "verify": {
    "fullTriggerPaths": ["package.json", "pnpm-lock.yaml", "tsconfig.json", "prisma/schema.prisma"],
    "task": [
      { "name": "harness", "cmd": "node scripts/check-harness.mjs" },
      { "name": "static", "cmd": "pnpm exec tsc --noEmit && pnpm exec eslint ." },
      {
        "name": "unit",
        "cmd": "pnpm exec vitest run src/features/{slice}",
        "cmdWhenNoSlice": "pnpm exec vitest run"
      },
      {
        "name": "e2e-slice",
        "cmd": "pnpm exec playwright test src/features/{slice}",
        "cmdWhenNoSlice": null,
        "skipIfE2eExempt": true
      },
      { "name": "e2e-smoke", "cmd": "pnpm exec playwright test e2e/smoke.e2e.ts" }
    ],
    "full": [
      { "name": "harness", "cmd": "node scripts/check-harness.mjs" },
      { "name": "static", "cmd": "pnpm exec tsc --noEmit && pnpm exec eslint ." },
      { "name": "unit", "cmd": "pnpm exec vitest run" },
      { "name": "e2e", "cmd": "pnpm exec playwright test" },
      { "name": "modern-web", "cmd": "npm run audit:modern-web" }
    ]
  }
}
```

#### Rust SSR + HTMX 例（境界は Cargo Workspace + Clippy で強制）
```json
{
  "boundary": {
    "sliceDir": "src/features",
    "publicApiFiles": ["mod.rs"],
    "sharedDir": "src/shared",
    "sharedUiDir": "templates/ui",
    "sharedDomainDir": "crates/domain",
    "appDir": "src/app"
  },
  "sdd": {
    "productSpecPath": "docs/PRODUCT_SPEC.md",
    "specFileName": "SPEC.md",
    "maxSpecLines": 50,
    "unitTestRegex": "_test\\.rs$",
    "e2eTestRegex": "\\.e2e\\.ts$",
    "requireUnitTest": true,
    "requireE2eTest": true,
    "e2eExemptSlices": []
  },
  "customChecks": [
    { "name": "ui-guard", "cmd": "node scripts/project-checks/check-ui-guard.mjs" }
  ],
  "verify": {
    "fullTriggerPaths": ["Cargo.toml", "Cargo.lock", "templates/ui", "static/tokens.css"],
    "task": [
      { "name": "harness", "cmd": "node scripts/check-harness.mjs" },
      { "name": "static", "cmd": "cargo fmt --check && cargo clippy --all-targets -- -D warnings" },
      { "name": "unit", "cmd": "cargo test {slice}", "cmdWhenNoSlice": "cargo test" },
      {
        "name": "e2e-slice",
        "cmd": "npx playwright test src/features/{slice}",
        "cmdWhenNoSlice": null,
        "skipIfE2eExempt": true
      },
      { "name": "e2e-smoke", "cmd": "npx playwright test e2e/smoke.e2e.ts" }
    ],
    "full": [
      { "name": "harness", "cmd": "node scripts/check-harness.mjs" },
      { "name": "static", "cmd": "cargo fmt --check && cargo clippy --all-targets -- -D warnings" },
      { "name": "unit", "cmd": "cargo test" },
      { "name": "e2e", "cmd": "npx playwright test" },
      { "name": "modern-web", "cmd": "npm run audit:modern-web" }
    ]
  }
}
```

---

## 5. Project Configuration の変更と冪等な再設定

- 初回初期化後に技術スタック・ディレクトリ構成・`e2eExemptSlices`・検証コマンド・CI を変更する場合は、`.ai-rules/10-project-config.md`・`harness.config.json`・`.github/workflows/ci.yml` を合意のうえ更新し、`node scripts/sync-ai-rules.mjs` と `node scripts/check-harness.mjs` を実行します（`.githooks/pre-commit` は変更を警告表示しつつコミットをブロックしません）。
- `node scripts/sync-ai-rules.mjs` は既存アプリ実装や `.ai-rules/20-project-mutable.md` を破壊しない冪等操作です。

### 開発規模に応じた段階拡張（`fitness` 自動検知 × `architecture-evolution`）

初期構成や `AGENTS.md`（Core Rules）には中・大規模向けの重い仕組みを先入れせず、常時コンテキスト消費と小規模での過剰設計を抑えます。`check-harness.mjs` の `fitness` ステージ（および `.harness/metrics.jsonl`）が以下の規模サインを `[WARN]` で自動検知した時点で、`.agents/skills/architecture-evolution/SKILL.md` を起動して段階導入してください。

| 規模サイン（トリガー） | 導入する手当て | 主な変更先 |
| :--- | :--- | :--- |
| テーブル増／AI が他スライス所有テーブルを直更新した | テーブルの Write 所有権を機械検知（所有モジュール外からの `INSERT`/`UPDATE`/`DELETE` 禁止） | `scripts/project-checks/*`（`customChecks`）または言語ネイティブ可視性 |
| `sharedDomainDir` に複数エンティティが溜まり `verify:full` 昇格や競合が頻発 | `sharedDomainDir` を中核ドメイン単位にサブ分割し、更新入口と所有権を分離 | `.ai-rules/10-project-config.md`・ディレクトリ構成 |
| 1 操作が 3 スライス以上の Public API 更新を跨ぎ始めた | 専用のオーケストレーションスライスまたは非同期イベント（Outbox 等）へ分離 | スライス構成・`docs/decisions/` |
| スライス 10 超／`verify:task` > 60 秒／`verify:full` > 3〜5 分 | テストごとの DB 分離・E2E 並列化・CI シャーディングと Flaky ゼロ維持 | `harness.config.json`・`.github/workflows/ci.yml` |
| 業務ルールが複雑化・仕様とテストの乖離リスクが増大 | 双方向 ID トレース有効化（`trace.enabled: true`） | `harness.config.json` |

---

## 6. テンプレートリポジトリ保守時の手順（人間向け）

1. **ハーネス自己テストの実行（依存インストール不要）:**
   ```bash
   node --test scripts/check-harness.test.mjs
   ```
2. **Core Rules / テンプレート本体を意図的に更新してコミットする場合:**
   ```bash
   git add -A && ALLOW_IMMUTABLE_EDIT=1 git commit -m "<commit message>"
   ```
   （`BOOTSTRAP.md` が残るテンプレート保守モードでは全チェックをバイパスし、初期化済みアプリ運用モードでは Core Rules ロックのみ解除して未ステージ検査と `check-harness.mjs` を継続実行します）
3. **GitHub ブランチ保護（推奨）:**
   新規アプリリポジトリの **Settings → Rules → Rulesets** で `main` ブランチの Required status checks に `Secret Scan (Gitleaks)`・`Harness Check (Fail-Fast)`・`Full Verification (verify:full)` を登録すると、ローカルフック迂回時も確実に保護できます。さらに `.github/workflows/ci.yml` 自体の改変によるガード無効化を防ぐため、同梱の `.github/CODEOWNERS`（`@your-github-handle` を置換してコメント解除）と Rulesets の「Require review from Code Owners」を併用することを推奨します。
4. **Gitleaks がテスト用ダミー値を誤検知した場合:**
   テストフィクスチャのダミー鍵・ダミーJWT等が `Secret Scan (Gitleaks)` で誤検知された場合は、該当行のコメントへ `gitleaks:allow` を付与するか、ルートに `.gitleaksignore` を配置して該当フィンガープリントのみ明示除外してください（本物のシークレットには使用禁止）。
