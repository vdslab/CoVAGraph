# 0068. 選択UIと調整パネルを文章で示すモードをチャットごとに選べるようにする

- **状態**: 採用
- **日付**: 2026-12-14
- **関連**: [0014](./0014-activation-survives-a-question.md)（回答で作業を再開する）、[0016](./0016-parameter-tuning.md)（調整パネル）、[0039](./0039-explicit-answers-and-held-messages.md)（質問中に書かれたメッセージ）、[0055](./0055-generative-panels-in-chat.md)、[0061](./0061-interaction-ui-inline-in-conversation.md)、[0065](./0065-usage-export.md)

## 背景

選択UI（`ask_user` の選択カード）と調整パネル（`offer_parameter_tuning`）の効果を、
同じモデル・同じデータを使った被験者内比較で確かめたい。比べたいのは
「構造化された UI で選ぶ」と「同じ候補を文章で示し、番号か文章で答える」の違いであり、
「確認する」と「確認しない」の違いではない。

ツールを隠し、プロンプトで「代わりに文章で尋ねよ」と指示する方法では、条件によって
システムプロンプトとツール集合が変わる。モデルが質問する頻度や候補の文面も条件ごとに
揺れるので、UI の効果と区別できなくなる。

## 決定

1. **チャットに `presentation_mode` を持たせる**。値は `ui`（既定）か `text`。
   チャットを作るときにだけ決め、メッセージが 1 件でもあるチャットでは変更を拒む。
   作成時に指定がなければ環境変数 `DEFAULT_PRESENTATION_MODE` を使い、それもなければ `ui` とする。
2. **モデル側は条件で何も変えない**。システムプロンプト、スキル、ツールの公開、hook、
   ツール結果は両条件で同じにする。モードはモデルに渡さない。
3. **`text` では、フロントが質問を番号付きの文章として描く**。`ask_user` の仕様
   （question、各欄の label、options の文言と順序）をそのまま使い、
   「番号か文章で答えてください」とだけ添える。レイアウトのサムネイル
   （`preview_layouts`）は構造化 UI の一部とみなし、出さない。回答は入力欄から受ける。
4. **番号を選択肢に対応づける処理は両モードに置く**。選択欄（select か multiselect）が
   1 つだけの質問に「2」や「1,3」と答えると、カードで選んだときと同じ値と同じ回答文になる。
   欄が複数ある質問、範囲外の番号、数字以外の文は、どちらのモードでも自由記述として受ける。
5. **`text` の調整パネルは、パネルと同じ情報を文章で示す**。各欄のラベル、引数名、
   現在値、範囲、両端の意味、推奨値とその理由を出す。値は入力欄で受け、
   モデルが `apply_parameter_tuning` で反映する。Apply ボタンと確定ボタンは出さない。
6. **入口は実験者だけが使う**。チャット作成の URL に `?presentation=text` を付けると、
   文章提示のチャットになる。画面にはヘッダーの小さな印だけを出し、切り替える操作は置かない。
7. **モードを記録に残す**。ターンのトレースと監査ログ、使用量の書き出し（0065）に
   `presentation_mode` を入れ、質問の回答経路（カード・番号・自由記述）と、
   調整パネルの提示・適用の回数も残す。

## 根拠

- **ツールを隠してプロンプトで代える案**は採らなかった。理由は背景に書いたとおりである。
- **環境変数だけで切り替える案**も採らなかった。1 つのスタックで両条件のチャットを並べて
  作れないからである。作成時の既定値としてだけ使う。
- **番号の対応づけを `text` だけに置く案**も採らなかった。入力欄から番号を打つ経路は
  `ui` にもある。同じ入力が条件によって別の意味になると、回答後の turn の入力がそろわない。
- 描き方をフロントで切り替えれば、保存されるメッセージと履歴は両条件で同じになる。
  `ask_user` の marker は履歴に入らないので、モデルが次の turn で見る文脈も変わらない。

## 帰結

- 不変条件: `presentation_mode` はモデルへの入力（システムプロンプト、ツール定義、ツール結果）
  を変えない。`backend/tests/test_presentation_mode.py` がこれを確かめる。
- 文章条件の調整は、毎回 LLM の turn を通る。この遅延とトークン量は条件の差として測る。
- 実装: `common/models.py`（`Chat.presentation_mode`）と Alembic の revision、
  `backend/app/schemas/chat.py`、`backend/app/services/chat_service.py`、
  `backend/app/services/llm/inputs.py`（番号の対応づけ）、`engine.py`・`service.py`・
  `hooks/builtin/audit.py`（記録）、`backend/app/services/usage_export.py`、
  `frontend/src/components/chat/ToolCall.jsx`、`InputRequestText.jsx`、`TuningText.jsx`、
  `frontend/src/hooks/useChatRoute.js`、`frontend/src/stores/chat/sessionSlice.js`。
