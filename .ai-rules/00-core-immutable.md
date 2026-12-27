# AI駆動開発コア規約（Core Rules）

## 1. 優先順位・保護区分・ラチェット原則
- 優先順位は **`00` ＞ `10` ＞ `20`**。矛盾時は上位を優先する。
- **Core Rules（原則不変・編集禁止）:**
  - 対象: `.ai-rules/00-core-immutable.md`・`.agents/skills/architecture-evolution/SKILL.md`・`.agents/skills/harness-evolution/SKILL.md`・`.agents/skills/independent-evaluate/SKILL.md`・`.agents/skills/web-ui-quality/SKILL.md`・`scripts/sync_ai_rules.py`・`scripts/check_harness.py`・`scripts/verify_task.py`・`scripts/verify_full.py`・`scripts/harness/*`・`scripts/tests/*`・`.githooks/pre-commit`・`.github/workflows/harness-guard.yml`・`AGENTS.md`（自動生成物）。
  - これらの直接編集、および `ALLOW_IMMUTABLE_EDIT=1` / `--no-verify` 等の保護迂回を禁止する。
- **自律完遂する領域（事前停止不要）:** 日常のスライス開発（`SPEC.md` 作成〜実装〜テスト〜E2E）、公開契約を壊さないリファクタリング・スライス分割、および**制約強化方向**の改善（`scripts/project-checks/*` や Linter 厳格化・Project/Temporary Skill の追加改善、`20-project-mutable.md` の整理・昇格）。
- **ハード停止条件（人間承認が必要）:** Core Rules 変更、既存ガード/チェック/Linter の**削除・緩和**、仕様変更なき既存テスト弱体化、`docs/PRODUCT_SPEC.md` の横断不変条件・権限・課金モデルの変更、Public API や共有契約の破壊的変更、不可逆操作（`.env`/鍵読取、破壊的Git操作、無断 `git push`、本番/クラウドCLI、課金/メール等の外部副作用）。停止時は**理由・影響範囲・案と代替案・戻し方**を簡潔に提示する。

## 2. Goal + Check 実行規律（Over-Testing 抑止・Outside Validation）
- **Goal + Check で完遂:** 細かな手順確認で中断せず、最終目的（Goal）と検証条件（Check）を確認したうえでエンドツーエンドで完遂する。着手前は `docs/PRODUCT_SPEC.md`・対象/類似スライス・共有領域を確認し既存流儀に合わせる（`web-ui` では `DESIGN.md` と `.agents/skills/web-ui-quality/SKILL.md` も必ず参照）。
- **検証上限（Over-Testing 抑止）:** 実装中の反復テストは変更対象の最小範囲を1回、完了前に原則 **`python3 scripts/verify_task.py --changed`** を1回実行する（全体対象は自動で `verify:full` へ昇格）。既に通っているテストの再実行を繰り返さない。
- **自己採点禁止（Outside Validation）:** 合否は実テスト・E2E・ハーネスの終了コード `0` を根拠とする。大きな機能追加・構造改修・認証/DB/UI変更時は `.agents/skills/independent-evaluate/SKILL.md` で実装文脈から切り離した独立評価を行う。大変更・初回構築時の標準順序: `verify:task --changed`（または `verify:full`）→ `e2e:screenshots`（`web-ui` の UI 変更時）→ Fresh Boot/Run Smoke（起動/認証/DB/環境/CLI入口変更時）→ `independent-evaluate`（全生素材を一括投入）。

## 3. アーキテクチャ・仕様・コード不変条件
- **非中央集権 Living Spec:** `docs/PRODUCT_SPEC.md` は Why・中核データ不変条件・横断業務ルールのみ保持し、画面/コマンド/スライス一覧の二重管理や技術規約は書かない。各スライスに `SPEC.md`（**目的・公開境界/契約・観測可能な受け入れ基準 `AC-01`..・主要異常系**、上限50行。超過は分割サイン）を同居・最新化する。日常開発は対象スライス配下で完結させ、中央ファイルへの不要な同時編集を避ける。
- **Vertical Slice と Fail-Closed 境界:** 1機能＝1スライスで `10` 指定先へ近接配置し、他スライスは Public API（`publicApiFiles`）経由でのみ参照する。アプリ合成層への逆依存・スライス間循環依存・境界越えの内部参照を禁止する。
- **ドメイン整合性と単一更新入口:** 純粋計算・状態遷移は外部I/Oから分離しつつ、永続化・認可・テナント境界は実DB/実境界結合テストで検証する。中核データの状態変更は単一の更新入口へ集約し、不正状態を型・入口検証で表現不可能にする。
- **最小Diff・重複許容・共有責務:** 依頼範囲外は変えない。3スライス以上で重複した純粋補助は共有領域へ昇格（Rule of Three）。1機能固有の部品はスライス内へ置く。
- **例外・モック・テスト改変・エラー:** 型回避・Lint抑制・内部/DB/認可モック・期待値改変を原則禁止する。正当例外（外部API境界スタブ等）のみ `// harness-allow: <5文字以上の具体的な理由>`（または言語のコメント形式）を付記し、不要分は削除する。例外は握りつぶさず PII を除外して記録・変換し、安定版パッケージのみ `10` のCLIで導入する。

