#!/usr/bin/env python3
"""配布形の型から、ストリーミング版のカードの型を生成する。

レイアウトは配布形（mini-player-dist/assets/card-template.html）を
そのまま土台にし、書き直しはしない。差し替えはこのファイルに集約し、
配布形の原文に対する置換として定義する。原文が見つからなければ
失敗して止まる（配布形が変わったら、ここを見直す合図になる）。

差し替えは次の点だけ（SPEC.md「カードの型の作り方」）:
  1. 音声の持ち方（CACHE → 恒久アドレスの空インデックス）
  2. 合言葉の期限と、初期選択
  3. 再生を押した時点の合図（合図アドレスをaudioタグで叩く。
     話者・モードを切り替えただけでは投げない）
  4. 再生時の待ち方（文の完了待ち・期限切れ・自動再生失敗）
  5. ❌表示を外す（全部再生できるため）
  6. 生成待ちでも操作できる（再生ボタンで待ちを止める。
     話者・速さ・モード・文移動でも待ちを止める）
  7. 文と文の間を詰める（次の音の読み込みを間隔の待ちと重ねる）
  8. 生成中の表示を小さく細くする
  9. 話者に「Museの声」を任意の選択肢として足す
 12. スキンの最後にシンプルUIを足す
 13. 端末の声から、Irodori [エンジン名] 形式でない外部エンジン話者を除く
     （システム音声はそのまま残す）
 14. 話者リストのリロードボタン（🔄）を表示する（シンプルUIでは行ごと隠れる）

使い方: python3 build_template.py
出力: assets/card-template.html（生成物。直接編集しない）
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = Path(os.environ.get("SPEAKER_DIST", ROOT.parent / "mini-player-dist"))
SRC = DIST / "assets/card-template.html"
OUT = ROOT / "assets/card-template.html"

# 1+2. 恒久アドレスの空インデックスと、期限・初期選択、合図と完了待ち。
OLD_CACHE = """  var CACHE = __CACHE__; window.__mpCache = CACHE;   // {speakerId: {chunkText: dataUrl}}"""
NEW_CACHE = """  var AUDIO_INDEX = __AUDIO_INDEX__; // 話者・モード・文ごとの恒久アドレスだけ。音声は含まない
  var MOUTH_EXP = __EXP__;           // 合言葉の期限(Unix秒)
  var PREPARED = __PREPARED__;       // 初期選択 {speakerId, mode}
  // 最初は空インデックスだけ。選択した話者だけが生成され、
  // MP3はバイトチャンクで同じ恒久アドレスへ足されていく。
  // 話者を変えただけでは合図を投げない。再生を押して初めて投げる。
  var mouthSeq = Math.floor(Date.now() / 1000) % 1000000;
  var mouthReadyKeys = {};   // "話者|モード|文番号" -> true（完了済み）
  var mouthLastSignal = { key: '', at: 0 };
  var mouthWaitGen = 0;
  window.__mouthCancelWait = function () {
    mouthWaitGen += 1;
    mouthLastSignal = { key: '', at: 0 };
  };
  function mouthUrl(sid, targetMode, idx) {
    var byMode = AUDIO_INDEX[String(sid)] || {};
    var urls = byMode[targetMode] || [];
    return urls[idx] || null;
  }
  function mouthFirstUrl() {
    return mouthUrl(PREPARED.speakerId, PREPARED.mode, 0) || '';
  }
  window.__mouthSignal = function (sid, targetMode) {
    try {
      var key = sid + '|' + targetMode;
      var now = Date.now();
      if (mouthLastSignal.key === key && now - mouthLastSignal.at < 15000) return;
      mouthLastSignal = { key: key, at: now };
      var first = mouthFirstUrl();
      var q = first.indexOf('?');
      if (q < 0) return;
      var signalUrl = first.slice(0, q)
          .replace(/[/][0-9]+[/](full|summary)[/][0-9]+[.]cache$/, '/signal.cache')
        + first.slice(q)
        + '&s=' + encodeURIComponent(sid)
        + '&m=' + encodeURIComponent(targetMode)
        + '&n=' + (++mouthSeq);
      var a = new Audio();
      a.preload = 'auto';
      a.src = signalUrl;
      a.load();
    } catch (_) {}
  };
  function probeAudio(url) {
    return new Promise(function (resolve) {
      var a = new Audio();
      var done = false;
      function finish(ok) {
        if (!done) {
          done = true;
          try { a.removeAttribute('src'); a.load(); } catch (_) {}
          resolve(ok);
        }
      }
      a.preload = 'metadata';
      a.onloadedmetadata = function () { finish(true); };
      a.onerror = function () { finish(false); };
      setTimeout(function () { finish(false); }, 2500);
      a.src = url + '&probe=' + Date.now();
    });
  }
  async function waitForSentence(url, tries) {
    // 文の状態口だけを聞く。complete になってから音を取りに行く。
    // 再生開始は、その文のアップロード完了を待ってから。
    var statusUrl = url.replace(/[.]cache([?])/, '.status.cache$1');
    var myWaitGen = mouthWaitGen;
    for (var i = 0; i < (tries || 240); i++) {
      if (myWaitGen !== mouthWaitGen) return false;
      if (await probeAudio(statusUrl)) return true;
      if (myWaitGen !== mouthWaitGen) return false;
      await new Promise(function (r) { setTimeout(r, 500); });
    }
    return false;
  }"""

