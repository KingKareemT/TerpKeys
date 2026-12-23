(() => {
  const form = document.getElementById('listing-compare-form');
  if (!form) return;
  const page = form.closest('[data-mode]');
  const status = document.getElementById('listing-status');
  const action = document.querySelector('[form="listing-compare-form"]');
  const tray = document.getElementById('comparison-tray');
  const fields = document.getElementById('listing-compare-ids');
  const selectionKey = 'terpkeys.compare.v2';
  const cards = [...document.querySelectorAll('[data-compare-listing]')];
  const detail = document.querySelector('[data-add-compare]');
  const removals = [...document.querySelectorAll('[data-remove-compare]')];
  let expiryTimer;

  function read() {
    const {response, savedAt, expiresAt} = window.readRecommendationSearch(page.dataset.mode);
    const eligible = new Set(response.categories.flatMap(group => group.results.map(row => String(row.offer_id))));
    const raw = sessionStorage.getItem(selectionKey);
    let ids = [];
    let notice = '';
    if (raw !== null) {
      let stored;
      try { stored = JSON.parse(raw); } catch (_) { /* discard corrupt selection */ }
      if (stored && stored.savedAt === savedAt && stored.mode === response.mode &&
          Array.isArray(stored.ids) && stored.ids.length <= 3 &&
          new Set(stored.ids).size === stored.ids.length && stored.ids.every(id => eligible.has(id))) {
        ids = stored.ids;
      } else {
        sessionStorage.removeItem(selectionKey);
        notice = 'The previous selection was cleared. ';
      }
    }
    return {ids, eligible, savedAt, expiresAt, mode: response.mode, preferences: response.preferences, notice};
  }

  function render(state) {
    const {ids, eligible} = state;
    fields.replaceChildren(...ids.map(id => {
      const input = document.createElement('input');
      input.type = 'hidden'; input.name = 'offer_ids'; input.value = id;
      return input;
    }));
    form.elements.preferences.value = JSON.stringify(state.preferences);
    action.disabled = ids.length < 2;
    for (const input of cards) {
      input.checked = ids.includes(input.value);
      input.disabled = !eligible.has(input.value);
    }
    if (detail) {
      const selected = ids.includes(detail.dataset.addCompare);
      detail.disabled = !eligible.has(detail.dataset.addCompare);
      detail.setAttribute('aria-pressed', String(selected));
      detail.textContent = selected ? 'Remove from comparison' : 'Add to comparison';
    }
    for (const button of removals) button.disabled = !ids.includes(button.dataset.removeCompare);
    if (tray) tray.hidden = !cards.length;
    status.textContent = state.notice + ids.length + ' of 3 offers selected.' +
      (detail?.disabled ? ' This offer is outside your current results.' :
       ids.length < 2 ? ' Choose at least two to compare.' : '');
    clearTimeout(expiryTimer);
    expiryTimer = setTimeout(() => update(), Math.max(1, state.expiresAt - Date.now() + 1));
  }

  function unavailable() {
    try { sessionStorage.removeItem(selectionKey); } catch (_) { /* storage unavailable */ }
    clearTimeout(expiryTimer);
    fields.replaceChildren();
    form.elements.preferences.value = '';
    action.disabled = true;
    for (const input of cards) { input.checked = false; input.disabled = true; }
    if (detail) { detail.disabled = true; detail.setAttribute('aria-pressed', 'false'); detail.textContent = 'Add to comparison'; }
    for (const button of removals) button.disabled = true;
    if (tray) tray.hidden = false;
    status.textContent = 'Comparison needs current results and tab storage. Submit your answers again to choose offers.';
  }

  function update(change) {
    try {
      const state = read();
      if (change) change(state);
      render(state);
      return state;
    } catch (_) {
      unavailable();
      return null;
    }
  }

  function select(id, add) {
    return update(state => {
      if (!state.eligible.has(id)) return;
      if (add && !state.ids.includes(id)) {
        if (state.ids.length === 3) {
          state.notice = 'Remove an offer before adding a fourth. ';
          return;
        }
        state.ids.push(id);
      } else if (!add) {
        state.ids = state.ids.filter(selected => selected !== id);
      }
      sessionStorage.setItem(selectionKey, JSON.stringify({
        ids: state.ids, savedAt: state.savedAt, mode: state.mode
      }));
    });
  }

  for (const input of cards) input.addEventListener('change', () => select(input.value, input.checked));
  if (detail) detail.addEventListener('click', () =>
    select(detail.dataset.addCompare, detail.getAttribute('aria-pressed') !== 'true'));
  for (const button of removals) button.addEventListener('click', () => {
    const state = select(button.dataset.removeCompare, false);
    if (!state) return;
    if (state.ids.length >= 2) form.requestSubmit();
    else window.location.assign('/results');
  });
  form.addEventListener('submit', event => {
    const state = update();
    if (!state || state.ids.length < 2) event.preventDefault();
  });
  // Back/forward restoration can revive a page from before the last search.
  window.addEventListener('pageshow', event => {
    if (event.persisted && page.id === 'results-page') window.location.reload();
    else if (event.persisted) update();
  });
  if (page.hasAttribute('data-refresh-search')) {
    try { sessionStorage.removeItem('terpkeys.recommendations.v1'); } catch (_) {}
  }
  update();
})();
