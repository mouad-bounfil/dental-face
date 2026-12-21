const $ = id => document.getElementById(id);
let room = null, active = null, busy = false, muted = false, speakerMuted = false;
const SESSION_LIMIT_MS = 5 * 60 * 1000;
let timer = null, expiryTimer = null, startedAt = null;

function setStatus(text, state = '') {
  $('status').textContent = text;
  $('status').dataset.state = state;
}
function controls(live) {
  $('stop').disabled = !live;
  $('mute').disabled = !live;
  $('speaker').disabled = !live;
  $('start').disabled = busy || live;
  $('connect').hidden = live;
  document.body.classList.toggle('connecting', busy);
  $('call-controls').hidden = !live;
}
function updateToggle(id, pressed, label, icon) {
  const button = $(id);
  button.setAttribute('aria-pressed', String(pressed));
  button.setAttribute('aria-label', label);
  button.title = label;
  button.querySelector('use').setAttribute('href', `#i-${icon}`);
}
function startTimer() {
  startedAt = Date.now();
  clearInterval(timer);
  clearTimeout(expiryTimer);
  const connection = room;
  let expired = false;
  const expire = () => {
    if (expired || room !== connection || !room) return;
    expired = true;
    void stop()
      .then(() => setStatus('Les cinq minutes sont écoulées. Vous pouvez rappeler.'))
      .catch(error => setStatus(error.message, 'error'));
  };
  const tick = () => {
    const elapsed = Date.now() - startedAt;
    const seconds = Math.ceil(Math.max(0, SESSION_LIMIT_MS - elapsed) / 1000);
    $('session-timer').textContent = `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
    if (elapsed >= SESSION_LIMIT_MS) expire();
  };
  tick();
  timer = setInterval(tick, 1000);
  expiryTimer = setTimeout(expire, SESSION_LIMIT_MS);
}

function showVideo(visible) {
  const placeholder = $('placeholder');
  placeholder.inert = visible;
  if (!visible) $('media').parentElement.style.removeProperty('--video-ratio');
  placeholder.classList.toggle('leaving', visible);
}

function showSpeaking(speaking) {
  $('call-surface').classList.toggle('local-speaking', speaking && !muted);
}

async function stop() {
  const current = room, session = active;
  room = null; active = null;
  showSpeaking(false);
  clearInterval(timer); timer = null;
  clearTimeout(expiryTimer); expiryTimer = null;
  showVideo(false);
  if (current) await current.disconnect();
  $('media').replaceChildren();
  muted = false; speakerMuted = false;
  updateToggle('mute', false, 'Couper le micro', 'mic');
  updateToggle('speaker', false, 'Couper le son', 'volume');
  $('start').textContent = 'Démarrer l’appel';
  $('session-timer').textContent = '00:00';
  $('mode').textContent = 'Appel de 5 minutes maximum';
  controls(false);
  if (session) {
    const response = await fetch(`/api/presenter/sessions/${encodeURIComponent(session.room)}`, { method: 'DELETE', keepalive: true });
    if (!response.ok) throw new Error('Déconnexion en cours sur le serveur.');
  }
}
$('connect').onsubmit = async event => {
  event.preventDefault(); if (busy || room) return;
  const query = new URLSearchParams(new FormData(event.currentTarget));
  const pending = new AbortController();
  const cancel = () => pending.abort();
  callSurface.addEventListener('close', cancel, {once:true});
  $('session-timer').textContent = '05:00';
  busy = true; controls(false); setStatus('Connexion à l’assistant du cabinet…');
  $('start').textContent = 'Connexion…';
  try {
    const { Room, RoomEvent, Track } = await import('https://esm.sh/livekit-client@2.15.6');
    if (pending.signal.aborted) return;
    const stage = $('media').getBoundingClientRect();
    if (stage.width <= stage.height) query.set('video_layout', 'portrait');
    const response = await fetch(`/api/presenter/sessions?${query}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    if (!response.ok) {
      const result = await response.json().catch(() => ({}));
      throw new Error(response.status === 404 ? 'The presenter route is unavailable. Restart the API and refresh this page.' : typeof result.detail === 'string' ? result.detail : 'Could not start the conversation.');
    }
    const result = await response.json();
    active = { room: result.room };
    if (pending.signal.aborted) return await stop();
    $('mode').textContent = result.avatar_enabled ? 'Chargement de l’avatar…' : 'Appel vocal';
    const connection = new Room(); room = connection;
    connection.on(RoomEvent.TrackSubscribed, track => {
      if (room !== connection) return;
      const element = track.attach();
      element.muted = speakerMuted;
      if (track.kind === Track.Kind.Video) {
        element.playsInline = true;
        const fitStage = () => {
          if (!element.videoWidth || !element.videoHeight) return;
          $('media').parentElement.style.setProperty(
            '--video-ratio', element.videoWidth / element.videoHeight
          );
        };
        const reveal = () => {
          if (room !== connection || element.parentElement !== $('media')) return;
          fitStage();
          element.classList.add('video-ready');
          showVideo(true);
        };
        element.addEventListener('playing', reveal, { once: true });
        element.addEventListener('resize', () => {
          if (room === connection && element.parentElement === $('media') && element.classList.contains('video-ready')) fitStage();
        });
        $('media').append(element);
        if (!element.paused && element.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) reveal();
      } else {
        $('media').append(element);
      }
    });
    connection.on(RoomEvent.TrackUnsubscribed, track => {
      track.detach().forEach(el => el.remove());
      if (room === connection && !$('media').querySelector('.video-ready')) showVideo(false);
    });
    connection.on(RoomEvent.ActiveSpeakersChanged, speakers => {
      if (room === connection) showSpeaking(speakers.includes(connection.localParticipant));
    });
    connection.on(RoomEvent.Reconnecting, () => {
      if (room !== connection) return;
      showSpeaking(false);
      setStatus('Reconnexion…');
    });
    connection.on(RoomEvent.Reconnected, () => { if (room === connection) setStatus('Connexion rétablie.', 'live'); });
    connection.on(RoomEvent.Disconnected, () => {
      if (room === connection) void stop().then(() => setStatus('Appel terminé. Vous pouvez rappeler.')).catch(error => setStatus(error.message, 'error'));
    });
    await connection.connect(result.url, result.token);
    if (room !== connection) return;
    await connection.localParticipant.setMicrophoneEnabled(true);
    if (room !== connection) return;
    startTimer();
    setStatus('Vous pouvez parler après le message d’accueil.', 'live');
  } catch (error) {
    try { await stop(); } catch { /* Server expiry remains the backup cleanup. */ }
    if (!pending.signal.aborted) setStatus(error.name === 'NotAllowedError' ? 'Autorisez le microphone pour démarrer l’appel.' : 'Connexion impossible. Réessayez ou appelez le cabinet au 05 22 93 17 57.', 'error');
  } finally { callSurface.removeEventListener('close', cancel); busy = false; controls(Boolean(room)); }
};
$('stop').onclick = async () => {
  try { await stop(); setStatus('Appel terminé. Vous pouvez rappeler.'); }
  catch (error) { setStatus(error.message, 'error'); }
};
$('mute').onclick = async () => {
  if (!room) return;
  try {
    await room.localParticipant.setMicrophoneEnabled(muted); muted = !muted;
    if (muted) showSpeaking(false);
    updateToggle('mute', muted, muted ? 'Activer le micro' : 'Couper le micro', muted ? 'mic-off' : 'mic');
    setStatus(muted ? 'Micro coupé.' : 'Micro activé.', 'live');
  } catch { setStatus('Microphone indisponible.', 'error'); }
};
$('speaker').onclick = () => {
  speakerMuted = !speakerMuted;
  $('media').querySelectorAll('audio, video').forEach(element => { element.muted = speakerMuted; });
  updateToggle('speaker', speakerMuted, speakerMuted ? 'Activer le son' : 'Couper le son', speakerMuted ? 'volume-off' : 'volume');
};
const callSurface = $('call-surface');
const fullscreenButton = $('fullscreen');

