import { $, element } from './common.js';
import { PresentationPlayer } from './player.js';

function reviewTimeline(show) {
  const notes = [];
  const pictures = show.cues.filter(cue => cue.lane === 'picture').sort((a, b) => a.start - b.start);
  if (!pictures.length) notes.push('No picture cues in this presentation.');
  if (pictures[0]?.start > 0.001) notes.push(`The first picture starts at ${pictures[0].start.toFixed(1)}s; review the opening gap.`);
  for (let index = 1; index < pictures.length; index++) {
    const previous = pictures[index - 1], cue = pictures[index];
    const difference = cue.start - (previous.start + previous.duration);
    if (difference > 0.001) notes.push(`Gap of ${difference.toFixed(1)}s between "${previous.name}" and "${cue.name}"; check the held picture.`);
    else if (difference < -0.001) notes.push(`Overlap of ${(-difference).toFixed(1)}s between "${previous.name}" and "${cue.name}"; review the crossfade.`);
  }
  const unknown = show.cues.filter(cue => cue.kind === 'youtube' && !cue.asset?.duration);
  if (unknown.length) notes.push(`${unknown.length} YouTube cue(s) have no saved source length; verify their stop points.`);
  if (show.cues.some(cue => cue.kind === 'youtube')) notes.push('YouTube needs an internet connection and can be interrupted by ads or buffering. Rehearse on the audience device.');
  if (show.youtubeTransitions !== false && !show.music &&
      show.cues.some(cue => cue.kind === 'youtube' && ((cue.youtubeBlackHold ?? 3) > 0 || (cue.youtubeBlackFade ?? 1) > 0)))
    notes.push('YouTube openings play muted behind black before fading in; check that no important picture or sound is missed.');
  if (show.cues.some(cue => cue.asset?.localOnly)) notes.push('Select and test each local video on every audience device; this check cannot inspect those files.');
  if (show.music) {
    const events = show.music.events || [];
    if (!events.length) notes.push('Linked music has no visual events; add a mapping before broadcasting.');
    const mapped = new Set(events.map(event => event.cueId));
    const missing = pictures.filter(cue => !mapped.has(cue.id));
    if (missing.length) notes.push(`${missing.length} picture cue(s) have no direct musical event. They may still run within another event; review intended jumps.`);
  }
  return notes;
}

async function checkAsset(cues, signal) {
  const cue = cues[0];
  if (cue.asset?.localOnly) return 'Warning: local-only video. Choose and rehearse its downloaded copy on EVERY audience/output computer; controller checks cannot verify those files.';
  if (!cue.asset?.url) throw new Error('Missing library media. Re-add the asset to this cue.');
  const host = element('div', undefined, 'preflight-probe');
  host.setAttribute('aria-hidden', 'true');
  document.body.append(host);
  const player = new PresentationPlayer(host, element('p'), element('button'));
  player.muted = true;
  try {
    const layer = player.create(cue);
    await new Promise((resolve, reject) => {
      const start = performance.now();
      const finish = error => {
        clearInterval(timer);
        signal.removeEventListener('abort', cancelled);
        if (error) reject(error); else resolve();
      };
      const cancelled = () => finish(new Error('Checks cancelled.'));
      const timer = setInterval(() => {
        if (layer.error) finish(new Error(layer.error));
        else if (layer.ready && (!layer.video || layer.video.readyState >= 3)) finish();
        else if (performance.now() - start > 12000) finish(new Error('Timed out loading/buffering media. Check the URL, codec and network.'));
      }, 100);
      signal.addEventListener('abort', cancelled, { once: true });
      if (signal.aborted) cancelled();
    });
    const length = layer.video?.duration ?? layer.yt?.getDuration?.();
    if (['video', 'audio', 'youtube'].includes(cue.kind)) {
      if (!Number.isFinite(length) || length <= 0) return 'Warning: player loaded, but duration and excerpt bounds could not be verified. Rehearse this cue.';
      const invalid = cues.find(item => item.offset + item.duration > length + 0.05);
      if (invalid) throw new Error(`"${invalid.name}" extends beyond this media (${length.toFixed(1)} seconds). Shorten it or change the in point.`);
    }
    return cue.kind === 'youtube'
      ? 'YouTube embed ready and excerpt bounds checked. Playback, sound and buffering still need a rehearsal.'
      : cue.kind === 'image' ? 'Image loaded.' : 'Media loaded with initial playback data; excerpt bounds checked. Full playback is not pre-buffered.';
  } finally {
    player.clear();
    host.remove();
  }
}