OLD_FIRST = """        audioDataUrl: (CACHE[String(curSpeaker)] || {})[d.chunks[0]] || null, sampleRate: 48000,"""
NEW_FIRST = """        audioDataUrl: mouthFirstUrl() || null, sampleRate: 48000,"""

# 3. 文の音声を引く所。再生を押した時点で合図を投げ、文の完了を待つ。
OLD_SYNTH = """      if (name === 'app_synth_chunk') {
        var sid = String(args.speakerId != null ? args.speakerId : 0);
        var url = CACHE[sid] && CACHE[sid][String(args.text || '')];
        if (url) return result({ ok: true, audioDataUrl: url, sampleRate: 48000 });
        return result({ ok: false, error: 'cache miss' });
      }"""
NEW_SYNTH = """      if (name === 'app_synth_chunk') {
        var sid = String(args.speakerId != null ? args.speakerId : 0);
        var chunks = (DATA[mode] || DATA.full).chunks;
        var idx = chunks.indexOf(String(args.text || ''));
        var url = idx >= 0 ? mouthUrl(sid, mode, idx) : null;
        if (!url) return result({ ok: false, error: 'cache miss' });
        var readyKey = sid + '|' + mode + '|' + (idx + 1);
        if (mouthReadyKeys[readyKey]) {
          return result({ ok: true, audioDataUrl: url, sampleRate: 48000 });
        }
        // ここは再生を押した後の経路。話者を変えただけでは来ない。
        // 未完了なら合図を投げ、その文のアップロード完了を待つ。
        // 次の文は再生しながら先読みで待ち、裏側が足し続ける。
        window.__mouthSignal(Number(sid), mode);
        return waitForSentence(url).then(function (ok) {
          if (ok) {
            mouthReadyKeys[readyKey] = true;
            return { structuredContent: { ok: true, audioDataUrl: url,
              sampleRate: 48000 } };
          }
          return { structuredContent: { ok: false,
            error: 'generation timeout' } };
        });
      }"""

# 4. 再生時の待ち方。まだ無い文は生成待ちで再試行し、
#    期限切れは表示して止め、自動再生が止められたら待機に戻す。
OLD_PLAY = """    player.src = url; player.playbackRate = speed; try { player.preservesPitch = true; player.webkitPreservesPitch = true; } catch (_) {}
    try {
      await player.play();
      isPlayingAudio = true;
      audioUnlocked = true;
      claimActivePlayer();
      if (continuous) ensurePolling();
      setPlayingUi(true);
      $('st-meta').textContent = suffix || '再生中';
      startPrefetchNext();
      return true;
    } catch (_) {
      isPlayingAudio = false;
      setPlayingUi(false);
      $('st-meta').textContent = suffix ? `▶ ${suffix}` : '▶ 待機';
      return false;
    }"""
