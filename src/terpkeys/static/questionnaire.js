(() => {
  const form = document.querySelector('[data-questionnaire]');
  if (!form) return;

  const steps = [...form.querySelectorAll('.question-step')];
  const previous = form.querySelector('[data-previous]');
  const next = form.querySelector('[data-next]');
  const count = document.getElementById('step-count');
  const percent = document.getElementById('step-percent');
  const progress = document.getElementById('step-progress');
  const fill = document.getElementById('step-progress-fill');
  const error = document.getElementById('wizard-error');
  const status = document.getElementById('submission-status');
  const storageKey = 'terpkeys.preferences.v1';
  let current = 0;

  function selected(name) {
    return [...form.querySelectorAll(`[name="${name}"]:checked`)].map(input => input.value);
  }

  function persist() {
    const answers = {};
    for (const name of ['budget_cents', 'distance_miles', 'bedrooms', 'bathrooms']) {
      const input = form.querySelector(`[name="${name}"]:checked`);
      answers[name] = input ? input.value : null;
    }
    answers.amenities = selected('amenities');
    answers.mandatory_amenities = selected('mandatory_amenities');
    answers.current_step = current;
    for (const name of ['distance_required', 'bedrooms_required', 'bathrooms_required']) {
      answers[name] = form.elements[name].checked;
    }
    try { sessionStorage.setItem(storageKey, JSON.stringify(answers)); } catch (_) { /* private mode may disable storage */ }
  }

  function payload() {
    const answers = {};
    for (const [name, kind] of [['budget_cents', 'int'], ['distance_miles', 'float'],
      ['bedrooms', 'int'], ['bathrooms', 'int']]) {
      const input = form.querySelector('[name="' + name + '"]:checked');
      answers[name] = !input || input.value === '' ? null : Number(input.value);
      if (answers[name] !== null && kind === 'int') answers[name] = Math.trunc(answers[name]);
    }
    answers.amenities = selected('amenities');
    answers.mandatory_amenities = selected('mandatory_amenities');
    for (const name of ['distance_required', 'bedrooms_required', 'bathrooms_required']) {
      answers[name] = form.elements[name].checked;
    }
    return answers;
  }

  function syncMustHaves() {
    for (const input of form.querySelectorAll('[data-requires]')) {
      const value = form.querySelector(`[name="${input.dataset.requires}"]:checked`);
      input.disabled = !value || value.value === '';
      if (input.disabled) input.checked = false;
    }
    for (const option of form.querySelectorAll('[data-mandatory-for]')) {
      const code = option.dataset.mandatoryFor;
      const selectedAmenity = form.querySelector(`[name="amenities"][value="${code}"]`).checked;
      option.hidden = !selectedAmenity;
      const input = option.querySelector('input');
      input.disabled = !selectedAmenity;
      if (!selectedAmenity) input.checked = false;
    }
  }

  function show(index, moveFocus = true) {
    current = Math.max(0, Math.min(index, steps.length - 1));
    steps.forEach((step, i) => { step.hidden = i !== current; });
    const value = current + 1;
    const ratio = Math.round(value / steps.length * 100);
    count.textContent = `Step ${value} of ${steps.length}`;
    percent.textContent = `${ratio}%`;
    progress.setAttribute('aria-valuenow', String(value));
    progress.setAttribute('aria-valuetext', `Step ${value} of ${steps.length}`);
    fill.style.width = `${ratio}%`;
    previous.disabled = current === 0;
    next.textContent = current === steps.length - 1 ? 'See recommendations' : 'Continue';
    error.hidden = true;
    if (moveFocus) steps[current].querySelector('legend').focus();
  }

  function restore() {
    let saved;
    try { saved = JSON.parse(sessionStorage.getItem(storageKey) || 'null'); } catch (_) { saved = null; }
    if (!saved || typeof saved !== 'object') return;
    for (const name of ['budget_cents', 'distance_miles', 'bedrooms', 'bathrooms']) {
      if (saved[name] !== null && saved[name] !== undefined) {
        const input = form.querySelector(`[name="${name}"][value="${CSS.escape(String(saved[name]))}"]`);
        if (input) input.checked = true;
      }
    }
    for (const name of ['amenities', 'mandatory_amenities']) {
      for (const value of (Array.isArray(saved[name]) ? saved[name] : []).filter(value => typeof value === 'string')) {
        const input = form.querySelector(`[name="${name}"][value="${CSS.escape(value)}"]`);
        if (input) input.checked = true;
      }
    }
    for (const name of ['distance_required', 'bedrooms_required', 'bathrooms_required']) {
      form.elements[name].checked = saved[name] === true;
    }
  }

  function clearSearch() {
    sessionStorage.removeItem('terpkeys.recommendations.v1');
    sessionStorage.removeItem('terpkeys.compare.v2');
    sessionStorage.removeItem('terpkeys.compare.v1');
    sessionStorage.removeItem('terpkeys.search-preferences.v1');
  }

  form.addEventListener('change', () => {
    syncMustHaves();
    persist();
    try {
      clearSearch();
      status.textContent = 'Submit these answers to start a new comparison selection.';
      status.hidden = false;
    } catch (_) {
      status.textContent = 'Enable tab storage to save your search and comparison.';
      status.hidden = false;
    }
  });
  previous.addEventListener('click', () => show(current - 1));
  next.addEventListener('click', () => {
    syncMustHaves();
    if (current === 0 && !form.querySelector('[name="budget_cents"]:checked')) {
      error.textContent = 'Choose an individual monthly budget to continue.';
      error.hidden = false;
      form.querySelector('[name="budget_cents"]').focus();
      return;
    }
    if (current < steps.length - 1) {
      show(current + 1);
      persist();
      return;
    }
    persist();
    form.requestSubmit();
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    syncMustHaves();
    if (!form.reportValidity()) return;
    const answers = payload();
    if (answers.budget_cents === null) {
      error.textContent = 'Choose an individual monthly budget to continue.';
      error.hidden = false;
      show(0);
      form.querySelector('[name="budget_cents"]').focus();
      return;
    }
    next.disabled = true;
    previous.disabled = true;
    status.textContent = 'Getting recommendations…';
    status.hidden = false;
    error.hidden = true;
    try {
      clearSearch();
      const response = await fetch('/api/recommendations', {
        method: 'POST', headers: {'Content-Type': 'application/json', 'Accept': 'application/json'},
        body: JSON.stringify(answers), credentials: 'same-origin'
      });
      const result = await response.json();
      if (!response.ok) {
        const fieldErrors = result.field_errors ? Object.values(result.field_errors).join(' ') : '';
        throw new Error(fieldErrors || result.message || 'Recommendations could not be loaded. Your answers are saved.');
      }
      sessionStorage.setItem('terpkeys.recommendations.v1', JSON.stringify({savedAt: Date.now(), response: result}));
      window.location.assign('/results');
    } catch (failure) {
      error.textContent = failure instanceof Error ? failure.message : 'Recommendations could not be loaded. Your answers are saved.';
      error.hidden = false;
      status.hidden = true;
      next.disabled = false;
      previous.disabled = current === 0;
      error.focus();
    }
  });

  restore();
  syncMustHaves();
  let restoredStep = 0;
  try {
    const saved = JSON.parse(sessionStorage.getItem(storageKey) || 'null');
    if (saved && Number.isInteger(saved.current_step)) restoredStep = saved.current_step;
  } catch (_) { /* start at the first question */ }
  show(restoredStep, false);
})();
