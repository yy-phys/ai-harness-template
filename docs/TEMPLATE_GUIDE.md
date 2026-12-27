# AI App Template ガイド（思想・構成・保守）

本ドキュメントは、テンプレートリポジトリ自体の設計思想・ファイル構成・ハーネス仕様・保守手順をまとめたガイドです。対象プロジェクト固有の起動/実行手順はルートの `README.md`、常時ロード規範は `.ai-rules/` から生成される `AGENTS.md`、節目ごとの専門能力は `.agents/skills/` に分離しています。

---

## 1. 設計思想と適用範囲

- **マルチプロファイル適応（`web-ui` / `backend-api` / `cli-tool`・配列指定可）:** `harness.config.json` の `profile` で対象形態を宣言します（複合構成時は `["web-ui", "backend-api"]` のように非空配列も指定可）。画面・ブラウザ固有の品質基準は `web-ui-quality` Core Skill（段階的開示）へ分離しているため、非 UI 案件のコンテキストを汚さず、後日 UI を追加するときも `profile` 切替だけで全 UI 基準が即座に復活します（`DESIGN.md` のみ `web-ui` を含む時必須・非 UI 時削除可）。
- **最終目的と検証条件に基づく薄い憲法（`AGENTS.md`）:** 細かな手順レシピを排し、不変条件・安全境界・過剰なテスト再実行の抑止・完了基準のみを `AGENTS.md` に凝縮します。人間の役割を実装詳細から**検証・決断・見切り**へ集中させ、判断が必要な場面では生根拠・案と代替案・中止/見切り案・戻し方を提示します。
- **AI 実装前提の機能単位分割と型付きデータ／純粋関数の分離:** 継承や隠れた可変状態を抱えるクラス・無型マップの引き回しを避け、言語ネイティブの静的型検査を品質の第一選択にします。振る舞いを持たない型付きデータ・純粋関数・薄い I/O 層へ分け、外部境界でのみスキーマ検証して厳格な型へ変換します（内部は型を信頼）。
- **制約の追加・強化は自律実行可、削除・緩和は人間承認必須:** 日常のスライス開発、非破壊リファクタリング、および**制約強化方向**のハーネス育成（Linter・`scripts/project-checks/*`・Project/Temporary Skill の追加改善）は事前停止なしで自律完遂します。人間の事前承認ゲートは Core Rules 変更・既存ガードの削除/緩和・テスト弱体化・不可逆操作に絞ります。
- **客観的検証（テスト・ハーネス・実出力による判定）と生データ起点:** 実装者の自己採点に頼らず、テスト/E2E/ハーネス結果・生スクリーンショット・実HTTP/CLI出力・`.harness/metrics.jsonl` という一次情報を根拠にします。規定の起動基準を満たす変更時は `.agents/skills/independent-evaluate/SKILL.md` で実装文脈を切り離した独立評価を行います。
- **完全 Node.js 非依存（Python 3.9+ 標準ライブラリのみ・POSIX 前提）:** コアハーネスは Linux / macOS / WSL 標準の `python3` のみで動作し、AI サンドボックスや非 JS スタックでも摩擦なく実行・自己テストできます。`web-ui` の実ブラウザ E2E も **Python Playwright（`pytest-playwright` + `axe-playwright-python`）** を標準推奨し、`modern-web-guidance` はエージェント環境側のプラグイン／Skill として**完全オプトイン**（CLI 監査も任意）としています。
- **責務単位のモジュール分割（`scripts/harness/`）:** CLI 入口・共通処理・設定検証・各ステージ・Review Surface を高凝集・疎結合な単位へ整理し、プロジェクトに応じて必要なステージや機能を取捨選択しやすくしています。
- **ハーネスの代謝（機械化昇格＋不要ルールの定期削除）:** 再発する失敗は機械チェック（負の回帰テスト付き）へ昇格させ、モデル進化や構成変更で役目を終えたメモ・Temporary Skill・不要例外は `.agents/skills/harness-evolution/SKILL.md` で削除し続けます。
- **4つの設計軸:**
  1. **薄い汎用ハーネス＋Fail-Closed 設定検証:** 未知キー・型ミス・不正 `profile`・`{slice}` 欠落パターンを即時ブロックし、対象 0 件のステージは必ず `[SKIP]` とします。
  2. **Review Surface 自動分離と多言語 `trace`:** 仕様・公開契約/DB・認可/設定/Skills（`harness-allow`）・仕様変更なき既存テストの期待値弱体化・削除（純粋追記は除外）を自動分離します。`trace.enabled: true` で `SPEC.md` の `AC-01`... とテストの双方向網羅を機械保証します。
  3. **コードと同居し常に最新化する機能仕様（`SPEC.md`）:** `docs/PRODUCT_SPEC.md` には目的・データ不変条件・横断業務ルールのみ記載し、画面/コマンド/スライス一覧の二重管理を排除します。
  4. **並列開発で衝突しないスライス構造:** 日常変更は対象スライス配下（または `boundary.slicePathPatterns`）で完結させます。
