import { $, config, limitPosition } from './common.js';
import { PresentationPlayer } from './player.js';
import { applyOutput, screenHealth } from './output.js';
import { LocalMedia } from './local-media.js';

const player = new PresentationPlayer($('preview'), $('player-status'), $('allow-playback'));
let state = null, received = 0, lastSuccess = 0, ended = false, latency = 0;
const screenId = [...crypto.getRandomValues(new Uint8Array(16))].map(value => value.toString(16).padStart(2, '0')).join('');
let outputPosition = 0;
let resolvedShow = { cues: [] };
let windowed = false;
function fullscreenState() {
  const active = !!document.fullscreenElement;
  document.body.classList.toggle('audience-fullscreen', active);
  $('audience-fullscreen').hidden = active || windowed;
}
async function enterFullscreen() {
  windowed = false;
  $('fullscreen-status').textContent = '';
  try {
    if (!document.documentElement.requestFullscreen) throw new Error('Fullscreen is unavailable in this browser. Use its fullscreen command (F11 on Windows) or continue in a window.');
    await document.documentElement.requestFullscreen();
    fullscreenState();
  } catch (error) {
    $('fullscreen-status').textContent = 'Could not enter fullscreen: ' + error.message;
    fullscreenState();
  }
}
$('start-fullscreen').onclick = enterFullscreen;
$('continue-windowed').onclick = () => { windowed = true; fullscreenState(); };
document.addEventListener('fullscreenchange', fullscreenState);
const local = new LocalMedia($('local-media-files'), $('local-media-status'), () => {
  if (state) resolvedShow = local.resolve(state.show);
});
local.render();
$('local-media-bulk').onchange = async event => {
  const input = event.target, files = [...input.files];
  if (!files.length) return;
  input.disabled = true;
  try { await local.chooseMany(files, $('local-media-bulk-results')); }
  finally { input.value = ''; input.disabled = false; }
};
function toggleSetup(open) {
  $('local-media-panel').hidden = !open;
  $('open-local-media').hidden = !open;
  document.body.classList.toggle('audience-setup', open);
}
$('open-local-media').onclick = () => toggleSetup(true);
$('close-local-media').onclick = () => toggleSetup(false);
window.addEventListener('keydown', event => {
  if (event.code === 'KeyF' && !event.repeat && !event.ctrlKey && !event.metaKey && !event.altKey &&
    !event.target.closest('input,textarea,select')) {
    event.preventDefault();
    enterFullscreen();
  }
  if (event.code === 'KeyL' && !event.repeat && !event.ctrlKey && !event.metaKey && !event.altKey &&
    !event.target.closest('input,textarea,select')) {
    event.preventDefault();
    toggleSetup($('local-media-panel').hidden);
  }
});
$('load-local-media').onclick = async () => {
  const abort = new AbortController(), timer = setTimeout(() => abort.abort(), 10000);
  $('load-local-media').disabled = true;
  try {
    const response = await fetch(config.stateUrl.replace(/state$/, 'media'), { credentials: 'omit', cache: 'no-store', signal: abort.signal });
    if (!response.ok) throw new Error('HTTP ' + response.status);
    const value = await response.json();
    // Never let an older preparation response replace the current on-air manifest.
    local.setCues(state?.active ? state.show.cues : value.cues);
    local.notify('Video list loaded. Choose copies on this output computer; hide setup before performance.');
  } catch (error) { local.notify('Could not load video list: ' + error.message, true); }
  finally { clearTimeout(timer); $('load-local-media').disabled = false; }
};
window.addEventListener('pagehide', () => local.dispose());
async function poll() {
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), 3500);
  try {
    const start = performance.now();
    const response = await fetch(config.stateUrl, { credentials: 'omit', cache: 'no-store', signal: abort.signal });
    if (response.status === 404) { ended = true; throw new Error('This presentation link has ended or been replaced.'); }
    if (!response.ok) throw new Error('HTTP ' + response.status);
    state = await response.json();
    if (state.active) local.setCues(state.show.cues);
    resolvedShow = local.resolve(state.show);
    received = performance.now();
    latency = state.playing ? (received - start) / 2000 : 0;
    lastSuccess = received;
    $('connection-status').textContent = state.active ? '' : 'Waiting for the presenter…';
  } catch (error) {
    state = null;
    $('connection-status').textContent = 'Presentation unavailable: ' + error.message + (ended ? '' : ' Reconnecting…');
  } finally {
    clearTimeout(timer);
    if (!ended) setTimeout(poll, 500);
  }
}
function frame() {
  if (!state || performance.now() - lastSuccess > 5000) {
    player.render({ cues: [] }, 0, false, true);
    applyOutput($('preview'), {}, true);
  }
  else {
    const now = limitPosition(state.show.cues, state.position, (performance.now() - received) / 1000 + latency, state.playing, state.musicBoundary);
    outputPosition = now.position;
    player.muted = !!state.muted || state.output?.pattern !== undefined && state.output.pattern !== 'off';
    player.render(resolvedShow, now.position, now.playing, state.black || !state.active,
      state.placeholder ? state.placeholderAsset : null, state.musicFrozen, state.cutCue);
    applyOutput($('preview'), state.output, state.black || !state.active);
  }
  requestAnimationFrame(frame);
}
poll();
frame();
let reporting = false;
setInterval(async () => {
  if (reporting || ended || !state?.active) return;
  reporting = true;
  const abort = new AbortController(), timer = setTimeout(() => abort.abort(), 3500);
  try {
    const health = screenHealth(player), localMedia = local.health();
    if (localMedia.required) {
      health.ready = false;
      health.error = `${localMedia.required} required local video(s) not selected on this output computer.`;
    }
    const response = await fetch(config.reportUrl, { method: 'POST', credentials: 'omit',
      headers: { 'Content-Type': 'application/json' }, signal: abort.signal,
      body: JSON.stringify({ id: screenId, position: outputPosition, ...health, localMedia }) });
    if (!response.ok) throw new Error('HTTP ' + response.status);
  } catch (error) { $('connection-status').textContent = 'Screen status reporting failed: ' + error.message; }
  finally { clearTimeout(timer); reporting = false; }
}, 2000);
