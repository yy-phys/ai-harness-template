# プロジェクト初回ブートストラップ手順（完了時に本ファイルを削除）

このリポジトリは**言語・フレームワーク非依存・マルチプロファイル（`web-ui` / `backend-api` / `cli-tool`）対応**の開発テンプレートから作成されました（**POSIX 環境〔Linux / macOS / WSL〕＋ Python 3.12+ 標準ライブラリのみ**でコアハーネスがゼロ依存動作）。
以下の手順で **初期設定 → 基盤初期化 → アプリ土台スキャフォールディング** までを一貫して進め、ステップ2完了時点で本ファイル（`BOOTSTRAP.md`）を削除してください。

> **このフェーズでの編集権限と冪等性原則**
> - **編集許可:** Project Configuration（`.ai-rules/10-project-config.md`・`harness.config.json`・`.github/workflows/ci.yml`・`scripts/project-checks/*`）、`docs/PRODUCT_SPEC.md`、`DESIGN.md`（非 UI プロファイル時は削除可）、`README.md`、必要時のAIエージェント固有の入口ファイル、スキャフォールディング成果物、および削除対象の `BOOTSTRAP.md`（`AGENTS.md` はスクリプト経由で生成）
> - **編集禁止（Core Rules）:** `scripts/harness/protected_paths.py` の `CORE_PROTECTED_PATHS` 一覧（Core Rules・Core Skills・ハーネス本体・保護フック/ワークフロー）
> - **冪等性:** 途中中断からの再実行や部分適用に備え、**既に確定済みの設定・既存のユーザー実装は上書き破壊しないこと**。未初期化マーカー（`INIT_REQUIRED` / `_initRequired`）や未置換プレースホルダ（`{{...}}`）が残る箇所のみ補完・更新する。

---

## ステップ1: 最小ヒアリングと構成合意（原則1往復で確定）
ファイル編集の前に、以下を確認する（ユーザーが初期プロンプトで既に回答済みなら再質問しない）。
1. **作りたいものの概要と種別**（`web-ui`: 画面あり Web アプリ / `backend-api`: API・Worker / `cli-tool`: CLI・バッチ・ライブラリ）
2. **制約や希望**（対応環境・希望/避けたい言語や技術・ホスティング/配布先・使用AIエージェント名。特になければ「お任せ」）

確定内容に基づき、以下を簡潔に提示して合意を得る（ユーザーが「お任せ」と回答した場合は、**プロファイル・技術スタック・ディレクトリ構成・主要検証コマンド・`DESIGN.md` 方向性〔UI時〕**の 5 点へ絞った推奨案を 1 画面以内で提示して承認を取る）：
- **プロファイル（`profile`）と技術スタック・ディレクトリ構成:**
  - `web-ui` / `backend-api` / `cli-tool` のいずれか（複合構成時は配列指定可。例: `["web-ui", "backend-api"]`）を確定し、要件起点で最適な技術スタック・スタイリング手法・ディレクトリ構成を提案して合意を得る。
  - 選定時はコアハーネスの実行基盤（Python）・E2E ツール・ローカル既導入ランタイムの有無、さらにハーネスの既存チェックの当てやすさや実装容易性だけでフレームワーク・ルーティング・UI 部品ライブラリ・スタイリング手法・ORM 等のエコシステム標準を外さず、プロダクト要件・UI の表現力・静的型安全性・機能境界の静的強制のしやすさ・配布形態・エコシステムから中立に判断する。最良案がローカル未導入ランタイムの追加導入を要する場合や、ローカル環境制約（メモリ消費・ビルド負荷等）とのトレードオフがある場合は無断で候補から外さず、「要件起点の最良案（導入前提と負荷特性を明記）」と「既存環境・低負荷を優先した代替案」を並べて提示し、人間に選択を委ねる。
- **合意に含める確定項目（該当しない項目は `該当なし` / `null`）:**

