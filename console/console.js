// The console. Live and replay use the same file; replay only turns off what needs a server.
const REPLAY = document.querySelector('meta[name="console-mode"]').content === 'replay';
const $ = (id) => document.getElementById(id);
const LANGUAGES = { en: 'English', es: 'Spanish', hi: 'Hindi' };
const TOOLS = { check_outage: 'looked up the outage', verify_account: 'checked the PIN', explain_bill: 'read the bill',
  list_slots: 'listed free visits', book_technician: 'technician booking', handoff_to_human: 'called a person' };
const PROBLEMS = { silence: 'No voice on the line', low_confidence: 'Too unclear to use' };
const player = new Audio();
let data, evidence, health, shown, step = -1, tryCall = null, recorder = null;

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) k === 'onclick' ? node.addEventListener('click', v) : v != null && node.setAttribute(k, v);
  node.append(...children.filter((c) => c != null));
  return node;
}

// ---- sound -------------------------------------------------------------------------------------
function play(src, button) {
  const same = player.dataset.src === src && !player.paused;
  player.pause();
  document.querySelectorAll('.clip button').forEach((b) => { b.textContent = 'Play'; });
  if (same) return;
  player.src = src;
  player.dataset.src = src;
  if (button) button.textContent = 'Stop';
  player.onended = () => { if (button) button.textContent = 'Play'; };
  player.onerror = () => { if (button) button.textContent = 'No audio'; };
  player.play().catch(() => { if (button) button.textContent = 'Play'; });
}

function clip(src, peaks, label) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', `0 0 ${peaks.length * 4} 40`);
  svg.setAttribute('preserveAspectRatio', 'none');
  svg.setAttribute('aria-hidden', 'true');
  peaks.forEach((p, i) => {
    const bar = document.createElementNS(svg.namespaceURI, 'rect');
    const h = Math.max(1.5, p * 38);
    for (const [k, v] of Object.entries({ x: i * 4, y: 20 - h / 2, width: 2.6, height: h })) bar.setAttribute(k, v);
    svg.append(bar);
  });
  const button = el('button', { type: 'button', 'aria-label': `Play ${label}`, onclick: () => play(src, button) }, 'Play');
  return el('div', { class: 'clip' }, button, svg);
}

// ---- one call as a timeline --------------------------------------------------------------------
function heardWords(turn) {
  if (!turn.heard.speech || !turn.user_text) return el('p', { class: 'words quiet' }, 'Nothing');
  const line = el('p', { class: 'words', lang: turn.lang });
  if (!turn.words || turn.words.every(([op]) => op === 'same')) return (line.append(turn.user_text), line);
  for (const [op, said, heard] of turn.words) {
    if (op === 'same') line.append(heard, ' ');
    else {
      const text = { changed: 'misheard', missed: 'not heard', added: 'never said' }[op];
      line.append(el('mark', { class: op, title: op === 'changed' ? `said: ${said}` : text }, heard ?? said), ' ');
    }
  }
  return line;
}

function sureness(turn) {
  const { confidence, speech } = turn.heard;
  if (!speech || turn.heard.seconds == null) return null;
  const limit = data.threshold;
  return el('div', { class: confidence < limit ? 'sure low' : 'sure' },
    el('div', { class: 'bar', role: 'img', 'aria-label': `Confidence ${confidence.toFixed(2)}, needs ${limit}` },
      el('i', { style: `width:${confidence * 100}%` }), el('b', { style: `left:${limit * 100}%` })),
    el('span', { class: 'small' }, `Confidence ${confidence.toFixed(2)}, needs ${limit.toFixed(2)}`));
}

function verdict(turn) {
  if (turn.handoff) return ['person', 'Hands the call to a person'];
  if (turn.heard.problem) return ['unclear', `${PROBLEMS[turn.heard.problem]}, asks again`];
  const done = turn.tools.filter((t) => t !== 'list_slots').map((t) => TOOLS[t]);
  if (turn.outcome === 'booked' && turn.tools.includes('book_technician')) return ['acted', 'Books the technician'];
  if (turn.tools.includes('book_technician')) return ['acted', 'Asks for a yes before booking'];
  if (done.length) return ['acted', `Acts: ${done.join(', ')}`];
  return ['', turn.ended ? 'Ends the call' : 'No action yet'];
}