NEW_PLAY = """    let mouthRetry = 0;
    while (true) {
      player.src = mouthRetry ? url + '&r=' + mouthRetry : url;
      player.playbackRate = speed; try { player.preservesPitch = true; player.webkitPreservesPitch = true; } catch (_) {}
      if (mouthRetry === 0 && startDelayMs > 0) {
        // 文と文の間: 読み込みを先に始めて、間隔の待ちと重ねる。
        // 待ち終わってから取りに行くと読み込み時間が間に足される。
        try { player.load(); } catch (_) {}
        await new Promise((r) => setTimeout(r, startDelayMs));
        if (stopped || myGen !== playGen) { setPlayingUi(false); return false; }
      }
      try {
        await player.play();
        if (stopped || myGen !== playGen) {
          try { player.pause(); } catch (_) {}
          setPlayingUi(false);
          return false;
        }
        isPlayingAudio = true;
        audioUnlocked = true;
        claimActivePlayer();
        if (continuous) ensurePolling();
        setPlayingUi(true);
        $('st-meta').textContent = suffix || '再生中';
        startPrefetchNext();
        return true;
      } catch (e) {
        isPlayingAudio = false;
        if (stopped || myGen !== playGen) { setPlayingUi(false); return false; }
        if (e && e.name === 'NotAllowedError') {
          setPlayingUi(false);
          $('st-meta').textContent = '▶ 待機';
          return false;
        }
        if (MOUTH_EXP && Math.floor(Date.now() / 1000) > MOUTH_EXP) {
          setPlayingUi(false);
          $('st-meta').textContent = '期限切れ（再生成で戻せる）';
          return false;
        }
        if (mouthRetry >= 170) {
          setPlayingUi(false);
          $('st-meta').textContent = '音が来ないので止めた';
          return false;
        }
        mouthRetry += 1;
        setLoadingUi(true);
        $('st-meta').textContent = '生成待ち ' + mouthRetry;
        await new Promise((r) => setTimeout(r, 700));
        if (stopped || myGen !== playGen) { setPlayingUi(false); return false; }
      }
    }"""

# 3. 話者を切り替えただけでは合図を投げない（原文のまま）。
OLD_SPEAKER = """    webSpeechVoice = '';
    speakerId = Number(val);
    $('st-meta').textContent = '▶で再生';"""
NEW_SPEAKER = OLD_SPEAKER

# 3. モードを切り替えただけでは合図を投げない（原文のまま）。
OLD_MODE = """        if (args.speakMode === 'summary' || args.speakMode === 'full') {
          mode = args.speakMode;"""
NEW_MODE = OLD_MODE

# 5. ❌表示を外す。全部再生できるようになったため（2026-12-26）。
#    音が無い話者に❌を出す見回りは、恒久アドレスでは意味を持たない。
OLD_X_INTERVAL = """  setInterval(function(){ try{ var sel=document.getElementById('sp-sel'); var meta=document.getElementById('st-meta'); if(!sel||!meta) return; var v=sel.value; var has = String(v).indexOf('ws:')===0 || (window.__mpCache && window.__mpCache[String(v)]); if(!has) meta.textContent='❌'; else if(meta.textContent==='❌') meta.textContent=''; }catch(e){} }, 500);"""
NEW_X_INTERVAL = """  // 音が無い話者への印は外した（全部再生できるため）。"""
OLD_X_REFRESH = """      if (forceRefresh) $('st-meta').textContent = '❌';"""
NEW_X_REFRESH = """      if (forceRefresh) $('st-meta').textContent = '▶ 待機';"""
OLD_X_PC = """        $('st-meta').textContent = '❌';
        return false;
      } catch (_) {
        if (myTok === switchToken) {
          setPlayingUi(false);
          $('st-meta').textContent = '通信エラー';
        }
        return false;
      }"""
NEW_X_PC = """        $('st-meta').textContent = '▶ 待機';
        return false;
      } catch (_) {
        if (myTok === switchToken) {
          setPlayingUi(false);
          $('st-meta').textContent = '通信エラー';
        }
        return false;
      }"""
OLD_X_SYNTH = """      setPlayingUi(false);
      $('st-meta').textContent = '❌';
      return false;"""
NEW_X_SYNTH = """      setPlayingUi(false);
      $('st-meta').textContent = '▶ 待機';
      return false;"""

