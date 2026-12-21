# muse-cord gadgetモード（自宅Docker）

監視役を自宅のDocker Desktopで常駐させ、判断は公式Gadget SDK経由で
Museに投げる構成。VM入れ替えで監視役が落ちなくなり、Botトークンも
家の中に置ける。自宅サーバーがある人向けの上級モード。

## 前提

- Docker Desktop（Windows + WSL2）
- Gadget SDKのペアリング。初回だけBluetooth LEが必要
- ペアリング状態（`/var/lib/musegadget`）はMuseへの鍵そのもの。
  ボリュームの置き場所と権限に注意する

## ペアリング（Raspberry Piがある場合・推奨、2026-12-21公式確認）

公式の想定機材そのものなので、Windows/WSL経由より確実。
対応モデルは 3B+ / 4 / 5 / Zero 2 W / Zero W（Zero Wは32bit版
Raspberry Pi OS）。OSは Raspberry Pi OS Bullseye以降だが、Bullseyeは
証明書まわりで追加作業が要る場合があるので、Bookworm以降を
新規に入れる方が楽。Python 3.9以降、sudoできるアカウントが前提。

1. gadgets.muse.ai（Account > SDK tokens）でSDKトークンを発行する
2. Pi上で公式インストーラを実行する（中身を読んでから）

   ```bash
   curl -fsSL https://raw.githubusercontent.com/meta/muse-gadget-sdk/main/linux/install.sh -o install.sh
   less install.sh
   bash install.sh --sdk-token mgst_…
   ```

   Museに渡すアカウントを絞りたい場合は `--run-as <sudoなしのユーザー>`。
   Museはそのアカウントの権限でコマンド実行できる点に注意
3. インストーラがペアリングを開いたら（10分間）、スマホのMuseアプリで
   Settings > Devices > Developer mode の Allow community devices を
   有効化し、Add Device から `MuseGadgetXXXXXX` を追加する。
   Wi-Fiを聞かれたら表示されたネットワークを選ぶ（パスワード不要）
4. `sudo musegadget doctor` と `sudo musegadget info` で確認する

その後の置き場所は2通り。

- **Piに監視役も常駐させる**: 状態コピーが不要で一番単純。
  Piを常時起動しておく必要がある
- **ペアリングだけPi、常駐はDocker**: `/var/lib/musegadget` を
  Dockerボリュームへコピーする（公式もBluetoothなし機への
  状態コピーを案内している）。同じ状態を2か所で同時に動かさないこと。
  コピー後はPi側の musegadget サービスを止める

公式: https://github.com/meta/muse-gadget-sdk/blob/main/linux/README.md

## ペアリング（Windowsの場合、2026-12-21調査）

**コンテナの中でbluetoothdは動かさない。** カーネルはBluetoothソケットを
初期ネットワーク名前空間でしか許可せず、Docker DesktopのWSL2でも
`bluetoothd` は `Failed to access management interface` で落ちる
（--privileged --net=host でも同じ。実機確認済み）。
bluetoothdはWSLディストリ側（ホスト側）で動かし、コンテナは
ペアリング済み状態だけを受け取る。

1. Ubuntu等のWSL2ディストリを入れる（docker-desktopディストリは
   通常のディストリではないので使わない）。systemdを有効化する
2. `Get-PnpDevice -Class Bluetooth` でアダプタがUSB接続か確認
   （例: Intel AX201 = `USB\VID_8087&PID_0026`）
3. usbipd-win でアダプタをWSL2に attach する
   （その間Windows側のBluetoothは使えない。終わったら detach）
4. WSL側で `sudo modprobe btusb`（自動で読まれないことがある。
   読まれると `/sys/class/bluetooth/hci0` が出る）
5. ファームウェア注意: WSL2カーネルはディストリの `/lib/firmware`
   を見ない。Intel AX201等は `intel/ibt-*.sfi/.ddc` が要るので、
   ファームウェアを `/mnt/wsl/firmware/intel/` にコピーし、
   `/sys/module/firmware_class/parameters/path` に `/mnt/wsl/firmware`
   を書いてから btusb を読み直す。`dmesg | grep -i bluetooth` で
   firmware load失敗が出ていないか確認する
   （参考: https://blueferry.weirdware.io/docs/en/user/wsl2/ ）
6. WSL側に bluez を入れ、`systemctl enable --now bluetooth`、
   `bluetoothctl show` でコントローラが見えることを確認
7. 公式インストーラで musegadget を入れ、SDKトークン
   （gadgets.muse.ai で発行）でペアリングする。
   スマホのMuseアプリで承認（Settings > Devices > Developer mode で
   Allow community devices を有効化してから Add Device）。
   ペアリング開放は10分間
   （公式: https://github.com/meta/muse-gadget-sdk/blob/main/linux/README.md ）
8. ペアリング後はBluetooth不要。usbipd detach してよい。
   `/var/lib/musegadget` をDockerボリュームへコピーし、
   コンテナ側では `musegadget run` 相当を常駐させる

注意: 内蔵Intel AX200系をUSB/IP越しに使うと、ペアリング中に
ファームウェア障害（`hci0: Invalid exception type`）が出た報告がある。
失敗したらUSBドングル型アダプタか、Bluetoothのある別Linux機で
ペアリングして状態をコピーする方が確実。

## 起動

1. Discord側の準備は通常モードと同じ（../SETUP.md）
2. `.env.example` を `.env` にコピーし、botトークン等を書く
   （トークンはチャットに貼らず、直接 `.env` に書く。
   `.env` はGitに上げない・共有しない）
3. 判断専用のサイドチャットを作り、そのUUIDを `.env` の
   `MUSE_SESSION_ID` に書く（空なら自動で新規作成）
4. `docker compose up -d --build`

## 注意

- musegadgetのインストール方法は公式ドキュメントに従うこと。
  Dockerfile内の取得手順は要確認
- 判断セッションはDiscord専用に分ける。私的情報を出さない指示は
  プロンプト側（monitor_gadget.py）に入っている

## Docker単体テスト（監視役を移す前に）

Discord監視役を移す前に、コンテナのmusegadgetだけで
Museに届くか確認する。

1. 状態フォルダの場所を `.env` に書く
   （例: `MUSEGADGET_STATE_DIR=./person-a/musegadget-state`）
2. ビルドして、musegadgetだけ起動する

```powershell
docker compose build
docker compose run --rm --entrypoint musegadget muse-cord info
```

`paired: yes` が出れば状態は読めている。次に送信テスト。
`musegadget run` を常駐させた状態で別ターミナルから送る必要が
あるため、テスト用に2つ起動する。

```powershell
docker compose run --rm --entrypoint musegadget muse-cord run --run-as root
```

別ターミナルで:

```powershell
docker compose exec muse-cord musegadget send-user-msg --session-id <UUID> --wait 60 "dockerテスト"
```

届いたらCtrl+Cで止める。ここまで通れば、監視役の移行に進める。

## 判断チャットの通知について

判断サイドチャットはアーカイブ状態では使えない
（2026-12-21確認: `read_only_session` で送信が409になる）。
通知を減らしたい場合は、バッチ間隔を長くする
（`MUSE_CORD_BATCH_SECONDS`）、メンション/ウェイクワード中心に
絞る、アプリ側にチャット単位のミュートがあれば使う、のいずれか。