function row(turn, n) {
  const [kind, text] = verdict(turn);
  const t = turn.timings;
  const real = turn.heard.seconds != null;
  const said = turn.clip || turn.said !== undefined ? el('div', {},
    el('span', { class: 'cell-name' }, 'Said'),
    turn.said ? el('p', { class: 'words', lang: turn.lang }, turn.said) : el('p', { class: 'words quiet' }, 'Nothing, the line is silent'),
    turn.meaning ? el('p', { class: 'small' }, `“${turn.meaning}”`) : null,
    turn.clip ? clip(turn.clip, turn.peaks, `caller, turn ${n}`) : null,
    turn.line ? el('span', { class: 'small' }, turn.line) : null)
    : el('div', {}, el('span', { class: 'cell-name' }, 'Said'), el('p', { class: 'quiet' }, real ? 'Your recording' : 'Typed by you'));
  const reply = turn.reply_clip ? clip(turn.reply_clip, turn.reply_peaks, `agent, turn ${n}`) : null;
  return el('li', { class: `turn ${kind}`, 'data-turn': n },
    el('span', { class: 'n', 'aria-hidden': 'true' }, String(n)), said,
    el('div', {}, el('span', { class: 'cell-name' }, 'Heard'), heardWords(turn), sureness(turn),
      real && t ? el('span', { class: 'small' }, `Listening took ${Math.round(t.stt_ms)} ms`) : null),
    el('div', {}, el('span', { class: 'cell-name' }, 'Decided'), el('p', { class: 'verdict' }, text),
      el('p', { class: 'words', lang: turn.lang }, turn.reply_text), reply));
}

function ending(call) {
  const last = call.turns.at(-1);
  const s = last.handoff_summary;
  if (!s) return el('div', { class: 'handoff done' }, el('h3', { style: 'margin:0' }, call.ending));
  const rows = { 'Why': s.open_issue, 'Language': LANGUAGES[s.language], 'Account': s.account_id ?? 'not known',
    'Area': s.area ?? 'not known', 'Done so far': s.what_was_done.join(', ') || 'nothing', 'Last words heard': s.last_caller_utterance || 'none' };
  return el('div', { class: 'handoff' }, el('h3', { style: 'margin:0' }, 'What the person receives'),
    el('dl', {}, ...Object.entries(rows).flatMap(([k, v]) => [el('dt', {}, k), el('dd', {}, v)])));
}

