import { element } from './common.js';

function matchName(name) {
  return name.replace(/\.(mp4|webm|mov)$/i, '').trim().toLowerCase();
}

function storedKey(key, source) { return JSON.stringify([key, source]); }

function openVideoStore() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('presentation-local-videos', 1);
    request.onupgradeneeded = () => request.result.createObjectStore('videos');
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
    request.onblocked = () => reject(new Error('Browser video storage is blocked by another tab.'));
  });
}

async function videoStore(mode, operation) {
  const db = await openVideoStore();
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction('videos', mode);
      const request = operation(tx.objectStore('videos'));
      tx.oncomplete = () => resolve(request.result);
      tx.onabort = tx.onerror = () => reject(tx.error || request.error || new Error('Browser storage transaction failed.'));
    });
  } finally { db.close(); }
}

export async function readLocalVideo(file) {
  if (!file?.size) throw new Error('Choose a downloaded, non-empty local video file.');
  const url = URL.createObjectURL(file), video = document.createElement('video');
  video.preload = 'metadata';
  video.muted = true;
  try {
    await new Promise((resolve, reject) => {
      const finish = error => {
        clearTimeout(timer);
        video.onloadedmetadata = video.onerror = null;
        if (error) reject(error); else resolve();
      };
      const timer = setTimeout(() => finish(new Error('Video metadata did not load. Download the OneDrive file first and check browser codec support.')), 20000);
      video.onloadedmetadata = () => finish();
      video.onerror = () => finish(new Error('This video could not load. Check that it is downloaded and uses a browser-supported codec.'));
      video.src = url;
    });
    if (!Number.isFinite(video.duration) || video.duration < 0.1 || video.duration > 86400 || !video.videoWidth) {
      throw new Error('Choose a playable video between 0.1 seconds and 24 hours long.');
    }
    return { url, duration: video.duration };
  } catch (error) {
    URL.revokeObjectURL(url);
    throw error;
  } finally {
    video.removeAttribute('src');
    video.load();
  }
}

