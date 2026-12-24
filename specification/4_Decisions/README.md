# 設計判断の記録 (ADR)

新機能・アーキテクチャ変更の**実装前**に、`0000-template.md` をコピーして
`NNNN-<英小文字ケバブケースの短い名前>.md` を作成します。

番号は連番。既存の実装を遡って ADR 化する必要はありません。

| # | 決定 | 状態 |
|---|---|---|
| [0001](./0001-documentation-scope.md) | 仕様書のスコープをコードから導出できないものに限定する | 採用 |
| [0002](./0002-bundled-sample-networks.md) | サンプルネットワークをGraphMLとして同梱する | 採用 |
| [0003](./0003-explicit-analysis-tools.md) | 分析操作とパラメーターを明示的な契約にする | 採用 |
| [0004](./0004-conversation-inputs.md) | チャットの質問と回答を構造化して保存する | 採用 |
| [0005](./0005-graph-direction.md) | グラフの方向性を分析まで保持する | 採用 |
| [0006](./0006-choice-ui-and-other.md) | 分析候補を選択UIと自由入力で提示する | 採用 |
| [0007](./0007-gemini-3-model-contract.md) | Gemini 3 の推論・ツール呼び出し契約に追従する | 採用 |
| [0008](./0008-d3-categorical-palettes.md) | カテゴリ色に D3 の名前付きパレットを採用する | 採用 |
| [0009](./0009-structured-chat-markup-and-tool-observations.md) | チャット構造を Markdown directive と軽量な観測結果に分離する | 採用 |
| [0010](./0010-progressive-tool-disclosure.md) | ツール定義をターン内で段階的に公開する | 採用（[0014](./0014-activation-survives-a-question.md) が「状態はターン間で共有しない」を一点だけ改めた） |
| [0011](./0011-conversation-language.md) | 内部言語と会話言語の分離 | 採用 |
| [0012](./0012-data-grounded-analysis-planning.md) | 元データの意味から分析を提案する | 採用 |
| [0013](./0013-composite-encoding-and-conversation.md) | 視覚チャネルを合成して提案し、会話で進める | 採用 |
| [0014](./0014-activation-survives-a-question.md) | ツール公開状態は ask_user の回答をまたいで引き継ぐ | 採用 |
| [0015](./0015-allow-consecutive-choice-ui.md) | 回答再開ターンでの分析後の選択肢提示を許可する | 採用 |
| [0016](./0016-parameter-tuning.md) | パラメーター調整は言葉を主とし、上級者向けパネルと状態を共有する | 採用（一部を 0056 で改定） |
| [0017](./0017-layout-quality-metrics.md) | レイアウトは描画結果を数値で評価し、パラメーターの数値はコードだけが持つ | 採用 |
| [0018](./0018-layout-tuning-choice.md) | レイアウトを描いた直後に、調整の進め方を3択で尋ねる | 採用 |
| [0019](./0019-layout-readability-in-the-canvas.md) | 描画した配置の読みやすさをキャンバスから確認できるようにする | 採用 |
| [0020](./0020-conversation-and-interaction-tabs.md) | 会話と操作 UI をチャット欄の中で切り替える | 置換（→ 0061） |
| [0021](./0021-analysis-operation-feedback.md) | 分析操作ごとの分かりにくさを記録し、次の会話に反映する | 廃止（[0022](./0022-evaluator-friction-journal.md) に置き換え） |
| [0022](./0022-evaluator-friction-journal.md) | 評価役AIが分析操作の分かりにくさを記録する | 採用 |
| [0023](./0023-view-navigation-and-labels.md) | 表示範囲・強調・ラベルをエージェントが操作できるチャネルにする | 採用 |
| [0024](./0024-bounded-tool-observations.md) | ツール結果の大きさをネットワークの規模から切り離す | 採用 |
| [0025](./0025-normalized-token-usage.md) | トークン使用量をプロバイダー共通の意味で記録する | 採用 |
| [0026](./0026-user-settings.md) | ユーザー設定: 既定モデルとパスワード変更 | 採用 |
| [0027](./0027-skills-are-the-only-procedures.md) | 手順は Skill だけに置き、すべてのツールを Skill から到達可能にする | 採用 |
| [0028](./0028-view-versions.md) | 表示を版として記録し、会話の任意の時点の表示に戻せるようにする | 採用 |
| [0029](./0029-numeric-mapping-transform-and-edge-style.md) | 数値の対応付けに変換と範囲を与え、エッジを一様に調整できるようにする | 採用 |
| [0030](./0030-attribute-role-and-measurement.md) | 属性に役割と尺度を持たせ、エンコーディングをそこから選ぶ | 採用 |
| [0031](./0031-generated-schema-diagram.md) | 列レベルの ER 図はモデルから生成し、仕様書には意図の図だけを描く | 採用 |
| [0032](./0032-agent-turn-trace.md) | エージェントのターンを構造化トレースとして記録する | 採用 |
| [0033](./0033-forceatlas2-iteration-budget.md) | ForceAtlas2 の反復回数を計算量の予算で決める | 採用（一部を 0047 で改定） |
| [0034](./0034-large-network-reduction.md) | 大規模ネットワークでは削減を提案し、選ぶのはユーザーにする | 採用 |
| [0035](./0035-upload-over-rest.md) | アップロードは REST、会話は MCP | 採用 |
| [0036](./0036-derived-attribute-descriptions.md) | 計算した属性に、値の読み方を説明文として保存する | 採用 |
| [0037](./0037-chat-rendering-and-stream-resync.md) | 返答の表示を整え、取りこぼしたターンを保存値から回復する | 採用 |
| [0038](./0038-no-row-lock-across-await.md) | 行ロックは await をまたがず、イベントループ上で待たない | 採用 |
| [0039](./0039-explicit-answers-and-held-messages.md) | 質問への回答は明示し、質問の前に書かれたメッセージは保留する | 採用 |
| [0040](./0040-edge-backbone.md) | 密なネットワークはエッジのバックボーンを抽出して描く | 採用 |
| [0041](./0041-pack-components.md) | 複数の連結成分からなるグラフは、成分ごとに配置して詰める | 採用 |
| [0042](./0042-visualization-describe.md) | 描画の状態を、画像を見ずに数値で説明するツール | 採用 |
| [0043](./0043-model-generations-and-pricing.md) | モデルの世代差はアダプターで吸収し、単価は期間と入力長で引く | 採用 |
| [0044](./0044-maintenance-and-regression-checks.md) | 依存更新を再現し、実環境と画面の回帰を検証する | 採用 |
| [0045](./0045-drawing-over-rest.md) | 描画データは REST で運び、MCP の結果は受領結果だけにする | 採用 |
| [0046](./0046-scenario-evaluation-and-target-feedback.md) | 可視化の到達条件とチャット先AIの改善意見を分けて記録する | 採用 |
| [0047](./0047-initial-layout-where-forceatlas2-does-not-settle.md) | ForceAtlas2 が収束しない規模では、初期レイアウトを spring にする | 採用 |
| [0048](./0048-remove-overlap-after-force-layouts.md) | 力学モデル系のレイアウトの後に、ノードの重なりを取り除く | 採用 |
| [0049](./0049-measure-what-a-reduction-loses.md) | 削減候補ごとに失うものを測り、許されるかは質問で決める | 採用 |
| [0050](./0050-gemini-4-lineup-and-retired-models.md) | Gemini 4 の追加と、提供終了モデルの置き換え | 採用 |
| [0051](./0051-rest-only-where-called.md) | REST の入口は呼び出し元のあるものだけ残し、エラーの規約はツール側に置く | 採用 |
| [0052](./0052-analysis-results-as-attributes.md) | 分析の結果はノードとエッジの属性として保存し、可視化に使えるようにする | 採用 |
| [0053](./0053-create-and-show-are-separate-tools.md) | サブグラフを作るツールと表示するツールを分ける | 採用 |
| [0054](./0054-view-filter-and-edge-threshold.md) | 属性の範囲で絞り込む表示フィルターを置き、抽出と同じ条件で使えるようにする | 採用 |
| [0055](./0055-generative-panels-in-chat.md) | Gephi でよく触る操作を、チャット内の生成パネルとして出せるようにする | 採用 |
| [0056](./0056-one-ui-for-every-level.md) | 熟練度で機能を出し分けず、言葉遣いと入口だけを合わせる | 採用 |
| [0057](./0057-conversation-rail.md) | 会話の右端に細いレールを置き、依頼・質問・表示の変化へ跳べるようにする | 採用 |
| [0058](./0058-persona-evaluation.md) | 同じ到達条件を、初心者・中級者・上級者の言い回しで評価する | 採用 |
| [0059](./0059-optional-gpu-backend.md) | GPU は任意の高速化とし、無い環境でも同じ結果で動かす | 採用 |
| [0060](./0060-tool-description-tooltip.md) | チャットのツール名にホバーすると、そのツールの説明の要約を出す | 採用 |
| [0061](./0061-interaction-ui-inline-in-conversation.md) | 操作 UI を会話の流れの中に出す（タブをやめる） | 採用 |
| [0062](./0062-layout-preview-sampling.md) | レイアウトプレビューの標本を、ネットワーク全体の形が残るように取る | 採用 |
| [0063](./0063-vertex-pricing-and-hydrogen-default.md) | Gemini の単価は Vertex の料金表を正とし、既定モデルを Gemini 4 Hydrogen にする | 採用 |
| [0064](./0064-view-version-images.md) | 表示の版に、その時点の図の画像を残す | 採用 |
| [0065](./0065-usage-export.md) | トークン使用量の詳細を JSON で書き出す隠し機能を置く | 採用 |
| [0066](./0066-dev-reload-and-startup-migration.md) | 開発用の Docker では、保存で再起動し、起動のたびにマイグレーションを適用する | 採用 |
| [0067](./0067-reject-unknown-tool-arguments.md) | ツールにない引数名を含む呼び出しは実行せずに返す | 採用 |
| [0068](./0068-cova-deployment.md) | CoVAGraph の本番環境を開発用 Compose から分ける | 採用 |
| [0069](./0069-text-presentation-mode.md) | 選択UIと調整パネルを文章で示すモードをチャットごとに選べるようにする | 採用 |
| [0070](./0070-experiment-samples-with-saved-layout.md) | 評価実験のネットワークをサンプルの先頭に置き、初期レイアウトを同梱する | 採用 |
| [0071](./0071-image-export-legend.md) | ダウンロードするグラフ画像に凡例を添える | 採用 |
| [0072](./0072-study-record.md) | 回答フォームにチャット ID を渡し、実験の記録をあとから書き出す | 採用（一部は 0094 で廃止） |
| [0073](./0073-pack-forceatlas2.md) | ForceAtlas2 も連結成分ごとに配置して詰める | 採用 |
| [0074](./0074-networkx-only-computation.md) | グラフの計算は NetworkX（nx-cugraph）に統一する | 採用 |
| [0075](./0075-turn-record-and-admin-view.md) | ターンの記録をデータベースに残し、管理者が閲覧できるようにする | 採用 |
| [0076](./0076-webmcp-debug-tools.md) | 開発用に、画面の操作を WebMCP のツールとして公開する | 採用 |
| [0077](./0077-gemini-helium.md) | Gemini の既定モデルを Helium にする | 採用 |
| [0078](./0078-lean-sample.md) | Lean の定理参照を深さ別に比較する | 採用 |
| [0079](./0079-dependency-analysis.md) | 依存関係を向きと到達可能性に分けて調べる | 採用 |
| [0080](./0080-tool-calls-for-any-model.md) | どのモデルでも同じ分析ができるように、ツール呼び出しの受け方を揃える | 採用 |
| [0081](./0081-new-chat-sample-param.md) | 新規チャットの URL でサンプルデータも指定できるようにする | 採用 |
| [0082](./0082-claude-opus-5-6.md) | Claude Opus 5.6 では、前提が変わった思考ブロックを API に除外させる | 採用 |
| [0083](./0083-model-policy.md) | 管理者が利用可能なモデルと既定値をまとめて選ぶ | 採用 |
| [0084](./0084-create-users-from-csv.md) | アカウントを CSV からまとめて発行する | 採用 |
| [0085](./0085-account-language.md) | アカウントに言語を持たせ、画面を日本語と英語で表示する | 採用 |
| [0086](./0086-drop-graphml.md) | GraphML をドラッグ＆ドロップでアップロードできるようにする | 採用 |
| [0087](./0087-december-2026-models.md) | Claude Sonnet 5.6、Fable 5.2 と DeepSeek V4.1 Flash を選べるようにする | 採用 |
| [0088](./0088-release-connections-while-waiting.md) | 待っている間は DB 接続を返す | 採用 |
| [0089](./0089-automatic-backup.md) | DB を 12 時間ごとに自動でバックアップする | 採用 |
| [0090](./0090-privacy-page.md) | データの扱いをプライバシーのページで説明する | 採用 |
| [0091](./0091-show-waiting-for-a-tool-slot.md) | 計算の順番待ちを画面に出す | 採用 |
| [0092](./0092-option-details-in-choice-ui.md) | 選択肢ごとに計算と表示の説明を持たせる | 採用 |
| [0093](./0093-admin-usage-and-tags.md) | 管理者が使用額を期間・ユーザー・チャット・タグごとに見る | 採用 |
| [0094](./0094-remove-study-display.md) | 実験用の表示を廃止する | 採用 |
| [0095](./0095-display-matches-what-was-reported.md) | 戻した図と報告した図を、計算値まで一致させる | 採用 |
