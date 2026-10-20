(() => {
  const form = document.querySelector('[data-payment-form]');
  const panel = document.querySelector('[data-payment-progress]');
  if (!form || !panel || !window.fetch || !window.FormData) return;

  const stepOrder = ['fraud', 'authorisation', 'settlement', 'payment'];
  const messageNode = panel.querySelector('[data-progress-message]');
  const titleNode = panel.querySelector('h2');
  let pollTimer = null;
  let requestFinished = false;

  const wait = (milliseconds) => new Promise((resolve) => window.setTimeout(resolve, milliseconds));

  function setStep(name, state) {
    const step = panel.querySelector(`[data-progress-step="${name}"]`);
    if (!step) return;
    step.classList.remove('is-active', 'is-complete', 'is-failed', 'is-action-required');
    if (state && state !== 'pending') step.classList.add(`is-${state}`);
    const marker = step.querySelector('[data-progress-marker]');
    if (!marker) return;
    marker.textContent = state === 'complete' ? '✓'
      : state === 'failed' ? '!'
      : state === 'action_required' ? '•'
      : String(stepOrder.indexOf(name) + 1);
  }

  function applyProgress(payload) {
    if (!payload || !payload.steps) return;
    stepOrder.forEach((name) => setStep(name, payload.steps[name] || 'pending'));
    if (payload.message && messageNode) messageNode.textContent = payload.message;
    const paymentState = payload.steps.payment;
    panel.classList.toggle('is-finished', paymentState === 'complete');
    panel.classList.toggle('is-failed', paymentState === 'failed' || paymentState === 'action_required');
    if (paymentState === 'complete' && titleNode) titleNode.textContent = 'Payment successful';
    if (paymentState === 'failed' && titleNode) titleNode.textContent = 'Payment not completed';
    if (paymentState === 'action_required' && titleNode) titleNode.textContent = 'Action required';
  }

  async function loadProgress() {
    const url = form.dataset.progressUrl;
    if (!url) return null;
    try {
      const response = await fetch(url, {
        credentials: 'same-origin',
        cache: 'no-store',
        headers: { Accept: 'application/json' }
      });
      if (!response.ok) return null;
      const payload = await response.json();
      applyProgress(payload);
      return payload;
    } catch (_error) {
      return null;
    }
  }

  async function pollProgress() {
    if (requestFinished) return;
    await loadProgress();
    if (!requestFinished) pollTimer = window.setTimeout(pollProgress, 350);
  }

  async function showConfirmedSuccess() {
    const confirmed = {
      fraud: 'complete',
      authorisation: 'complete',
      settlement: 'complete',
      payment: 'complete'
    };
    for (const name of stepOrder) {
      const step = panel.querySelector(`[data-progress-step="${name}"]`);
      if (!step?.classList.contains('is-complete')) {
        setStep(name, name === 'payment' ? 'active' : 'complete');
        if (name !== 'payment') await wait(260);
      }
    }
    setStep('payment', confirmed.payment);
    panel.classList.add('is-finished');
    panel.classList.remove('is-failed');
    if (titleNode) titleNode.textContent = 'Payment successful';
    if (messageNode) messageNode.textContent = 'All payment steps completed successfully.';
  }

  function restoreForm(message) {
    form.removeAttribute('aria-busy');
    panel.hidden = true;
    document.querySelectorAll('[data-payment-secondary]').forEach((element) => { element.hidden = false; });
    form.querySelectorAll('button, input').forEach((control) => { control.disabled = false; });
    const existing = document.querySelector('[data-live-payment-error]');
    if (existing) existing.remove();
    const error = document.createElement('div');
    error.className = form.closest('.auth-card') ? 'auth-flash auth-flash-error' : 'flash flash-error';
    error.dataset.livePaymentError = '';
    error.setAttribute('role', 'alert');
    error.textContent = message || 'The payment could not be started. Please try again.';
    form.before(error);
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (form.getAttribute('aria-busy') === 'true') return;

    const body = new FormData(form);
    form.setAttribute('aria-busy', 'true');
    form.querySelectorAll('button, input').forEach((control) => { control.disabled = true; });
    panel.hidden = false;
    panel.classList.remove('is-finished', 'is-failed');
    stepOrder.forEach((name) => setStep(name, 'pending'));
    const startStage = form.dataset.startStage || 'fraud';
    const startIndex = stepOrder.indexOf(startStage);
    stepOrder.slice(0, Math.max(startIndex, 0)).forEach((name) => setStep(name, 'complete'));
    setStep(startStage, 'active');
    document.querySelectorAll('[data-payment-secondary]').forEach((element) => { element.hidden = true; });
    if (titleNode) titleNode.textContent = 'Processing your payment';
    if (messageNode) messageNode.textContent = startStage === 'fraud'
      ? 'Running fraud assessment.'
      : 'Verifying your code and preparing card authorisation.';
    panel.scrollIntoView({ behavior: 'smooth', block: 'center' });

    requestFinished = false;
    pollTimer = window.setTimeout(pollProgress, 250);
    try {
      const response = await fetch(form.action, {
        method: 'POST',
        body,
        credentials: 'same-origin',
        headers: {
          Accept: 'application/json',
          'X-Requested-With': 'payment-progress'
        }
      });
      const contentType = response.headers.get('content-type') || '';
      if (!contentType.includes('application/json')) {
        window.location.assign(response.url || form.action);
        return;
      }
      const payload = await response.json();
      requestFinished = true;
      if (pollTimer) window.clearTimeout(pollTimer);
      await loadProgress();

      if (payload.error) {
        restoreForm(payload.message);
        return;
      }
      if (payload.next_url) {
        if (messageNode) messageNode.textContent = payload.message || 'Additional verification is required.';
        await wait(650);
        window.location.assign(payload.next_url);
        return;
      }
      if (payload.status === 'approved') {
        await showConfirmedSuccess();
        await wait(700);
      } else if (payload.message && messageNode) {
        messageNode.textContent = payload.message;
        await wait(700);
      }
      window.location.assign(payload.result_url);
    } catch (_error) {
      requestFinished = true;
      if (pollTimer) window.clearTimeout(pollTimer);
      restoreForm('The live payment connection was interrupted. Check the transaction before trying again.');
    }
  });
})();
