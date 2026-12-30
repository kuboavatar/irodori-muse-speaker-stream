// 中間層: 通信（恒久アドレス・合図・完了待ち・再試行・期限）。
// build_template.py が見た目層 card-src/view.html の差し込み口へ組み立てる。
// 区切り行 // === MIDDLE: 名前 === の次から、次の区切りまでが1部品。
// === MIDDLE: audio-index-signal-wait ===
  var AUDIO_INDEX = __AUDIO_INDEX__; // 話者・モード・文ごとの恒久アドレスだけ。音声は含まない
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
  window.__mouthUrls = function (sid, targetMode) {
    var byMode = AUDIO_INDEX[String(sid)] || {};
    return (byMode[targetMode] || []).slice();
  };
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
      setTimeout(function () { finish(false); }, 5000);
      a.src = url + '&probe=' + Date.now();
    });
  }
  // 表示判定用: このカードが開かれた環境で外の音が読めるかをその場で試す。
  // 結果はカードの中だけに持ち、状態には書かない（複数環境で上書きし合わないため）。
  window.__mouthProbeStream = function () {
    var first = mouthFirstUrl();
    if (!first) return Promise.resolve(false);
    var status = first.replace(/\.cache([?])/, '.status.cache$1');
    // 一度の失敗で遮断と確定しない。状態口で2回、だめなら音そのもので試す。
    return probeAudio(status).then(function (ok) {
      if (ok) return true;
      return probeAudio(status).then(function (ok2) {
        return ok2 || probeAudio(first);
      });
    });
  };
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
  }
// === MIDDLE: synth-chunk ===
      if (name === 'app_synth_chunk') {
        var sid = String(args.speakerId != null ? args.speakerId : 0);
        var chunks = (DATA[mode] || DATA.full).chunks;
        var idx = (typeof args.partIndex === 'number' && args.partIndex >= 0 &&
                   args.partIndex < chunks.length)
          ? args.partIndex : chunks.indexOf(String(args.text || ''));
        // 選択話者は常時埋め込み。埋め込み文があれば外へ取りに行かない。
        var embeddedUrl = idx >= 0 ? window.__embeddedFor(sid, mode, idx) : null;
        if (embeddedUrl) {
          return result({ ok: true, audioDataUrl: embeddedUrl,
            sampleRate: 48000 });
        }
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
      }
      if (name === 'save_settings' && args) {
        if (typeof args.continuous === 'boolean') {
// === MIDDLE: play-retry ===
    let mouthRetry = 0;
    while (true) {
      // 先読み済み要素へ切り替えた時は src が既に合っている。
      // 同じ住所を入れ直すと読み込みが最初からになるので触らない。
      const needSrc = mouthRetry > 0 || player.src !== url;
      if (needSrc) player.src = mouthRetry ? url + '&r=' + mouthRetry : url;
      player.playbackRate = speed; try { player.preservesPitch = true; player.webkitPreservesPitch = true; } catch (_) {}
      if (mouthRetry === 0 && startDelayMs > 0) {
        // 文と文の間: 読み込みを先に始めて、間隔の待ちと重ねる。
        // 待ち終わってから取りに行くと読み込み時間が間に足される。
        if (needSrc) { try { player.load(); } catch (_) {} }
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
          // 先読み要素への切り替えで再生を止められたら、前の要素で取り直して再生する。
          if (prevPlayerEl && player !== prevPlayerEl) {
            try { player.pause(); } catch (_) {}
            player.onended = null;
            player = prevPlayerEl;
            prevPlayerEl = null;
            player.onended = handlePlayerEnded;
            startDelayMs = 0;
            continue;
          }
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
    }
  }
