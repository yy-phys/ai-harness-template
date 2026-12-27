# AI駆動開発コア規約（Core Rules）

## 1. 優先順位・保護区分・ラチェット原則
- 優先順位は **`00` ＞ `10` ＞ `20`**。矛盾時は上位を優先する。
- **Core Rules（原則不変・編集禁止）:**
  - 対象: `.ai-rules/00-core-immutable.md`・`.agents/skills/architecture-evolution/SKILL.md`・`.agents/skills/harness-evolution/SKILL.md`・`.agents/skills/independent-evaluate/SKILL.md`・`scripts/sync-ai-rules.mjs`・`scripts/check-harness.mjs`・`scripts/check-harness.test.mjs`・`scripts/verify-task.mjs`・`scripts/verify-full.mjs`・`.githooks/pre-commit`・`AGENTS.md`（自動生成物）。
  - これらの直接編集、および `ALLOW_IMMUTABLE_EDIT=1` / `--no-verify` 等の保護迂回を禁止する。
- **自律完遂する領域（事前停止不要）:** 日常のスライス開発（`SPEC.md` 作成〜実装〜テスト〜E2E）、公開契約を壊さないリファクタリング・スライス分割、および**制約強化方向**の改善（`scripts/project-checks/*` や Linter 厳格化・Project/Temporary Skill の追加改善、`20-project-mutable.md` の整理・昇格）。
- **ハード停止条件（人間承認が必要）:** Core Rules 変更、既存ガード/チェック/Linter の**削除・緩和**、仕様変更なき既存テスト弱体化、`docs/PRODUCT_SPEC.md` の横断不変条件・権限・課金モデルの変更、Public API や共有UI/トークンの破壊的変更、不可逆操作（`.env`/鍵読取、破壊的Git操作、無断 `git push`、本番/クラウドCLI、課金/メール等の外部副作用）。停止時は**理由・影響範囲・案と代替案・戻し方**を簡潔に提示する。

## 2. Goal + Check 実行規律（Over-Testing 抑止・Outside Validation・Second Round）
- **Goal + Check で完遂:** 細かな手順確認で中断せず、最終目的（Goal）と検証条件（Check）を確認したうえでエンドツーエンドで完遂する。着手前は `docs/PRODUCT_SPEC.md`・`DESIGN.md`（配置時）・対象/類似スライス・共有領域を確認し既存流儀に合わせる。
- **検証上限（Over-Testing 抑止）:** 実装中の反復テストは変更対象の最小範囲を1回、完了前に第4章マトリクスの該当コマンドを1回実行する。既に通っているテストの再実行を繰り返さない。
- **自己採点禁止（Outside Validation）:** 合否は実テスト・E2E・ハーネスの終了コード `0` を根拠とする。大きな機能追加・構造改修・認証/DB変更・UI改修では `.agents/skills/independent-evaluate/SKILL.md` で実装文脈から切り離した独立評価を行う。大変更・初回構築時の標準順序: `verify:task --changed`（または `verify:full`）→ `e2e:screenshots`（UI変更時）→ Fresh Boot Smoke（起動/認証/DB/環境変更時）→ `independent-evaluate`（全生素材を一括投入）。
- **UI Second Round:** UI変更時は1周目で機能・E2E・a11yを通した後、Desktop/Mobile の実スクリーンショットを生素材として評価し、情報階層・余白・`DESIGN.md` トーン整合を引き上げる2周目を行う。

## 3. アーキテクチャ・仕様・コード不変条件
- **非中央集権 Living Spec:** `docs/PRODUCT_SPEC.md` は Why・中核データ不変条件・横断業務ルールのみ保持し、画面/スライス一覧の二重管理や技術規約は書かない。各スライスに `SPEC.md`（**目的・関連画面/公開API・観測可能な受け入れ基準 `AC-01`..・主要異常系**、上限50行。超過は分割サイン）を同居・最新化する。日常開発は対象スライス配下で完結させ、中央ファイルへの不要な同時編集を避ける。
- **Vertical Slice と Fail-Closed 境界:** 1機能＝1スライスで `10` 指定先へ近接配置し、他スライスは Public API（`publicApiFiles`）経由でのみ参照する。アプリ合成層への逆依存・スライス間循環依存・クライアントからの `server.ts` / `*.server.*` 参照を禁止する。
- **ドメイン整合性と単一更新入口:** 純粋計算・状態遷移は外部I/Oから分離しつつ、永続化・認可・テナント境界は実DB結合テストで検証する。中核データの状態変更は単一の更新入口へ集約し、不正状態を型・入口検証で表現不可能にする。
- **最小Diff・重複許容・共有責務:** 依頼範囲外は変えない。3スライス以上で重複した純粋補助は共有領域へ昇格（Rule of Three）。基礎可視コントロール・トークン・共通レイアウトのみ共有UIへ集約し、1機能固有UIはスライス内へ置く。UI実装前は `10` 指定の Web 標準ガイドを参照し、Baseline 内でネイティブ HTML/CSS を優先する。
- **例外・モック・テスト改変・エラー:** 型回避・Lint抑制・内部/DB/認可モック・期待値改変を原則禁止する。正当例外（外部API境界スタブ等）のみ `// harness-allow: <5文字以上の具体的な理由>` を付記し、不要分は削除する。例外は握りつぶさず PII を除外して記録・変換し、安定版パッケージのみ `10` のCLIで導入する。

