#!/usr/bin/env python3
"""プレイヤーの状態（widget.stateで読んだJSON）をstate.jsonへ持ち越す。

使い方: python3 sync_state.py '{"auto":false,"mode":"summary","speakerId":10,"speed":1.15,"gapMs":250}'
"""
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
from precache import load_state, state_path
state = load_state()
incoming = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
state.pop("embedded", None)  # 埋め込みチェックは廃止。選択話者は常時埋め込み。
state.pop("streamOk", None)  # 表示判定はカード側。コンフィグには持たない。
for k in ("auto", "mode", "speakerId", "speed", "gapMs", "fixedSpeaker", "skin"):
    if k in incoming:
        state[k] = incoming[k]
state["updated"] = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
state_path().write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(state, ensure_ascii=False))