- **動作前提:** **POSIX 環境（Linux / macOS / WSL）＋ Python 3.9+（標準ライブラリのみ）**

---

## 2. ファイル構成と保護区分

| パス | 役割 | 保護区分 | 初期化後の扱い |
| :--- | :--- | :--- | :--- |
| `BOOTSTRAP.md` | 初回ヒアリング・プロファイル確定・土台構築手順 | 導入用 | ステップ2完了時に削除 |
| `.ai-rules/00-core-immutable.md` | 全形態共通のコア規約（不変条件・自律/停止決定表・検証下限） | **Core Rules**（ロック） | 原則不変 |
| `.ai-rules/10-project-config.md` | プロジェクト固有設定（`profile`・スタック・境界・検証コマンド） | **Project Config**（合意・強化） | 構成変更時に更新 → `AGENTS.md` 同期 |
| `.ai-rules/20-project-mutable.md` | AI自律学習メモ（上限50行・完了ゲート連携） | **Mutable** | 知見獲得時に更新 → `AGENTS.md` 同期 |
| `AGENTS.md` | `.ai-rules/{00,10,20}` から自動生成される規範 | 自動生成物 | `python3 scripts/sync_ai_rules.py` で同期 |
| `docs/PRODUCT_SPEC.md` | Why・中核データ不変条件・横断業務ルール | 仕様 | 横断制約変更時のみ更新 |
| `docs/examples/check_code_migrations.py` | ORM コード系マイグレーション破壊的操作検査の `customChecks` 雛形（標準ライブラリのみ） | 任意雛形 | 必要時 `scripts/project-checks/` へコピー |
| `DESIGN.md` | UI の視覚言語 7 セクション（`web-ui` のみ必須） | デザイン規範 | `backend-api` / `cli-tool` では削除 |
| `.agents/skills/architecture-evolution/SKILL.md` | 規模変化・`fitness` 警告時のアーキテクチャ段階最適化（Core Skill） | **Core Rules**（ロック） | 原則固定 |
| `.agents/skills/harness-evolution/SKILL.md` | 生テレメトリ・学習メモからの自律昇格と不要ルールの定期削除（Core Skill） | **Core Rules**（ロック） | 原則固定 |
| `.agents/skills/independent-evaluate/SKILL.md` | プロファイル対応の独立評価・視覚品質の2周目点検（Core Skill） | **Core Rules**（ロック） | 原則固定 |
| `.agents/skills/web-ui-quality/SKILL.md` | `web-ui` 品質基準・Python Playwright・非UIからの昇格手順（Core Skill） | **Core Rules**（ロック） | 原則固定（非UI時も常駐・コスト極小） |
| `.agents/skills/<custom>/SKILL.md` | Project（成長）/ Temporary（卒業削除前提）Skills | Project / Temporary | 必要に応じて追加・統合・削除 |
| `harness.config.json` | `profile`・境界・SDD・`trace`・`migrationSafety`・`fitness`・`telemetry`・`verify` 定義 | **Project Config**（合意・強化） | 構成変更・段階拡張時に更新 |
| `.harness/metrics.jsonl` | 検証時間・昇格率・直叩き率・失敗・`allowCount` 生ログ（`.gitignore` 対象） | ローカル自動生成 | 自動追記・自動トリム |
| `scripts/project-checks/*` | コンパイラ/Linter が見ない層の固有検査（既定 Python 3 + `unittest`） | **Project Config**（強化自律可） | 開発中に追加・洗練 |
| `scripts/sync_ai_rules.py` | `.ai-rules/` → `AGENTS.md` 同期・`profile` 連動 `DESIGN.md` 検査 | **Core Rules**（ロック） | 原則不変 |
| `scripts/check_harness.py` | 7ステージ抽象ハーネス CLI 入口 | **Core Rules**（ロック） | 原則不変 |
| `scripts/verify_task.py` | `verify.task` 単一プロセス直列ランナー（`--changed` / `<slice>` / `--review-surface` / `--eval-bundle`） | **Core Rules**（ロック） | 原則不変 |
| `scripts/verify_full.py` | `verify.full` 単一プロセス直列ランナー | **Core Rules**（ロック） | 原則不変 |
| `scripts/harness/*` | 共通モジュール（`common`, `config`, `protected_paths`, `stages_core`, `stages_audit`, `stage_fitness`, `review_surface`） | **Core Rules**（ロック） | 原則不変 |
| `scripts/tests/*` | ゼロ依存 `unittest` 自己テスト | **Core Rules**（ロック） | 原則不変 |
| `.githooks/pre-commit` | Core Rules ロック・未ステージ設定検査・`check_harness.py` 実行（`protected_paths.py` を単一の正本として参照） | **Core Rules**（ロック） | 原則不変 |
| `.github/workflows/harness-guard.yml` | ハーネス自己テスト・Core ステージ検証・`fitness` Summary・PR 保護＆Review Surface | **Core Rules**（ロック） | 原則不変 |
| `.github/workflows/ci.yml` | Gitleaks・プロジェクト足場検知・`verify:full` | **Project Config**（合意） | 構成変更時に更新 |
| `.github/CODEOWNERS` | Core Rules・CI・Project Config の人間レビュー必須化ひな形 | 任意設定 | 利用時に置換・コメント解除 |

