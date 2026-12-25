/*
 * 門戶跨 app 進度備份／匯入（2026-12-26 card 4）
 *
 * 設計約束：
 *  - 純本機：只用 localStorage／Blob／FileReader，唔發任何網絡請求、唔上傳。
 *  - 備份範圍：只包五個 app 嘅 localStorage 進度（前綴白名單），
 *    未知前綴（cardlab、第三方、hub/lang、parent/lang…）一律唔匯出、唔改。
 *  - 無損：data 係 key → 原始字串（localStorage 原本就係字串），唔 parse／唔改寫；
 *    匯入逐 key setItem 還原原字串。
 *  - 匯入防呆：app／version／data 形狀／值類型／key 白名單全部驗過，
 *    再經確認對話框先寫入；任何驗證失敗或取消 ⇒ localStorage 完全唔改。
 *  - 寫入失敗（例如 quota）會 rollback 返匯入前嘅白名單範圍內容。
 *
 * 白名單（由 5 個 app 實際源碼核實，見 hub/docs/hub-ux-upgrade-2026-12-26.md）：
 *   dictalab/   dictalab/v1、dictalab/lang
 *   mathslab.   mathslab.state.v1、mathslab.session.v1、mathslab.scratch.v1、…
 *   reading/    reading/answers、reading/srs、reading/short、reading/custom/v1、
 *               reading/grade、reading/lang
 *   sentence/   sentence/progress、sentence/score、sentence/streak、sentence/grade、
 *               sentence/mode、sentence/lang、sentence/challenge/<mode>
 *   wordlab/    wordlab/progress/v1、wordlab/streak、wordlab/phrase-progress/v1、
 *               wordlab/sense-progress/v1、wordlab/lang、wordlab/grade、…
 *   hub/events  hub/events/v1（共用進度事件）
 * 語言偏好：各 app 自己嘅 xx/lang 喺前綴白名單內（會備份）；
 *           hub/lang、parent/lang 唔喺白名單（唔備份、匯入唔改）。
 *
 * 注意：呢個檔要喺 index.html 主 inline script（設定 window.HUB_I18N）之後載入。
 */
