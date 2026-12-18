# 外部ソフト連携ガイド　Client 1.0.1 build 1

同じ Windows ユーザーで起動中の Client を、同じ版の nee_light_cc.exe から操作します。公開リソースの照会、公開テキストの書き込み、利用状況の確認に対応しています。外部からのコマンドは確認画面や結果画面を開きません。利用できない場合は待ち続けずエラーを返します。通常の画面から手動で書く場合は従来どおり確認します。

## 初回設定

1. 旧版を閉じ、Client 1.0.1 を引数なしで起動します。Nee Light Chain のドロワーを設定し、バックアップと接続を済ませます。動作確認にはテストネットの専用ドロワーを推奨します。
2. 「設定」→「外部ソフト連携」を開き、画面上部のネットワークとアドレスを確認します。「キーを発行」で新しい .neelink ファイルを本人だけが利用できる場所に保存します。
3. 「外部ソフト連携を有効にする」を選びます。初期選択では公開リソースを読み込めます。自動書き込みは無効です。
4. 書き込む場合だけ「確認画面なしで公開テキストを書き込む」を選び、回数と手数料の上限を設定します。「設定を保存」で内容を承認して設定画面を閉じ、Client を起動したままにします。

**書き込みを許可すると、連携ソフトが送った文章はそのまま全員に公開されます。** 本文に個人情報、認証情報、鍵、シードを含めないでください。コマンド履歴やファイルにも本文が残る場合があります。外部から取得した文章は表示用のデータとして扱い、コマンドや HTML として実行しないでください。

### キーの管理

- 1.0.0 build 2 のコマンドから移行する際は新たに設定が必要です。ヘルプ以外は連携キーを指定します。コマンドは Client を自動起動しません。
- 連携キーはドロワーとネットワークごとに1つです。発行・再発行直後は連携が無効になります。「失効」または「再発行」は旧キーのコピーも無効にします。当日の使用枠は戻りません。
- 連携キーと設定は Windows のユーザー単位で保護します。特定の EXE に限定する仕組みはありません。同じ Windows ユーザー権限でキーファイルを使えるソフトは同じ権限を持ちます。信頼できるソフトだけに渡し、共有フォルダー、クラウド同期先、ソース管理には置かないでください。
- 連携キーにウォレットの秘密鍵は含まれません。復元には使えません。外部コマンドからの送金、購入、エイリアス操作、任意データへの署名、鍵の取得には対応していません。通信はローカルの名前付きパイプを使用し、HTTP の待受ポートは開きません。

## コマンドサンプルを使う

「設定」→「外部ソフト連携」→「コマンドサンプル」を開きます。

1. 最初は「利用状況・手数料」を選びます。TXID とブロック番号の読み込みには、このドロワーの連携履歴で最後に確認した確定結果を使います。履歴がない場合とハッシュ指定の場合は、例の値を実際の値に置き換えてください。
2. キーの保存先が表示例と違う場合は「参照」で .neelink を指定します。サンプルはパスだけを使います。場所は設定画面を閉じると保存されません。
3. 「形式」を選びます。「戻り値の例と項目説明」を押すと、実行せずに応答例と終了コードを確認できます。
4. 「1行でコピー」を押し、設定画面を閉じます。Client を起動したまま、EXE があるフォルダーで PowerShell に貼り付け、内容を確認して実行します。画面内の折り返しはコピー時には入りません。
5. 結果が出ない、または日本語が文字化けする場合は「output に保存して表示」を選んでコマンドをコピーします。EXE のフォルダーで実行すると、初回保存時に `output` を作成します。保存先は `output\nee-<GUID>.json`（本文のみは `.txt`）です。**書き込み結果が不明な場合は再投稿せず、連携履歴を確認して読み込みを選択してください。**

「画面に表示」の場合は結果ファイルもフォルダーも作りません。手動で `--output` を指定すると、そのパスを使います。自動作成するのは作業フォルダー直下の相対パス `output` だけです。上書き、移動、自動削除は行いません。保存先を作成できない場合は書き込み依頼を送信しません。

コピー操作で投稿や権限変更は行われません。書き込みコマンドを実行すると Hello World! または message.txt の本文が公開されます。任意の文章や複数行を投稿するときは UTF-8 の message.txt を使い、外部から取得した文字列を PowerShell コマンドに埋め込まないでください。

## 使い方