---

## 3. ハーネスの責務境界（7ステージ抽象コア）

1. **`rules`:** 未初期化マーカー・プレースホルダ残存、`BOOTSTRAP.md` 残存、`profile` 妥当性、`web-ui` 時 `DESIGN.md` 必須、`20-project-mutable.md` 行数上限、`AGENTS.md` 同期一致
2. **`sdd`:** `docs/PRODUCT_SPEC.md` 存在・非空、各スライスの `SPEC.md` 存在・行数上限、単体/結合テスト存在・外部境界 E2E テスト存在（`sliceDir` / `sliceDirs`、分離テストDir、`e2eExemptSlices`、`requireE2eTest: false` 対応）
3. **`trace`（`trace.enabled: true` 時）:** 各スライス `SPEC.md` の `AC-01`... とテストファイルの双方向網羅突合（未検証 AC・孤児 AC 参照を検出。1テスト複数 AC・複数テスト同一 AC も可。`trace.extraTestDirs` 設定時は複数スライス横断テストからの `<slice>:AC-01` / `<slice>/AC-01` 明示参照およびプロジェクト内一意 ID 参照も計上）
4. **`migration-safety`:** SQL マイグレーションの破壊的 DDL・`DEFAULT` なし `NOT NULL` カラム追加に加え、Git 管理下の確定済み SQL ファイルの改変・削除をブロック（`migrationSafety.checkImmutability` 既定 `true`、改変のみ先頭5行以内の `-- harness-allow: <5文字以上の理由>` で例外可）
5. **`allow`:** 全ソース（スライス・共有領域・`appDir`・テストDir・`fitness.extraDirs`・`boundary.slicePathPatterns`、`.sql` と非ソース除外）のコメント形式 `harness-allow` を走査し、理由5文字未満ブロック・有効例外一覧・`allowCount` 反映
6. **`fitness`（既定有効・`[WARN]` 出力、`failOnWarn: true` でブロック化可）:** スライス数・スライス内ファイル数（テストファイル除外）・単一ファイル行数（既定 800 行、テストファイル除外、`appDir`・`extraDirs`・`slicePathPatterns` 含む）・共有領域比率（テストファイル除外）・`.harness/metrics.jsonl`（遅延・昇格率〔成功完了ラン `ok: true` のみ・ハーネス構成変更のみの昇格を除外〕・直接 `verify:full` 実行比率〔成功完了ラン `ok: true` のみ・既定 `maxDirectFullRate: 0.8`〕・ツール別窓＋3段階回復減衰〔既定 `failureRecoveryPasses: 2`、回復中 `[INFO]` 表示〕付き同一失敗反復）・Git ホットスポット（`sliceDirs`＋`slicePathPatterns`）・`20-project-mutable.md` 行数（既定警告 35 行）・`.agents/skills/` 総数（既定警告 10 個）
7. **`custom`:** `harness.config.json` の `customChecks`（`scripts/project-checks/*`）を順次実行。境界分離・認可・テスト衛生を担うネイティブ Linter ルールと合わせ、サイレント劣化を防ぐ**負の回帰テスト（1〜2件）**を併設する

