// Client-side upload + progress polling
document.addEventListener('DOMContentLoaded', function () {
  const form = document.getElementById('uploadForm');
  const progressBar = document.getElementById('progressBar');
  const statusText = document.getElementById('statusText');
  const resultBox = document.getElementById('resultBox');
  const countersDiv = document.getElementById('counters');
  const cntRead = document.getElementById('cnt_read');
  const cntInserted = document.getElementById('cnt_inserted');
  const cntDup = document.getElementById('cnt_dup');
  const cntInvalid = document.getElementById('cnt_invalid');
  const fileInput = document.getElementById('fileInput');
  const yearInput = document.getElementById('yearInput');
  const cancelBtn = document.getElementById('cancelBtn');

  let pollInterval = null;
  let currentTaskId = null;

  function setProgress(pct) {
    if (pct === null || pct === undefined) {
      progressBar.style.width = '0%';
      progressBar.textContent = '0%';
    } else {
      progressBar.style.width = `${pct}%`;
      progressBar.textContent = `${pct}%`;
    }
  }

  function updateCounters(data) {
    if (!countersDiv) return;
    countersDiv.style.display = 'block';
    if (cntRead) cntRead.textContent = data.rows_read ?? 0;
    if (cntInserted) cntInserted.textContent = data.rows_inserted ?? 0;
    if (cntDup) cntDup.textContent = data.rows_skipped_duplicates ?? 0;
    if (cntInvalid) cntInvalid.textContent = data.rows_rejected_invalid ?? 0;
    // server progress may be under 'progress' or 'progress_pct'
    const pct = data.progress ?? data.progress_pct ?? null;
    if (pct !== null && pct !== undefined) {
      progressBar.dataset.override = '1';
      setProgress(Math.min(100, Math.max(0, pct)));
    }
  }

  async function pollStatus(taskId) {
    try {
      const res = await fetch('/api/status/' + encodeURIComponent(taskId));
      if (!res.ok) {
        statusText.textContent = `Status-Fehler: ${res.status}`;
        return null;
      }
      const info = await res.json();
      updateCounters(info);
      return info;
    } catch (e) {
      console.error('Status poll error', e);
      statusText.textContent = 'Fehler beim Abrufen des Status';
      return null;
    }
  }

  function startPolling(taskId) {
    stopPolling();
    currentTaskId = taskId;
    if (cancelBtn) {
      cancelBtn.style.display = 'inline-block';
      cancelBtn.disabled = false;
    }
    statusText.textContent = 'Import gestartet...';
    pollInterval = setInterval(async () => {
      const info = await pollStatus(taskId);
      if (!info) return;
      if (info.status === 'running' || info.status === 'importing') {
        statusText.textContent = info.message || 'Import läuft...';
      } else if (info.status === 'cancelling') {
        statusText.textContent = info.message || 'Abbruch läuft...';
      } else if (info.status === 'done') {
        stopPolling();
        setProgress(100);
        statusText.textContent = 'Import abgeschlossen';
        if (info.result) {
          resultBox.style.display = 'block';
          resultBox.textContent = JSON.stringify(info.result, null, 2);
        }
      } else if (info.status === 'cancelled') {
        stopPolling();
        statusText.textContent = 'Import abgebrochen';
        if (info.result) {
          resultBox.style.display = 'block';
          resultBox.textContent = JSON.stringify(info.result, null, 2);
        }
      } else if (info.status === 'error') {
        stopPolling();
        statusText.textContent = 'Fehler: ' + (info.message || '');
        resultBox.style.display = 'block';
        resultBox.textContent = info.message || '';
      }
    }, 1000);
  }

  function stopPolling() {
    if (pollInterval) {
      clearInterval(pollInterval);
      pollInterval = null;
    }
    currentTaskId = null;
    if (cancelBtn) cancelBtn.style.display = 'none';
    // allow local simulated ticks again
    if (progressBar) delete progressBar.dataset.override;
  }

  if (cancelBtn) {
    cancelBtn.addEventListener('click', async () => {
      if (!currentTaskId) return;
      cancelBtn.disabled = true;
      statusText.textContent = 'Abbruch angefragt...';
      try {
        const cres = await fetch('/api/cancel/' + encodeURIComponent(currentTaskId), { method: 'POST' });
        if (!cres.ok) {
          statusText.textContent = `Abbruch fehlgeschlagen: ${cres.status}`;
          cancelBtn.disabled = false;
          return;
        }
        statusText.textContent = 'Abbruch angefragt';
      } catch (e) {
        console.error('Cancel error', e);
        statusText.textContent = 'Fehler beim Abbruch';
        cancelBtn.disabled = false;
      }
    });
  }

  if (form) {
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      if (!fileInput || !fileInput.files.length) return alert('Bitte CSV wählen.');
      const year = yearInput ? parseInt(yearInput.value, 10) : null;
      if (!year || year < 1900) return alert('Bitte ein gültiges Import-Jahr angeben.');

      // reset UI
      resultBox.style.display = 'none';
      resultBox.textContent = '';
      if (countersDiv) countersDiv.style.display = 'none';
      if (cntRead) cntRead.textContent = '0';
      if (cntInserted) cntInserted.textContent = '0';
      if (cntDup) cntDup.textContent = '0';
      if (cntInvalid) cntInvalid.textContent = '0';
      setProgress(0);
      statusText.textContent = 'Upload...';

      const fd = new FormData();
      fd.append('file', fileInput.files[0]);
      fd.append('import_year', year);

      try {
        const res = await fetch('/api/upload', { method: 'POST', body: fd });
        if (!res.ok) {
          const txt = await res.text();
          statusText.textContent = `Upload fehlgeschlagen: ${res.status}`;
          resultBox.style.display = 'block';
          resultBox.textContent = txt;
          return;
        }
        const j = await res.json();
        const taskId = j.task_id || j.id || null;
        if (!taskId) {
          statusText.textContent = 'Kein Task-ID erhalten';
          resultBox.style.display = 'block';
          resultBox.textContent = JSON.stringify(j, null, 2);
          return;
        }
        startPolling(taskId);
      } catch (e) {
        console.error('Upload error', e);
        statusText.textContent = 'Fehler beim Upload';
        resultBox.style.display = 'block';
        resultBox.textContent = String(e);
      }
    });
  }
});
