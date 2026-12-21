# muse-cord セットアップ

Muse完結のVM常駐方式。監視役がDiscordに常時接続し、hookが新着のときだけ
Museを起こす。チャンネルの絞り込みはDiscord側のロール権限で行う。

## 1. DiscordでBotを作る（あなたの作業）

1. https://discord.com/developers/applications で New Application
2. 左メニュー Installation → Install Link を **None** にして保存
   （誰でも招待できる公開リンクを作らない）
3. 左メニュー Bot → **公開Bot（Public Bot）をオフ** にする
   （オフにすると招待できるのは自分だけ。配布は各自がBotを作る形なので問題ない）
4. 同じBot画面で **Message Content Intent** をオンにして保存
5. Reset Token でトークンをコピー
   （まだ貼らない。手順4の専用チャットで貼る）
6. 左メニュー OAuth2 → URL Generator で scope `bot` を選び、
   権限は次だけにチェックする
   - View Channels / Send Messages / Read Message History / Add Reactions
   - 任意: Create Public Threads / Send Messages in Threads
   （権限値 68672、スレッド込み 309237713984）
   - Embed Links / Attach Files は付けない。画像送信は将来、
     監視役側で送信元フォルダを限定してから解禁する
7. 生成されたURLを開いて、家庭内サーバーに招待する

## 2. ロールでチャンネルを絞る（あなたの作業）

1. サーバー設定 → ロールに、Bot専用ロールが自動で増えているのを確認
2. 見せたくないチャンネル／カテゴリで、そのロールに
   「チャンネルを見る」を拒否に上書きする
3. 見せたいチャンネルだけ許可する
   （プライベートチャンネル＋Botロール追加が一番確実）

## 3. Muse側の準備（Museの作業）

- `pip install -r requirements.txt`（websocketsのみ、バージョン固定）
- `monitor.py` をsystemdサービスとして常駐させる
  （`muse-cord.service` 参照。VM置換後の復旧はhookのwatchdogで担保する）
- `hooks/mention-watch.sh` を5秒間隔のhookとして登録する
- worker指示は `worker-prompt.md`

## 4. トークンを渡す（配布時の標準フロー）

トークンをメインの会話ログに残さないため、使い捨てサイドチャットを使う。

1. Museがセットアップ専用サイドチャットを作る
   （名前は「muse-cord セットアップ」など。contextは fresh）
2. Museがそのチャットで、トークンを貼るよう促す。あわせて
   「接続確認が取れたら、このチャットごと削除していい？」と明示の同意を取る
   （チャット削除はユーザーの明示同意が必須）
3. ユーザーがトークンを貼る。Museはトークンを復唱・引用・メモリ保存しない
4. Museが `bot_token` ファイル（権限600）に書き、監視役を起動する
5. Gatewayの READY（Bot名とID）で接続確認を取る
6. 確認が取れたら、Museがそのサイドチャットを削除する
   （`chat.delete`。削除できなかった場合はユーザーに手動削除を頼む）
7. メインのチャットには「接続できた」ことだけを報告する

- Botは弱い権限だけなので、万一漏れても被害は見えるチャンネルの範囲内。
  漏れたらDeveloper PortalでReset Tokenすれば即無効化できる

## トラブルシュート

- 返信が来ない: `data/monitor.log`（readyがあるか）、`data/heartbeat`
  （3分以上止まってたら監視役が落ちてる）、`data/queue.json`
  （未処理が溜まってないか、リースが詰まってないか）を確認する
- 判断セッションが詰まる: キュー項目のリースは10分で切れて再試行される。
  繰り返す場合はworker指示を短くし、履歴件数を減らす
- 監視役の再起動: 既存プロセスを止めてから通常のexec環境で
  `.venv/bin/python -u monitor.py` をバックグラウンド起動する
  （systemdからだと外向き通信の経路が通らない場合がある）

## 5. 動作確認

- テストチャンネルで自分のMuseの名前で呼んでと呼んで反応を見る
- 通常発言では30秒まとめてから判断する。無言も正常動作