export function setupPreflight(getShow) {
  let running = null;
  $('cancel-preflight').onclick = () => running?.abort();
  $('run-preflight').onclick = async () => {
    if (running) return;
    const controller = new AbortController();
    running = controller;
    $('run-preflight').disabled = true;
    $('cancel-preflight').hidden = false;
    $('preflight-results').replaceChildren();
    $('preflight-review').replaceChildren(element('li', 'Reviewing the running order...'));
    $('preflight-status').textContent = 'Loading timeline...';
    try {
      const show = await getShow();
      if (!show.cues.length) throw new Error('Add timeline cues before running checks.');
      const review = reviewTimeline(show);
      $('preflight-review').replaceChildren(...(review.length ? review : ['No running-order points identified. Still rehearse the complete show.'])
        .map(note => element('li', note)));
      const groups = new Map();
      for (const cue of show.cues) {
        if (!['image', 'video', 'audio', 'youtube'].includes(cue.kind)) continue;
        const key = cue.assetId ?? cue.id;
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(cue);
      }
      let failed = 0, warned = 0, checked = 0;
      for (const warning of show.readinessWarnings || []) {
        $('preflight-results').append(element('li', 'Needs attention: ' + warning));
        warned += 1;
      }
      for (const cues of groups.values()) {
        if (controller.signal.aborted) break;
        const row = element('li', cues[0].name + ': checking...');
        $('preflight-results').append(row);
        $('preflight-status').textContent = `Checking media ${++checked} of ${groups.size}...`;
        try {
          const result = await checkAsset(cues, controller.signal);
          row.textContent = cues[0].name + ': ' + result;
          if (result.startsWith('Warning:')) warned += 1;
        } catch (error) {
          if (controller.signal.aborted) { row.textContent = 'Checks cancelled.'; break; }
          failed += 1;
          row.textContent = cues[0].name + ': FAILED: ' + error.message;
          row.classList.add('danger');
        }
      }
      $('preflight-status').textContent = controller.signal.aborted ? 'Checks cancelled. Results are incomplete.'
        : `Media checks finished: ${failed} failed, ${warned} warnings. ${failed || warned ? 'Needs attention.' : 'Ready for rehearsal.'} ${groups.size ? '' : 'No external media to load. '}Test sound and rehearse on every audience device.`;
    } catch (error) {
      $('preflight-review').replaceChildren(element('li', 'Running-order review could not be completed.'));
      $('preflight-status').textContent = 'Could not check presentation: ' + error.message;
    } finally {
      running = null;
      $('run-preflight').disabled = false;
      $('cancel-preflight').hidden = true;
    }
  };
  $('test-sound').onclick = async () => {
    const button = $('test-sound');
    let audio;
    button.disabled = true;
    try {
      audio = new AudioContext();
      await audio.resume();
      if (audio.state !== 'running') throw new Error('The browser has not allowed audio playback.');
      const oscillator = audio.createOscillator();
      const gain = audio.createGain();
      oscillator.connect(gain).connect(audio.destination);
      gain.gain.setValueAtTime(0, audio.currentTime);
      gain.gain.linearRampToValueAtTime(0.1, audio.currentTime + 0.03);
      gain.gain.linearRampToValueAtTime(0, audio.currentTime + 0.5);
      oscillator.frequency.value = 440;
      oscillator.start();
      oscillator.stop(audio.currentTime + 0.5);
      await new Promise(resolve => { oscillator.onended = resolve; });
      $('sound-check-status').textContent = 'Test tone sent. Confirm you heard it on the correct speakers. This does not verify video/YouTube autoplay or audience devices.';
    } catch (error) {
      $('sound-check-status').textContent = 'Sound check failed: ' + error.message;
    } finally {
      if (audio) await audio.close();
      button.disabled = false;
    }
  };
}
