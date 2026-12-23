# 0081. 新規チャットの URL でサンプルデータも指定できるようにする

- **状態**: 採用
- **日付**: 2026-12-22
- **関連**: [0069](./0069-text-presentation-mode.md)（文章で示すモード）、[0070](./0070-experiment-samples-with-saved-layout.md)（評価実験のサンプルと初期レイアウト）、[0072](./0072-study-record.md)（回答フォームと記録）

## 背景

評価実験では、参加者が表示モード（`ui` または `text`）とデータセット（セット X・Y・Z）の組ごとに新しいチャットを開く。これまで表示モードは `/chat/new?presentation=text` で指定できたが、データセットはチャット作成後に画面上で選ぶ必要があり、押し間違いの恐れがあった。

また、会話のみ（`text`）モードのチャットを開いたまま `ChatList` の「New」ボタンを押すと `/chat/new`（既定の `ui` モード）へ遷移してしまうほか、未ログインで `/chat/new?...` を開いたあとに新規登録（`/register`）へ移動すると元の遷移先（`state.from`）が失われていた。

## 決定

1. **`/chat/new?sample=<id>`（`?presentation=text&sample=<id>` 併用可）を受け付ける**。
   `useChatRoute` は新規チャット作成後に `/chat/:id` へ `location.state.initialSample` を渡して置換遷移する。`NetworkChatPage` はチャット情報の取得（`fetchChat`・`fetchMessages`）と SSE 接続（`isConnected`）がそろってから `loadSampleNetwork` を 1 回だけ呼び出し、直前に `location.state` を消す。
2. **認証遷移のあいだ `state.from` を引き継ぐ**。
   `ProtectedRoute` が保存する `state.from`（`pathname`・`search`・`hash`）を、`LoginPage` と `RegisterPage` の相互リンクおよびアカウント作成後のリダイレクトでも保持する。
3. **`ChatList` の「New」ボタンは現在の `presentation_mode` を引き継ぐ**。
   現在 `text` モードのチャットにいるときは `/chat/new?presentation=text` へ遷移する。

## 根拠

- **クエリパラメータを `/chat/:id` まで残さない理由**: ページ再読み込みや URL 共有のたびにサンプルの二重読み込みが起きるのを防ぐため、`location.state` に載せて消費後すぐ消す。
- **SSE 接続を待ってから読み込む理由**: `POST /api/chat/{id}/samples/{sample_id}` は SSE で `render_update` と完了通知を送るため、接続前に投げるとイベントを取りこぼす。
- **ホーム画面に新しい条件・データセット選択 UI を足さない理由**: 余計な操作や誤クリックを増やさず、実験者から配る URL だけで条件とデータセットを確実に固定するため。

## 帰結

- 無効な `sample` ID を指定した場合は、既存のバックエンド 404 とエラーバナーで扱う。
- 実装: `frontend/src/hooks/useChatRoute.js`、`frontend/src/hooks/useNetworkImport.js`、`frontend/src/pages/NetworkChatPage.jsx`、`frontend/src/components/ChatList.jsx`、`frontend/src/pages/LoginPage.jsx`、`frontend/src/pages/RegisterPage.jsx`。