# 6. 生成待ちでも操作できる。配布形は生成中（isLoading）に再生ボタンを
#    無反応にし、停止ボタンは隠れているため、未生成文で待ち続けると
#    何も操作できなくなる。生成待ち中の再生ボタンは待ちを止める操作にし、
#    話者・速さ・モード・文移動でも待ちを止めて待機へ戻す。
#    話者・モードを切り替えただけでは合図を投げない決まりは変えない。
OLD_PLAY_BTN = """  $('play-btn').onclick = async () => {
    if (isLoading) return;"""
NEW_PLAY_BTN = """  $('play-btn').onclick = async () => {
    if (isLoading) {
      stopped = true;
      switchToken++;
      if (window.__mouthCancelWait) window.__mouthCancelWait();
      prefetched = [];
      window.__mouthNeedRestore = true;
      stopCurrentAudio();
      setPlayingUi(false);
      $('st-meta').textContent = '停止';
      return;
    }"""
OLD_SPEAKER_CHANGE = """  $('sp-sel').onchange = async () => {
    const val = String($('sp-sel').value || '0');
    prefetched = [];"""
NEW_SPEAKER_CHANGE = """  $('sp-sel').onchange = async () => {
    const val = String($('sp-sel').value || '0');
    if (isLoading) {
      stopped = true;
      switchToken++;
      if (window.__mouthCancelWait) window.__mouthCancelWait();
      stopCurrentAudio();
      setPlayingUi(false);
    }
    prefetched = [];"""
OLD_SPEED_CHANGE = """  $('spd-sel').onchange = async () => {
    speed = Number($('spd-sel').value) || 1;
    prefetched = [];"""
NEW_SPEED_CHANGE = """  $('spd-sel').onchange = async () => {
    speed = Number($('spd-sel').value) || 1;
    if (isLoading) {
      stopped = true;
      switchToken++;
      if (window.__mouthCancelWait) window.__mouthCancelWait();
      stopCurrentAudio();
      setPlayingUi(false);
    }
    prefetched = [];"""
OLD_MODE_BTN = """  $('mode-btn').onclick = async () => {
    speakMode = speakMode === 'full' ? 'summary' : 'full';"""
NEW_MODE_BTN = """  $('mode-btn').onclick = async () => {
    if (isLoading) {
      stopped = true;
      switchToken++;
      if (window.__mouthCancelWait) window.__mouthCancelWait();
      prefetched = [];
      stopCurrentAudio();
      setPlayingUi(false);
    }
    speakMode = speakMode === 'full' ? 'summary' : 'full';"""
OLD_GO_CHUNK = """    let idx = Math.min(all.length - 1, Math.max(0, (curPart - 1) + delta));
    stopCurrentAudio(); stopped = false; prefetched = [];"""
NEW_GO_CHUNK = """    let idx = Math.min(all.length - 1, Math.max(0, (curPart - 1) + delta));
    if (window.__mouthCancelWait) window.__mouthCancelWait();
    switchToken++;
    stopCurrentAudio(); stopped = false; prefetched = [];"""
OLD_WAIT_RETURN = """        sc = await entry.promise;
      }
      if (stopped) return;"""
NEW_WAIT_RETURN = """        sc = await entry.promise;
      }
      if (stopped) { setPlayingUi(false); return; }"""


# 7. 文と文の間を詰める。
#    自動間隔の計算自体は配布形のまま。配布形は音が埋め込みのため
#    間隔を待ってから再生でよかったが、こちらは恒久アドレスから
#    取りに行くため、待ち終わってから読み込むと読み込み時間が
#    間に直列で足される。間隔は playUrl へ渡し、読み込みと重ねる。
#    生成待ちで間隔ぶん過ぎていたら、その分は引く。
OLD_PLAY_URL_SIG = """  async function playUrl(url, sr, kb, sliceId = '', sliceCount = 1) {"""
NEW_PLAY_URL_SIG = """  async function playUrl(url, sr, kb, sliceId = '', sliceCount = 1, startDelayMs = 0) {"""
OLD_GAP_WAIT = """      const waitMs = gapMs < 0 ? calcAutoGapMs(lastPlayedText, nextEntry.text) : gapMs;
      if (waitMs > 0) {
        await new Promise((r) => setTimeout(r, waitMs));
        if (stopped) return;
      }"""