| 項目 | 設定先 | 既定値・要点 |
| :--- | :--- | :--- |
| スライス配置先 | `boundary.sliceDir` / `sliceDirs` / `slicePathPatterns` | 単一・複数ルート、またはスライス外配置ファイル用の `{slice}` パターンを指定 |
| 公開契約ファイル | `boundary.publicApiFiles` | 他スライス向け契約のみを指定し、HTTP ルーター／CLI ハンドラ等の外部入口ファイルと同居させない（実行・ビルド境界別は複数指定可） |
| 共有領域・合成層 | `boundary.sharedDir` / `sharedDomainDir` / `sharedUiDir` / `appDir` | 非 UI は `sharedUiDir` / UI カタログを `該当なし` / `null` |
| 設計・品質強制方針 | `.ai-rules/10-project-config.md` | **振る舞いを持たない型付きデータ・純粋関数・薄い I/O 層（不変更新・外部境界スキーマ検証）** を基本とし、静的型検査・境界分離・静的品質は採用言語のネイティブ機構・Linter を第一選択とする |
| 認可・テナント境界 | `.ai-rules/10-project-config.md` | 単一ユーザー／認証なしは `該当なし`。RBAC・認証必須・マルチテナントでは入口ラッパー＋負の回帰テスト付き検査を初期構築対象に含める |
| UI・デザイン方針 | `DESIGN.md` / `.agents/skills/web-ui-quality/SKILL.md` | `web-ui` のみ（非 UI は `該当なし`）。特段の指定がなければ `awesome-design-md` から異なるカテゴリ・視覚方向性の候補（2〜3案）を適合理由付きで提案して合意。`modern-web-guidance` は利用可能な環境で任意参照 |
| テスト・トレース | `sdd.unitTestRegex` / `e2eTestRegex` / `unitTestDir` / `e2eTestDir` / `e2eExemptSlices` / `trace.enabled` | 採用スタックの命名に合わせる。複雑な業務ルール・中規模開発では `trace.enabled: true` 推奨 |
| マイグレーション出力先 | `migrationSafety.dirs` | 既定は `migrations`, `db/migrations`。別ディレクトリへ出力する機構を使う場合は必ず設定する（SQL 不使用時は変更不要） |
| 検証コマンド | `verify.task` / `verify.full` | `{slice}` プレースホルダ対応。`verify.full` の `security` は採用スタックの依存脆弱性監査コマンド（`optionalInLocal: true`〔ラッパー経由時は副作用のない `probeCmd` を任意併用可〕または `ciOnly: true` は `security` 等の外部依存監査に限定し、静的型検査・Linter はローカル必須とする。不要時は `null`） |
| 全体検証トリガー | `verify.fullTriggerPaths` | 依存マニフェスト・lockfile・主要設定・コード系マイグレーション・名前に `auth` を含まない認証/認可ファイルを登録（`harness.config.json`・`scripts/project-checks/`・`migrations/` 等のハーネス既定対象は重複列挙不要。前方一致パス・glob 非対応） |
| CI・エージェント入口 | `.github/workflows/ci.yml` / 入口ファイル | Python バージョン・対象ツールチェーン・マニフェスト・E2E 導入・失敗時アーティファクト、`AGENTS.md` 非自動読込エージェント時の入口ファイル要否 |

  - **プロファイル別の外部境界 E2E ツール:**
    - `web-ui`: `.agents/skills/web-ui-quality/SKILL.md` 準拠の実ブラウザ E2E（標準推奨の Python Playwright はアプリ本体とは独立した外部ブラウザ実行基盤として利用でき、アプリ本体の言語を合わせる必要はない。採用スタック標準ツールへの差替可）＋スクショ補助 `scripts/capture_screenshots.py`。
    - `backend-api`: 実起動サーバ＋実DBの HTTP/RPC 結合 E2E＋`/healthz`。
    - `cli-tool`: 実プロセス実行 E2E（終了コード・stdout/stderr・パイプ・異常引数）。ライブラリ等で E2E 不要なら `sdd.requireE2eTest: false`。

---

## ステップ2: 設定確定・基盤初期化（冪等）
合意内容を各ファイルへ反映する（既に初期化済み・ユーザー編集済みの箇所は保持する）。
1. **`.ai-rules/10-project-config.md`:** `<!-- INIT_REQUIRED -->` と全 `{{...}}` を確定値へ置換する。
2. **`harness.config.json`:** `"_initRequired": true` を削除し、`profile` と全 `{{...}}` を確定値へ置換する（不要ステップは `null`）。
3. **`.github/workflows/ci.yml`:** `# INIT_REQUIRED` を削除し、全 `{{...}}` を確定値へ置換する。ツールチェーン導入は単一の `run:` シェルへ押し込まず、採用スタックの公式セットアップ Action（`uses:`・バージョン固定）を含むステップ群へ差し替える（不要な E2E 導入ステップは削除可）。
4. **`docs/PRODUCT_SPEC.md`:** `<!-- INIT_REQUIRED -->` と全 `{{...}}` をプロダクト概要で埋める（技術規約は書かない）。
5. **`DESIGN.md`:**
   - `profile` に `web-ui` を含む場合: `<!-- INIT_REQUIRED -->` が残っていれば、`awesome-design-md` 選定結果等を反映した7セクションで埋める（持ち込み `DESIGN.md` は自アプリ向け調整のみ）。
   - `profile` に `web-ui` を含まない場合（`backend-api` / `cli-tool` のみ）: **`DESIGN.md` を削除する**（`.agents/skills/web-ui-quality/SKILL.md` は将来の UI 追加・昇格に備えて Core Skill としてそのまま残す）。
6. **`README.md`:** `<!-- INIT_REQUIRED -->` が残っている場合のみ、対象アプリ／ツール向けの説明書初版（概要・技術スタック・起動/実行/検証コマンド）へ書き換える。

