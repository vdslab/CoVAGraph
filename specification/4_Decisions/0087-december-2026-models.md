# 0087. Claude Sonnet 5.6、Fable 5.2 と DeepSeek V4.1 Flash を選べるようにする

- **状態**: 採用
- **日付**: 2026-12-24

## 背景

各社の公式ページ、Google Cloud の課金カタログ、実際の API 呼び出しで、選択肢にない新しいモデルを調べた。
Claude Sonnet 5.6 と Fable 5.2 は、Opus 5.6 と同じく、思考ブロックより前の `system`・`tools`・
`messages` が変わると既定で 400 を返す。DeepSeek は、ツール利用時に system prompt を省くよう
案内されているという理由で、ADR 0080 で対象から外していた。

## 決定

1. **Claude Sonnet 5.6 と Fable 5.2 を加え、ADR 0082 の `drop_block` を適用する。**
2. **DeepSeek V4.1 Flash 1017 を加える。** ADR 0080 の「対象に入れない」のうち、DeepSeek の分を
   置き換える。思考は `reasoning_effort` で有効にする。
3. **本番の初期許可リストには Sonnet 5.6 だけを加える。** 既定モデルは変えない。

## 根拠

- DeepSeek は、system prompt とツールを同時に渡しても、ツールを呼び、結果を受けて答えた。
- Fable 5.2 は単価が高く、送信内容を 30 日間保持するデータ共有も要るので、管理者が選んだときだけ使う。
- GPT-6.2 と 6.3 は加えない。OpenAI は、GPT-6.2 のツール呼び出しに Responses API が要ると案内しているが、
  本システムは Chat Completions を使う。API キーがなく、実機でも確かめられない。

## 帰結

- Sonnet 5.6 と Fable 5.2 は、プロジェクトで有効にしていないため、まだ実機で確かめていない。
- DeepSeek V4.1 Flash 1017 はプレビュー版で、提供が予告なく変わり得る。