function show(id, turns = null) {
  shown = data.calls.find((c) => c.id === id);
  const call = turns ? { ...shown, turns } : shown;
  document.querySelectorAll('#tabs button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.id === id)));
  $('call-title').textContent = call.title;
  $('call-about').textContent = `${call.about} ${call.take > 1 ? `Recorded on take ${call.take}, because earlier takes went differently.` : 'Recorded on the first take.'}`;
  $('timeline').replaceChildren(...call.turns.map((t, i) => row(t, i + 1)));
  $('ending').replaceChildren(ending(call));
  if (!turns) $('rerun-note').textContent = REPLAY ? 'Needs the app running on your computer' : '';
}

async function rerun() {
  $('rerun').disabled = true;
  $('rerun-note').textContent = 'Running…';
  try {
    const result = await api(`demo/rerun/${shown.id}`, {});
    const turns = result.turns.map((t, i) => ({ ...shown.turns[i], ...t, words: result.source === 'whisper' ? null : shown.turns[i].words, reply_clip: shown.turns[i].reply_text === t.reply_text ? shown.turns[i].reply_clip : null }));
    const same = result.outcome === shown.outcome && turns.length === shown.turns.length;
    show(shown.id, turns);
    $('rerun-note').textContent = `${result.source === 'whisper' ? 'Whisper heard the clips again just now.' : 'The recorded words went through the rules again just now.'} ${same ? 'Same ending.' : 'Different ending from the recording.'}`;
  } catch (error) {
    $('rerun-note').textContent = `Could not run it: ${error.message}`;
  }
  $('rerun').disabled = false;
}

// ---- your own call -----------------------------------------------------------------------------
async function api(path, body, type = 'application/json') {
  const response = await fetch(path, body === undefined ? {} : { method: 'POST', headers: { 'content-type': type }, body: type === 'application/json' ? JSON.stringify(body) : body });
  if (!response.ok) throw new Error((await response.json().catch(() => ({}))).detail ?? `error ${response.status}`);
  return response.json();
}

async function send(body, path, type) {
  $('try-status').textContent = 'Working…';
  for (const id of ['try-send', 'try-mic', 'try-new']) $(id).disabled = true;
  try {
    tryCall ??= { id: (await api('calls', {})).call_id, n: 0 };
    const turn = await api(`calls/${tryCall.id}/${path}`, body, type);
    if (turn.reply_audio) play(turn.reply_audio);
    $('try-line').append(row(turn, ++tryCall.n));
    $('try-status').textContent = turn.ended ? 'The call has ended. Start a new one to go on.' : `Heard as ${LANGUAGES[turn.lang]}.`;
    if (turn.ended) tryCall.ended = true;
    $('try-text').value = '';
  } catch (error) {
    $('try-status').textContent = `That did not work: ${error.message}`;
  }
  for (const id of ['try-send', 'try-mic']) $(id).disabled = Boolean(tryCall?.ended);
  $('try-new').disabled = false;
}

function newCall() {
  tryCall = null;
  $('try-line').replaceChildren();
  $('try-status').textContent = 'New call started.';
  for (const id of ['try-send', 'try-mic']) $(id).disabled = false;
}

function wav(samples, rate) {
  const view = new DataView(new ArrayBuffer(44 + samples.length * 2));
  const text = (at, s) => [...s].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
  text(0, 'RIFF'); view.setUint32(4, 36 + samples.length * 2, true); text(8, 'WAVEfmt ');
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  text(36, 'data'); view.setUint32(40, samples.length * 2, true);
  samples.forEach((s, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, s)) * 32767, true));
  return view.buffer;
}

async function toggleMic() {
  if (recorder) return recorder.stop();
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } });
    const parts = [];
    recorder = new MediaRecorder(stream);
    recorder.ondataavailable = (e) => parts.push(e.data);
    recorder.onstop = async () => {
      clearTimeout(limit);
      recorder = null;
      stream.getTracks().forEach((t) => t.stop());
      $('try-mic').textContent = 'Record';
      $('try-mic').classList.remove('recording');
      const context = new AudioContext({ sampleRate: 16000 });
      const sound = await context.decodeAudioData(await new Blob(parts).arrayBuffer());
      context.close();
      send(wav(sound.getChannelData(0), sound.sampleRate), 'audio', 'audio/wav');
    };
    const limit = setTimeout(() => recorder?.stop(), 20000);
    recorder.start();
    $('try-mic').textContent = 'Stop and send';
    $('try-mic').classList.add('recording');
    $('try-status').textContent = 'Listening. Speak, then press “Stop and send”.';
  } catch (error) {
    recorder = null;
    $('try-status').textContent = `No microphone: ${error.message}`;
  }
}

function setUpTry() {
  const audio = health?.mode === 'audio';
  $('try-mode').textContent = REPLAY ? 'Not available in this recording. Run the app on your computer to use it.'
    : audio ? 'Audio mode: Whisper listens to your microphone and Piper answers. Sound stays on this computer.'
      : 'Transcript mode: you type what the caller says, so nothing can be misheard. For the microphone, start the app with “make demo-audio”.';
  $('try-form').querySelector('label').hidden = $('try-text').hidden = $('try-send').hidden = audio;
  $('try-mic').hidden = !audio;
  if (!REPLAY) for (const id of ['try-text', 'try-send', 'try-new']) $(id).disabled = false;
}

