# ゆる旅プランナー (Trip Make)

「日程には余裕があるが、予算は抑えたい層」に向けた、**安さ優先・時間軸なしのゆるい旅行計画アプリ**です。
**Supabase クラウド同期**および **Streamlit Community Cloud** での公開に対応しており、計画ごとに発行される **計画ID（共有ID）** を共有することで複数人で閲覧・共同編集できます。

## 主な特徴

- **計画ID（共有ID）による複数人共同編集**
  - 旅行計画を1つ作成するごとに固有の 10桁の計画ID（例: `k9Qx2mP4vL`）が自動発行されます。
  - クラウド公開時は「その端末で作成した計画」または「計画ID / 共有URL（`?share=計画ID`）で開いた計画」だけが表示されるため、別グループの友人に他の旅行計画が見えることはありません。
  - 計画IDを共有されたメンバーは全員、日程候補・予約・Wish・予定ボード・写真・コラージュを閲覧・編集できます。
- **Supabase 同期 ＆ ローカル SQLite 両対応**
  - `SUPABASE_URL` と `SUPABASE_KEY` を設定すると Supabase（PostgreSQL + Supabase Storage）へリアルタイム保存されます。
  - 未設定時はローカル SQLite（`data/trip_make.db`）でそのまま動作し、後からサイドバーの「ローカルSQLiteをSupabaseへ同期」ボタン1つで既存データを Supabase にアップロードできます。
- **Streamlit Community Cloud 単体デプロイ対応**
  - `API_BASE_URL` 未設定時は FastAPI ルーターをアプリ内（in-process ASGI）で直接実行するため、別途バックエンドサーバーをホスティングする必要がありません。

---

## 1. Supabase のセットアップ手順

1. [Supabase](https://supabase.com/) で新規プロジェクトを作成します。
2. Supabase ダッシュボード左メニューの **SQL Editor** を開き、`supabase/schema.sql` の中身をすべて貼り付けて **Run** を押します。
   - これにより `trips`, `date_candidates`, `wish_items`, `bookings`, `photos`, `visited_regions` テーブル、RLSポリシー、および写真保存用の `trip-photos` Storageバケットが一括作成されます。
3. **Project Settings > API** から以下の2つを控えます。
   - **Project URL**（`https://xxxx.supabase.co`）
   - **API Key**（`anon` `public` キー、またはサーバー専用の `service_role` キー）

---

## 2. Streamlit Community Cloud へのデプロイ手順

1. このリポジトリを GitHub に push します（`.env` や `.streamlit/secrets.toml`、`data/` は `.gitignore` により除外されます）。
2. [Streamlit Community Cloud](https://share.streamlit.io/) にログインし、**Create app** を押します。
   - **Repository**: GitHub リポジトリを選択
   - **Branch**: `cloud`（または `main`）
   - **Main file path**: `streamlit_app.py`（`frontend/app.py` でも動作します）
3. **Advanced settings... > Secrets** に `.streamlit/secrets.toml.example` を参考に以下を入力します。

```toml
SUPABASE_URL = "https://YOUR_PROJECT_REF.supabase.co"
SUPABASE_KEY = "YOUR_SUPABASE_KEY"
SUPABASE_STORAGE_BUCKET = "trip-photos"
APP_PUBLIC_URL = "https://your-app-name.streamlit.app"
```

4. **Deploy!** を押すと公開完了です。

---

## 3. ローカルでの起動方法

```bash
# 仮想環境作成（Python 3.11）
/opt/homebrew/bin/python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt

# (任意) ローカルでも Supabase に繋ぐ場合は .env を作成
cp .env.example .env
# .env に SUPABASE_URL と SUPABASE_KEY を記入

# 方法A: Streamlit 単体起動（in-process モード）
.venv/bin/streamlit run streamlit_app.py

# 方法B: FastAPI(8000) + Streamlit(8501) 同時起動
./run.sh
```

## テスト実行

```bash
PYTHONPATH=. .venv/bin/pytest -v
```
