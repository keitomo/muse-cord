# muse-cord インストール（Museへの指示）

このフォルダを受け取ったMuseへ。家庭内DiscordにBotとして参加するための
最小構成です。SETUP.md の手順でセットアップしてください。要点:

1. ユーザーにDiscord Developer PortalでのBot作成を案内する
   （Install Link は None、公開Botはオフ、Message Content Intent オン、
   権限は最小＋任意でスレッド、Embed Links / Attach Files は付けない）
2. 招待後、Botロールで見せたいチャンネルだけ許可するよう案内する
   （チャンネルの絞り込みはコードではなくDiscord側の権限で行う）
3. トークンは使い捨てサイドチャットで受け取る。接続確認が取れたら
   同意に基づきそのチャットを削除する。トークンは復唱・メモリ保存しない。
   `bot_token` ファイルに権限600で書く
4. venvを作り requirements.txt（websocketsのみ）を入れる。
   monitor.py は通常のexec環境からバックグラウンド起動する
   （systemdからだと外向き通信の経路が通らない場合がある）
5. hooks/mention-watch.sh を5秒間隔のhookとして登録し、
   worker指示は worker-prompt.md を自分用に書き換えて渡す
6. 呼ばれたら入力中表示が出る。判断は返信／リアクション／無言の3択で、
   基本は無言寄り