NEW_GAP_WAIT = """      const waitMs = gapMs < 0 ? calcAutoGapMs(lastPlayedText, nextEntry.text) : gapMs;
      const gapStartedAt = Date.now();"""
OLD_NEXT_PLAY = """      if (stopped) return;
      if (sc && sc.ok && sc.audioDataUrl) {
        const kb = Math.round((sc.remoteBytes || 0) / 1024);
        await playUrl(sc.audioDataUrl, sc.sampleRate, kb, sc.sliceId || '', sc.sliceCount || 1);
        return;
      }"""
NEW_NEXT_PLAY = """      if (stopped) return;
      if (sc && sc.ok && sc.audioDataUrl) {
        const kb = Math.round((sc.remoteBytes || 0) / 1024);
        const remainMs = Math.max(0, waitMs - (Date.now() - gapStartedAt));
        await playUrl(sc.audioDataUrl, sc.sampleRate, kb, sc.sliceId || '', sc.sliceCount || 1, remainMs);
        return;
      }"""

OLD_PLAY_RESUME = """    claimActivePlayer();
    stopped = false;
    if (webSpeechVoice) {"""
NEW_PLAY_RESUME = """    claimActivePlayer();
    stopped = false;
    if (window.__mouthNeedRestore && !webSpeechVoice) {
      window.__mouthNeedRestore = false;
      await restoreOrResynth(false);
      return;
    }
    window.__mouthNeedRestore = false;
    if (webSpeechVoice) {"""

# 8. 生成中の「生成」の文字を、再生ボタンの太く大きい字にしない。
OLD_GEN_LABEL = """      btn.innerHTML = '<span class="spin"></span>生成';"""
NEW_GEN_LABEL = """      btn.innerHTML = '<span class="spin"></span><span style="font-size:12px;font-weight:500">生成</span>';"""

# 9. Museの声を話者の選択肢に足す。今の話者はそのまま。
#    名前は個人名にしない（使う人ごとにアシスタントの名前が違うため）。
OLD_STYLES = """{"id": 350001, "speaker_name": "yamato", "style_name": "ノーマル", "engine_name": "chibi-tts"}];"""
NEW_STYLES = """{"id": 350001, "speaker_name": "yamato", "style_name": "ノーマル", "engine_name": "chibi-tts"}, {"id": 900001, "speaker_name": "Museの声", "style_name": "自分の声", "engine_name": "Muse"}];"""
OLD_LABELS = """350001:'yamato・ノーマル'}"""
NEW_LABELS = """350001:'yamato・ノーマル',900001:'Museの声'}"""

# 12. スキンの最後にシンプルUIを足す。通常版の見た目トグルの最後に来て、
#     話者や設定は通常表示の設定を引き継ぐ。単体のシンプル版はそのまま。
OLD_SKINS = """  const SKINS = ['navy', 'dark', 'light', 'sakura', 'minimal'];
  const SKIN_NAMES = { navy: 'ネイビー', dark: 'ダーク', light: 'ライト', sakura: 'さくら', minimal: 'ミニマル' };"""