function updateFullscreen() {
  const expanded =
    callSurface.classList.contains('viewport-fullscreen');
  const label = expanded ? 'Réduire la fenêtre' : 'Plein écran';
  fullscreenButton.setAttribute('aria-label', label);
  fullscreenButton.title = label;
  fullscreenButton.querySelector("use").setAttribute("href", expanded ? "#i-collapse" : "#i-expand");
}

fullscreenButton.onclick = () => {
  callSurface.classList.toggle('viewport-fullscreen');
  updateFullscreen();
};
$('talk').onclick = () => {
  callSurface.classList.add('viewport-fullscreen');
  updateFullscreen();
  callSurface.showModal();
};
$('menu').onclick = () => $('about').showModal();
document.querySelectorAll('[data-service]').forEach(button => {
  button.addEventListener('click', () => {
    $(button.dataset.service).showModal();
  });
});
document.querySelectorAll('.close').forEach(button => {
  button.onclick = () => button.closest('dialog').close();
});
callSurface.addEventListener('close', () => {
  if (room || active) void stop().catch(() => {});
  setStatus('');
});
window.addEventListener('pagehide', () => { void stop().catch(() => {}); });


const callShortcuts = new Map([
  ['KeyM', 'mute'],
  ['KeyS', 'speaker'],
  ['KeyF', 'fullscreen'],
]);

document.addEventListener('keydown', event => {
  if (event.defaultPrevented || event.repeat || event.isComposing ||
      !event.altKey || !event.shiftKey || event.ctrlKey || event.metaKey || $("call-controls").hidden) return;

  const control = callShortcuts.get(event.code);
  if (!control || $(control).disabled) return;
  event.preventDefault();
  $(control).click();
});
const svgNS = 'http://www.w3.org/2000/svg';
for (let i = 0; i < 12; i++) {
  const path = document.createElementNS(svgNS, 'path');
  path.setAttribute('d', `M0 42 Q68 ${-8+i*2} 141 33 T265 ${28-i} T400 36`);
  path.setAttribute('opacity', i === 0 ? 1 : .19);
  $('ribbon').append(path);
}
for (let i = -17; i <= 17; i++) {
  const bar = document.createElementNS(svgNS, 'line');
  const height = 1 + 19 * Math.exp(-Math.abs(i)/4.7);
  bar.setAttribute('x1', 200+i*5);
  bar.setAttribute('x2', 200+i*5);
  bar.setAttribute('y1', 30-height);
  bar.setAttribute('y2', 30+height);
  bar.style.animationDelay = (-Math.abs(i)*.12)+'s';
  $('bars').append(bar);
}


