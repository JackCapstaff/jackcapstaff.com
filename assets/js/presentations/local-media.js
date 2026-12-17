import { element } from './common.js';

function matchName(name) {
  return name.replace(/\.(mp4|webm|mov)$/i, '').trim().toLowerCase();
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
    this.bulkBusy = false;
    this.version = 0;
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
      const previous = this.selected.get(key);
      this.selected.set(key, { ...media, name: file.name, source: entry.asset.url });
      if (previous) URL.revokeObjectURL(previous.url);
      media = null;
      this.version += 1;
      this.changed();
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
    for (const selected of this.selected.values()) URL.revokeObjectURL(selected.url);
    this.selected.clear();
  }
}