## 4. 検証マトリクス・E2E下限・完了報告
- **検証マトリクス:**
  - 日常タスクの完了検証は原則 **`verify:task --changed`** を1回実行する（共有領域・認証・DB・設定等の全体対象変更は自動で `verify:full` へ昇格。リリース前や明示的全件確認時のみ `verify:full` を直接実行）。
  - 純粋計算のみ: `check:harness` → 静的検証 → 対象単体テスト
  - API / DB / 認可 / 状態遷移: 上記 ＋ **モックなしの実DB・実ハンドラ・実認可を通す結合テスト**（マイグレーション追加時は旧スキーマ＋既存データ適用テスト1件含む）
  - スライスUI・主要導線: `verify:task <slice>`（`check:harness` → 静的検証 → 対象テスト → 対象E2E＋スモークE2E）
  - 共有UI/レイアウト・認証/認可・DBスキーマ・完成・リリース前: `verify:full`（全テスト＋全E2E＋`10` の Web 標準監査〔有効時〕）
- **実ブラウザE2E下限:** UIなし専用スライスのみ `sdd.e2eExemptSlices` で除外可。主要導線・永続化・ネイティブUIは Desktop/Mobile 2ビューポート・a11y基準ロケータ（曖昧選択・固定待機禁止）・console/未処理例外/意図しない5xx検知・`@axe-core/playwright`（critical/serious 0件）・基礎セキュリティヘッダ/Cookieを検証する。マルチテーマ（Light/Dark 等）対応時は全テーマでスクリーンショット取得と切替後の計算済みスタイル（`getComputedStyle`）変化を検証し、Canvas/SVG 等の動的描画がある場合は要素存在だけでなく実描画（非空ピクセルや幾何要素）も検証する。初回構築および起動/環境変数/DB/認証変更時は、テスト用環境変数なしの素起動（`README.md` 手順で `/healthz`＋トップ/ログイン到達を確認する Fresh Boot Smoke）も実施する。
- **責務境界:** 汎用ハーネス（`scripts/check-harness.mjs`）は抽象検証に限定し、境界分離・テスト衛生・静的品質は採用言語のネイティブ機構/Linterを第一選択とする。それらが見ない層のみ `scripts/project-checks/*`（最小テスト併設）で補う。境界分離・認可・テスト衛生を担うネイティブ Linter ルールおよび `scripts/project-checks/*` には、意図的な違反を失敗させる**負の回帰テスト（1〜2件）**を併設し、設定のサイレント劣化を防ぐ。
- **完了報告:** 固定長文形式は不要。**変更概要・適用した検証結果（終了コード/件数）・仕様/設定同期・`harness-allow` 件数と理由・`fitness` の `[WARN]` 残存状況・学習メモ更新/機械化結果**（バグ修正・独立評価 `NEEDS_FIX`・想定外エラーがあった場合は再現性ある罠を `20-project-mutable.md` へ記録または機械化したか）を簡潔に示す。E2E未実行時は完了扱いにせず理由と未検証範囲を明記して停止する。

## 5. 継続進化（ハーネス・アーキテクチャ・Skills の代謝）
- **観測と自律昇格・剪定:** 検証ログは `.harness/metrics.jsonl` に自動蓄積される。初回遭遇の再現性ある罠・回避策は `.ai-rules/20-project-mutable.md`（上限50行）へ1〜3行追記し `node scripts/sync-ai-rules.mjs` で同期する（単発ミスは書かない）。再発する罠の機械化昇格と、不要になったルール・チェック・例外の剪定は `.agents/skills/harness-evolution/SKILL.md` に従う。
- **規模変化への適応:** `check:harness` の `fitness` 警告（スライス肥大・共有比率・昇格率・検証遅延・ホットスポット）発生時は `.agents/skills/architecture-evolution/SKILL.md` に従って段階最適化する。
- **Skills ライフサイクル:** `.agents/skills/` は **Core（固定） / Project（成長・改善） / Temporary（卒業条件付き・削除前提）** の3区分で運用し、選択ノイズ防止のため総数を **5〜10 個以内** に保つ。
