# Gadget SDK ペアリング手順（Windows + WSL2）

Windowsには公式SDKが無い（Linux / ESP32のみ）ため、ペアリングだけ
WSL2のUbuntuで行い、ペアリング状態をWindows側に移してWSL環境は
消す手順。2026-12-21に実機（Intel AX201）で確認済み。

前提:

- Windows 11 + Docker Desktop（WSL2）
- usbipd-win（確認時 5.3.0）
- BluetoothアダプタがUSB接続であること
  （PowerShell: `Get-PnpDevice -Class Bluetooth` で
  `USB\VID_xxxx&PID_xxxx` 形式か確認。Intel AX201 = `8087:0026`）
- スマホのMuseアプリ

注意: コンテナの中でbluetoothdは動かない（カーネルがBluetooth
ソケットを初期ネットワーク名前空間でしか許可しない）。
ペアリングは必ずWSLディストリ側で行う。

## 安全のための約束（先に読む）

- この手順で作るUbuntuは**ペアリング専用の使い捨て環境**。
  普段使うWSL環境や、他のデータがある環境ではやらない。
  インストーラを入れると、MuseがそのUbuntuのアカウント権限
  （sudo含む）で何でもできるようになるため
- SDKトークンとペアリング状態は**鍵**。チャット・SNS・Git・
  スクリーンショットに出さない。人に渡さない。
  クラウド同期フォルダ（OneDrive等）にも置かない
- コマンドは1つずつ実行し、「確認」ポイントで表示が合っているか
  見てから次へ進む。合っていなければ止める
- 削除コマンド（`wsl --unregister`）は、消す対象を一覧で
  確認してから実行する

## 1. SDKトークンを取得する

1. https://gadgets.muse.ai にMuseアカウントでログイン
2. Account > SDK tokens でトークンを発行（`mgst_...`）
3. トークンはチャット等に貼らない。WSL側のコマンドに直接入れる

## 2. Ubuntu（WSL2）を入れる

PowerShellで:

```powershell
wsl --install -d Ubuntu
```

初回起動でユーザー名とパスワードを設定する。
このUbuntuはペアリング専用の使い捨て環境。

## 3. BluetoothアダプタをWSLに渡す

管理者PowerShellで:

```powershell
usbipd list
usbipd attach --wsl Ubuntu --busid <BUSID>
```

- 【確認】`<BUSID>` は `usbipd list` で、説明に Bluetooth と
  書かれた行のBUSIDを使う（例: `1-14`）。
  キーボードやマウスのBUSIDを渡すと操作できなくなるので、
  行をよく見る
- attach中はWindows側のBluetoothが使えない。終わったらdetachする
- usbipd 5.x系は `--wsl <ディストリ名>` 形式。
  `--distribution` オプションは無い

## 4. Ubuntu側でBluetoothを有効化する

Ubuntuで:

```bash
sudo apt update
sudo apt install -y usbutils bluez linux-firmware
lsusb
sudo modprobe btusb
ls /sys/class/bluetooth/
sudo systemctl enable --now bluetooth
bluetoothctl show
```

- `lsusb` にBluetoothアダプタ（例: `8087:0026 Intel Corp. AX201`）
- `/sys/class/bluetooth/` に `hci0`（btusbは自動で読まれない
  ことがあるので `modprobe` する）
- `bluetoothctl show` で `Powered: yes` になればOK
- ファームウェアはWindows側が読み込んだ状態を引き継ぐことが多い。
  `sudo dmesg | grep -i bluetooth` で firmware load失敗が出る場合は、
  WSL2カーネルがディストリの `/lib/firmware` を見ない問題なので、
  ファームウェアを `/mnt/wsl/firmware/` にコピーして
  `/sys/module/firmware_class/parameters/path` にそのパスを書き、
  btusbを読み直す

## 5. musegadgetを入れてペアリングする

スマホのMuseアプリで先に
Settings > Devices > Developer mode を開き、
Allow community devices を有効化しておく。

Ubuntuで:

```bash
curl -fsSL https://raw.githubusercontent.com/meta/muse-gadget-sdk/main/linux/install.sh -o install.sh
less install.sh
bash install.sh --sdk-token mgst_…
```

- 【確認】インストーラは「Museがこのマシンで何でもできる」
  という確認を出す。これは本当で、sudo権限のあるアカウントなら
  MuseはそのUbuntuの中で何でもできる。だからペアリング専用の
  使い捨てUbuntuでやる。普段の環境で実行していたら、ここで
  n を押して止める
- ペアリング開放は10分間。アプリの
  Settings > Devices > Add Device で `MuseGadgetXXXXXX` を選ぶ
- Wi-Fiを聞かれたら表示されたネットワークを選ぶ（パスワード不要）
- 成功すると `paired: yes` とnode idが表示される

動作確認（任意のサイドチャットのUUIDを指定）:

```bash
musegadget send-user-msg --session-id <UUID> --wait 60 "gadgetテスト"
```

## 6. ペアリング状態をWindowsに移す

ペアリング状態は `/var/lib/musegadget` の中のファイル
（SDKトークン含む、rootだけ読める）。これがMuseへの鍵そのもの。

Ubuntuで、サービスを止めてからコピーする:

コピー先は人ごとに分ける（例: `muse-cord/person-a/` と
`muse-cord/person-b/`）。誰の状態か分からなくなると、
他人のMuseに接続する事故になる。

```bash
sudo systemctl stop musegadget
mkdir -p /mnt/c/Users/<ユーザー名>/muse-cord/<名前>
sudo cp -a /var/lib/musegadget /mnt/c/Users/<ユーザー名>/muse-cord/<名前>/musegadget-state
sudo ls -la /mnt/c/Users/<ユーザー名>/muse-cord/<名前>/musegadget-state
```

【確認】`sdk_token` を含むファイルが並んでいること。
空だったりエラーが出ていたら、WSLを消さずに止める。

- Windows側（NTFS）では権限が緩くなるので、共有フォルダや
  クラウド同期フォルダには置かない。Gitにも上げない
- コピー先とUbuntu側を両方同時に動かさない（同じガジェットとして競合）
- 使うときはこの状態をDockerボリューム等に戻し、
  musegadgetを入れ直して起動する。Bluetoothはもう不要

## 7. WSL環境をリセットする

管理者PowerShellで:

```powershell
usbipd detach --busid <BUSID>
wsl -l -v
```

【確認】一覧で、消すのがペアリング専用に作ったUbuntuであること。
普段使うディストリの名前になっていたら止める。

```powershell
wsl --unregister Ubuntu
```

- detachでWindows側のBluetoothが復活する
- unregisterでUbuntuごと消える。状態コピーが壊れていても、
  SDKトークンがあればペアリングはやり直せる

## 家族の分もやる場合

1つのUbuntuにはmusegadgetの状態が1セットしか置けない。
別の人のMuse用には、その人のSDKトークンとスマホアプリで
ペアリングした別状態が要るので、2つ目のディストリ
（Debian等）を入れて同じ手順を繰り返す。
状態フォルダとDockerコンテナも人ごとに分ける。
ペアリング済みUbuntuをコピーして使い回さない（状態が混ざる）。
