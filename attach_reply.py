#!/usr/bin/env python3
"""選択話者で返事全文を1発生成し、添付用MP3を置く（PC用）。"""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent; sys.path.insert(0,str(ROOT))
from publish_reply import generate_one,to_mp3
from make_card import selected
manifest=json.loads(Path(sys.argv[1]).read_text())
speaker,mode=selected(manifest.get('state') or {})
if speaker is None: print('WebSpeech選択中。添付は作らない。'); raise SystemExit
text=manifest['text'] if mode=='full' else manifest.get('summary') or manifest['text']
generate_one(speaker,text,manifest.get('chat') or 'main')
out=ROOT/"history"/f"{manifest['historyId']}-attach.mp3"
out.parent.mkdir(parents=True,exist_ok=True)
out.write_bytes(to_mp3(speaker,text,64))
print(out, out.stat().st_size)
