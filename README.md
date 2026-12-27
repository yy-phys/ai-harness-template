<!-- INIT_REQUIRED -->
# AI-Driven App Template

言語・フレームワーク非依存・マルチプロファイル（`web-ui` / `backend-api` / `cli-tool`）対応の開発テンプレートです。**Python 3.9+ 標準ライブラリのみ（ゼロ依存）・POSIX 前提**の薄い汎用ハーネスと、独立評価・自律進化・規模適応のための 4 つの Core Skills を備え、Node.js を必須とせずに個人小規模から業務中規模まで継続開発できます。

> 本 `README.md` はテンプレート導入用の最小クイックスタートです。初回ブートストラップ完了時に**開発対象プロジェクト向けの説明書（概要・起動/実行方法・検証コマンド）へ書き換え**られます。設計思想・ハーネス仕様・保守手順は [docs/TEMPLATE_GUIDE.md](docs/TEMPLATE_GUIDE.md) を参照してください。

---

## クイックスタート（3ステップ）

### 1. テンプレートからリポジトリを作成してクローン
GitHub の **「Use this template」→「Create a new repository」** から新規リポジトリを作成し、クローンします。

```bash
git clone git@github.com:<your-name>/<new-app>.git
cd <new-app>
```

> 直接このテンプレートをクローンした場合は `rm -rf .git && git init -b main` で履歴を初期化してから進めてください。

### 2. AIエージェントに初回ブートストラップ〜スキャフォールディングを依頼
クローンしたリポジトリを AI エージェントで開き、最初のプロンプトで次を指示します。

```text
BOOTSTRAP.md を読み込み、手順に沿って初回設定とプロジェクト土台のスキャフォールディングを進めてください。
```

プロファイル（`web-ui` / `backend-api` / `cli-tool`）と技術スタックを1往復で合意し、設定確定・Gitフック有効化・`AGENTS.md` 生成・土台と外部境界 E2E 基盤の初期化までを一貫して進められます（`AGENTS.md` 非自動読込エージェントでは `@AGENTS.md` を参照する1行の入口ファイルを追加）。

### 3. 差分を確認して初回コミット＆開発開始
AI の完了報告と `git diff` を確認し、問題なければコミット＆push して機能開発を開始します。

```bash
git status
git diff
git add -A && git commit -m "chore: bootstrap and scaffold project"
git push -u origin main
```

---

## テンプレート保守・詳細ドキュメント
- 動作前提: **POSIX 環境（Linux / macOS / WSL）＋ Python 3.9+（標準ライブラリのみ・Node.js 不要）**
- 構成特徴: Goal + Check 型の薄い `AGENTS.md`・7ステージ抽象ハーネス（`scripts/harness/` モジュール分割）・`.harness/metrics.jsonl` 生テレメトリ・`.agents/skills/`（Core Skills 4本：`architecture-evolution` / `harness-evolution` / `independent-evaluate` / `web-ui-quality`）
- 設計思想・ファイル構成・ハーネス仕様・保守手順: [docs/TEMPLATE_GUIDE.md](docs/TEMPLATE_GUIDE.md)
- ハーネス自己テスト実行: `python3 -m unittest discover -s scripts/tests -p "test_*.py" -v`
