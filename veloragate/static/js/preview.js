/*
  VeloraGate shared UI and portal interactions.
*/

document.documentElement.classList.remove('no-js');

// A browser may restore a portal from its back/forward cache without making a
// request. Force a server-side session check before showing that restored page.
window.addEventListener('pageshow', (event) => {
  if (event.persisted && document.body?.classList.contains('app-body')) {
    window.location.reload();
  }
});

const VG = {
  charts: new Map(),
  lenis: null,
  prefersReduced: window.matchMedia('(prefers-reduced-motion: reduce)').matches,

  init() {
    this.initIcons();
    this.initPasswordToggles();
    this.initCardNumberFormatting();
    this.initNavigation();
    this.applyInitialPortalState();
    this.initMobileMenu();
    this.initSmoothScroll();
    this.initMotion();
    this.initCharts();
    this.initTabs();
    this.initFraudRules();
    this.initPreviewActions();
    this.openInitialModal();
    this.initOtpInputs();
    this.initPasswordStrength();
    this.initFlatpickr();
    this.updatePageTitleFromActiveScreen();
  },

  initIcons() {
    if (window.lucide) lucide.createIcons();
  },

  initPasswordToggles() {
    document.querySelectorAll('.password-toggle').forEach((button) => {
      const inputId = button.getAttribute('aria-controls');
      const input = inputId ? document.getElementById(inputId) : null;
      if (!input) return;

      button.addEventListener('click', () => {
        const passwordIsHidden = input.type === 'password';
        input.type = passwordIsHidden ? 'text' : 'password';
        button.setAttribute('aria-label', passwordIsHidden ? 'Hide password' : 'Show password');
        button.setAttribute('aria-pressed', String(passwordIsHidden));
        button.innerHTML = `<i data-lucide="${passwordIsHidden ? 'eye-off' : 'eye'}"></i>`;
        if (window.lucide) lucide.createIcons();
      });
    });
  },

  initCardNumberFormatting() {
    document.querySelectorAll('[data-card-number-format]').forEach((input) => {
      const formatCardNumber = () => {
        const originalValue = input.value;
        const originalCursor = input.selectionStart ?? originalValue.length;
        const digitsBeforeCursor = originalValue
          .slice(0, originalCursor)
          .replace(/\D/g, '')
          .length;
        const digits = originalValue.replace(/\D/g, '').slice(0, 19);
        const formattedValue = digits.replace(/(\d{4})(?=\d)/g, '$1 ');

        input.value = formattedValue;
        if (document.activeElement !== input) return;

        let cursor = 0;
        let digitsSeen = 0;
        while (cursor < formattedValue.length && digitsSeen < digitsBeforeCursor) {
          if (/\d/.test(formattedValue[cursor])) digitsSeen += 1;
          cursor += 1;
        }
        input.setSelectionRange(cursor, cursor);
      };

      input.addEventListener('input', formatCardNumber);
      formatCardNumber();
    });
  },

  initPasswordStrength() {
    document.querySelectorAll('[data-password-strength]').forEach((meter) => {
      const field = meter.closest('.form-field');
      const input = field?.querySelector('input[type="password"]');
      const label = field?.querySelector('[data-password-strength-label]');
      if (!input || !label) return;

      const updateStrength = () => {
        const value = input.value;
        let score = 0;
        let strength = '';
        let message = 'Use 8–128 characters with an uppercase letter, number and symbol.';

        if (value) {
          if (value.length < 8) {
            score = 1;
            strength = 'too-short';
            message = `Too short — add ${8 - value.length} more character${value.length === 7 ? '' : 's'}.`;
          } else {
            score = 1;
            if (value.length >= 12) score += 1;
            if (/[a-z]/.test(value) && /[A-Z]/.test(value)) score += 1;
            if (/\d/.test(value)) score += 1;
            if (/[^A-Za-z0-9\s]/.test(value)) score += 1;

            const levels = {
              1: ['weak', 'Weak — add uppercase letters, numbers and symbols.'],
              2: ['fair', 'Fair — add more character variety.'],
              3: ['good', 'Good — one more improvement will make it stronger.'],
              4: ['strong', 'Strong password.'],
              5: ['very-strong', 'Very strong password.']
            };
            [strength, message] = levels[score];
          }
        }

        if (strength) {
          meter.dataset.strength = strength;
          label.dataset.strength = strength;
        } else {
          delete meter.dataset.strength;
          delete label.dataset.strength;
        }
        meter.setAttribute('aria-valuenow', String(score));
        meter.setAttribute('aria-valuetext', message);
        label.textContent = message;
      };

      input.addEventListener('input', updateStrength);
      updateStrength();
    });
  },

  initNavigation() {
    document.querySelectorAll('[data-screen-target]').forEach((button) => {
      button.addEventListener('click', () => {
        const target = button.dataset.screenTarget;
        const screen = document.querySelector(`[data-screen="${target}"]`);
        if (!screen) return;

        const current = document.querySelector('.screen.active');
        const activate = () => {
          document.querySelectorAll('.screen').forEach((item) => item.classList.remove('active'));
          document.querySelectorAll('[data-screen-target]').forEach((item) => item.classList.remove('active'));
          screen.classList.add('active');
          document.querySelectorAll(`[data-screen-target="${target}"]`).forEach((item) => item.classList.add('active'));
          document.querySelector('.sidebar')?.classList.remove('open');
          document.querySelector('.overlay')?.classList.remove('open');
          document.body.classList.remove('modal-open');
          window.scrollTo({ top: 0, behavior: this.prefersReduced ? 'auto' : 'smooth' });
          this.updatePageTitleFromActiveScreen();
          this.animateScreen(screen);
          this.resizeCharts();
          if (window.ScrollTrigger) requestAnimationFrame(() => ScrollTrigger.refresh());
        };

        if (!current || this.prefersReduced || !window.gsap) {
          activate();
          return;
        }

        gsap.to(current, {
          opacity: 0,
          y: -12,
          duration: .18,
          ease: 'power2.in',
          onComplete: () => {
            current.style.opacity = '';
            current.style.transform = '';
            activate();
          }
        });
      });
    });
  },

  updatePageTitleFromActiveScreen() {
    const active = document.querySelector('.screen.active');
    const title = active?.dataset.title;
    const topbarTitle = document.querySelector('[data-topbar-title]');
    if (title && topbarTitle) topbarTitle.textContent = title;
  },

  applyInitialPortalState() {
    const target = document.body.dataset.initialScreen;
    if (!target) return;
    const screen = document.querySelector(`[data-screen="${target}"]`);
    if (!screen) return;
    document.querySelectorAll('.screen').forEach((item) => item.classList.remove('active'));
    document.querySelectorAll('[data-screen-target]').forEach((item) => item.classList.remove('active'));
    screen.classList.add('active');
    document.querySelectorAll(`[data-screen-target="${target}"]`).forEach((item) => item.classList.add('active'));
  },

  openInitialModal() {
    const modalId = document.body.dataset.initialModal;
    if (modalId) this.openModal(modalId);
  },

  initMobileMenu() {
    const menu = document.querySelector('.sidebar');
    const overlay = document.querySelector('.overlay');
    document.querySelectorAll('[data-menu-toggle]').forEach((button) => {
      button.addEventListener('click', () => {
        menu?.classList.toggle('open');
        overlay?.classList.toggle('open', menu?.classList.contains('open'));
      });
    });
  },

  initSmoothScroll() {
    if (this.prefersReduced || !window.Lenis) return;
    this.lenis = new Lenis({
      duration: 1.05,
      smoothWheel: true,
      wheelMultiplier: .92,
      touchMultiplier: 1.05
    });

    if (window.gsap && window.ScrollTrigger) {
      this.lenis.on('scroll', ScrollTrigger.update);
      gsap.ticker.add((time) => this.lenis.raf(time * 1000));
      gsap.ticker.lagSmoothing(0);
    } else {
      const raf = (time) => {
        this.lenis.raf(time);
        requestAnimationFrame(raf);
      };
      requestAnimationFrame(raf);
    }
  },

  initMotion() {
    if (this.prefersReduced || !window.gsap || !window.ScrollTrigger) return;
    gsap.registerPlugin(ScrollTrigger);
    if (window.Flip) gsap.registerPlugin(Flip);

    const active = document.querySelector('.screen.active');
    if (active) this.animateScreen(active, true);

    document.querySelectorAll('.auth-copy h1').forEach((heading) => {
      if (!window.SplitType) return;
      const split = new SplitType(heading, { types: 'lines' });
      gsap.from(split.lines, {
        yPercent: 100,
        opacity: 0,
        duration: .9,
        stagger: .12,
        ease: 'power4.out',
        delay: .15
      });
    });

    gsap.from('.auth-card', {
      y: 38,
      opacity: 0,
      scale: .975,
      filter: 'blur(7px)',
      duration: .95,
      ease: 'power4.out',
      delay: .18
    });

    gsap.to('.security-orbit', {
      rotate: 360,
      duration: 40,
      repeat: -1,
      ease: 'none'
    });

    gsap.to('.orbit-node.n2', {
      y: -18,
      duration: 3.4,
      repeat: -1,
      yoyo: true,
      ease: 'sine.inOut'
    });
  },

  animateScreen(screen, initial = false) {
    if (this.prefersReduced || !window.gsap || !window.ScrollTrigger) return;

    ScrollTrigger.getAll().forEach((trigger) => {
      if (trigger.vars?.id?.startsWith('vg-screen-')) trigger.kill();
    });

    const pageHeader = screen.querySelector('.page-header');
    if (pageHeader) {
      gsap.fromTo(pageHeader.children,
        { opacity: 0, y: 24, filter: 'blur(5px)' },
        { opacity: 1, y: 0, filter: 'blur(0px)', duration: .72, stagger: .08, ease: 'power3.out', delay: initial ? .05 : .12 }
      );
    }

    const metrics = screen.querySelectorAll('.reveal-metric');
    if (metrics.length) {
      gsap.fromTo(metrics,
        { opacity: 0, y: (i) => -(42 + i * 12), scale: .97, filter: 'blur(5px)' },
        { opacity: 1, y: 0, scale: 1, filter: 'blur(0px)', duration: .82, stagger: .09, ease: 'power4.out', delay: .18 }
      );
      this.animateCounters(screen);
    }

    const revealSelector = '.reveal, .reveal-up, .reveal-down, .reveal-left, .reveal-right, .reveal-scale, .reveal-table, .reveal-chart, .reveal-security';
    screen.querySelectorAll(revealSelector).forEach((element, index) => {
      if (element.classList.contains('reveal-metric')) return;
      const distance = Number(element.dataset.distance || 48);
      const duration = Number(element.dataset.duration || .78);
      const delay = Number(element.dataset.delay || 0);
      const from = { opacity: 0, filter: 'blur(5px)', scale: element.classList.contains('reveal-scale') ? .96 : 1 };
      if (element.classList.contains('reveal-left')) from.x = -distance;
      else if (element.classList.contains('reveal-right')) from.x = distance;
      else if (element.classList.contains('reveal-down')) from.y = -distance;
      else from.y = distance;

      gsap.fromTo(element, from, {
        opacity: 1,
        x: 0,
        y: 0,
        scale: 1,
        filter: 'blur(0px)',
        duration,
        delay,
        ease: 'power3.out',
        scrollTrigger: {
          id: `vg-screen-${screen.dataset.screen || 'page'}-${index}`,
          trigger: element,
          start: 'top 84%',
          once: true,
          onEnter: () => {
            if (element.classList.contains('reveal-chart')) this.animateChartInside(element);
          }
        }
      });
    });

    screen.querySelectorAll('.reveal-stagger').forEach((group, groupIndex) => {
      const children = group.children;
      gsap.fromTo(children,
        { opacity: 0, y: 34, scale: .98, filter: 'blur(4px)' },
        {
          opacity: 1, y: 0, scale: 1, filter: 'blur(0px)', duration: .65,
          stagger: Number(group.dataset.stagger || .085), ease: 'power3.out',
          scrollTrigger: { id: `vg-screen-stagger-${screen.dataset.screen}-${groupIndex}`, trigger: group, start: 'top 86%', once: true }
        }
      );
    });
  },

  animateCounters(scope = document) {
    if (this.prefersReduced || !window.gsap) return;
    scope.querySelectorAll('[data-count]').forEach((node) => {
      const raw = node.dataset.count;
      const target = Number(raw);
      const prefix = node.dataset.prefix || '';
      const suffix = node.dataset.suffix || '';
      const decimals = Number(node.dataset.decimals || 0);
      const counter = { value: 0 };
      gsap.to(counter, {
        value: target,
        duration: 1.25,
        ease: 'power3.out',
        onUpdate: () => {
          node.textContent = `${prefix}${counter.value.toLocaleString(undefined, { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}${suffix}`;
        }
      });
    });
  },

  initCharts() {
    if (!window.Chart) return;
    Chart.defaults.font.family = 'Inter, system-ui, sans-serif';
    Chart.defaults.color = '#7d899b';
    Chart.defaults.borderColor = '#edf0f4';

    let dashboardChartData = {};
    document.querySelectorAll('#admin-dashboard-data, [data-chart-data]').forEach((dashboardDataNode) => {
      try {
        Object.assign(dashboardChartData, JSON.parse(dashboardDataNode.textContent || '{}'));
      } catch (_error) {
        // Ignore one malformed payload without discarding other dashboards.
      }
    });

    document.querySelectorAll('canvas[data-chart]').forEach((canvas) => {
      const type = canvas.dataset.chart;
      const suppliedData = dashboardChartData[canvas.dataset.chartSource] || null;
      let config;
      if (type === 'line') {
        config = {
          type: 'line',
          data: {
            labels: suppliedData?.labels || ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'],
            datasets: [{
              label: canvas.dataset.label || 'Payment volume',
              data: suppliedData?.values || [0, 0, 0, 0, 0, 0, 0],
              borderColor: '#4f6ef7',
              backgroundColor: 'rgba(79,110,247,.10)',
              tension: .42,
              borderWidth: 2.4,
              fill: true,
              pointRadius: 0,
              pointHoverRadius: 5
            }]
          },
          options: this.chartOptions(false)
        };
      } else if (type === 'doughnut') {
        config = {
          type: 'doughnut',
          data: {
            labels: suppliedData?.labels || ['Successful','Failed','Flagged'],
            datasets: [{
              data: suppliedData?.values || [0, 0, 0],
              backgroundColor: ['#159a68','#dc4353','#7c4dff','#4f6ef7'],
              borderWidth: 0,
              hoverOffset: 5
            }]
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            cutout: '70%',
            plugins: { legend: { position: 'bottom', labels: { boxWidth: 8, usePointStyle: true, pointStyle: 'circle', padding: 18, font: { size: 10 } } } },
            animation: { duration: 0 }
          }
        };
      } else if (type === 'bar') {
        config = {
          type: 'bar',
          data: {
            labels: suppliedData?.labels || ['00:00','04:00','08:00','12:00','16:00','20:00'],
            datasets: [{ label: canvas.dataset.label || 'Transactions', data: suppliedData?.values || [0,0,0,0,0,0], backgroundColor: '#4f6ef7', borderRadius: 7, maxBarThickness: 28 }]
          },
          options: this.chartOptions(false)
        };
      }
      if (config) this.charts.set(canvas, new Chart(canvas, config));
    });
  },

  chartOptions(showLegend = false) {
    return {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { intersect: false, mode: 'index' },
      plugins: {
        legend: { display: showLegend },
        tooltip: { backgroundColor: '#101a2b', padding: 10, titleFont: { size: 11 }, bodyFont: { size: 11 }, displayColors: false }
      },
      scales: {
        x: { grid: { display: false }, border: { display: false }, ticks: { font: { size: 9 } } },
        y: { beginAtZero: true, grid: { color: '#edf0f4' }, border: { display: false }, ticks: { font: { size: 9 } } }
      },
      animation: { duration: 0 }
    };
  },

  animateChartInside(container) {
    const canvas = container.querySelector('canvas');
    const chart = canvas ? this.charts.get(canvas) : null;
    if (!chart || this.prefersReduced) return;
    chart.options.animation = { duration: 1100, easing: 'easeOutQuart' };
    chart.update();
  },

  resizeCharts() {
    this.charts.forEach((chart) => chart.resize());
  },

  initTabs() {
    document.querySelectorAll('[data-tab-group]').forEach((group) => {
      group.querySelectorAll('[data-tab]').forEach((tab) => {
        tab.addEventListener('click', () => {
          const name = tab.dataset.tab;
          group.querySelectorAll('[data-tab]').forEach((item) => item.classList.toggle('active', item === tab));
          const scope = group.closest('.screen') || document;
          scope.querySelectorAll('[data-tab-panel]').forEach((panel) => panel.classList.toggle('hidden', panel.dataset.tabPanel !== name));
          if (window.ScrollTrigger) ScrollTrigger.refresh();
        });
      });
    });
  },

  initFraudRules() {
    const cards = [...document.querySelectorAll('[data-fraud-rule]')];
    if (!cards.length) return;

    cards.forEach((card) => {
      const enabled = card.querySelector('[data-rule-enabled]');
      const range = card.querySelector('[data-rule-range]');
      const number = card.querySelector('[data-rule-number]');
      const startTime = card.querySelector('[data-rule-time-start]');
      const endTime = card.querySelector('[data-rule-time-end]');

      const refreshCard = () => {
        const isEnabled = Boolean(enabled?.checked);
        card.classList.toggle('is-enabled', isEnabled);
        card.querySelectorAll('[data-rule-control]').forEach((control) => {
          control.disabled = !isEnabled;
        });
        this.updateFraudRuleActiveCount();
      };

      const syncRange = (source, normaliseNumber = true) => {
        if (!range || !number) return;
        const minimum = Number(range.min);
        const maximum = Number(range.max);
        if (String(source.value).trim() === '') return;
        const rawValue = Number(source.value);
        if (!Number.isFinite(rawValue)) return;
        const value = Math.min(maximum, Math.max(minimum, rawValue));
        range.value = String(value);
        if (source !== number || normaliseNumber) number.value = String(value);
        const output = card.querySelector('[data-rule-output]');
        if (output) output.textContent = this.formatFraudRuleValue(value, range.dataset.format);
      };

      const updateTimeWindow = () => {
        const output = card.querySelector('[data-rule-time-output]');
        if (!output || !startTime || !endTime) return;
        output.textContent = `${this.formatRuleTime(startTime.value)}–${this.formatRuleTime(endTime.value)}`;
      };

      enabled?.addEventListener('change', refreshCard);
      range?.addEventListener('input', () => syncRange(range));
      number?.addEventListener('input', () => syncRange(number, false));
      number?.addEventListener('blur', () => {
        if (number.value.trim() === '' && range) number.value = range.value;
        syncRange(number);
      });
      startTime?.addEventListener('input', updateTimeWindow);
      endTime?.addEventListener('input', updateTimeWindow);

      if (range) syncRange(range);
      updateTimeWindow();
      refreshCard();
    });

    this.fraudRuleDefaults = this.collectFraudRules();
    const configurationNode = document.getElementById('fraud-rule-data');
    try {
      if (configurationNode) {
        this.applyFraudRuleConfiguration(JSON.parse(configurationNode.textContent || '{}'));
      }
    } catch (_) {
      // The disabled template defaults remain safe if configuration is invalid.
    }
  },

  formatFraudRuleValue(value, format) {
    if (format === 'currency') return `SGD ${Number(value).toLocaleString('en-SG')}`;
    if (format === 'percent') return `${value}%`;
    if (format === 'seconds') return `${value} second${Number(value) === 1 ? '' : 's'}`;
    return String(value);
  },

  formatRuleTime(value) {
    const [hourText, minuteText] = String(value || '00:00').split(':');
    const hour = Number(hourText);
    const suffix = hour >= 12 ? 'PM' : 'AM';
    const displayHour = hour % 12 || 12;
    return `${displayHour}:${minuteText || '00'} ${suffix}`;
  },

  updateFraudRuleActiveCount() {
    const toggles = [...document.querySelectorAll('[data-fraud-rule] [data-rule-enabled]')];
    const count = toggles.filter((toggle) => toggle.checked).length;
    const badge = document.querySelector('[data-fraud-active-count]');
    if (badge) {
      badge.textContent = `${count} of ${toggles.length} enabled`;
      badge.className = `status-badge ${count ? 'status-success' : 'status-info'}`;
    }
  },

  collectFraudRules() {
    const configuration = {};
    document.querySelectorAll('[data-fraud-rule]').forEach((card) => {
      const id = card.dataset.fraudRule;
      const range = card.querySelector('[data-rule-range]');
      configuration[id] = {
        enabled: Boolean(card.querySelector('[data-rule-enabled]')?.checked),
        threshold: range ? Number(range.value) : undefined,
        startTime: card.querySelector('[data-rule-time-start]')?.value,
        endTime: card.querySelector('[data-rule-time-end]')?.value,
        action: card.querySelector('[data-rule-action]')?.value || 'otp'
      };
    });
    return configuration;
  },

  applyFraudRuleConfiguration(configuration) {
    if (!configuration || typeof configuration !== 'object') return;
    document.querySelectorAll('[data-fraud-rule]').forEach((card) => {
      const values = configuration[card.dataset.fraudRule];
      if (!values || typeof values !== 'object') return;
      const enabled = card.querySelector('[data-rule-enabled]');
      const range = card.querySelector('[data-rule-range]');
      const number = card.querySelector('[data-rule-number]');
      const startTime = card.querySelector('[data-rule-time-start]');
      const endTime = card.querySelector('[data-rule-time-end]');
      const action = card.querySelector('[data-rule-action]');

      if (enabled) enabled.checked = Boolean(values.enabled);
      if (range && Number.isFinite(Number(values.threshold))) {
        const threshold = Math.min(Number(range.max), Math.max(Number(range.min), Number(values.threshold)));
        range.value = String(threshold);
        if (number) number.value = String(threshold);
      }
      if (startTime && /^\d{2}:\d{2}$/.test(values.startTime || '')) startTime.value = values.startTime;
      if (endTime && /^\d{2}:\d{2}$/.test(values.endTime || '')) endTime.value = values.endTime;
      if (action && [...action.options].some((option) => option.value === values.action)) action.value = values.action;

      enabled?.dispatchEvent(new Event('change'));
      range?.dispatchEvent(new Event('input'));
      startTime?.dispatchEvent(new Event('input'));
    });
    this.updateFraudRuleActiveCount();
  },

  async saveFraudRules() {
    const configurationNode = document.getElementById('fraud-rule-data');
    const url = configurationNode?.dataset.saveUrl;
    const csrfToken = configurationNode?.dataset.csrfToken;
    if (!url || !csrfToken) {
      this.toast('The fraud-rule service is unavailable.', 'danger');
      return;
    }
    try {
      const response = await fetch(url, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken, Accept: 'application/json' },
        body: JSON.stringify(this.collectFraudRules())
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.message || 'The rules could not be saved.');
      this.applyFraudRuleConfiguration(payload.configuration);
      configurationNode.textContent = JSON.stringify(payload.configuration);
      this.toast(payload.message, 'success');
    } catch (_) {
      this.toast(_.message || 'The fraud-rule configuration could not be saved.', 'danger');
    }
  },

  async resetFraudRules() {
    const configurationNode = document.getElementById('fraud-rule-data');
    const url = configurationNode?.dataset.resetUrl;
    const csrfToken = configurationNode?.dataset.csrfToken;
    if (!url || !csrfToken) {
      this.toast('The fraud-rule service is unavailable.', 'danger');
      return;
    }
    try {
      const response = await fetch(url, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'X-CSRF-Token': csrfToken, Accept: 'application/json' }
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.message || 'The rules could not be reset.');
      this.applyFraudRuleConfiguration(payload.configuration);
      configurationNode.textContent = JSON.stringify(payload.configuration);
      this.toast(payload.message, 'success');
    } catch (_) {
      this.toast(_.message || 'The fraud-rule configuration could not be reset.', 'danger');
    }
  },

  initPreviewActions() {
    document.addEventListener('click', (event) => {
      const action = event.target.closest('[data-action]');
      if (!action) return;
      const type = action.dataset.action;

      const actions = {
        toast: () => { this.toast(action.dataset.message || 'Action completed.'); if (action.closest('.modal')) setTimeout(() => this.closeOverlays(), 180); },
        modal: () => this.openModal(action.dataset.modal),
        drawer: () => this.openDrawer(action.dataset.drawer),
        close: () => this.closeOverlays(),
        logout: () => this.confirmLogout(),
        editProfile: () => this.toggleProfileEdit(true),
        cancelProfile: () => this.toggleProfileEdit(false),
        copy: () => this.copyText(action.dataset.copy || ''),
        toggleFilter: () => this.toggleFilterPanel(action.dataset.target),
        merchantTransaction: () => this.showMerchantTransaction(action),
        customerTransaction: () => this.showCustomerTransaction(action),
        adminAccount: () => this.showAdminAccount(action),
        adminTransaction: () => this.showAdminTransaction(action),
        saveFraudRules: () => this.saveFraudRules(),
        resetFraudRules: () => this.resetFraudRules(),
        switchScreen: () => document.querySelector(`[data-screen-target="${action.dataset.target}"]`)?.click()
      };
      actions[type]?.();
    });

    document.querySelectorAll('.overlay').forEach((overlay) => overlay.addEventListener('click', () => this.closeOverlays()));
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') this.closeOverlays();
    });
  },

  openModal(id) {
    const modal = document.getElementById(id);
    if (!modal) return;
    document.querySelector('.overlay')?.classList.add('open');
    modal.classList.add('open');
    document.body.classList.add('modal-open');
    if (window.gsap && !this.prefersReduced) gsap.fromTo(modal, { xPercent: -50, yPercent: -48, scale: .96, opacity: 0 }, { xPercent: -50, yPercent: -50, scale: 1, opacity: 1, duration: .3, ease: 'power3.out' });
  },

  openDrawer(id) {
    const drawer = document.getElementById(id);
    if (!drawer) return;
    document.querySelector('.overlay')?.classList.add('open');
    drawer.classList.add('open');
    document.body.classList.add('modal-open');
    if (window.gsap && !this.prefersReduced) gsap.fromTo(drawer, { x: '100%' }, { x: 0, duration: .38, ease: 'power4.out' });
  },

  showMerchantTransaction(action) {
    const drawer = document.getElementById('merchant-transaction-drawer');
    if (!drawer) return;
    const values = {
      reference: action.dataset.reference || '—',
      order: action.dataset.order || '—',
      customer: action.dataset.customer || '—',
      amount: action.dataset.amount || '—',
      created: action.dataset.created || '—',
      method: action.dataset.method || '—',
      status: (action.dataset.status || 'unknown').replaceAll('_', ' '),
      bankReference: action.dataset.bankReference || '—',
      settlementStatus: (action.dataset.settlementStatus || 'not started').replaceAll('_', ' '),
      settlementReference: action.dataset.settlementReference || '—',
      failure: action.dataset.failure || '—'
    };
    drawer.querySelectorAll('[data-merchant-transaction-field]').forEach((field) => {
      const fieldName = field.dataset.merchantTransactionField;
      const value = values[fieldName] || '—';
      field.textContent = ['status', 'settlementStatus'].includes(fieldName)
        ? value.replace(/\b\w/g, (letter) => letter.toUpperCase()) : value;
    });
    const status = action.dataset.status || 'unknown';
    const badge = drawer.querySelector('[data-merchant-transaction-badge]');
    if (badge) {
      const statusClass = status === 'approved' ? 'status-success'
        : ['declined', 'blocked', 'cancelled'].includes(status) ? 'status-failed'
        : status === 'flagged' ? 'status-flagged'
        : status === 'unknown' ? 'status-neutral' : 'status-pending';
      badge.className = `status-badge ${statusClass}`;
      badge.textContent = status.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
    }
    this.openDrawer('merchant-transaction-drawer');
  },

  showCustomerTransaction(action) {
    const drawer = document.getElementById('customer-transaction-drawer');
    if (!drawer) return;
    const values = {
      reference: action.dataset.reference || '—',
      order: action.dataset.order || '—',
      merchant: action.dataset.merchant || '—',
      amount: action.dataset.amount || '—',
      created: action.dataset.created || '—',
      method: action.dataset.method || '—',
      status: (action.dataset.status || 'unknown').replaceAll('_', ' '),
      settlementStatus: (action.dataset.settlementStatus || 'not started').replaceAll('_', ' '),
      failure: action.dataset.failure || '—'
    };
    drawer.querySelectorAll('[data-customer-transaction-field]').forEach((field) => {
      const fieldName = field.dataset.customerTransactionField;
      const value = values[fieldName] || '—';
      field.textContent = ['status', 'settlementStatus'].includes(fieldName)
        ? value.replace(/\b\w/g, (letter) => letter.toUpperCase()) : value;
    });
    const status = action.dataset.status || 'unknown';
    const badge = drawer.querySelector('[data-customer-transaction-badge]');
    if (badge) {
      const statusClass = status === 'approved' ? 'status-success'
        : ['declined', 'blocked', 'cancelled'].includes(status) ? 'status-failed'
        : status === 'flagged' ? 'status-flagged'
        : status === 'unknown' ? 'status-neutral' : 'status-pending';
      badge.className = `status-badge ${statusClass}`;
      badge.textContent = status.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
    }
    this.openDrawer('customer-transaction-drawer');
  },

  showAdminTransaction(action) {
    const drawer = document.getElementById('admin-transaction-drawer');
    if (!drawer) return;
    const values = {
      reference: action.dataset.reference || '—',
      order: action.dataset.order || '—',
      customer: action.dataset.customer || '—',
      merchant: action.dataset.merchant || '—',
      bank: action.dataset.bank || '—',
      method: action.dataset.method || '—',
      amount: action.dataset.amount || '—',
      created: action.dataset.created || '—',
      bankReference: action.dataset.bankReference || '—',
      settlementStatus: (action.dataset.settlementStatus || 'not started').replaceAll('_', ' '),
      settlementReference: action.dataset.settlementReference || '—',
      risk: action.dataset.risk || 'Not assessed',
      failure: action.dataset.failure || '—'
    };
    drawer.querySelectorAll('[data-admin-transaction-field]').forEach((field) => {
      const fieldName = field.dataset.adminTransactionField;
      const value = values[fieldName] || '—';
      field.textContent = fieldName === 'settlementStatus'
        ? value.replace(/\b\w/g, (letter) => letter.toUpperCase()) : value;
    });
    const status = action.dataset.status || 'unknown';
    const badge = drawer.querySelector('[data-admin-transaction-badge]');
    if (badge) {
      const statusClass = status === 'approved' ? 'status-success'
        : ['declined', 'blocked', 'cancelled'].includes(status) ? 'status-failed'
        : status === 'flagged' ? 'status-flagged'
        : status === 'unknown' ? 'status-neutral' : 'status-pending';
      badge.className = `status-badge ${statusClass}`;
      badge.textContent = status.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
    }
    const reviewForm = drawer.querySelector('[data-admin-review-form]');
    if (reviewForm) {
      const reviewPending = status === 'flagged' && (action.dataset.risk || '').toLowerCase().startsWith('review');
      reviewForm.classList.toggle('hidden', !reviewPending);
      reviewForm.action = reviewPending ? (action.dataset.reviewUrl || '') : '';
    }
    this.openDrawer('admin-transaction-drawer');
  },

  showAdminAccount(action) {
    const drawer = document.getElementById('account-drawer');
    if (!drawer) return;
    const values = {
      id: action.dataset.id || '—',
      name: action.dataset.name || '—',
      email: action.dataset.email || '—',
      phone: action.dataset.phone || '—',
      role: action.dataset.role || '—',
      created: action.dataset.created || '—'
    };
    drawer.querySelectorAll('[data-admin-account-field]').forEach((field) => {
      field.textContent = values[field.dataset.adminAccountField] || '—';
    });
    const status = action.dataset.status || 'unknown';
    const badge = drawer.querySelector('[data-admin-account-badge]');
    if (badge) {
      badge.className = `status-badge ${status === 'active' ? 'status-success' : 'status-neutral'}`;
      badge.textContent = status.replace(/\b\w/g, (letter) => letter.toUpperCase());
    }
    this.openDrawer('account-drawer');
  },

  closeOverlays() {
    const modal = document.querySelector('.modal.open');
    const drawer = document.querySelector('.drawer.open');
    const done = () => {
      document.querySelectorAll('.modal.open,.drawer.open').forEach((item) => item.classList.remove('open'));
      document.querySelector('.sidebar')?.classList.remove('open');
      document.querySelector('.overlay')?.classList.remove('open');
      document.body.classList.remove('modal-open');
    };
    if (window.gsap && !this.prefersReduced && (modal || drawer)) {
      gsap.to(modal || drawer, { opacity: 0, x: drawer ? '100%' : undefined, scale: modal ? .97 : 1, duration: .2, ease: 'power2.in', onComplete: () => { if (modal) modal.style.opacity = ''; if (drawer) { drawer.style.opacity = ''; drawer.style.transform = ''; } done(); } });
    } else done();
  },

  toast(message, tone = 'primary') {
    if (window.Toastify) {
      const colors = { primary: 'linear-gradient(135deg,#4f6ef7,#6366f1)', success: 'linear-gradient(135deg,#159a68,#0f8258)', danger: 'linear-gradient(135deg,#dc4353,#bd3040)' };
      Toastify({ text: message, duration: 2600, gravity: 'bottom', position: 'right', close: false, stopOnFocus: true, style: { background: colors[tone] || colors.primary, borderRadius: '9px', boxShadow: '0 18px 40px rgba(15,23,42,.16)', fontSize: '12px', fontWeight: '700' } }).showToast();
    }
  },

  confirmLogout() {
    const submitLogout = () => document.getElementById('logout-form')?.requestSubmit();
    if (!window.Swal) {
      submitLogout();
      return;
    }
    Swal.fire({
      title: 'Log out of VeloraGate?',
      text: 'Your session will end and you will return to the login screen.',
      icon: 'question',
      showCancelButton: true,
      confirmButtonText: 'Logout',
      confirmButtonColor: '#dc4353',
      cancelButtonColor: '#667085',
      customClass: { popup: 'vg-swal' }
    }).then((result) => {
      if (result.isConfirmed) submitLogout();
    });
  },

  toggleProfileEdit(editing) {
    document.querySelectorAll('[data-profile-input]').forEach((input) => {
      if (!editing) input.value = input.defaultValue;
      input.disabled = !editing;
    });
    document.querySelectorAll('[data-edit-state]').forEach((item) => item.classList.toggle('hidden', !editing));
    document.querySelectorAll('[data-view-state]').forEach((item) => item.classList.toggle('hidden', editing));
  },

  copyText(value) {
    const clipboardWrite = navigator.clipboard?.writeText?.(value);
    if (clipboardWrite) {
      clipboardWrite
        .then(() => this.toast('Copied to clipboard.', 'success'))
        .catch(() => this.toast('Copy is unavailable in this browser.', 'danger'));
      return;
    }
    this.toast('Copy is unavailable in this browser.', 'danger');
  },

  toggleFilterPanel(id) {
    const panel = document.getElementById(id);
    if (!panel) return;
    panel.classList.toggle('hidden');
    if (window.gsap && !this.prefersReduced && !panel.classList.contains('hidden')) gsap.fromTo(panel, { y: -10, opacity: 0 }, { y: 0, opacity: 1, duration: .28, ease: 'power2.out' });
    if (window.ScrollTrigger) ScrollTrigger.refresh();
  },

  initOtpInputs() {
    document.querySelectorAll('.otp-box').forEach((input, index, list) => {
      input.addEventListener('input', () => {
        input.value = input.value.replace(/\D/g, '').slice(0,1);
        if (input.value && list[index + 1]) list[index + 1].focus();
      });
      input.addEventListener('keydown', (event) => {
        if (event.key === 'Backspace' && !input.value && list[index - 1]) list[index - 1].focus();
      });
      input.addEventListener('paste', (event) => {
        const digits = event.clipboardData.getData('text').replace(/\D/g,'').slice(0,6).split('');
        if (!digits.length) return;
        event.preventDefault();
        digits.forEach((digit, i) => { if (list[i]) list[i].value = digit; });
        list[Math.min(digits.length,6)-1]?.focus();
      });
    });
  },

  initFlatpickr() {
    if (!window.flatpickr) return;
    document.querySelectorAll('[data-date]').forEach((input) => flatpickr(input, { dateFormat: 'd M Y', allowInput: true }));
    document.querySelectorAll('[data-date-range]').forEach((input) => flatpickr(input, { mode: 'range', dateFormat: 'd M Y', allowInput: true }));
  }
};

document.addEventListener('DOMContentLoaded', () => VG.init());