---

## 4. 検証ランナーと `harness.config.json` サンプル

日常タスクの完了検証は **`python3 scripts/verify_task.py --changed`** を標準の唯一の入口とします（共有領域・認証・DB・設定変更時は自動で `verify:full` へ昇格）。Askama / Rails / Django 等のスライス外に分散配置されたファイルは `boundary.slicePathPatterns` でスライスへ紐づけられます。

```bash
python3 scripts/verify_task.py --changed
python3 scripts/verify_task.py --review-surface --base=main
python3 scripts/verify_task.py --eval-bundle --base=main
python3 scripts/verify_task.py <slice>
python3 scripts/verify_full.py
```

#### 例1：`web-ui`（Rust + Axum + Askama + Python Playwright）
```json
{
  "profile": "web-ui",
  "boundary": {
    "sliceDir": "src/features",
    "slicePathPatterns": ["templates/features/{slice}.*", "static/js/{slice}.*"],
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
    "e2eTestDir": "tests/e2e",
    "e2eTestRegex": "_e2e_test\\.py$",
    "requireUnitTest": true,
    "requireE2eTest": true,
    "e2eExemptSlices": []
  },
  "customChecks": [
    { "name": "ui-guard", "cmd": "python3 scripts/project-checks/check_ui_guard.py" }
  ],
  "fitness": { "enabled": true },
  "telemetry": { "enabled": true },
  "verify": {
    "fullTriggerPaths": ["Cargo.toml", "Cargo.lock", "pyproject.toml", "templates/ui"],
    "task": [
      { "name": "harness", "cmd": "python3 scripts/check_harness.py" },
      { "name": "static", "cmd": "cargo fmt --check && cargo clippy --all-targets -- -D warnings" },
      { "name": "unit", "cmd": "cargo test {slice}", "cmdWhenNoSlice": "cargo test" },
      { "name": "e2e-slice", "cmd": "pytest tests/e2e/{slice}", "cmdWhenNoSlice": null, "skipIfE2eExempt": true },
      { "name": "e2e-smoke", "cmd": "pytest tests/e2e/test_smoke_e2e.py" }
    ],
    "full": [
      { "name": "harness", "cmd": "python3 scripts/check_harness.py" },
      { "name": "static", "cmd": "cargo fmt --check && cargo clippy --all-targets -- -D warnings" },
      { "name": "security", "cmd": "cargo audit" },
      { "name": "unit", "cmd": "cargo test" },
      { "name": "e2e", "cmd": "pytest tests/e2e" }
    ]
  }
}
```