NEW_SKINS = """  const SKINS = ['navy', 'dark', 'light', 'sakura', 'minimal', 'simple'];
  const SKIN_NAMES = { navy: 'ネイビー', dark: 'ダーク', light: 'ライト', sakura: 'さくら', minimal: 'ミニマル', simple: 'シンプル' };
  // シンプルUIスキン: 再生ボタン・波形・セグメントと時間だけ。
  // 操作は通常表示の再生ボタンへ渡し、話者や設定はそのまま引き継ぐ。
  (function () {
    var card = document.querySelector('.card');
    if (!card) return;
    var style = document.createElement('style');
    style.textContent =
      '.sm-skin{display:none}' +
      ':root[data-skin="simple"] .card>.row{display:none!important}' +
      ':root[data-skin="simple"] .sm-skin{display:flex;align-items:center;gap:14px;' +
      'background:#ececee;border:2px solid #c9c9cf;border-radius:18px;padding:12px 14px;box-sizing:border-box}' +
      '.sm-skin{--sm-fg:#111;--sm-bar:#b9b9bf;--sm-time:#333}' +
      '@media (prefers-color-scheme: dark){.sm-skin{background:#26262a!important;border-color:#4a4a52;--sm-fg:#f2f2f5;--sm-bar:#5a5a61;--sm-time:#d8d8de}}' +
      'html[data-theme="dark"] .sm-skin{background:#26262a!important;border-color:#4a4a52;--sm-fg:#f2f2f5;--sm-bar:#5a5a61;--sm-time:#d8d8de}' +
      'html[data-theme="light"] .sm-skin{background:#ececee!important;border-color:#c9c9cf;--sm-fg:#111;--sm-bar:#b9b9bf;--sm-time:#333}' +
      ':root[data-skin="simple"]{--bg:transparent}' +
      ':root[data-skin="simple"] body{padding:0!important}' +
      ':root[data-skin="simple"] .card{background:transparent!important;border:0!important;box-shadow:none!important;padding:0!important;gap:0!important}' +
      '.sm-skin button{flex:0 0 auto;border:0;background:transparent!important;padding:0;cursor:pointer;color:var(--sm-fg)!important;display:flex;align-items:center;justify-content:center}' +
      '.sm-skin .sm-main{width:34px;height:34px}.sm-skin .sm-main svg{width:26px;height:26px;fill:currentColor}' +
      '.sm-skin .sm-main svg.line{fill:none}' +
      '.sm-skin .spin{width:18px;height:18px;border:2.5px solid var(--sm-bar);border-top-color:var(--sm-fg)}' +
      '.sm-wave{flex:1 1 auto;min-width:0;display:flex;align-items:center;gap:3px;height:34px;overflow:hidden}' +
      '.sm-wave i{flex:1 1 0;min-width:2px;border-radius:2px;background:var(--sm-bar)}' +
      '.sm-wave i.on{background:var(--sm-fg)}' +
      '.sm-time{flex:0 0 auto;font-size:14px;color:var(--sm-time);font-variant-numeric:tabular-nums;white-space:nowrap}' +
      '.sm-skin .sm-palette{font-size:14px;opacity:.55}';
    document.head.appendChild(style);
    var wrap = document.createElement('div');
    wrap.className = 'sm-skin';
    wrap.innerHTML = '<button class="sm-main" aria-label="再生"></button>' +
      '<div class="sm-wave"></div><div class="sm-time"></div>' +
      '<button class="sm-palette" title="スキン切替">🎨</button>';
    card.appendChild(wrap);
    var btn = wrap.querySelector('.sm-main');
    var wave = wrap.querySelector('.sm-wave');
    var timeEl = wrap.querySelector('.sm-time');
    var bars = [];
    var seed = 7;
    for (var i = 0; i < 42; i++) {
      seed = (seed * 37 + 11) % 97;
      var bar = document.createElement('i');
      bar.style.height = (7 + (seed % 24)) + 'px';
      wave.appendChild(bar);
      bars.push(bar);
    }
    var PLAY = '<svg viewBox="0 0 24 24"><path d="M7 4.5v15l13-7.5z"/></svg>';
    var PAUSE = '<svg viewBox="0 0 24 24"><rect x="6" y="4.5" width="4" height="15" rx="1"/><rect x="14" y="4.5" width="4" height="15" rx="1"/></svg>';
    btn.innerHTML = PLAY;
    btn.onclick = function () { $('play-btn').click(); };
    wrap.querySelector('.sm-palette').onclick = function () { $('skin-btn').click(); };
    setInterval(function () {
      if (document.documentElement.dataset.skin !== 'simple') return;
      btn.innerHTML = isLoading ? '<span class="spin"></span>'
        : isPlayingAudio ? PAUSE : PLAY;
      var seg = totalParts > 0 ? Math.min(Math.max(curPart, 1), totalParts) + '/' + totalParts + ' ' : '';
      var dur = (player && player.duration) || 0;
      var left = dur ? Math.max(0, dur - (player.currentTime || 0)) : 0;
      var sec = Math.round(left);
      timeEl.textContent = seg + Math.floor(sec / 60) + ':' + ('0' + (sec % 60)).slice(-2);
      var frac = totalParts > 0
        ? ((Math.max(curPart, 1) - 1) + (dur ? (player.currentTime || 0) / dur : 0)) / totalParts
        : 0;
      var onCount = Math.round(Math.min(1, frac) * bars.length);
      bars.forEach(function (b, i) { b.classList.toggle('on', i < onCount); });
    }, 250);
  })();"""

