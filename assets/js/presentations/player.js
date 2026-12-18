import { element } from './common.js';

let youtube;
function loadYoutube() {
  if (window.YT?.Player) return Promise.resolve(window.YT);
  if (!youtube) {
    youtube = new Promise((resolve, reject) => {
      const script = document.createElement('script');
      const timer = setTimeout(() => reject(new Error('YouTube did not load. Check the connection.')), 12000);
      window.onYouTubeIframeAPIReady = () => { clearTimeout(timer); resolve(window.YT); };
      script.onerror = () => { clearTimeout(timer); reject(new Error('YouTube could not load.')); };
      script.src = 'https://www.youtube.com/iframe_api';
      document.head.append(script);
    }).catch(error => { youtube = null; throw error; });
  }
  return youtube;
}

export async function youtubeMetadata(asset) {
  const host = element('div', undefined, 'preflight-probe');
  host.setAttribute('aria-hidden', 'true');
  host.style.height = '200px';
  document.body.append(host);
  const player = new PresentationPlayer(host, element('p'), element('button'));
  try {
    const layer = player.create({ id: 'duration-probe', name: asset.name, kind: 'youtube', lane: 'picture', asset });
    return await new Promise((resolve, reject) => {
      const start = performance.now();
      let requestedPlayback = false;
      const timer = setInterval(() => {
        const length = layer.ready && layer.yt?.getDuration?.();
        if (!layer.error && layer.ready && !length && !requestedPlayback) {
          requestedPlayback = true;
          try {
            layer.yt.mute();
            layer.yt.playVideo();
          } catch (error) {
            clearInterval(timer);
            reject(new Error('Could not start muted YouTube metadata check: ' + error.message));
            return;
          }
        }
        if (layer.error || (Number.isFinite(length) && length >= 0.1) || performance.now() - start > 12000) {
          clearInterval(timer);
          if (layer.error) reject(new Error(layer.error));
          else if (Number.isFinite(length) && length >= 0.1) resolve({
            duration: Math.round(length * 1000) / 1000,
            title: layer.yt?.getVideoData?.()?.title || null,
          });
          else reject(new Error('YouTube did not provide a video duration.'));
        }
      }, 100);
    });
  } finally {
    player.clear();
    host.remove();
  }
}

export async function youtubeDuration(asset) {
  return (await youtubeMetadata(asset)).duration;
}

export async function youtubePlaylist(id) {
  const yt = await loadYoutube();
  const host = element('div', undefined, 'preflight-probe');
  host.setAttribute('aria-hidden', 'true');
  host.style.height = '200px';
  document.body.append(host);
  let player;
  try {
    return await new Promise((resolve, reject) => {
      let timer;
      const finish = (error, value) => {
        clearTimeout(timer);
        if (error) reject(error); else resolve(value);
      };
      timer = setTimeout(() => finish(new Error('YouTube did not return this playlist. Check that it is public or unlisted and embeddable.')), 15000);
      const frame = element('iframe');
      frame.title = 'YouTube playlist import';
      frame.allow = 'autoplay; encrypted-media';
      frame.referrerPolicy = 'strict-origin-when-cross-origin';
      frame.src = 'https://www.youtube-nocookie.com/embed/videoseries?' + new URLSearchParams({
        enablejsapi: '1', playsinline: '1', listType: 'playlist', list: id, origin: location.origin,
      });
      host.append(frame);
      player = new yt.Player(frame, { events: {
        onReady: event => event.target.cuePlaylist({ listType: 'playlist', list: id }),
        onStateChange: event => {
          if (event.data !== 5) return;
          const ids = event.target.getPlaylist();
          if (!Array.isArray(ids) || !ids.length || !ids.every(value => /^[A-Za-z0-9_-]{11}$/.test(value))) {
            finish(new Error('YouTube returned no usable videos for this playlist.'));
          } else finish(null, ids);
        },
        onError: event => finish(new Error('YouTube playlist could not be loaded (error ' + event.data + ').')),
      } });
    });
  } finally {
    player?.destroy();
    host.remove();
  }
}

