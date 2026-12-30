# 裁判傍聴タイムテーブル（公開版）

裁判所が公式に事前公開している期日（裁判員裁判・傍聴券が必要な注目事件・最高裁）を、
都道府県ごとの静的ページで日付順にまとめるサイトです。Firebase Hosting に置き、
Google検索に載る形（静的HTML＋sitemap.xml）にしています。

通常の裁判の全予定はネットに公開されていないため、載るのは事前公開されている期日だけです。
被告人の実名は掲載しません（罪名・事件番号まで）。

## 仕組み（AIトークンを使わない理由）

毎日AIが公式ページを読んで更新すると、トークンを大量に消費します。
この公開版の更新は、決定的なPythonスクリプトだけで完結します。AIは一切使いません。

```
毎日 JST 7:35頃（GitHub Actions）
  1. updater/update.py    公式62ソースを取得 → data/hearings.json に正規化
  2. generator/generate.py JSON → public/ に静的HTML生成（トップ＋47都道府県＋sitemap）
  3. Firebase Hosting へデプロイ
  4. data/hearings.json をリポジトリにコミット（次回の失敗時フォールバック用）
```

- `updater/update.py`: Python標準ライブラリのみ。裁判員裁判開廷期日情報（各地裁61ページ、
  最高裁含む）と傍聴券交付情報（全国一覧＋詳細）を取得します。1日1回の低頻度取得で、
  リクエスト間に1秒の間隔を入れ、User-Agentを明記しています。
  取得・解析に失敗したソースは前回データを保持し、全体が空になる場合や
  件数が前回の半分未満に減った場合は異常終了して、公開データを壊しません。
- `updater/prefectures.json`: 都道府県・裁判所・公式URLの一覧。
- `generator/generate.py`: Python標準ライブラリのみ。`public/index.html`（県を選ぶ入口＋直近の期日）、
  `public/pref/<slug>/index.html`（47都道府県）、`public/terms/index.html`
  （利用規約・プライバシー・運営者情報。運営者ヌマテラス、連絡はnoteプロフィールから。
  全ページのフッターからリンク）、`sitemap.xml`、`robots.txt`、`404.html` を生成します。
  各ページに title / description / canonical / OGP が入ります。
  サイトURLは環境変数 `SITE_BASE_URL` で指定します。
- `.github/workflows/update.yml`: 上記の日次実行とデプロイ。
- `firebase.json`: Hosting設定（キャッシュヘッダ含む）。

手元で試す場合:

```bash
python3 updater/update.py                 # 公式から取得して data/hearings.json を更新
SITE_BASE_URL=https://<プロジェクトID>.web.app python3 generator/generate.py
# public/ を任意の静的サーバーで開く。例: python3 -m http.server -d public 8000
```

## セットアップ手順（初回だけ、人間の作業）

### 1. GitHubリポジトリを作る

このフォルダをGitHubリポジトリとしてpushします（publicでもprivateでも動きます。
ただしGitHub Actionsの無料枠はpublicの方が大きいです）。

### 2. Firebaseプロジェクトを作る

1. [Firebaseコンソール](https://console.firebase.google.com/) で新規プロジェクトを作成
   （Spark無料プランで十分です。支払い情報は不要）。
2. プロジェクトIDを控えます。サイトURLは `https://<プロジェクトID>.web.app` になります。
   希望の名前が取れない場合は、取れたIDに合わせて次の変数を設定してください。

### 3. サービスアカウント鍵を発行してGitHubに登録する

1. Firebaseコンソール → プロジェクトの設定 → サービスアカウント → 「新しい秘密鍵の生成」で
   JSON鍵ファイルをダウンロードします。
2. GitHubリポジトリ → Settings → Secrets and variables → Actions:
   - Secrets に `FIREBASE_SERVICE_ACCOUNT` として、鍵JSONの中身をそのまま登録
   - Variables に `FIREBASE_PROJECT_ID`（プロジェクトID）と
     `SITE_BASE_URL`（`https://<プロジェクトID>.web.app`）を登録
3. 鍵ファイルは手元に残さず削除してください。**鍵やトークンの実値をコードやREADMEに書かないこと。**

### 4. 初回デプロイ

GitHubリポジトリ → Actions → 「裁判傍聴タイムテーブル 日次更新」→ Run workflow で手動実行し、
`https://<プロジェクトID>.web.app` が開けることを確認します。
以降は毎日 JST 7:35頃に自動で更新・デプロイされます。

### 5. Google検索に載せる（Search Console）

1. [Google Search Console](https://search.google.com/search-console/) に
   `https://<プロジェクトID>.web.app` をURLプレフィックスで登録します。
2. 所有権の確認は、HTMLファイルのアップロードかHTMLタグで行います
   （タグの場合は `generator/generate.py` の `<head>` に追加して再生成・再デプロイ）。
3. サイトマップに `sitemap.xml` を送信します。
4. 検索結果に出るまで数日〜数週間かかることがあります。トップページの
   「URL検査 → インデックス登録をリクエスト」も併せて行うと早い場合があります。

## 壊れた場合の直し方

- **Actionsが失敗する**: Actionsのログでどのステップか確認します。
  updaterが「件数が半減」と言って止まった場合は、公式ページの形式が変わった可能性が高いです。
  その場合はデプロイされず、公開中のサイトは前回のまま残ります（壊れません）。
  直し方は、形式が変わった裁判所のページを見て `updater/update.py` の解析を直すことです。
  ここだけは人（またはAI）の作業が要りますが、毎日ではなく形式変更時だけです。
- **特定の県だけ古い**: その裁判所のページ取得に失敗し、前回データが保持されています。
  ログの `NG` 行と `data/hearings.json` の `sourcesFailed` を見てください。
- **期日が間違っている**: 出典は裁判所公式ページです。公式側の変更・取消が反映されるのは
  翌朝の更新です。サイトには最終確認日時と公式リンクを表示しています。
- **デプロイだけ失敗する**: Secretsの鍵とVariablesのプロジェクトIDを確認してください。
  鍵を再発行したらSecretsも差し替えます。

## 注意

- 取得は1日1回を想定しています。頻度を上げないでください（裁判所サイトへの負荷配慮）。
- 期日・法廷・集合時刻は変更や取消のことがあります。サイトにも明記していますが、
  傍聴に行く人は出発前に公式ページで確認する前提です。
- 性犯罪被害者が特定される情報や少年事件は扱いません。
