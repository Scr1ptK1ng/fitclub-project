// Клиент таңдаған тақырып пен қозғалыс әсерін сақталған баптаумен сәйкестендіру.
const settingsForm = document.querySelector('[data-preferences-form]');
if (settingsForm) {
  settingsForm.querySelectorAll('input[name="theme"]').forEach((input) => {
    input.addEventListener('change', () => {
      document.body.classList.remove('theme-forest', 'theme-sand', 'theme-ocean');
      document.body.classList.add(`theme-${input.value}`);
    });
  });
  settingsForm.querySelectorAll('input[name="motion"]').forEach((input) => {
    input.addEventListener('change', () => document.body.classList.toggle('motion-off', input.value === 'off'));
  });
}

const motionPreference = window.matchMedia('(prefers-reduced-motion: reduce)');
const motionAllowed = () => !document.body.classList.contains('motion-off') && !motionPreference.matches;

if (motionAllowed() && 'IntersectionObserver' in window) {
  const sections = document.querySelectorAll(
    '.club-direction, .club-plan, .auth-card, .club-order, .assistant-answer, '
    + 'body.client-page .digital-pass, body.client-page .club-portal-section, '
    + '.club-schedule-card, .portal-booking-row, .settings-fieldset'
  );
  sections.forEach((section, index) => {
    section.classList.add('reveal');
    section.style.setProperty('--reveal-delay', (index % 3) * 45 + 'ms');
  });
  document.documentElement.classList.add('motion-ready');
  const observer = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (entry.isIntersecting) {
        entry.target.classList.add('in-view');
        observer.unobserve(entry.target);
      }
    });
  }, { threshold: 0.08, rootMargin: '0px 0px 40px 0px' });
  sections.forEach((section) => observer.observe(section));
}

if (motionAllowed()) {
  document.querySelectorAll('[data-count]').forEach((element) => {
    const target = Number(element.dataset.count);
    if (!Number.isInteger(target) || target <= 0 || target > 10000) return;
    element.setAttribute('aria-label', String(target));
    element.textContent = '0';
    let started;
    const step = (time) => {
      if (started === undefined) started = time;
      if (!motionAllowed()) {
        element.textContent = String(target);
        return;
      }
      const progress = Math.min((time - started) / 650, 1);
      element.textContent = String(Math.round(target * (1 - (1 - progress) ** 3)));
      if (progress < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  });
}

// A post response and a deep-linked class should be visible without a second search.
const focusedResult = document.querySelector('#assistant-answer');
if (focusedResult) {
  focusedResult.focus({ preventScroll: true });
  focusedResult.scrollIntoView({ block: 'center', behavior: 'instant' });
}

// Keep submitted controls in place while the server processes the request.
const pendingForms = document.querySelectorAll(
  '.auth-card form, .assistant-form, .club-schedule-action form, '
  + '.portal-booking-row form, .club-plan form, .club-order form'
);
pendingForms.forEach((form) => {
  form.addEventListener('submit', (event) => {
    if (event.defaultPrevented) return;
    form.setAttribute('aria-busy', 'true');
    const button = event.submitter || form.querySelector('button[type="submit"], button:not([type])');
    if (button) button.classList.add('is-submitting');
  });
});
window.addEventListener('pageshow', () => {
  pendingForms.forEach((form) => {
    form.removeAttribute('aria-busy');
    form.querySelectorAll('.is-submitting').forEach(button => button.classList.remove('is-submitting'));
  });
});