export class LocalMedia {
  constructor(host, status, changed) {
    this.host = host;
    this.status = status;
    this.changed = changed;
    this.entries = new Map();
    this.selected = new Map();
    this.pending = new Set();
    this.restoring = new Set();
    this.restoreRunning = false;
    this.restoreAgain = false;
    this.bulkBusy = false;
    this.version = 0;
    this.disposed = false;
    this.channel = typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel('presentation-local-videos');
    if (this.channel) this.channel.onmessage = event => {
      if (event.data?.type === 'saved') this.restore();
    };
    const storage = element('div');
    const explanation = element('p', 'Optional: save copies of selected videos in this browser for later and other tabs on this computer. Uses disk space; browser storage can be cleared or evicted. Do not use shared computers for private videos.');
    const save = element('button', 'Save selected videos on this browser');
    save.type = 'button';
    const remove = element('button', 'Delete all saved video copies on this browser');
    remove.type = 'button';
    const storageStatus = element('p');
    storageStatus.setAttribute('role', 'status');
    storageStatus.setAttribute('aria-live', 'polite');
    this.storageStatus = storageStatus;
    save.onclick = async () => {
      save.disabled = remove.disabled = true;
      try { await this.saveSelected(); }
      finally { save.disabled = remove.disabled = false; }
    };
    remove.onclick = async () => {
      if (!confirm('Delete all saved video copies for this website on this browser? Original files and current tab selections are not deleted.')) return;
      save.disabled = remove.disabled = true;
      try {
        await videoStore('readwrite', store => store.clear());
        this.storageStatus.textContent = 'Saved browser copies deleted. Open tabs may still have selected files until closed.';
      } catch (error) { this.storageStatus.textContent = 'Could not delete saved browser copies: ' + error.message; }
      finally { save.disabled = remove.disabled = false; }
    };
    storage.append(explanation, save, remove, storageStatus);
    host.before(storage);
  }
  setCues(cues) {
    const entries = new Map();
    for (const cue of cues) {
      if (!['video', 'youtube'].includes(cue.kind) || !cue.asset) continue;
      const key = String(cue.asset.id);
      const entry = entries.get(key) || { asset: cue.asset, kind: cue.kind, end: 0 };
      entry.end = Math.max(entry.end, cue.offset + cue.duration);
      entries.set(key, entry);
    }
    if (JSON.stringify([...entries]) === JSON.stringify([...this.entries])) return;
    this.entries = entries;
    for (const [key, selected] of this.selected) {
      const entry = entries.get(key);
      if (entry && entry.asset.url === selected.source && selected.duration + 0.05 >= entry.end) continue;
      URL.revokeObjectURL(selected.url);
      this.selected.delete(key);
      this.notify('A show change invalidated a selected local video. Choose the correct file again.', true);
    }
    this.render();
    this.version += 1;
    this.changed();
    this.restore();
  }
  async saveSelected() {
    const selections = [...this.selected];
    if (!selections.length) { this.storageStatus.textContent = 'Select local videos in this tab first.'; return; }
    let saved = 0;
    this.storageStatus.textContent = `Saving ${selections.length} video(s) on this browser...`;
    try {
      const persistent = navigator.storage?.persist ? await navigator.storage.persist() : false;
      for (const [key, selected] of selections) {
        await videoStore('readwrite', store => store.put({ file: selected.file, name: selected.name, source: selected.source },
          storedKey(key, selected.source)));
        saved += 1;
        this.storageStatus.textContent = `Saved ${saved} of ${selections.length} video(s) on this browser...`;
        this.channel?.postMessage({ type: 'saved' });
      }
      this.storageStatus.textContent = `Saved ${saved} video(s) on this browser. ` +
        (persistent ? 'Persistent storage granted; clearing browser data still removes them.' : 'Persistent storage was not granted; the browser may evict these copies. Keep the originals and check before the concert.');
    } catch (error) {
      this.storageStatus.textContent = `Saved ${saved} of ${selections.length}. Could not save the rest: ${error.message}. Check disk space and browser storage permissions.`;
    }
  }
  async restore() {
    if (this.restoreRunning) { this.restoreAgain = true; return; }
    this.restoreRunning = true;
    try {
      do {
        this.restoreAgain = false;
        await this.restoreEntries();
      } while (this.restoreAgain && !this.disposed);
    } finally { this.restoreRunning = false; }
  }
  async restoreEntries() {
    for (const [key, entry] of this.entries) {
      if (this.selected.has(key) || this.pending.has(key) || this.restoring.has(key)) continue;
      this.restoring.add(key);
      let media;
      try {
        const saved = await videoStore('readonly', store => store.get(storedKey(key, entry.asset.url)));
        if (!saved) continue;
        media = await readLocalVideo(saved.file);
        const latest = this.entries.get(key);
        if (this.disposed || !latest || latest.asset.url !== entry.asset.url || this.selected.has(key) || this.pending.has(key)) continue;
        if (media.duration + 0.05 < latest.end) {
          this.storageStatus.textContent = `Saved copy of ${entry.asset.name} is too short for this show. Select the correct file again.`;
          continue;
        }
        this.selectMedia(key, saved.file, media, entry.asset.url);
        media = null;
        this.render();
        this.storageStatus.textContent = 'Saved local video copies restored from this browser. Verify the edits and source start before the concert.';
      } catch (error) {
        this.storageStatus.textContent = `Could not restore ${entry.asset.name} from browser storage: ${error.message}. Select the file again.`;
      } finally {
        if (media) URL.revokeObjectURL(media.url);
        this.restoring.delete(key);
      }
    }
  }
  notify(text, error = false) {
    this.status.textContent = text;
    this.status.dataset.error = String(error);
  }
  render() {
    this.host.replaceChildren();
    for (const [key, entry] of this.entries) {
      const row = element('div', undefined, 'local-media-row');
      const chosen = this.selected.get(key);
      row.append(element('strong', entry.asset.name),
        element('p', `${entry.asset.localOnly ? 'Local file required' : 'Optional local replacement'} · needs source through ${entry.end.toFixed(2)}s. ` +
          (chosen ? 'Selected: ' + chosen.name : 'No local file selected.')));
      const label = element('label', 'Choose downloaded copy');
      const input = document.createElement('input');
      input.type = 'file';
      input.accept = '.mp4,.webm,.mov,video/*';
      input.disabled = this.bulkBusy || this.pending.has(key);
      input.onchange = () => this.choose(key, input.files[0]);
      label.append(input);
      const clear = element('button', entry.asset.localOnly ? 'Forget selected file' : 'Use online source');
      clear.disabled = !chosen || this.bulkBusy || this.pending.has(key);
      clear.onclick = () => {
        URL.revokeObjectURL(chosen.url);
        this.selected.delete(key);
        this.version += 1;
        this.render();
        this.changed();
        this.notify(entry.asset.localOnly ? 'Local file removed. This media is NOT ready.' : 'Online media source restored.');
      };
      row.append(label, clear);
      this.host.append(row);
    }
    if (!this.entries.size) this.host.append(element('p', 'No video sources in this presentation. Start a broadcast or load its saved video list.'));
  }
  selectMedia(key, file, media, source) {
    const previous = this.selected.get(key);
    this.selected.set(key, { ...media, file, name: file.name, source });
    if (previous) URL.revokeObjectURL(previous.url);
    this.version += 1;
    this.changed();
  }
  async choose(key, file, bulk = false) {
    if (!file || this.pending.has(key) || (this.bulkBusy && !bulk)) return 'Selection is already in progress.';
    const entry = this.entries.get(key);
    if (!entry) return 'This video is no longer in the show.';
    this.pending.add(key);
    this.render();
    if (!bulk) this.notify('Checking local video metadata. Nothing is being uploaded...');
    let media;
    try {
      media = await readLocalVideo(file);
      const latest = this.entries.get(key);
      if (!latest || latest.asset.url !== entry.asset.url) throw new Error('The show changed while reading this video. Choose the file again.');
      if (media.duration + 0.05 < latest.end) {
        throw new Error(`The local file is too short (${media.duration.toFixed(2)}s); this show needs source through ${latest.end.toFixed(2)}s.`);
      }
      this.selectMedia(key, file, media, entry.asset.url);
      media = null;
      if (!bulk) this.notify('Local video selected for this output computer only. Verify it is the same edit and source zero; matching duration cannot verify the content.');
      return null;
    } catch (error) {
      if (media) URL.revokeObjectURL(media.url);
      if (!bulk) this.notify('Local video not changed: ' + error.message, true);
      return error.message;
    } finally { this.pending.delete(key); this.render(); }
  }
  async chooseMany(files, results) {
    if (this.bulkBusy) return;
    results.replaceChildren();
    if (!this.entries.size) {
      this.notify('Load the saved / on-air video list before selecting files.', true);
      return;
    }
    this.bulkBusy = true;
    this.render();
    const names = new Map(), sources = new Map();
    for (const file of files) {
      const name = matchName(file.name);
      names.set(name, [...(names.get(name) || []), file]);
    }
    for (const [key, entry] of this.entries) {
      const name = matchName(entry.asset.name);
      sources.set(name, [...(sources.get(name) || []), { key, entry }]);
    }
    let matched = 0, skipped = 0;
    try {
      for (const file of files) {
        const name = matchName(file.name), candidates = sources.get(name) || [];
        let detail;
        if (names.get(name).length !== 1 || candidates.length > 1) detail = 'Ambiguous name; select manually.';
        else if (!candidates.length) detail = 'No matching video source; select manually if needed.';
        else if (this.selected.has(candidates[0].key)) detail = 'Already selected; existing choice kept.';
        else {
          this.notify(`Checking ${file.name} locally. Nothing is being uploaded...`);
          const error = await this.choose(candidates[0].key, file, true);
          if (error) detail = error;
          else {
            matched += 1;
            detail = `Selected for ${candidates[0].entry.asset.name}. Verify the edit and start.`;
          }
        }
        if (!detail.startsWith('Selected for ')) skipped += 1;
        results.append(element('li', `${file.name}: ${detail}`));
      }
      const missing = [...this.entries].filter(([key]) => !this.selected.has(key));
      for (const [, entry] of missing) results.append(element('li', `No local file selected for ${entry.asset.name}; select it manually.`));
      this.notify(`${matched} local video(s) selected; ${skipped} file(s) not selected; ${missing.length} source(s) without a local file. Verify each edit and source start.`, !!(skipped || missing.length));
    } finally {
      this.bulkBusy = false;
      this.render();
    }
  }
  resolve(show) {
    return { ...show, cues: show.cues.map(cue => {
      const selected = this.selected.get(String(cue.asset?.id));
      if (!selected || selected.source !== cue.asset.url) return cue;
      return { ...cue, kind: 'video', asset: { ...cue.asset, localOnly: false, url: selected.url } };
    }) };
  }
  health() {
    const required = [...this.entries].filter(([key, entry]) => entry.asset.localOnly && !this.selected.has(key)).length;
    return { required, selected: this.selected.size };
  }
  dispose() {
    this.disposed = true;
    this.channel?.close();
    for (const selected of this.selected.values()) URL.revokeObjectURL(selected.url);
    this.selected.clear();
  }
}
