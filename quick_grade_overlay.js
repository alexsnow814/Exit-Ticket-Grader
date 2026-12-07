(() => {
  const data = __PAYLOAD__;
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
    #quick-grade-note {font-size:.9rem; color:#475569; margin-top:.6rem}
    #quick-grade-nav {display:flex; justify-content:space-between; gap:.5rem; margin-top:.8rem}
    #quick-grade-nav button {border:1px solid #64748b; border-radius:.4rem; background:#fff; padding:.45rem .8rem; cursor:pointer}
    @media (max-width:640px) {#quick-grade-panel {padding:.8rem} #quick-grade-picture {max-height:46vh} #quick-grade-choice select {min-width:9rem}}
  `;
  doc.head.appendChild(style);

  const save = [...doc.querySelectorAll('button')].find(
    b => b.textContent.trim() === 'Save all grades');
  if (!save) return;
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
    <div id="quick-grade-note">Changes are not saved yet. Close this window, then press Save all grades.</div>
    <div id="quick-grade-nav"><button type="button" id="quick-grade-prev">Previous student</button><button type="button" id="quick-grade-next">Skip student</button></div>
  </div>`;
  doc.body.appendChild(root);

  const workspaces = [...doc.querySelectorAll('div')].filter(el =>
    [...el.classList].some(name => name.startsWith('st-key-grading_workspace_')));
  let questionIndex = 0;
  let studentIndex = 0;
  const byId = id => root.querySelector('#' + id);
  const picture = byId('quick-grade-picture');
  const scores = byId('quick-grade-scores');

  function inputFor(index, qIndex) {
    const workspace = workspaces[index];
    if (!workspace) return null;
    return workspace.querySelectorAll('div[data-testid="stNumberInput"] input')[qIndex] || null;
  }

  function render() {
    const row = data.rows[studentIndex];
    const q = data.questions[questionIndex];
    if (!row || !q) return;
    byId('quick-grade-heading').textContent = `${row.name} · ${q.id}`;
    byId('quick-grade-subheading').textContent = `Student ${studentIndex + 1} of ${data.rows.length} · ${q.possible} points possible`;
    picture.replaceChildren();
    scores.replaceChildren();
    const workspace = workspaces[studentIndex];
    const source = workspace && workspace.querySelector('.hold-zoom img');
    if (row.uploaded && source && source.complete && source.naturalWidth) {
      const box = q.box;
      const width = box[2] - box[0];
      const height = box[3] - box[1];
      const ratio = source.naturalWidth * width / (source.naturalHeight * height);
      picture.style.width = `${Math.min(byId('quick-grade-panel').clientWidth - 32, window.parent.innerHeight * .5 * ratio)}px`;
      picture.style.aspectRatio = String(ratio);
      const image = doc.createElement('img');
      image.src = source.src;
      image.alt = `Student work for ${q.id}`;
      image.style.width = `${100 / width}%`;
      image.style.left = `${-100 * box[0] / width}%`;
      image.style.top = `${-100 * box[1] / height}%`;
      picture.appendChild(image);
      if (!q.cropped) {
        const notice = doc.createElement('div');
        notice.textContent = 'Question boundary not verified; showing the whole page.';
        notice.style.cssText = 'position:absolute;bottom:0;background:#fffdf1;padding:.2rem .5rem;font-size:.8rem';
        picture.appendChild(notice);
      }
    } else {
      picture.style.width = '100%';
      picture.style.aspectRatio = '16 / 5';
      const empty = doc.createElement('div');
      empty.id = 'quick-grade-empty';
      empty.textContent = row.uploaded ? 'The work image is still loading.' : 'This student’s work has not been uploaded yet.';
      picture.appendChild(empty);
      if (source && !source.complete) source.addEventListener('load', render, {once:true});
    }
    const input = inputFor(studentIndex, questionIndex);
    if (row.name === 'Unmatched / Extra' || !input) {
      byId('quick-grade-note').textContent = 'Assign this page to a student in the main view before grading it.';
      return;
    }
    const current = Number(input.value);
    const scoreValues = q.possible === 100
      ? Array.from({length: 10}, (_, index) => 55 + index * 5)
      : Array.from({length: Math.floor(q.possible) + 1}, (_, index) => index);
    for (const score of scoreValues) {
      const button = doc.createElement('button');
      button.type = 'button';
      button.textContent = String(score);
      button.setAttribute('aria-label', `${score} out of ${q.possible}`);
      if (input.value !== '' && current === score) button.className = 'current';
      button.addEventListener('click', () => {
        const setter = Object.getOwnPropertyDescriptor(window.parent.HTMLInputElement.prototype, 'value').set;
        setter.call(input, String(score));
        input.dispatchEvent(new window.parent.Event('input', {bubbles:true}));
        input.dispatchEvent(new window.parent.Event('change', {bubbles:true}));
        if (studentIndex + 1 < data.rows.length) studentIndex++;
        else {
          byId('quick-grade-note').textContent = 'Last student graded. Close this window and press Save all grades.';
        }
        render();
      });
      scores.appendChild(button);
    }
    byId('quick-grade-note').textContent = q.possible % 1
      ? 'Whole-number buttons only. Use the main page for decimal scores. Changes are unsaved until Save all grades.'
      : 'Changes are not saved yet. Close this window, then press Save all grades.';
  }

  function close() { root.classList.remove('open'); select.focus(); }
  select.addEventListener('change', () => {
    if (select.value === '') return;
    questionIndex = Number(select.value);
    studentIndex = 0;
    root.classList.add('open');
    render();
    byId('quick-grade-close').focus();
    select.value = '';
  });
  byId('quick-grade-close').addEventListener('click', close);
  byId('quick-grade-prev').addEventListener('click', () => {studentIndex = Math.max(0, studentIndex - 1); render();});
  byId('quick-grade-next').addEventListener('click', () => {studentIndex = Math.min(data.rows.length - 1, studentIndex + 1); render();});
  root.addEventListener('click', event => {if (event.target === root) close();});
  doc.addEventListener('keydown', event => {if (root.classList.contains('open') && event.key === 'Escape') close();});
})();