# 13. 端末の声の絞り込み。Irodori [AivisSpeech] のような統合ハブ経由の話者は残し、
# AivisSpeech / VOICEVOX 等のエンジン単体の話者は除く。システム音声はそのまま。
OLD_VOICES = """      const ja = all.filter((v) => /^ja/i.test(v.lang || '')); const en = all.filter((v) => /^en[-_](US|GB|AU|CA)/i.test(v.lang || '')); return [...ja, ...en];"""
NEW_VOICES = """      const keep = (v) => /^Irodori\\s*\\[/i.test(v.name || '') || !/(AivisSpeech|VOICEVOX|COEIROINK|SHAREVOX|Nemo)/i.test(v.name || '');
      const ja = all.filter((v) => /^ja/i.test(v.lang || '') && keep(v)); const en = all.filter((v) => /^en[-_](US|GB|AU|CA)/i.test(v.lang || '') && keep(v)); return [...ja, ...en];"""

# 14. リロードボタンを表示する。シンプルUIは .card>.row ごと隠れるので出ない。
OLD_HIDE = """#cb-btn,#dict-btn,#gap-btn,#stop-btn,#mode-btn,#cont-btn,#reload-btn{display:none!important}"""
NEW_HIDE = """#cb-btn,#dict-btn,#gap-btn,#stop-btn,#mode-btn,#cont-btn{display:none!important}"""

REPLACEMENTS = [
    (OLD_CACHE, NEW_CACHE),
    (OLD_FIRST, NEW_FIRST),
    (OLD_SYNTH, NEW_SYNTH),
    (OLD_PLAY, NEW_PLAY),
    (OLD_SPEAKER, NEW_SPEAKER),
    (OLD_MODE, NEW_MODE),
    (OLD_X_INTERVAL, NEW_X_INTERVAL),
    (OLD_X_REFRESH, NEW_X_REFRESH),
    (OLD_X_PC, NEW_X_PC),
    (OLD_X_SYNTH, NEW_X_SYNTH),
    (OLD_PLAY_BTN, NEW_PLAY_BTN),
    (OLD_SPEAKER_CHANGE, NEW_SPEAKER_CHANGE),
    (OLD_SPEED_CHANGE, NEW_SPEED_CHANGE),
    (OLD_MODE_BTN, NEW_MODE_BTN),
    (OLD_GO_CHUNK, NEW_GO_CHUNK),
    (OLD_PLAY_URL_SIG, NEW_PLAY_URL_SIG),
    (OLD_GAP_WAIT, NEW_GAP_WAIT),
    (OLD_NEXT_PLAY, NEW_NEXT_PLAY),
    (OLD_WAIT_RETURN, NEW_WAIT_RETURN),
    (OLD_PLAY_RESUME, NEW_PLAY_RESUME),
    (OLD_GEN_LABEL, NEW_GEN_LABEL),
    (OLD_STYLES, NEW_STYLES),
    (OLD_LABELS, NEW_LABELS),
    (OLD_SKINS, NEW_SKINS),
    (OLD_VOICES, NEW_VOICES),
    (OLD_HIDE, NEW_HIDE),
]


def main() -> int:
    html = SRC.read_text(encoding="utf-8")
    for old, new in REPLACEMENTS:
        if html.count(old) != 1:
            raise SystemExit(
                f"配布形の原文が見つからない（{html.count(old)}件）: {old[:60]}…")
        html = html.replace(old, new)
    header = ("<!-- ストリーミング版カードの型。配布形の型を土台に、"
              "build_template.py が音の口だけ差し替えて生成したもの。"
              "直接編集しない。 -->\n")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(header + html, encoding="utf-8")
    print(OUT, len(header + html))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