(function () {
  'use strict';

  var APP_ID = 'hub-backup';
  var VERSION = 1;
  var EXPORT_PREFIXES = [
    'dictalab/',
    'mathslab.',
    'reading/',
    'sentence/',
    'wordlab/',
    'hub/events',
  ];
  /* 上限 5MB：localStorage 一般配額約 5MB，再大唔可能來自正常備份。 */
  var MAX_FILE_BYTES = 5 * 1024 * 1024;
  var MAIL_SUBJECT = 'Primary%20Practice%20Portal%20feedback';

  function isAllowedKey(key) {
    if (typeof key !== 'string' || !key) return false;
    for (var i = 0; i < EXPORT_PREFIXES.length; i++) {
      if (key.indexOf(EXPORT_PREFIXES[i]) === 0) return true;
    }
    return false;
  }

  function collect() {
    var data = {};
    var keys = [];
    for (var i = 0; i < localStorage.length; i++) {
      var key = localStorage.key(i);
      if (key === null || !isAllowedKey(key)) continue;
      var raw = localStorage.getItem(key);
      if (typeof raw === 'string') {
        data[key] = raw;
        keys.push(key);
      }
    }
    keys.sort();
    return data;
  }

  function validateBackup(parsed) {
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { ok: false, error: 'backup.err.format' };
    }
    if (parsed.app !== APP_ID) return { ok: false, error: 'backup.err.format' };
    if (parsed.version !== VERSION) return { ok: false, error: 'backup.err.version' };
    var data = parsed.data;
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
      return { ok: false, error: 'backup.err.data' };
    }
    var keys = Object.keys(data);
    for (var i = 0; i < keys.length; i++) {
      var key = keys[i];
      if (!isAllowedKey(key)) return { ok: false, error: 'backup.err.key' };
      if (typeof data[key] !== 'string') return { ok: false, error: 'backup.err.data' };
    }
    return { ok: true, keys: keys };
  }

  function pad2(n) {
    return n < 10 ? '0' + n : String(n);
  }

  function localDateStamp() {
    var d = new Date();
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
  }

  function tr(key, vars) {
    var api = window.HUB_I18N;
    if (api && typeof api.t === 'function') return api.t(key, vars);
    return key;
  }

  function init() {
    var downloadBtn = document.getElementById('backup-download');
    var fileInput = document.getElementById('backup-file');
    var statusEl = document.getElementById('backup-status');
    var dialog = document.getElementById('backup-confirm');
    var fileLine = document.getElementById('backup-confirm-file');
    var countLine = document.getElementById('backup-confirm-count');
    var cancelBtn = document.getElementById('backup-confirm-cancel');
    var applyBtn = document.getElementById('backup-confirm-apply');
    if (!downloadBtn || !fileInput || !statusEl || !dialog) return;

    var pending = null; /* { name, data } — 已驗證、等確認嘅匯入 */
    var lastStatus = { key: '', vars: null, state: '' };

    function setStatus(key, vars, state) {
      lastStatus = { key: key, vars: vars || null, state: state || '' };
      statusEl.textContent = tr(key, vars);
      if (state) statusEl.setAttribute('data-state', state);
      else statusEl.removeAttribute('data-state');
    }

    function refreshDynamicText() {
      if (lastStatus.key) {
        statusEl.textContent = tr(lastStatus.key, lastStatus.vars);
      }
      if (pending) {
        if (fileLine) fileLine.textContent = tr('backup.confirm.file', { name: pending.name });
        if (countLine) {
          countLine.textContent = tr('backup.confirm.count', { n: Object.keys(pending.data).length });
        }
      }
    }

    function dialogSupported() {
      return typeof dialog.showModal === 'function';
    }

    function openConfirm() {
      if (dialogSupported()) {
        if (!dialog.open) dialog.showModal();
      } else {
        dialog.setAttribute('open', '');
      }
      if (cancelBtn) {
        try {
          cancelBtn.focus();
        } catch (e) {
          /* focus 失敗唔影響功能 */
        }
      }
    }

    function closeConfirm() {
      if (dialog.open) {
        if (typeof dialog.close === 'function') dialog.close();
        else dialog.removeAttribute('open');
      } else {
        dialog.removeAttribute('open');
      }
    }

    function showError(key) {
      pending = null;
      closeConfirm();
      setStatus(key, null, 'error');
    }

    function handleDownload() {
      var data;
      try {
        data = collect();
      } catch (e) {
        setStatus('backup.err.storage', null, 'error');
        return;
      }
      var payload = {
        app: APP_ID,
        version: VERSION,
        exportedAt: new Date().toISOString(),
        data: data,
      };
      var count = Object.keys(data).length;
      try {
        var blob = new Blob([JSON.stringify(payload, null, 2)], {
          type: 'application/json',
        });
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url;
        a.download = 'hub-progress-backup-' + localDateStamp() + '.json';
        a.style.display = 'none';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        window.setTimeout(function () {
          URL.revokeObjectURL(url);
        }, 1000);
        setStatus('backup.status.downloaded', { n: count }, 'ok');
      } catch (e) {
        setStatus('backup.err.download', null, 'error');
      }
    }

    function applyPending() {
      if (!pending) {
        closeConfirm();
        return;
      }
      var data = pending.data;
      var newKeys = Object.keys(data);
      var snapshot = {};
      var existing = [];
      try {
        for (var i = 0; i < localStorage.length; i++) {
          var k = localStorage.key(i);
          if (k !== null && isAllowedKey(k)) existing.push(k);
        }
        for (var j = 0; j < existing.length; j++) {
          snapshot[existing[j]] = localStorage.getItem(existing[j]);
        }
      } catch (e) {
        showError('backup.err.storage');
        return;
      }

      try {
        /* 白名單範圍內先清後寫：結果正好等於備份檔內容（備份冇嘅舊 key 唔會留低）。
           白名單以外（hub/lang、parent/lang、cardlab、第三方…）一律唔郁。 */
        for (var r = 0; r < existing.length; r++) localStorage.removeItem(existing[r]);
        for (var w = 0; w < newKeys.length; w++) localStorage.setItem(newKeys[w], data[newKeys[w]]);
      } catch (e) {
        /* 寫入失敗（quota 等）：rollback 返匯入前嘅白名單範圍內容 */
        try {
          var nowKeys = [];
          for (var n = 0; n < localStorage.length; n++) {
            var nk = localStorage.key(n);
            if (nk !== null && isAllowedKey(nk)) nowKeys.push(nk);
          }
          for (var d = 0; d < nowKeys.length; d++) localStorage.removeItem(nowKeys[d]);
          Object.keys(snapshot).forEach(function (sk) {
            if (typeof snapshot[sk] === 'string') localStorage.setItem(sk, snapshot[sk]);
          });
        } catch (e2) {
          /* 最壞情況：瀏覽器唔俾寫，如實顯示錯誤 */
        }
        showError('backup.err.write');
        return;
      }

      var count = newKeys.length;
      pending = null;
      closeConfirm();
      setStatus('backup.status.imported', { n: count }, 'ok');
      try {
        document.dispatchEvent(
          new CustomEvent('hub-backup-imported', { detail: { count: count } })
        );
      } catch (e) {
        /* 舊瀏覽器冇 CustomEvent constructor：唔影響匯入 */
      }
    }

    function handleFile(file) {
      if (!file) return;
      if (typeof file.size === 'number' && file.size > MAX_FILE_BYTES) {
        showError('backup.err.tooBig');
        return;
      }
      var reader;
      try {
        reader = new FileReader();
      } catch (e) {
        showError('backup.err.read');
        return;
      }
      reader.onerror = function () {
        showError('backup.err.read');
      };
      reader.onload = function () {
        var parsed;
        try {
          var text = typeof reader.result === 'string' ? reader.result : String(reader.result || '');
          parsed = JSON.parse(text);
        } catch (e) {
          showError('backup.err.badJson');
          return;
        }
        var check = validateBackup(parsed);
        if (!check.ok) {
          showError(check.error);
          return;
        }
        pending = { name: file.name || 'backup.json', data: parsed.data };
        if (fileLine) fileLine.textContent = tr('backup.confirm.file', { name: pending.name });
        if (countLine) {
          countLine.textContent = tr('backup.confirm.count', { n: check.keys.length });
        }
        openConfirm();
      };
      try {
        reader.readAsText(file);
      } catch (e) {
        showError('backup.err.read');
      }
    }

    downloadBtn.addEventListener('click', handleDownload);

    fileInput.addEventListener('change', function () {
      var file = fileInput.files && fileInput.files[0];
      /* 清空 value：揀完同一個檔（或取消後再揀）都一定再觸發 change */
      try {
        fileInput.value = '';
      } catch (e) {
        /* 舊瀏覽器可能唔俾設 value，唔影響 */
      }
      if (!file) return;
      handleFile(file);
    });

    if (applyBtn) applyBtn.addEventListener('click', applyPending);
    if (cancelBtn) {
      cancelBtn.addEventListener('click', function () {
        pending = null;
        closeConfirm();
        setStatus('backup.status.cancelled', null, '');
      });
    }
    dialog.addEventListener('cancel', function (ev) {
      /* Esc 閂 dialog = 取消：唔寫任何 key */
      ev.preventDefault();
      pending = null;
      closeConfirm();
      setStatus('backup.status.cancelled', null, '');
    });

    document.addEventListener('hub-lang', refreshDynamicText);
  }

  window.HubBackup = {
    app: APP_ID,
    version: VERSION,
    prefixes: EXPORT_PREFIXES.slice(),
    maxFileBytes: MAX_FILE_BYTES,
    mailto: 'mailto:seraphine55555@gmail.com?subject=' + MAIL_SUBJECT,
    isAllowedKey: isAllowedKey,
    collect: collect,
    validate: validateBackup,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
