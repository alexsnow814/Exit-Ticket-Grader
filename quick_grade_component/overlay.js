window.initializeQuickGrade = (data, draft, publish) => {
  const doc = window.parent.document;
  const old = doc.getElementById('quick-grade-root');
  if (old) old.remove();
  const oldChoice = doc.getElementById('quick-grade-choice');
  if (oldChoice) oldChoice.remove();
  const oldStyle = doc.getElementById('quick-grade-style');
  if (oldStyle) oldStyle.remove();

  const style = doc.createElement('style');
  style.id = 'quick-grade-style';
  style.textContent = `
    #quick-grade-choice {display:inline-flex; align-items:center; gap:.5rem; margin-left:1rem; font-size:.95rem}
    #quick-grade-choice select {min-width:12rem; padding:.52rem 2rem .52rem .7rem; border:1px solid #9ba5b5; border-radius:.5rem; background:#fff; color:#111827; font-size:1rem}
    #quick-grade-root {position:fixed; inset:0; z-index:2147483000; display:none; align-items:center; justify-content:center; background:rgba(15,23,42,.72); padding:1rem}
    #quick-grade-root.open {display:flex}
    #quick-grade-panel {position:relative; width:min(980px,98vw); max-height:96vh; overflow:auto; border-radius:.8rem; background:#fff; color:#111827; box-shadow:0 1rem 3rem rgba(0,0,0,.35); padding:1rem 1.2rem 1.3rem}
    #quick-grade-close {position:absolute; right:1rem; top:.7rem; width:2.5rem; height:2.5rem; border:1px solid #64748b; border-radius:.5rem; background:#fff; font-size:1.5rem; cursor:pointer}
    #quick-grade-heading {font-size:1.35rem; font-weight:700; padding-right:3rem; margin:.2rem 0}
    #quick-grade-subheading {font-size:.92rem; color:#475569; margin-bottom:.65rem}
    #quick-grade-picture {position:relative; overflow:hidden; width:100%; max-height:52vh; border:1px solid #cbd5e1; border-radius:.35rem; background:#f8fafc}
    #quick-grade-picture img {position:absolute; max-width:none; height:auto; pointer-events:none}
    #quick-grade-empty {display:flex; align-items:center; justify-content:center; min-height:18vh; color:#475569; text-align:center; padding:1rem}
    #quick-grade-scores {display:grid; grid-template-columns:repeat(auto-fit,minmax(3.2rem,1fr)); gap:.45rem; max-height:20vh; overflow:auto; margin-top:.9rem}
    #quick-grade-scores button {min-height:3.1rem; border:1px solid #64748b; border-radius:.5rem; background:#eef2ff; color:#111827; font-size:1.1rem; font-weight:700; cursor:pointer}
    #quick-grade-scores button.current {border:3px solid #1d4ed8; background:#bfdbfe}
    #quick-grade-scores button:hover {background:#c7d2fe}
    #quick-grade-nav {display:flex; justify-content:space-between; gap:.5rem; margin-top:.8rem}
    #quick-grade-nav button {border:1px solid #64748b; border-radius:.4rem; background:#fff; padding:.45rem .8rem; cursor:pointer}
    @media (max-width:640px) {#quick-grade-root {padding:.25rem} #quick-grade-panel {box-sizing:border-box; width:100%; max-height:99dvh; padding:.6rem} #quick-grade-picture {max-height:none} #quick-grade-choice select {min-width:9rem}}
  `;
  doc.head.appendChild(style);

  const save = [...doc.querySelectorAll('button')].find(
    b => b.textContent.trim() === 'Save all grades');
  if (!save) return () => {};
  const choice = doc.createElement('label');
  choice.id = 'quick-grade-choice';
  choice.textContent = 'Grade question';
  const select = doc.createElement('select');
  select.setAttribute('aria-label', 'Grade one question across students');
  const prompt = doc.createElement('option');
  prompt.value = '';
  prompt.textContent = 'Choose a question…';
  select.appendChild(prompt);
  data.questions.forEach((q, i) => {
    const option = doc.createElement('option');
    option.value = String(i);
    option.textContent = q.id;
    select.appendChild(option);
  });
  choice.appendChild(select);
  save.parentElement.appendChild(choice);

  const root = doc.createElement('div');
  root.id = 'quick-grade-root';
  root.setAttribute('role', 'dialog');
  root.setAttribute('aria-modal', 'true');
  root.setAttribute('aria-label', 'Grade by question');
  root.innerHTML = `<div id="quick-grade-panel">
    <button id="quick-grade-close" type="button" aria-label="Close quick grading">×</button>
    <div id="quick-grade-heading"></div><div id="quick-grade-subheading"></div>
    <div id="quick-grade-picture"></div><div id="quick-grade-scores"></div>
    <div id="quick-grade-nav"><button type="button" id="quick-grade-prev">Previous student</button><button type="button" id="quick-grade-next">Skip student</button></div>
  </div>`;
  doc.body.appendChild(root);

  // The page id is stable across sorting, missing uploads, and scroll position.
  const workspaces = data.rows.map(row =>
    doc.querySelector(`.st-key-grading_workspace_${row.page}`));
  const abort = new window.parent.AbortController();
  const entryKey = (row, q) => JSON.stringify([row.page, q.id]);
  // If a teacher changes a regular field after selecting a quick grade,
  // honor the later manual edit instead of replaying the previous quick score.
  data.rows.forEach((row, index) => data.questions.forEach((q, qIndex) => {
    const input = inputFor(index, qIndex);
    const key = entryKey(row, q);
    if (!input) return;
    input.addEventListener('input', event => {
      if (event.isTrusted && Object.hasOwn(draft, key)) {
        delete draft[key];
        publish();
      }
    }, {signal: abort.signal});
  }));
  let questionIndex = 0;
  let studentIndex = -1;
  let fullKey = false;
  const answerImage = data.answerKey ? new window.parent.Image() : null;
  if (answerImage) answerImage.src = data.answerKey;
  const byId = id => root.querySelector('#' + id);
  const picture = byId('quick-grade-picture');
  const scores = byId('quick-grade-scores');

  function inputFor(index, qIndex) {
    const workspace = workspaces[index];
    if (!workspace) return null;
    return workspace.querySelectorAll('div[data-testid="stNumberInput"] input')[qIndex] || null;
  }

  function render() {
    const q = data.questions[questionIndex];
    const preview = studentIndex === -1;
    const row = data.rows[studentIndex];
    if (!q || (!preview && !row)) return;
    byId('quick-grade-heading').textContent = preview ? `Answer key · ${q.id}` : `${row.name} · ${q.id}`;
    byId('quick-grade-subheading').textContent = preview
      ? `Review the answer before grading · ${q.possible} points possible`
      : `Student ${studentIndex + 1} of ${data.rows.length} · ${q.possible} points possible`;
    const prev = byId('quick-grade-prev');
    const next = byId('quick-grade-next');
    prev.disabled = preview || (studentIndex === 0 && !answerImage);
    prev.textContent = studentIndex === 0 && answerImage ? 'Answer key' : 'Previous student';
    next.disabled = !preview && studentIndex >= data.rows.length - 1;
    next.textContent = preview ? 'Start grading →' : 'Skip student';
    picture.replaceChildren();
    scores.replaceChildren();
    const workspace = workspaces[studentIndex];
    const source = preview ? answerImage : workspace && workspace.querySelector('.hold-zoom img');
    if ((preview || row.uploaded) && source && source.complete && source.naturalWidth) {
      const box = preview && fullKey ? [0,0,1,1] : q.box;
      const width = box[2] - box[0];
      const height = box[3] - box[1];
      const ratio = source.naturalWidth * width / (source.naturalHeight * height);
      picture.style.width = `${Math.min(byId('quick-grade-panel').clientWidth - 32, window.parent.innerHeight * .5 * ratio)}px`;
      if ((!preview || (!fullKey && q.cropped)) && window.parent.matchMedia('(max-width:640px)').matches) picture.style.width = '100%';
      picture.style.aspectRatio = String(ratio);
      const image = doc.createElement('img');
      image.src = source.src;
      image.alt = preview ? `Answer key for ${q.id}` : `Student work for ${q.id}`;
      image.style.width = `${100 / width}%`;
      image.style.left = `${-100 * box[0] / width}%`;
      image.style.top = `${-100 * box[1] / height}%`;
      picture.appendChild(image);
    } else {
      picture.style.width = '100%';
      picture.style.aspectRatio = '16 / 5';
      const empty = doc.createElement('div');
      empty.id = 'quick-grade-empty';
      empty.textContent = preview
        ? 'The answer key is still loading.'
        : row.uploaded ? 'The work image is still loading.' : 'This student’s work has not been uploaded yet.';
      picture.appendChild(empty);
      if (source && !source.complete) source.addEventListener('load', render, {once:true});
    }
    if (preview) {
      if (q.cropped) {
        const toggle = doc.createElement('button');
        toggle.type = 'button';
        toggle.textContent = fullKey ? 'Show selected question' : 'Show full answer key';
        toggle.addEventListener('click', () => {fullKey = !fullKey; render();});
        scores.appendChild(toggle);
      }
      return;
    }
    const input = inputFor(studentIndex, questionIndex);
    if (row.name === 'Unmatched / Extra' || !input) {
      scores.textContent = 'Assign this page to a student in the main view before grading it.';
      return;
    }
    const key = entryKey(row, q);
    const staged = draft[key];
    const current = staged ? staged.score : Number(input.value);
    const scoreValues = q.possible === 100
      ? Array.from({length: 10}, (_, index) => 55 + index * 5)
      : Array.from({length: Math.floor(q.possible) + 1}, (_, index) => index);
    for (const score of scoreValues) {
      const button = doc.createElement('button');
      button.type = 'button';
      button.textContent = String(score);
      button.setAttribute('aria-label', `${score} out of ${q.possible}`);
      if ((staged || input.value !== '') && current === score) button.className = 'current';
      button.addEventListener('click', () => {
        draft[key] = {
          page: row.page, student: row.name, question: q.id, score,
          revision: window.parent.crypto.randomUUID?.() || `${Date.now()}-${Math.random()}`
        };
        publish();
        const setter = Object.getOwnPropertyDescriptor(window.parent.HTMLInputElement.prototype, 'value').set;
        setter.call(input, String(score));
        input.dispatchEvent(new window.parent.Event('input', {bubbles:true}));
        input.dispatchEvent(new window.parent.Event('change', {bubbles:true}));
        if (studentIndex + 1 < data.rows.length) studentIndex++;
        render();
      });
      scores.appendChild(button);
    }
  }

  function close() { root.classList.remove('open'); select.focus(); }
  select.addEventListener('change', () => {
    if (select.value === '') return;
    questionIndex = Number(select.value);
    studentIndex = answerImage ? -1 : 0;
    fullKey = false;
    root.classList.add('open');
    render();
    byId('quick-grade-close').focus();
    select.value = '';
  });
  byId('quick-grade-close').addEventListener('click', close);
  byId('quick-grade-prev').addEventListener('click', () => {studentIndex = Math.max(answerImage ? -1 : 0, studentIndex - 1); render();});
  byId('quick-grade-next').addEventListener('click', () => {studentIndex = Math.min(data.rows.length - 1, studentIndex + 1); render();});
  root.addEventListener('click', event => {if (event.target === root) close();});
  doc.addEventListener('keydown', event => {
    if (root.classList.contains('open') && event.key === 'Escape') close();
  }, {signal: abort.signal});
  return () => { abort.abort(); root.remove(); choice.remove(); style.remove(); };
};

