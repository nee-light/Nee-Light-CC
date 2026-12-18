Client0.8.1：SEはassets/shared/se/SE_001〜SE_011の11点を共用。
元71_SE.zipのユーザー指定ファイル名と原音を保持しています。
Slotsのlever/line_1/line_2/line_3/win_small/win_bonus/win_777/ng/cherry/coin_changeは、順にSE_001〜SE_010へ対応します。
現行ボーナス音win_bonusはSE_006_bonus2.wavです。SE_011_bonus1.wavは旧音として共通プールに保持し、Slotsの現行音へ置換しません。
原音32000Hz stereo16bitを、従来と同じ計算で16000Hz monoへ変換してnative_audio.Mixerで再生します。
元の8採用SEの承認hashはapproved_se_manifest.jsonに新ファイル名で保持し、全11点のhashはassets/shared/catalog.jsonに収録。

通常/ボーナスBGMはA_JackpotSwing_loop共通136 BPM/28.235秒。
PCM SHA256：190baa8a1b9dbb092ea4d08085f7521c3c71be30a172fe95a2b5b7d3ceac5828
sound_bank.json.z、既存の譜面JSON、BGM生成・連続再生、音量/ON・OFF設定と演出時の発音条件は維持。
追加SoundFont/プレイヤー不要。詳しい共用方法はdocs/SHARED_ASSETS_0.8.1_JA.mdを参照。