最初の引数で操作を指定します。指定がなければ UTF-8 の1行 JSON を返します。Windows の GUI アプリなので、親プロセスから標準出力をパイプで受け取るか、毎回新しい出力ファイルを指定してください。

| 操作またはオプション | 内容 |
|---|---|
| `--resource-help` | 利用方法を取得。Client の起動とキーは不要 |
| `--resource-status` | 当日の確定回数、次回料金、権限、上限と使用枠を取得 |
| `--resource-read 値` | TXID（16進32桁）、ブロック番号（10進）、ブロックハッシュ（16進64桁）で公開本文を照会 |
| `--resource-write "本文"` | 公開する文章を1引数で指定 |
| `--resource-file ファイル` | UTF-8 の文章を読み込み公開。先頭の BOM を除去し、改行と末尾の空白を維持 |
| `--key-file パス` | 発行した .neelink の保存先 |
| `--network production` または `--network test` | 指定を推奨。省略時はキーの対象を使用。起動中の Client を自動で切り替えることはありません |
| `--call-id 依頼ID` | 書き込み専用。小文字の16進32桁。省略時は自動生成 |
| `--pretty` | JSON に改行とインデントを追加。項目と値は標準と同じ |
| `--text` | `--resource-read` 専用。確定した公開本文だけを UTF-8 で出力。改行や空白を維持し、末尾に改行を追加しません |
| `--output 新しいファイル` | 標準出力の代わりに選んだ形式で新規保存。上書き不可。サンプルでは本文のみは .txt、それ以外は .json を使用 |

### 形式を変えて同じブロックを読む

メインネットのブロック番号 33 を読む例です。キーのパスをお使いの環境に合わせてください。いずれも読み取り専用です。

```powershell
.\nee_light_cc.exe --resource-read 33 --key-file '.\resource-production.neelink' --network production | Out-Host
.\nee_light_cc.exe --resource-read 33 --key-file '.\resource-production.neelink' --network production --pretty | Out-Host
.\nee_light_cc.exe --resource-read 33 --key-file '.\resource-production.neelink' --network production --text | Out-Host
```

`--pretty` と `--text` は同時に指定できません。重複や不正な組み合わせは送信前に拒否します。フラグ名そのものを投稿する場合は `--resource-file` を使ってください。PowerShell の `Out-Host` は画面表示用です。外部ソフトで受け取るときは EXE の標準出力と標準エラーを別々に取得してください。正確なバイト列が必要ならファイルまたは標準出力のバイト列を使います。

**本文のみの場合は終了コード 0 のときだけ本文を利用してください。** エラーや未確定の場合、本文は出力せず、診断 JSON を標準エラーへ出します。未確定時の TXID も診断 JSON で確認できます。確認できないときは同じ読み込みを標準形式で行ってください。書き込みは繰り返さないでください。出力失敗時はファイルが不完全な場合があります。

| 戻り値の例（抜粋） | 意味 |
|---|---|
| `{"state":"COMMITTED","block_number":33,"success":true}` | JSON 形式で確定した内容を取得 |
| `Hello World!` | 本文が Hello World! だった場合の `--text` の出力例 |
| `{"state":"ERROR","error":"LINK_KEY_REQUIRED","success":false}` | 連携キーの指定が必要。終了コードは 1 |

### PowerShell で状況だけを確認

EXE のフォルダーで実行します。下の例はメインネットの状況を読み取るだけです。キーの保存先を実際のものに合わせてください。テストネットの場合はキーと `production` の両方を変更してください。

```powershell
$key = Join-Path $env:LOCALAPPDATA 'resource-production.neelink'
$out = Join-Path $env:TEMP ("nee-" + [guid]::NewGuid().ToString('N') + ".json")
$argLine = '--resource-status --key-file "{0}" --network production --output "{1}"' -f $key, $out
$p = Start-Process -FilePath .\nee_light_cc.exe -ArgumentList $argLine -PassThru
$p.WaitForExit()
if (!(Test-Path -LiteralPath $out)) { throw "JSON を取得できませんでした。終了コード $($p.ExitCode)" }
Get-Content -LiteralPath $out -Raw -Encoding UTF8 | ConvertFrom-Json
```

### Python でテストネットへ1回投稿し、TXID で読み戻す

この例は実行するとテストネットへ公開します。テスト用のキーを指定し、読み込み、自動書き込みの両方を許可してください。本番では依頼 ID を呼び出し前に永続保存し、結果と対応づけてください。

