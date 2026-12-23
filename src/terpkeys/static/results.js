(() => {
  const page = document.getElementById('results-page');
  const groupsNode = document.getElementById('results-groups');
  const summaryNode = document.getElementById('preferences-summary');
  const error = document.getElementById('results-error');
  const cacheKey = 'terpkeys.recommendations.v1';
  const answerKey = 'terpkeys.preferences.v1';
  const maxAgeMs = 15 * 60 * 1000;
  const text = (tag, value, className) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = value == null ? '' : String(value);
    return node;
  };

  const formatMoney = cents => '$' + (cents / 100).toLocaleString(undefined, {
    minimumFractionDigits: 2, maximumFractionDigits: 2
  });

  function fail(message, clearCache = true) {
    groupsNode.replaceChildren();
    summaryNode.replaceChildren();
    if (clearCache) {
      try { sessionStorage.removeItem(cacheKey); } catch (_) { /* storage may be unavailable */ }
    }
    error.textContent = message;
    error.hidden = false;
    error.focus();
  }

  function numberOrNull(value, integer = false) {
    if (value === null || value === undefined || value === '') return null;
    if (typeof value !== 'number' && typeof value !== 'string') throw new Error('Saved preferences need to be submitted again.');
    const number = Number(value);
    if (!Number.isFinite(number) || (integer && !Number.isInteger(number))) {
      throw new Error('Saved preferences need to be submitted again.');
    }
    return number;
  }

  function preferenceShape(value) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
      throw new Error('Saved preferences could not be read. Return to your answers and submit again.');
    }
    const amenities = value.amenities;
    const mandatory = value.mandatory_amenities;
    if (!Array.isArray(amenities) || !amenities.every(x => typeof x === 'string') ||
        !Array.isArray(mandatory) || !mandatory.every(x => typeof x === 'string')) {
      throw new Error('Saved preferences could not be read. Return to your answers and submit again.');
    }
    const flags = ['distance_required', 'bedrooms_required', 'bathrooms_required'];
    if (!flags.every(name => typeof value[name] === 'boolean')) {
      throw new Error('Saved preferences could not be read. Return to your answers and submit again.');
    }
    return {
      budget_cents: numberOrNull(value.budget_cents, true),
      distance_miles: numberOrNull(value.distance_miles),
      bedrooms: numberOrNull(value.bedrooms, true),
      bathrooms: numberOrNull(value.bathrooms, true),
      amenities: [...amenities].sort(),
      mandatory_amenities: [...mandatory].sort(),
      distance_required: value.distance_required,
      bedrooms_required: value.bedrooms_required,
      bathrooms_required: value.bathrooms_required
    };
  }

  function validateEnvelope(envelope, mode) {
    if (!envelope || typeof envelope !== 'object' || !Number.isFinite(envelope.savedAt) ||
        Date.now() - envelope.savedAt < 0 || Date.now() - envelope.savedAt > maxAgeMs) {
      throw new Error('These recommendations are no longer current. Return to your answers and request updated recommendations.');
    }
    const response = envelope.response;
    if (!response || response.mode !== mode || typeof response.disclaimer !== 'string') {
      throw new Error('The saved recommendation mode is out of date. Return to your answers and request updated recommendations.');
    }
    const saved = preferenceShape(JSON.parse(sessionStorage.getItem(answerKey) || 'null'));
    const resultPrefs = preferenceShape(response.preferences);
    if (JSON.stringify(saved) !== JSON.stringify(resultPrefs)) {
      throw new Error('These recommendations do not match your current answers. Return to your answers and request updated recommendations.');
    }
    const expected = mode === 'demo'
      ? ['Illustrative base-budget matches', 'Illustrative base-budget alternatives',
        'Illustrative whole-unit exploration', 'Illustrative price unknown']
      : ['Best Matches', 'Worth Considering', 'Whole-Unit Rentals to Explore', 'Contact Needed'];
    if (!Array.isArray(response.categories) || response.categories.length !== expected.length ||
        response.categories.some((group, index) => !group || group.name !== expected[index] || !Array.isArray(group.results))) {
      throw new Error('The saved recommendation response is incomplete. Return to your answers and request updated recommendations.');
    }
    for (const group of response.categories) {
      for (const item of group.results) {
        if (!item || !Number.isSafeInteger(item.offer_id) || item.offer_id < 1 || typeof item.name !== 'string' || typeof item.floor_plan !== 'string' ||
            typeof item.base_label !== 'string' || typeof item.total_label !== 'string' ||
            typeof item.pricing_basis !== 'string' || item.fictional !== (mode === 'demo')) {
          throw new Error('The saved recommendation response is invalid. Return to your answers and request updated recommendations.');
        }
      }
    }
    return response;
  }

  function renderPreferenceSummary(preferences) {
    const budget = formatMoney(preferences.budget_cents) + ' individual monthly budget';
    summaryNode.append(text('span', budget, 'summary-chip'));
    const distance = preferences.distance_miles == null ? 'No distance preference'
      : 'Within ' + preferences.distance_miles + ' mile' + (preferences.distance_miles === 1 ? '' : 's') +
        (preferences.distance_required ? ' · must-have' : ' · flexible');
    summaryNode.append(text('span', distance, 'summary-chip'));
    const bedrooms = preferences.bedrooms == null ? 'Any bedrooms'
      : preferences.bedrooms + (preferences.bedrooms === 1 ? ' bedroom' : ' bedrooms') +
        (preferences.bedrooms_required ? ' · must-have' : ' · flexible');
    const bathrooms = preferences.bathrooms == null ? 'Any bathrooms'
      : preferences.bathrooms + (preferences.bathrooms === 1 ? ' bathroom' : ' bathrooms') +
        (preferences.bathrooms_required ? ' · must-have' : ' · flexible');
    summaryNode.append(text('span', bedrooms, 'summary-chip'));
    summaryNode.append(text('span', bathrooms, 'summary-chip'));
    const amenityNames = {gym: 'Gym', study_rooms: 'Study rooms', parking: 'Parking', pool: 'Pool',
      furnished: 'Furnished', in_unit_laundry: 'In-unit laundry'};
    if (!preferences.amenities.length) summaryNode.append(text('span', 'No amenity preferences', 'summary-chip'));
    else for (const code of preferences.amenities) {
      const label = amenityNames[code] || code;
      summaryNode.append(text('span', label + (preferences.mandatory_amenities.includes(code) ? ' · must-have' : ' · flexible'), 'summary-chip'));
    }
  }

  function card(item) {
    const article = document.createElement('article');
    article.className = 'property-card recommendation-card';
    const image = document.createElement('div');
    image.className = 'card-image';
    if (item.fictional) {
      const illustration = document.createElement('img');
      illustration.src = '/static/building.svg';
      illustration.alt = 'Illustrative apartment building artwork, not a specific property';
      image.append(illustration, text('span', 'Fictional illustration', 'ribbon'));
    } else {
      const placeholder = document.createElement('div');
      placeholder.className = 'property-image-placeholder';
      placeholder.setAttribute('role', 'img');
      placeholder.setAttribute('aria-label', 'Property image unavailable');
      placeholder.append(text('span', '⌂', 'placeholder-building'));
      placeholder.append(text('small', 'Property image unavailable'));
      image.append(placeholder);
    }
    article.append(image);

    const body = document.createElement('div');
    body.className = 'card-body result-card-body';
    const actions = document.createElement('div');
    actions.className = 'listing-card-actions';
    const detail = document.createElement('a');
    detail.className = 'secondary small';
    detail.href = '/apartments/' + encodeURIComponent(item.offer_id);
    detail.textContent = 'View details';
    actions.append(detail);
    const selectLabel = document.createElement('label');
    selectLabel.className = 'compare-choice';
    const select = document.createElement('input');
    select.type = 'checkbox';
    select.value = String(item.offer_id);
    select.dataset.compareListing = '';
    select.setAttribute('aria-label', 'Add ' + item.name + ', ' + item.floor_plan + ', to comparison');
    selectLabel.append(select, document.createTextNode(' Compare'));
    actions.append(selectLabel);
    body.append(actions);
    const heading = document.createElement('div');
    heading.className = 'card-heading result-card-heading';
    heading.append(text('h3', item.name));
    const price = document.createElement('div');
    price.append(text('div', item.base_label, 'price result-price'));
    if (item.fictional ? item.pricing_basis !== 'whole_unit' : item.base_label === 'Contact Needed') {
      price.append(text('div', item.pricing_basis.replaceAll('_', ' '), 'price-note result-price-note'));
    }
    heading.append(price);
    body.append(heading);

    const facts = [];
    if (item.bedrooms != null) facts.push(item.bedrooms + (item.bedrooms === 1 ? ' bedroom' : ' bedrooms'));
    if (item.bathrooms != null) facts.push(item.bathrooms + (item.bathrooms === '1' ? ' bathroom' : ' bathrooms'));
    if (item.distance_miles != null) {
      const miles = Number(item.distance_miles);
      facts.push(miles.toLocaleString(undefined, {maximumFractionDigits: 2}) +
        ' mile' + (miles === 1 ? '' : 's') + ' from campus');
    }
    if (facts.length) body.append(text('p', facts.join(' · '), 'meta result-facts'));
    if (item.distance_disclosure) body.append(text('p', item.distance_disclosure, 'fine-print'));
    const amenityOutcomes = (item.preference_outcomes || []).filter(outcome =>
      !['distance', 'bedrooms', 'bathroom_half_units'].includes(outcome.field));
    if (amenityOutcomes.length) body.append(text('p',
      'Amenities: ' + amenityOutcomes.map(outcome => outcome.reason.replace(/\.$/, '')).join(' · '),
      'meta result-amenities'));

    const financial = document.createElement('section');
    financial.className = 'result-financial';
    financial.append(text('p', item.total_label, 'financial-total'));
    if (item.starting_cents != null) financial.append(text('p',
      'Published starting amount: ' + formatMoney(item.starting_cents) + ' / month; exact rent needs confirmation.', 'result-reason'));
    if (item.verified_monthly_fee_subtotal_cents != null) financial.append(text('p',
      'Verified monthly fees: ' + formatMoney(item.verified_monthly_fee_subtotal_cents) + '.', 'result-reason'));
    if (item.individual_lower_bound_cents != null && item.individual_total_cents == null) financial.append(text('p',
      'Known individual monthly lower bound: ' + formatMoney(item.individual_lower_bound_cents) + '.', 'result-reason'));
    const primaryReason = (item.financial_reasons || []).find(reason =>
      reason !== 'Verified monthly base rent.' && reason !== 'Advertised rent covers the entire apartment.');
    if (primaryReason && !item.fictional) financial.append(text('p', primaryReason, 'result-reason'));
    for (const issue of item.financial_issues || []) financial.append(text('p', issue, 'result-issue'));
    body.append(financial);
    if (item.pricing_basis === 'whole_unit' && !item.fictional) body.append(text('p',
      'Whole-unit rental. Your individual monthly cost has not been established.', 'reason result-disclosure'));

    const explanations = document.createElement('details');
    explanations.className = 'result-explanations';
    explanations.append(text('summary', 'Why this recommendation'));
    const explanationList = document.createElement('ul');
    for (const reason of item.financial_reasons || []) explanationList.append(text('li', reason));
    for (const outcome of item.preference_outcomes || []) explanationList.append(text('li', outcome.reason));
    if (explanationList.childElementCount) explanations.append(explanationList);
    else explanations.append(text('p', 'No additional preference explanation is available.', 'fine-print'));
    const dates = [];
    if (item.price_evidence_at) dates.push('Price evidence: ' + new Date(item.price_evidence_at).toLocaleDateString());
    if (item.fee_review_at) dates.push('Mandatory-fee review: ' + new Date(item.fee_review_at).toLocaleDateString());
    if (item.fee_evidence_dates && item.fee_evidence_dates.length) {
      for (const fee of item.fee_evidence_dates) dates.push(fee.name + ' evidence: ' + new Date(fee.verified_at).toLocaleDateString());
    }
    for (const date of dates) explanations.append(text('p', date, 'fine-print'));
    if (item.nonmonthly_charges && item.nonmonthly_charges.length) {
      const list = document.createElement('ul');
      list.className = 'nonmonthly-list';
      for (const fee of item.nonmonthly_charges) {
        const amount = fee.amount_cents == null ? 'Amount needs confirmation' : formatMoney(fee.amount_cents);
        list.append(text('li', fee.name + ': ' + amount + ' (' + fee.frequency.replaceAll('_', ' ') + '; not included in monthly total)'));
      }
      explanations.append(text('h4', 'Separately reviewed nonmonthly charges'));
      explanations.append(list);
    }
    body.append(explanations);
    article.append(body);
    return article;
  }

  function render(response) {
    const prefs = preferenceShape(response.preferences);
    renderPreferenceSummary(prefs);
    let count = 0;
    for (const group of response.categories) {
      const section = document.createElement('section');
      section.className = 'results-section result-group';
      section.append(text('h2', group.name));
      if (!group.results.length) {
        section.append(text('p', response.mode === 'demo'
          ? 'No illustrative examples are in this group for these answers.'
          : 'No approved records are currently available in this group for these answers.', 'empty-results'));
      } else {
        const grid = document.createElement('div');
        grid.className = 'card-grid result-grid';
        for (const item of group.results) {
          grid.append(card(item));
          count += 1;
        }
        section.append(grid);
      }
      groupsNode.append(section);
    }
    if (count === 0) groupsNode.prepend(text('p', response.mode === 'demo'
      ? 'No demonstration examples matched these preferences.'
      : 'No approved housing records are currently available for these preferences.', 'empty-overall'));
  }

  window.readRecommendationSearch = mode => {
    const raw = sessionStorage.getItem(cacheKey);
    if (!raw) throw new Error('Submit your answers to start a current comparison.');
    const envelope = JSON.parse(raw);
    return {response: validateEnvelope(envelope, mode), savedAt: envelope.savedAt,
      expiresAt: envelope.savedAt + maxAgeMs};
  };

  if (!page) return;
  try {
    render(window.readRecommendationSearch(page.dataset.mode).response);
  } catch (failure) {
    fail(failure instanceof SyntaxError ? 'Saved results could not be read. Submit your answers again.' : failure.message);
  }
})();
