# 0076. 開発用に、画面の操作を WebMCP のツールとして公開する

- **状態**: 採用
- **日付**: 2026-12-17
- **関連**: [0016](./0016-parameter-tuning.md)（調整）、[0028](./0028-view-versions.md)（表示の版）、[0072](./0072-study-record.md)、[0075](./0075-turn-record-and-admin-view.md)（記録）

## 背景

画面の不具合を調べるとき、開発者の代わりにコーディングエージェントに画面を操作させたい。
今のエージェントはスクリーンショットと DOM のクリックで操作するため、遅く、壊れやすい。
「ターンが終わるまで待つ」「開いている質問に答える」といった、画面の状態に結びついた操作も
クリックの列でしか表せない。

WebMCP は、ページが自分の操作をツールとして登録し、ブラウザ経由でエージェントに渡す仕組みである。
Chrome のオリジントライアル中で、仕様は固まっていない。手元の Chrome 159 で
`--enable-features=WebMCP` を付けて確かめたところ、`document.modelContext` が
`registerTool`・`getTools`・`executeTool` を持ち、`registerTool(tool, { signal })` の
`signal` を中断すると登録が外れる。仕様案（2026-12-14）は別の名前（`window.toolManager`）を
挙げており、今後も変わりうる。

## 決定

1. **開発用に限って WebMCP のツールを登録する**。`VITE_WEBMCP=true` でビルドしたときだけで、
   既定では登録しない。ブラウザに `document.modelContext` がなければ何もしない。
2. **API に触れるのは `frontend/src/webmcp/modelContext.js` の 1 か所だけにする**。
   API の名前が変わったら、そこだけを直す。
3. **ツールは画面と同じ関数を呼ぶ**。送信は `chatStore.sendMessage`、質問への回答は選択カードと
   同じ内容と引数、調整は調整パネルと同じ API と後処理、表示の復元は `viewVersionStore.restore`
   を使う。別の近道を作ると、画面にしかない不具合をツールが素通りしてしまう。
4. **分析の機能そのものは公開しない**。分析はチャットに頼み、エージェントのツール（MCP）が行う。
   WebMCP のツールは、利用者が画面でできることと、画面の状態を読むことに限る。
5. **WebMCP から送ったものには印を付ける**。送信リクエストと調整の適用に `sent_via: "webmcp"`
   を付け、利用者のメッセージの `meta_data` と調整の履歴に残す。書き出し（ADR 0072）と
   管理者画面（ADR 0075）は、参加者の操作と区別できる。
6. **ターンの完了を待てるようにする**。送信と回答は、既定でターンが終わるまで待って返答を返す。

## 根拠

- **DOM の操作だけで済ませる案**は採らなかった。待ち合わせと状態の読み取りが画面の作りに依存し、
  表示を少し変えるたびに手順が壊れる。DOM の確認が要る不具合には、これまでどおり
  スクリーンショットを併用する。
- **バックエンドに操作用の API を足し、エージェントから直接呼ぶ案**は採らなかった。
  画面の状態（未送信のメッセージ、開いている質問、描画）を通らないので、画面の不具合を調べられない。
- **常に登録する案**は見送った。オリジントライアルの機能で、実験の参加者のブラウザに
  操作の入口を出す理由がない。
- **公開済みの React 用フックを使う案**は見送った。API が変わりうる段階で依存を増やすより、
  1 ファイルの薄い層のほうが追従しやすい。

## 帰結

- 不変条件: WebMCP のツールは、画面の操作と同じ関数を通る。新しい操作を足すときも同じとする。
- `sent_via` は印であり、権限ではない。サーバーはこの値で振る舞いを変えない。
- チャットの作成、サンプルの読み込み、表示の復元には印を付けない。実験の集計はメッセージと
  調整の変更だけを数えるためである。
- 使うには Chrome を `--enable-features=WebMCP` で起動する。Claude Code からは
  chrome-devtools-mcp を `--categoryExperimentalWebmcp` 付きで使う（`QUICKSTART.md`）。
- 実装: `frontend/src/webmcp/`、`backend/app/schemas/chat.py`、
  `backend/app/services/chat_service.py`、`backend/app/services/llm/tuning/pipeline.py`、
  `backend/app/services/study_export.py`。