#### 例2：`cli-tool`（Go / 実プロセス実行 E2E）
```json
{
  "profile": "cli-tool",
  "boundary": {
    "sliceDir": "internal/commands",
    "publicApiFiles": ["command.go"],
    "sharedDir": "internal/shared",
    "sharedUiDir": null,
    "sharedDomainDir": "internal/domain",
    "appDir": "cmd"
  },
  "sdd": {
    "productSpecPath": "docs/PRODUCT_SPEC.md",
    "specFileName": "SPEC.md",
    "maxSpecLines": 50,
    "unitTestRegex": "_test\\.go$",
    "e2eTestRegex": "_e2e_test\\.go$",
    "requireUnitTest": true,
    "requireE2eTest": true,
    "e2eExemptSlices": []
  },
  "customChecks": [],
  "fitness": { "enabled": true },
  "telemetry": { "enabled": true },
  "verify": {
    "fullTriggerPaths": ["go.mod", "go.sum"],
    "task": [
      { "name": "harness", "cmd": "python3 scripts/check_harness.py" },
      { "name": "static", "cmd": "go vet ./..." },
      { "name": "unit", "cmd": "go test ./internal/commands/{slice}/...", "cmdWhenNoSlice": "go test ./..." },
      { "name": "e2e-smoke", "cmd": "go test ./tests/smoke/..." }
    ],
    "full": [
      { "name": "harness", "cmd": "python3 scripts/check_harness.py" },
      { "name": "static", "cmd": "go vet ./..." },
      { "name": "security", "cmd": "govulncheck ./..." },
      { "name": "unit", "cmd": "go test ./..." },
      { "name": "e2e", "cmd": "go test -tags=e2e ./..." }
    ]
  }
}
```

> `security` スロットが不要な構成では `null` を設定すると自動で `[SKIP]` されます。ローカル環境で未導入だが CI では必須にしたい監査ツールには、`null` ではなく `"optionalInLocal": true`（未導入時のみローカル `[SKIP]`）または `"ciOnly": true`（CI 環境のみ実行）を指定できます。ラッパーコマンド経由で先頭バイナリの有無だけでは判定できない場合は、`"optionalInLocal": true` に副作用のない確認コマンド `"probeCmd"`（終了コード `0` のとき実行、非 `0` 時はローカル `[SKIP]`）を任意で併用できます。SQL ではなくコード系 ORM マイグレーション（Alembic / Django / Rails / Prisma / TypeORM 等）を採用する場合は、`docs/examples/check_code_migrations.py` を `scripts/project-checks/` へコピーして `customChecks` へ登録できます（最小の単体テスト併設を推奨）。

---

## 5. 規模変化への段階拡張（`fitness` 自動検知 × `architecture-evolution`）

初期構成には中・大規模向けの重い仕組みを先入れせず、`fitness` の `[WARN]` や `.harness/metrics.jsonl` が規模サインを示した時点で `.agents/skills/architecture-evolution/SKILL.md` を起動して段階最適化します。

| 規模サイン（トリガー） | 導入する手当て |
| :--- | :--- |
| テーブル増／他スライス所有テーブル直更新 | Write 所有権を言語ネイティブ可視性または `scripts/project-checks/*` で機械検知 |
| `sharedDomainDir` 肥大・競合頻発 | 中核ドメイン単位にサブ分割し、単一更新入口と所有権を分離 |
| 1操作が 3 スライス以上を跨ぎ始めた | オーケストレーションスライスまたは非同期イベント（Outbox 等）へ分離 |
| スライス 10 超・モノレポ化／検証遅延 | `boundary.sliceDirs` 拡張・テストDB分離・並列化・CI シャーディング・`fitness.failOnWarn: true` 段階検討 |
| 業務ルール複雑化・仕様乖離リスク増 | 双方向 ID トレース有効化（`trace.enabled: true`） |

---

## 6. テンプレートリポジトリ保守手順（人間向け）

1. **ハーネス自己テスト実行（依存インストール不要・Python 3.9+ のみ）:**
   ```bash
   python3 -m unittest discover -s scripts/tests -p "test_*.py" -v
   ```
2. **Core Rules / テンプレート本体を更新してコミットする場合:**
   ```bash
   git add -A && ALLOW_IMMUTABLE_EDIT=1 git commit -m "<commit message>"
   ```
3. **GitHub ブランチ保護・PR 運用を行う場合（任意）:** 個人開発で `main` 直コミット運用を行う場合は不要です。GitHub PR 運用を行う場合のみ、`main` の Rulesets で Required status checks に `Secret Scan (Gitleaks)`・`Harness Guard & Core Protection`・`Full Verification (verify:full)` を登録し、必要に応じて `.github/CODEOWNERS` と併用してください。
4. **Gitleaks 誤検知時:** ダミー値行へ `gitleaks:allow` を付与するか `.gitleaksignore` でフィンガープリントのみ除外してください。