// ---- evidence ----------------------------------------------------------------------------------
function setUpEvidence() {
  $('evidence-intro').textContent = evidence.intro;
  const cell = (tag, text) => el(tag, tag === 'th' ? { scope: 'col' } : {}, text);
  $('recognition').replaceChildren(
    el('thead', {}, el('tr', {}, ...evidence.table.head.map((h) => cell('th', h)))),
    el('tbody', {}, ...evidence.table.rows.map(([first, ...rest]) => el('tr', {}, el('th', { scope: 'row' }, first), ...rest.map((v) => cell('td', v))))));
  const names = { right: 'right', safe_miss: 'asks again or hands off', wrong: 'wrong action' };
  const bar = (label, r) => el('div', { class: 'gate-row' }, el('strong', {}, label),
    el('div', { class: 'gate-bar', role: 'img', 'aria-label': Object.keys(names).map((k) => `${r[k]} ${names[k]}`).join(', ') },
      ...Object.keys(names).filter((k) => r[k]).map((k) => el('span', { class: k, style: `flex:${r[k]}`, title: names[k] }, r[k] / r.clips > 0.17 ? `${r[k]} ${names[k]}` : String(r[k])))));
  $('gate').replaceChildren(bar('Gate off', evidence.gate.off), bar('Gate on', evidence.gate.on), el('p', {}, evidence.gate.text));
}

// ---- guided demo -------------------------------------------------------------------------------
function go(to) {
  step = to;
  const s = data.guide[step];
  player.pause();
  $('guide').hidden = false;
  document.body.classList.add('guided');
  $('guide-count').textContent = `Step ${step + 1} of ${data.guide.length}${REPLAY ? ' (recorded calls)' : ''}`;
  $('guide-text').textContent = s.text;
  $('guide-next').textContent = step === data.guide.length - 1 ? 'Finish' : 'Next';
  $('guide-back').disabled = step === 0;
  if (s.call && shown.id !== s.call) show(s.call);
  document.querySelectorAll('.turn.focus').forEach((t) => t.classList.remove('focus'));
  const turn = s.turn && document.querySelector(`#timeline [data-turn="${s.turn}"]`);
  turn?.classList.add('focus');
  $('guide-play').hidden = !turn;
  const target = s.show ? $(s.show) : turn;
  if (target) window.scrollTo({ top: target.getBoundingClientRect().top + scrollY - 90, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
}

function closeGuide() {
  $('guide').hidden = true;
  document.body.classList.remove('guided');
  document.querySelectorAll('.turn.focus').forEach((t) => t.classList.remove('focus'));
  $('guide-start').focus();
}

// ---- start -------------------------------------------------------------------------------------
async function start() {
  try {
    const load = async (path) => { const r = await fetch(path); if (!r.ok) throw new Error(`${path}: ${r.status}`); return r.json(); };
    [data, evidence, health] = await Promise.all([load('calls.json'), load('evidence.json'), REPLAY ? null : load('health')]);
  } catch (error) {
    $('notice').textContent = `The recorded calls could not be loaded (${error.message}). Reload the page, or start the app again with “make demo”.`;
    $('main').setAttribute('aria-busy', 'false');
    return;
  }
  const when = new Date(data.recorded_at.slice(0, 10)).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
  $('notice').textContent = REPLAY ? `Recorded replay. These calls ran on ${when}. Synthetic voices, no real callers, and nothing is running behind this page.`
    : `Running on this computer in ${health.mode} mode. The calls below were recorded on ${when} with synthetic voices, not real callers.`;
  $('tabs').replaceChildren(...data.calls.map((c) => el('button', { type: 'button', 'data-id': c.id, 'aria-pressed': 'false', onclick: () => show(c.id) }, c.tab)));
  show(data.calls[0].id);
  setUpEvidence();
  setUpTry();
  $('rerun').disabled = REPLAY;
  $('rerun').addEventListener('click', rerun);
  $('try-form').addEventListener('submit', (e) => { e.preventDefault(); const text = $('try-text').value.trim(); if (text && !$('try-send').disabled) send({ text }, 'turns'); });
  $('try-new').addEventListener('click', newCall);
  $('try-mic').addEventListener('click', toggleMic);
  $('guide-start').addEventListener('click', () => go(0));
  $('guide-next').addEventListener('click', () => (step === data.guide.length - 1 ? closeGuide() : go(step + 1)));
  $('guide-back').addEventListener('click', () => go(step - 1));
  $('guide-close').addEventListener('click', closeGuide);
  $('guide-play').addEventListener('click', () => document.querySelector('.turn.focus .clip button')?.click());
  $('guide-start').disabled = false;
  $('main').setAttribute('aria-busy', 'false');
}
start();