続けて基盤初期化を順に実行する：
1. `chmod +x .githooks/pre-commit && git config core.hooksPath .githooks`
2. `BOOTSTRAP.md`（本ファイル）を削除する（`test_config_and_rules.py` は `_initRequired` 削除と `BOOTSTRAP.md` 削除の一致を検証するため、必ずこのタイミングで削除する）。
3. `python3 scripts/sync_ai_rules.py` を実行して `AGENTS.md` を生成する。`AGENTS.md` を自動読み込みしない AI エージェントを利用する場合のみ `@AGENTS.md` の1行入口ファイルを作成する。Skills は標準の `.agents/skills/` を正とし、個別パスのみ参照するエージェント時だけシンボリックリンク等で接続する。
4. **チェックポイント検証:** `python3 scripts/check_harness.py` と `python3 -m unittest discover -s scripts/tests -p "test_*.py" -v` を実行し、終了コード `0` を確認する（小規模はそのままステップ3へ連続実行、認証・DB・RBAC 等を含む中規模構成ではここで一度途中コミットして区切ってよい）。

---

## ステップ3: アプリ土台スキャフォールディング（連続実行）
1. **土台初期化・境界構成・疎通入口・環境変数ひな形:** AI 実装前提で、選定言語のネイティブ機構により静的型検査・境界・静的品質を機械強制できる土台を作る。スライス追加のたびに合成層（`appDir`）本体へ編集が集中して `verify:full` 昇格率が上がらないよう、規約自動発見（ファイルベースルーティング等）を第一選択とし、利用できない場合もルート・ナビ・API/コマンド登録は薄いレジストリ配列へ分離する。`web-ui` / `backend-api` は **`GET /healthz`（`200 OK`）** を標準実装し、環境変数使用時は `.env.example` を用意する。
2. **標準スクリプト・単一ランナー登録:** 採用スタック標準のタスクランナー（または `Makefile` 等）へ `sync:ai-rules`、`check:harness`、`verify:task`（`python3 scripts/verify_task.py`）、`verify:full`（`python3 scripts/verify_full.py`）、E2E 実行コマンドを登録し、`harness.config.json` の `verify.task` / `verify.full` を実コマンドで確定させる。テストキャッシュや `.gitignore` により変更が検証対象から漏れないこと、およびローカル未導入の監査ツールは `null` で無効化せず、ステップ 1 の方針どおり `optionalInLocal` / `ciOnly` で CI 実行を担保することを確認する。
3. **現場拡張チェック・負の回帰テスト・結合テスト基盤:**
   - コンパイラ／標準 Linter が見ない層に `scripts/project-checks/*.py`（または採用言語ネイティブ）を追加して `customChecks` へ登録する場合は、**最小の単体テスト（1〜2件）**を併設する。境界分離・認可・テスト衛生を委譲したネイティブ Linter 設定にも、意図的違反フィクスチャを失敗させる**負の回帰テスト（1〜2件）**を併設する。
   - DB・API・認証を持つ場合は内部モックなしの実DB結合テスト共通基盤を用意する。コード系 ORM マイグレーション採用時は言語ネイティブ機構または `scripts/project-checks/*` で破壊的操作を検知する（雛形: `docs/examples/check_code_migrations.py` をコピーして `customChecks` へ登録可）。
4. **プロファイル別 E2E 共通基盤と初期スモーク:**（サーバ起動を伴う E2E ではテストごとに再起動せずモジュール／セッション単位で 1 回起動してテストごとのデータ／ユーザーで状態分離し、`/healthz` 待機ラッパーは起動プロセスの早期終了時にタイムアウトを待たず `stderr` を出力して即失敗させること）
   - **`web-ui`:** `.agents/skills/web-ui-quality/SKILL.md` に準拠（独立した外部ブラウザ検証基盤として構成）。エラー監視・実行時アクセシビリティ監査・状態独立・`/healthz` 待機起動ラッパー・Desktop/Mobile 初期スモーク・基礎セキュリティヘッダ検証を組み込み、スクショ補助（例: `scripts/capture_screenshots.py`、マルチテーマ時は全テーマ指定）を用意する。
   - **`backend-api`:** 実起動サーバ＋実DBに対する HTTP/RPC スモーク（`/healthz`・主要エラー形式・基礎セキュリティヘッダ）・`/healthz` 待機起動ラッパー・状態独立な実行設定を用意する。
   - **`cli-tool`:** 実プロセス実行スモーク（`--help`・主要サブコマンド正常系・不正引数時の非0終了コードと stderr）を用意する（ライブラリ等で E2E 不要時はスキップ）。
5. **最終同期と初回検証:** `README.md` の起動・実行・検証コマンドを実コマンドへ同期し、踏んだ罠があれば `.ai-rules/20-project-mutable.md` へ記録して `python3 scripts/sync_ai_rules.py` を実行。`python3 scripts/verify_full.py` の全通過と、**テスト用環境変数なしの素起動・素実行確認**を行う。

---

## ステップ4: 完了報告と初回コミット案内
- 確定したプロファイル・設計概要・更新/生成/削除ファイル一覧・起動/実行方法・全検証結果（`check_harness`・自己テスト・`verify_full`・テスト用環境変数なしの素起動・素実行確認）を報告する。
- 人間へ具体的なコミットメッセージ案（例: `chore: bootstrap and scaffold project`）を添えて初回コミットを促して停止する。
- 以降は生成された `AGENTS.md` と `.agents/skills/` に従って開発を進める。