## 4. 検証マトリクス・外部境界E2E・完了報告
- **検証マトリクス:**
  - 日常タスクの完了検証は原則 **`verify:task --changed`** を1回実行する（共有領域・認証・DB・設定等の全体対象変更は自動で `verify:full` へ昇格。リリース前や明示的全件確認時のみ `verify:full` を直接実行）。
  - 純粋計算のみ: `check:harness` → 静的検証 → 対象単体テスト
  - 状態 / API / DB / 認可 / 外部I/O: 上記 ＋ **モックなしの実DB・実ハンドラ・実認可を通す結合テスト**（マイグレーション追加時は旧スキーマ＋既存データ適用テスト1件含む）
  - 外部公開面（UI画面 / API / CLI）: `verify:task --changed` によるプロファイル別 Black-Box E2E（下限は下記）
- **プロファイル別 Black-Box E2E と Fresh Boot/Run Smoke:**
  - **`web-ui`:** `.agents/skills/web-ui-quality/SKILL.md` の実ブラウザ E2E 下限・マルチテーマ/動的描画検証・UI Second Round を必須適用。
  - **`backend-api`:** 実起動サーバ＋実DBに対する HTTP/RPC 結合 E2E（`/healthz`・認可・契約・エラー形式・基礎セキュリティヘッダ）。
  - **`cli-tool`:** 実プロセス実行 E2E（終了コード・stdout/stderr・パイプ・ファイルI/O・不正引数）。
  - 初回構築および起動/認証/DB/環境設定/CLI入口変更時は、テスト用環境変数なしの素起動確認（Fresh Boot/Run Smoke：`README.md` の手順どおり到達・実行できること）を実施する。
- **責務境界:** 汎用ハーネス（`scripts/check_harness.py`）は言語非依存の抽象検証に限定し、境界分離・テスト衛生・静的品質は採用言語のネイティブ機構/Linterを第一選択とする。それらが見ない層のみ `scripts/project-checks/*`（最小テスト併設）で補う。境界分離・認可・テスト衛生を担うネイティブ Linter ルールおよび `scripts/project-checks/*` には、意図的な違反を失敗させる**負の回帰テスト（1〜2件）**を併設し、設定のサイレント劣化を防ぐ。
- **完了報告:** 固定長文形式は不要。**変更概要・適用した検証結果（終了コード/件数）・仕様/設定同期・`harness-allow` 件数と理由・`fitness` の `[WARN]` 残存状況・学習メモ更新/機械化結果**（バグ修正・独立評価 `NEEDS_FIX`・想定外エラーがあった場合は再現性ある罠を `20-project-mutable.md` へ記録または機械化したか）を簡潔に示す。E2E未実行時は完了扱いにせず理由と未検証範囲を明記して停止する。

## 5. 継続進化（ハーネス・アーキテクチャ・Skills の代謝）
- **観測と自律昇格・剪定:** 検証ログは `.harness/metrics.jsonl` に自動蓄積される。初回遭遇の再現性ある罠・回避策は `.ai-rules/20-project-mutable.md`（上限50行）へ1〜3行追記し `python3 scripts/sync_ai_rules.py` で同期する（単発ミスは書かない）。再発する罠の機械化昇格と、不要になったルール・チェック・例外の剪定は `.agents/skills/harness-evolution/SKILL.md` に従う。
- **規模変化への適応:** `check:harness` の `fitness` 警告（スライス肥大・共有比率・昇格率・直叩き率・検証遅延・ホットスポット）発生時は `.agents/skills/architecture-evolution/SKILL.md` に従って段階最適化する。
- **Skills ライフサイクル:** `.agents/skills/` は **Core（固定4本） / Project（成長・改善） / Temporary（卒業条件付き・削除前提）** の3区分で運用し、選択ノイズ防止のため総数を **5〜10 個以内** に保つ。