export class PresentationPlayer {
  constructor(host, status, unlock) {
    this.host = host;
    this.status = status;
    this.unlock = unlock;
    this.layers = new Map();
    this.signature = '';
    this.source = null;
    this.lanes = new Map();
    this.muted = false;
    this.blocked = false;
    unlock.onclick = () => {
      this.blocked = false;
      unlock.hidden = true;
      this.status.textContent = '';
      for (const layer of this.layers.values()) layer.lastPlay = 0;
      this.render(this.lastShow, this.lastPosition, this.lastPlaying, this.lastBlack);
    };
  }
  error(message, blocked = false) {
    this.status.textContent = message;
    this.status.dataset.error = 'true';
    if (blocked) {
      this.blocked = true;
      this.unlock.hidden = false;
    }
  }
  clear() {
    for (const layer of this.layers.values()) {
      layer.disposed = true;
      clearTimeout(layer.timer);
      if (layer.video) { layer.video.pause(); layer.video.removeAttribute('src'); layer.video.load(); }
      layer.yt?.destroy();
      layer.node.remove();
    }
    this.layers.clear();
  }
  create(cue) {
    const node = element('div', undefined, 'media-layer');
    if (cue.lane === 'picture') node.style.background = '#000';
    const layer = { node, cue, disposed: false, lastSeek: 0, lastPlay: 0, ready: false };
    node.dataset.cue = cue.id;
    this.host.append(node);
    this.layers.set(cue.id, layer);
    const fail = message => {
      if (!layer.disposed) {
        layer.error = message;
        this.error(cue.name + ': ' + message);
      }
    };
    if (cue.asset?.localOnly) {
      fail('Local video required on this output device. Open Local video setup and choose the downloaded file.');
      return layer;
    }
    if (cue.kind === 'text') {
      node.classList.add('caption', cue.position);
      node.style.color = cue.color;
      node.style.fontSize = cue.fontSize + 'cqh';
      node.append(element('span', cue.text));
      layer.ready = true;
    } else if (cue.kind === 'blank') {
      node.style.background = '#000';
      layer.ready = true;
    } else if (cue.kind === 'image') {
      const image = new Image();
      image.alt = '';
      image.onload = () => { layer.ready = true; clearTimeout(layer.timer); };
      image.onerror = () => fail('Image could not load.');
      image.src = cue.asset.url;
      node.append(image);
    } else if (cue.kind === 'youtube') {
      loadYoutube().then(yt => {
        if (layer.disposed) return;
        const frame = element('iframe');
        frame.title = cue.name;
        frame.allow = 'autoplay; encrypted-media; fullscreen';
        frame.referrerPolicy = 'strict-origin-when-cross-origin';
        frame.src = 'https://www.youtube-nocookie.com/embed/' + cue.asset.url + '?' + new URLSearchParams({
          enablejsapi: '1', playsinline: '1', controls: '0', disablekb: '1', rel: '0', origin: location.origin,
        });
        node.append(frame);
        layer.yt = new yt.Player(frame, { events: {
          onReady: () => { layer.ready = true; clearTimeout(layer.timer); },
          onAutoplayBlocked: () => { if (!layer.disposed) this.error('Select Allow media playback and sound.', true); },
          onError: ({ data }) => fail('YouTube playback error ' + data + '.'),
        } });
      }).catch(error => fail(error.message));
    } else {
      const video = document.createElement(cue.kind === 'audio' ? 'audio' : 'video');
      layer.video = video;
      video.preload = 'auto';
      video.playsInline = true;
      video.muted = true;
      video.onloadedmetadata = () => { layer.ready = true; clearTimeout(layer.timer); };
      video.onerror = () => fail('Media could not load or the browser does not support its format.');
      video.src = cue.asset.url;
      node.append(video);
    }
    if (!layer.ready) layer.timer = setTimeout(() => fail('Media is still loading. Check the connection and media URL.'), 15000);
    return layer;
  }
  render(show = { cues: [] }, position = 0, playing = false, black = false, placeholder = null, frozen = false, cutCue = null) {
    if (placeholder) {
      show = { cues: [{ id: 'placeholder-' + placeholder.id, name: placeholder.name, lane: 'picture', kind: 'image',
        start: 0, duration: 86400, offset: 0, volume: 0, transition: 'cut', fade: 0, fadeOut: 0, asset: placeholder }] };
      position = 0;
      playing = false;
    }
    this.lastShow = show;
    this.lastPosition = position;
    this.lastPlaying = playing;
    this.lastBlack = black;
    const signature = show === this.source ? this.signature : JSON.stringify(show);
    this.source = show;
    if (signature !== this.signature) {
      this.clear();
      this.signature = signature;
      this.status.textContent = '';
      this.lanes = new Map(['picture', 'audio', 'text'].map(lane => [
        lane, show.cues.filter(cue => cue.lane === lane).sort((a, b) => a.start - b.start),
      ]));
    }
    const wanted = new Map();
    let pictureVisibility = 1;
    for (const [lane, cues] of this.lanes) {
      const index = cues.findLastIndex(cue => position >= cue.start && position < cue.start + cue.duration);
      const active = cues[index];
      if (active) {
        const elapsed = position - active.start;
        const previous = cues[index - 1];
        const next = cues[index + 1];
        const youtubeOpening = lane === 'picture' && active.kind === 'youtube' &&
          show.youtubeTransitions !== false && !show.music && active.id !== cutCue && !frozen;
        const hold = Math.min(active.youtubeBlackHold ?? 3, active.duration * 0.6);
        const openingFade = Math.min(active.youtubeBlackFade ?? 1, Math.max(0, active.duration - hold));
        const openingEnabled = youtubeOpening && (hold > 0 || openingFade > 0);
        const opening = !openingEnabled ? 1 : elapsed < hold ? 0
          : openingFade ? Math.min(1, (elapsed - hold) / openingFade) : 1;
        const overlap = previous ? previous.start + previous.duration - active.start : 0;
        const blending = !openingEnabled && !frozen && active.id !== cutCue && overlap > 0.0001 && elapsed < overlap;
        const fade = frozen || active.id === cutCue ? 1 : overlap > 0.0001 ? Math.min(1, elapsed / overlap)
          : active.transition !== 'cut' && active.fade > 0 ? Math.min(1, elapsed / active.fade) : 1;
        let out = active.fadeOut > 0 ? Math.min(1, (active.duration - elapsed) / active.fadeOut) : 1;
        if (lane === 'picture' && active.kind === 'youtube' && active.advance === 'auto' &&
            next?.kind === 'youtube' && show.youtubeTransitions !== false && !show.music &&
            ((next.youtubeBlackHold ?? 3) > 0 || (next.youtubeBlackFade ?? 1) > 0) &&
            active.id !== cutCue && !frozen) {
          const outgoing = Math.max(0, Math.min(1, Math.min(next.start, active.start + active.duration) - position));
          out = Math.min(out, outgoing);
          pictureVisibility = outgoing;
        }
        if (blending) {
          wanted.set(previous.id, { cue: previous, time: previous.offset + position - previous.start,
            playing, opacity: lane === 'picture' ? 1 : 1 - fade,
            volume: previous.volume * (1 - fade), z: lane === 'text' ? 3 : 1 });
        } else if (!openingEnabled && active.transition === 'crossfade' && fade < 1 && previous
          && Math.abs(previous.start + previous.duration - active.start) < 0.002 && lane !== 'audio') {
          wanted.set(previous.id, { cue: previous, time: previous.offset + previous.duration - 0.03,
            playing: false, opacity: lane === 'text' ? (1 - fade) * out : out, volume: 0, z: lane === 'text' ? 3 : 1 });
        }
        if (openingEnabled && previous?.kind === 'youtube' && previous.advance === 'manual' &&
            overlap <= 0.0001 && elapsed < 1) {
          wanted.set(previous.id, { cue: previous, time: previous.offset + previous.duration - 0.02,
            playing: false, opacity: 1 - elapsed, volume: 0, z: 1 });
        }
        if (openingEnabled) pictureVisibility = Math.min(pictureVisibility, Math.max(opening,
          previous?.kind === 'youtube' && previous.advance === 'manual' && overlap <= 0.0001 ? Math.max(0, 1 - elapsed) : 0));
        wanted.set(active.id, { cue: active, time: active.offset + elapsed, playing,
          opacity: (openingEnabled ? opening : fade) * out,
          volume: active.volume * (openingEnabled ? opening : fade) * out, z: lane === 'text' ? 4 : 2 });
      } else if (lane === 'picture') {
        const previous = cues.findLast(cue => cue.start + cue.duration <= position);
        const next = cues.find(cue => cue.start > position);
        const fadedToNext = previous?.kind === 'youtube' && previous.advance === 'auto' &&
          next?.kind === 'youtube' && show.youtubeTransitions !== false && !show.music &&
          ((next.youtubeBlackHold ?? 3) > 0 || (next.youtubeBlackFade ?? 1) > 0);
        if (fadedToNext) pictureVisibility = 0;
        if (previous && ['video', 'youtube'].includes(previous.kind) && !previous.fadeOut && !fadedToNext) {
          wanted.set(previous.id, { cue: previous, time: previous.offset + Math.max(0, previous.duration - 0.02),
            playing: false, opacity: 1, volume: 0, z: 1 });
        }
      }
      const upcoming = cues.find(cue => cue.start > position && cue.start <= position + 3);
      if (upcoming) wanted.set(upcoming.id, { cue: upcoming, time: upcoming.offset, playing: false,
        opacity: 0, volume: 0, z: 0 });
    }
    for (const [id, layer] of this.layers) {
      if (!wanted.has(id)) {
        layer.disposed = true;
        clearTimeout(layer.timer);
        layer.video?.pause();
        if (layer.video) { layer.video.removeAttribute('src'); layer.video.load(); }
        layer.yt?.destroy();
        layer.node.remove();
        this.layers.delete(id);
      }
    }
    for (const state of wanted.values()) {
      const layer = this.layers.get(state.cue.id) || this.create(state.cue);
      layer.node.style.opacity = String(black ? 0 : state.opacity * (state.cue.lane === 'text' ? pictureVisibility : 1));
      layer.node.style.zIndex = String(state.z);
      const volume = this.muted || black || state.cue.muted ? 0 : state.volume;
      if (!layer.ready) continue;
      const now = performance.now();
      if (layer.video) {
        const video = layer.video;
        video.muted = volume === 0;
        video.volume = volume;
        const target = Math.min(state.time, Math.max(0, video.duration - 0.02));
        if (Math.abs(video.currentTime - target) > (state.playing ? 0.35 : 0.03) && now - layer.lastSeek > 700) {
          video.currentTime = target;
          layer.lastSeek = now;
        }
        if (!state.playing) video.pause();
        else if (video.paused && now - layer.lastPlay > 1000 && !this.blocked) {
          layer.lastPlay = now;
          video.play().catch(error => {
            if (layer.disposed || error.name === 'AbortError') return;
            this.error('Playback could not start: ' + error.message + '. Select Allow media playback.', true);
          });
        }
      } else if (layer.yt) {
        const yt = layer.yt;
        const length = yt.getDuration?.();
        const currentTime = yt.getCurrentTime();
        const endFrame = Number.isFinite(length) && length > 0
          ? Math.max(0, length - Math.min(2, length / 4, Math.max(0, length - state.cue.offset) / 2)) : Infinity;
        const target = Math.min(state.time, endFrame);
        const playing = state.playing && state.time < endFrame && currentTime < endFrame;
        const outputVolume = state.playing && !playing ? 0 : volume;
        if (layer.volume !== outputVolume) {
          if (outputVolume === 0) yt.mute(); else { yt.setVolume(outputVolume * 100); yt.unMute(); }
          layer.volume = outputVolume;
        }
        if (Math.abs(currentTime - target) > (playing ? 0.7 : 0.05)
          && now - layer.lastSeek > 900) {
          yt.seekTo(target, true);
          layer.lastSeek = now;
        }
        const code = yt.getPlayerState();
        if (!playing && code !== 2 && code !== -1) yt.pauseVideo();
        else if (playing && code !== 1 && code !== 3 && now - layer.lastPlay > 1000 && !this.blocked) {
          layer.lastPlay = now;
          yt.playVideo();
        }
      }
    }
  }
}