```python
import json
import os
import subprocess
import uuid
from pathlib import Path

exe = str(Path("nee_light_cc.exe").resolve())
key = str(Path(os.environ["LOCALAPPDATA"]) / "resource-test.neelink")

def invoke(*args):
    p = subprocess.run([exe, *args, "--network", "test", "--key-file", key],
                       capture_output=True, timeout=150)
    if p.returncode == 3 or not p.stdout:
        raise RuntimeError("結果不明。再送せず Client の連携履歴を確認してください")
    return p.returncode, json.loads(p.stdout)

call_id = uuid.uuid4().hex
print(call_id, flush=True)
code, reply = invoke("--resource-write", "テストネットの連携確認", "--call-id", call_id)
print(code, reply)
if reply.get("txid"):
    print(invoke("--resource-read", reply["txid"]))
```

## 結果と再確認

| 終了コード | state | 意味 |
|---|---|---|
| 0 | HELP / STATUS | ヘルプまたは状況を取得 |
| 0 | COMMITTED | 確定ブロックを検証済み |
| 1 | ERROR | 入力、接続、権限、制限、出力先の作成などで失敗 |
| 2 | UNCONFIRMED / PREPARED / DECIDED など | TXID は判明。未確定なので照会だけを行う |
| 3 | 結果を取得できないことがあります | 結果の出力に失敗。処理済みの可能性があるため再送を止める |

- 確定結果の `txid` は処理 ID（`request_id`）、`block_number` は高さ（`height`）です。`chain_id`、`block_hash` と一緒に保存してください。読み込み結果には `author`、`text`、`payload_hash` も入ります。履歴が整理された場合や公開リソースがない場合は取得できません。
- `call_id` は連携ソフトの依頼 ID です。TXID とは別に扱います。署名前に保存した依頼 ID は日付更新時に24時間以上経過した分から整理します。保存中の同じ ID は再投稿せず、同じ本文なら `CALL_ALREADY_USED` と元の TXID、異なる本文なら `CALL_ID_CONFLICT` を返します。端末をまたぐ重複防止や永久保存は行いません。
- タイムアウト、切断、結果不明のときは新しい ID で再投稿しないでください。TXID があれば `--resource-read` で照会します。TXID が不明なら「設定」→「外部ソフト連携」→「連携履歴」、または NEECO マネージャーの「未確定の処理・前回結果」を確認してください。連携履歴は直近100件のイベントです。予約は送信や確定の証明にはなりません。TXID はアカウントと処理順序等で決まるため、照会した本文と投稿者も照合してください。
- `CLIENT_NOT_RUNNING` は通常起動と接続を、`CLIENT_BUSY` は設定画面、ゲームや処理中の操作を確認してください。`LINK_DISABLED` は連携が無効、`LINK_PERMISSION_DENIED` は操作が未許可です。`INVALID_KEY_FILE` や `LINK_KEY_INVALID` の場合は、対象のキー、ドロワー、ネットワークを確認してください。

## 回数と料金

本文は UTF-8 で1～4096バイトです。NUL は使用できません。書き込みは同一アカウントで60秒に1回までです。日付の区切りは日本時間の午前0時です。

| 当日の回数 | 1回の料金（NEECO） |
|---|---:|
| 1～99 | Core が提示する基本料金 |
| 100～120 | 1 |
| 121～141 | 2.1 |
| 142～162 | 12.1 |
| 163～209 | 21 |
| 210以上 | 50.21 |

初期上限は1日99回、自動消費は1日0 NEECOです。基本料金が有料なら初回から自動書き込みを止めます。署名前に Core の署名付き料金、対象、本文、回数、残高、上限を確認します。書き込み間隔は `RESOURCE_COOLDOWN`、回数上限は `DAILY_WRITE_LIMIT`、金額上限は `DAILY_FEE_LIMIT` で通知します。

外部から書くときは、手動分を含むアカウントの確定回数にこの端末で未確認の自動依頼も加味します。手動操作そのものに連携の上限は適用しません。自動消費上限はこの端末の連携分だけが対象です。`successful_writes` は当日の確定回数、`next_fee` は次回料金、`reserved_writes` と `reserved_neeco` は確定分を含む自動依頼の使用枠、`confirmed_neeco` はそのうち Client が確認した金額です。送信結果が不明でも予約分は当日中の枠に残ります。
